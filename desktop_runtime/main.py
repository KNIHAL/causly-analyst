"""Desktop runtime: wires every backend module into one FastAPI app.

This is the process Tauri spawns as a sidecar for the desktop app. It:
  - builds one ToolGateway with every module's contracts registered
  - builds an AgentLoop per request (provider chosen by the frontend, BYOK)
  - exposes POST /chat as an SSE stream (tool-call/tool-result/final events)
  - exposes GET /health so the Tauri shell knows the sidecar is ready

BYOK: the frontend sends the user's own API key + provider + model on each
request. Nothing is persisted server-side except the local SQLite catalogs
under ~/.causly-analyst and whatever the investigation store / dataset
registry hold in-memory for the life of the process.
"""
from __future__ import annotations

import asyncio
import shutil
import filecmp
import importlib
import json
import logging
import os
import re
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel, Field

from agent_core import (
    AgentCancelled,
    AgentLoop,
    ConversationContext,
    error_code,
    friendly_error_message,
    tool_specs_from_gateway,
)
from artifacts_visualization.output_dirs import ENV_OUTPUT_DIR, charts_dir, output_root
from artifacts_visualization.gateway_adapter import make_artifacts_visualization_contracts
from artifacts_visualization.repository import ArtifactRepository
from connectors.csv_connector import CSVConnector
from connectors.errors import EntityNotFoundError
from connectors.excel_connector import ExcelConnector
from connectors.gateway_adapter import make_connector_contracts
from connectors.registry import DatasetRegistry
from desktop_runtime import data_files
from desktop_runtime.app_paths import resolve_app_data_dir
from desktop_runtime.connections import ConnectionManager, ConnectionSetupError
from desktop_runtime.lifecycle import watch_parent_if_requested
from desktop_runtime.security import install_security, runtime_token
from desktop_runtime.tool_groups import split_tools
from desktop_runtime.usage import UsageStore
from data_catalog import CatalogRepository, make_data_catalog_contracts
from data_catalog import make_engine as make_catalog_engine
from data_catalog import make_session_factory as make_catalog_session_factory
from artifacts_visualization.db import make_engine as make_artifacts_engine
from artifacts_visualization.db import make_session_factory as make_artifacts_session_factory
from execution_backend import LocalExecutor, make_execute_code_contract
from investigation_engine.gateway_adapter import make_investigation_engine_contracts
from investigation_engine.loop_controller import InvestigationLoopController
from investigation_engine.persistence import get_default_store
from settings import ProviderNotFoundError, MappingNotFoundError, SettingsRepository
from settings import make_engine as make_settings_engine
from settings import make_session_factory as make_settings_session_factory
from settings.contracts import (
    DataSourceMappingIn,
    DataSourceMappingOut,
    DataSourceMappingUpdate,
    ProviderIn,
    ProviderOut,
    ProviderUpdate,
    SystemPromptIn,
    SystemPromptOut,
)
from tool_gateway import AuditLogger, ToolGateway
from tool_gateway.contracts import Permission

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger("desktop_runtime")

APP_DATA_DIR = resolve_app_data_dir()
# Charts and exports go into the app data folder (they must survive restarts).
os.environ[ENV_OUTPUT_DIR] = str(APP_DATA_DIR)


DATA_DIR_FILE = APP_DATA_DIR / "data_dir.txt"
# Counts of model calls (tokens, seconds), never content; see desktop_runtime/usage.py.
USAGE = UsageStore(APP_DATA_DIR / "usage.db")


def load_data_folder() -> Path:
    """The folder CSV/Excel files are read from: $CAUSLY_DATA_DIR, else the last folder the
    user picked (saved in data_dir.txt), else ~/.causly-analyst/data."""
    env = os.environ.get("CAUSLY_DATA_DIR")
    if env:
        return Path(env).expanduser()
    try:
        saved = DATA_DIR_FILE.read_text(encoding="utf-8").strip()
        if saved and Path(saved).is_dir():
            return Path(saved)
    except OSError:
        pass
    default = APP_DATA_DIR / "data"
    default.mkdir(parents=True, exist_ok=True)
    return default


def attach_data_folder(registry: DatasetRegistry, roots: list[Path], folder: Path) -> None:
    """Point the CSV and Excel connectors at `folder` and make it the only place
    execute_code may read `file_path` from. Mutates `roots` in place (execute_code holds it)."""
    folder = Path(folder).resolve()
    registry.register_connector(CSVConnector(folder))
    registry.register_connector(ExcelConnector(folder))
    roots[:] = [folder]


@dataclass
class Runtime:
    """Every shared, stateful object the HTTP layer needs.

    Built once at process start. The same investigation store and
    artifacts repo back both the agent-facing tools (via ToolGateway) and
    the desktop app's own status/artifact-browsing endpoints below, so
    what the agent does and what the UI shows are always the same data.
    """

    gateway: ToolGateway
    investigations: InvestigationLoopController
    artifacts: ArtifactRepository
    settings: SettingsRepository
    datasets: DatasetRegistry
    data_roots: list[Path]
    connections: ConnectionManager


def build_runtime() -> Runtime:
    """Wire every module's ToolContracts into one ToolGateway, and keep
    direct handles to the investigation store / artifacts repo for the
    desktop app's own REST endpoints (status display, artifact download).

    Fully permissive on purpose: the desktop app is single-user/local (the
    user's own machine, their own BYOK key), so every Permission is granted
    at startup rather than negotiated per tool call. Revisit if a future
    "review tool calls before they run" setting needs finer control.
    """
    # The audit log goes in the app data folder: the default (a relative path) would land next to
    # the program, i.e. inside the install folder.
    gateway = ToolGateway(
        granted_permissions=set(Permission), audit_logger=AuditLogger(APP_DATA_DIR / "audit_log.jsonl")
    )

    catalog_repo = CatalogRepository(make_catalog_session_factory(make_catalog_engine(APP_DATA_DIR / "catalog.db")))
    for contract in make_data_catalog_contracts(catalog_repo):
        gateway.register(contract)

    # One registry is shared by connectors, execute_code, investigations and charts, so a
    # dataset_id returned by any tool is valid in every other tool.
    dataset_registry = DatasetRegistry()
    data_roots: list[Path] = []  # folders execute_code's `file_path` may point into
    attach_data_folder(dataset_registry, data_roots, load_data_folder())
    for contract in make_connector_contracts(dataset_registry):
        gateway.register(contract)

    def resolve_dataset(dataset_id: str):
        return dataset_registry.get_dataset(dataset_id).df

    def register_result(df) -> str:
        return dataset_registry.register_dataframe(df, source="execute_code", entity="result").dataset_id

    gateway.register(
        make_execute_code_contract(
            LocalExecutor(),
            dataset_resolver=resolve_dataset,
            dataset_registrar=register_result,
            dataset_loader=lambda source, entity: dataset_registry.fetch_dataset(source, entity).dataset_id,
            allowed_file_roots=data_roots,
        )
    )

    investigation_store = get_default_store()
    for contract in make_investigation_engine_contracts(investigation_store, dataset_resolver=resolve_dataset):
        gateway.register(contract)

    artifacts_repo = ArtifactRepository(
        make_artifacts_session_factory(make_artifacts_engine(APP_DATA_DIR / "artifacts.db"))
    )
    for contract in make_artifacts_visualization_contracts(artifacts_repo, dataset_resolver=resolve_dataset):
        gateway.register(contract)

    settings_repo = SettingsRepository(make_settings_session_factory(make_settings_engine(APP_DATA_DIR / "settings.db")))

    return Runtime(
        gateway=gateway,
        investigations=InvestigationLoopController(store=investigation_store),
        artifacts=artifacts_repo,
        settings=settings_repo,
        datasets=dataset_registry,
        data_roots=data_roots,
        connections=ConnectionManager(dataset_registry, settings_repo),
    )


RUNTIME = build_runtime()
GATEWAY = RUNTIME.gateway

# Saved connections reconnect in the background: some connectors talk to the network
# while they are created, and the server must not wait for that before it can answer.
threading.Thread(target=RUNTIME.connections.load_saved, name="load-connections", daemon=True).start()

# Provider SDKs (anthropic, google-genai, groq) take several seconds to import, so they are
# loaded on first use instead of when the runtime starts.
_PROVIDER_CLASSES = {
    "claude": ("agent_core.providers.claude", "ClaudeProvider"),
    "gemini": ("agent_core.providers.gemini", "GeminiProvider"),
    "groq": ("agent_core.providers.groq_provider", "GroqProvider"),
}


def provider_class(name: str) -> type:
    module, cls = _PROVIDER_CLASSES[name]
    return getattr(importlib.import_module(module), cls)


app = FastAPI(title="Causly Analyst Runtime")
install_security(app, token=runtime_token())


class ChatMessage(BaseModel):
    role: Literal["user", "assistant", "tool"]
    content: str | None = None


class ChatRequest(BaseModel):
    # provider/api_key/model are optional now: if omitted, the default
    # provider saved in Settings is used. Still overridable per-request so
    # the frontend's "pick a connected model for this message" affordance
    # keeps working without a Settings round-trip.
    provider: Literal["claude", "gemini", "groq"] | None = None
    api_key: str | None = None
    model: str | None = None
    system: str | None = None
    history: list[ChatMessage] = []
    message: str
    # Which UI chat this message belongs to; only used to total usage per chat.
    chat_id: str | None = Field(default=None, max_length=64)


@app.get("/usage")
def usage_summary(period: Literal["today", "month", "all"] = "month") -> dict[str, Any]:
    """Tokens and time used by this app: totals, per model and per day."""
    return USAGE.summary(period)


@app.get("/usage/chats/{chat_id}")
def usage_for_chat(chat_id: str) -> dict[str, Any]:
    """Totals for one chat (kept even after the chat is deleted in the UI)."""
    return USAGE.chat_total(chat_id)


@app.get("/health")
def health() -> dict[str, Any]:
    return {"status": "ok", "tools": GATEWAY.list_tools()}


# -- investigation status -----------------------------------------------


class StartInvestigationRequest(BaseModel):
    question: str


@app.post("/investigations")
def start_investigation(req: StartInvestigationRequest) -> dict[str, Any]:
    """Create a new investigation and return its id + initial state.

    Not a ToolContract on purpose: starting an investigation is a desktop-
    app-level action (the UI's "Investigate" affordance), while the agent's
    tools (create_hypothesis/test_hypothesis/...) all operate on an
    investigation_id the app hands it after this call.
    """
    state = RUNTIME.investigations.start(req.question)
    return state.to_dict()


@app.get("/investigations/{investigation_id}")
def get_investigation(investigation_id: str) -> dict[str, Any]:
    state = RUNTIME.investigations.load(investigation_id)
    if state is None:
        raise HTTPException(status_code=404, detail=f"No investigation with id {investigation_id}")
    return state.to_dict()


# -- artifacts -------------------------------------------------------------


@app.get("/artifacts")
def list_artifacts(artifact_type: str | None = None) -> dict[str, Any]:
    return {"artifacts": RUNTIME.artifacts.list(artifact_type)}


@app.get("/artifacts/{artifact_id}")
def get_artifact(artifact_id: int) -> dict[str, Any]:
    try:
        return RUNTIME.artifacts.get(artifact_id)
    except Exception as e:  # noqa: BLE001 - ArtifactNotFoundError from the repo
        raise HTTPException(status_code=404, detail=str(e)) from e


def _remove_artifact_files(path: Path) -> None:
    """Delete an artifact's file (and a chart's sidecar), only inside our own output folder."""
    root = output_root().resolve()
    for target in (path, path.with_suffix(".payload.json")):
        try:
            resolved = target.resolve()
            if root in resolved.parents and resolved.is_file():
                resolved.unlink()
        except OSError:
            logger.warning("Could not delete artifact file %s", target, exc_info=True)


@app.delete("/artifacts/{artifact_id}", status_code=204)
def delete_artifact(artifact_id: int) -> None:
    try:
        record = RUNTIME.artifacts.delete(artifact_id)
    except Exception as e:  # noqa: BLE001 - ArtifactNotFoundError from the repo
        raise HTTPException(status_code=404, detail=str(e)) from e
    _remove_artifact_files(Path(record["file_path"]))


_CHART_FILE = re.compile(r"^chart_[a-z_]+_\d+_[0-9a-f]{8}\.html$")


@app.get("/charts/{filename}")
def get_chart(filename: str) -> FileResponse:
    """Serve a chart HTML that generate_chart just wrote (the UI shows it in an iframe).

    Only files in the charts dir that match the generated-name pattern are served, so the
    filename can never reach anything else on disk.
    """
    if not _CHART_FILE.match(filename):
        raise HTTPException(status_code=404, detail="No such chart.")
    path = charts_dir() / filename
    if not path.is_file():
        raise HTTPException(status_code=404, detail="No such chart.")
    return FileResponse(path, media_type="text/html")


@app.get("/artifacts/{artifact_id}/download")
def download_artifact(artifact_id: int, inline: bool = False) -> FileResponse:
    try:
        record = RUNTIME.artifacts.get(artifact_id)
    except Exception as e:  # noqa: BLE001 - ArtifactNotFoundError from the repo
        raise HTTPException(status_code=404, detail=str(e)) from e

    file_path = Path(record["file_path"])
    if not file_path.exists():
        raise HTTPException(status_code=404, detail=f"Artifact file missing on disk: {file_path}")
    # inline: the app previews PDFs in a frame instead of saving them.
    disposition = "inline" if inline else "attachment"
    return FileResponse(file_path, filename=file_path.name, content_disposition_type=disposition)


def _downloads_dir() -> Path:
    return Path.home() / "Downloads"


@app.post("/artifacts/{artifact_id}/save")
def save_artifact(artifact_id: int) -> dict[str, str]:
    """Copy the file into Downloads, so the app can say where it went."""
    try:
        source = Path(RUNTIME.artifacts.get(artifact_id)["file_path"])
    except Exception as e:  # noqa: BLE001 - ArtifactNotFoundError from the repo
        raise HTTPException(status_code=404, detail=str(e)) from e
    if not source.is_file():
        raise HTTPException(status_code=404, detail="The file is missing on disk.")
    folder = _downloads_dir()
    folder.mkdir(parents=True, exist_ok=True)
    target, n = folder / source.name, 2
    # Saving the same file again reuses the copy; a different file never overwrites one.
    while target.exists() and not filecmp.cmp(source, target, shallow=False):
        target, n = folder / f"{source.stem} ({n}){source.suffix}", n + 1
    if not target.exists():
        shutil.copyfile(source, target)
    return {"path": str(target)}


BASE_SYSTEM = (
    "You are Causly, a careful data analyst. Never guess numbers: compute them with execute_code. "
    "execute_code loads a table itself: pass a table reference from the data list below as "
    "dataset_id (it becomes `df`), or datasets={'name': reference} for several tables. "
    "Assign the final answer to `result`. "
    "Never read files yourself (no pd.read_csv). Compute every part of a multi-part question in one "
    "execute_code call. Use fetch_dataset only to get a dataset_id for generate_chart, drill_down or "
    "compare_segments. The loadable sources and tables are listed below; search the catalog only for "
    "something not listed. Show category names and other text values exactly as in the data: never "
    "translate or rename them. If tools keep failing, say so plainly and give no numbers you did not "
    "compute. If the data has no column or value the question needs (profit without cost data, "
"a status that does not occur), say so first and never substitute another one as if it were "
"the same (refunded is not cancelled). Before saying data is missing, look in the other listed "
"tables and join them if that answers it. Answer concisely with the exact numbers."
)

# Sent only with "why" questions, so other questions do not pay for it.
WHY_SYSTEM = (
    "This asks for a cause; a changed total is not a cause. Work in this order. "
    "1) Load tables only by passing their reference from the list (source/table) as dataset_id to execute_code, which gives you `df`; never create, read or overwrite it. Revenue counts only "
    "successful rows (for example status paid). Column names are unknown to you, so your first call on a "
    "table is `result = df.head(8).to_dict('records')`; then use the exact names. "
    "2) Compare the two periods by EVERY category column, find the segment that holds the change, then "
    "look inside that segment (statuses, gateways, dates). "
    "3) Before answering, load the other listed tables that could explain it (change log, events, notes) "
    "and read their rows around that date, again with execute_code and that reference as dataset_id. "
    "4) Name a cause only with that evidence; otherwise say the data does not show one."
)
_WHY = re.compile(r"\b(why|reason|cause[ds]?|kyu+n?|kyon|wajah)\b|क्यों|वजह", re.IGNORECASE)


# Limits on one agent run and on the history sent with it. Every model call re-sends the
# history and the tool results so far, so a run that wanders (or a very long chat) costs more
# on each step. These are generous for normal questions and stop the runaway cases.
MAX_AGENT_STEPS = 12  # model calls in one run (the hardest benchmark question needs 9-10)
MAX_RUN_TOKENS = 100_000  # input + output tokens in one run
MAX_HISTORY_MESSAGES = 20  # most recent chat messages sent along (10 exchanges)


def trim_history(history: list[ChatMessage]) -> list[ChatMessage]:
    """The most recent messages, starting on a user message (a reply with no question is noise)."""
    recent = history[-MAX_HISTORY_MESSAGES:]
    while recent and recent[0].role != "user":
        recent = recent[1:]
    return recent
MAX_LISTED_ENTITIES = 50
# With more tables than this across all sources, the prompt lists only a few per source and
# tells the model to search for the rest (each listed name costs tokens on every model call).
LARGE_CATALOG = 30
LARGE_CATALOG_PER_SOURCE = 8

SMALL_TALK_SYSTEM = (
    "You are Causly, a friendly data analyst. Reply in one or two short sentences, in the user's "
    "language. If they want an analysis, ask what they would like to know about their data."
)
_SMALL_TALK = re.compile(
    r"^(hi+|hello+|hey+|hii+|yo|namaste|namaskar|good (morning|afternoon|evening|night)|thanks?( you)?|thank u|"
    r"thx|ok(ay)?|cool|nice|great|got it|bye|goodbye|"
    r"(who|what) are you|what can you do|help|kya haal hai|kaise ho)$"
)


def is_small_talk(message: str) -> bool:
    """A bare greeting or thanks: answering it needs no tools and no data list.

    Deliberately narrow (whole message must match), so a real question is never treated as chat."""
    text = re.sub(r"[^\w\s]", "", message.casefold()).strip()
    return len(text) <= 40 and bool(_SMALL_TALK.match(text))


def data_sources_block(registry: DatasetRegistry) -> str:
    """What is actually loadable right now, so the agent doesn't have to guess (or search an empty catalog).

    Only table names, never columns or rows: those come from tools when a question needs them."""
    listed: list[tuple[str, list[str]]] = []
    for source in registry.list_sources():
        try:
            entities = registry.get_connector(source).list_entities()
        except Exception:  # noqa: BLE001 - one broken connector must not break chat
            continue
        if entities:
            listed.append((source, list(entities)))
    if not listed:
        return "No data files are connected yet. Ask the user to choose a data folder."
    cap = LARGE_CATALOG_PER_SOURCE if sum(len(e) for _, e in listed) > LARGE_CATALOG else MAX_LISTED_ENTITIES
    lines = []
    for source, entities in listed:
        shown = ", ".join(f"{source}/{e}" for e in entities[:cap])
        more = ""
        if len(entities) > cap:
            more = f" (+{len(entities) - cap} more: load_tools('catalog'), then find_data to search)"
        lines.append(f"- {shown}{more}")
    return "Loadable tables (use these exact references):\n" + "\n".join(lines)


def build_chat_system() -> str:
    parts = [BASE_SYSTEM, RUNTIME.settings.build_resolved_system_prompt(), data_sources_block(RUNTIME.datasets)]
    return "\n\n".join(p for p in parts if p)


# -- data folder --------------------------------------------------------------


class DataFolderIn(BaseModel):
    path: str


@app.get("/data-folder")
def get_data_folder() -> dict[str, Any]:
    folder = RUNTIME.data_roots[0] if RUNTIME.data_roots else None
    files = RUNTIME.datasets.get_connector("csv").list_entities() if folder else []
    return {"path": str(folder) if folder else None, "csv_files": files}


@app.put("/data-folder")
def set_data_folder(body: DataFolderIn) -> dict[str, Any]:
    """Choose the folder CSV/Excel files are loaded from (the UI's folder picker)."""
    folder = Path(body.path).expanduser()
    if not folder.is_dir():
        raise HTTPException(status_code=400, detail=f"Not a folder: {folder}")
    attach_data_folder(RUNTIME.datasets, RUNTIME.data_roots, folder)
    try:
        DATA_DIR_FILE.write_text(str(folder.resolve()), encoding="utf-8")
    except OSError:
        logger.warning("could not persist data folder choice")
    return get_data_folder()


def _data_root() -> Path:
    if not RUNTIME.data_roots:
        raise HTTPException(status_code=400, detail="No data folder is selected.")
    return RUNTIME.data_roots[0]


@app.get("/data-folder/files")
def list_data_files() -> dict[str, Any]:
    """Every CSV file and Excel sheet in the data folder, with size and modified time."""
    root = _data_root()
    csv_entities = RUNTIME.datasets.get_connector("csv").list_entities()
    excel_entities = RUNTIME.datasets.get_connector("excel").list_entities()
    return {"path": str(root), "files": data_files.describe_files(root, csv_entities, excel_entities)}


@app.get("/data-folder/preview")
def preview_data_file(entity: str, limit: int = 20) -> dict[str, Any]:
    """First rows of a file: `entity` is `file.csv` or `file.xlsx#Sheet` (as listed above)."""
    root = _data_root()
    try:
        return data_files.preview(root, entity, limit)
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Could not read '{entity}': {exc}")


@app.put("/data-folder/files/{filename}")
async def upload_data_file(
    filename: str, request: Request, overwrite: bool = False
) -> dict[str, Any]:
    """Save the request body (raw bytes, not multipart) as `filename` in the data folder.

    Answers 409 if the file exists and `overwrite` is not set, 415 for an unsupported
    extension, 413 above the size cap. The updated file list comes back with it.
    """
    root = _data_root()
    try:
        writer = data_files.UploadWriter(root, filename, overwrite=overwrite)
    except data_files.UploadError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    try:
        async for chunk in request.stream():
            writer.write(chunk)
        saved = writer.commit()
    except data_files.UploadError as exc:
        writer.abort()
        raise HTTPException(status_code=exc.status_code, detail=exc.message)
    except BaseException:
        writer.abort()
        raise
    return {"saved": saved.name, **list_data_files()}


@app.delete("/data-folder/files/{filename}")
def delete_data_file(filename: str) -> dict[str, Any]:
    """Delete an uploaded CSV/Excel file from the data folder; answers with the updated list."""
    root = _data_root()
    try:
        data_files.delete_file(root, filename)
    except EntityNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc))
    except OSError as exc:
        raise HTTPException(status_code=409, detail=f"Could not delete '{filename}': {exc}")
    return list_data_files()


class ConnectionIn(BaseModel):
    params: dict[str, Any] = {}


@app.get("/connections/types")
def connection_types() -> dict[str, Any]:
    """What can be connected and the fields each type needs (the UI builds its forms from this)."""
    return {"types": RUNTIME.connections.types()}


@app.get("/connections")
def list_connections() -> dict[str, Any]:
    """Saved connections. Secret fields come back masked, never in clear."""
    return {"connections": RUNTIME.connections.list()}


@app.put("/connections/{type_id}")
def save_connection(type_id: str, body: ConnectionIn) -> dict[str, Any]:
    """Validate, test and save a connection, replacing the saved one of this type.

    A secret sent back empty or masked keeps its stored value. Nothing is saved
    unless the connection actually works.
    """
    try:
        return RUNTIME.connections.save(type_id, body.params)
    except ConnectionSetupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@app.post("/connections/{type_id}/test")
def test_saved_connection(type_id: str) -> dict[str, Any]:
    """Re-check a saved connection: {ok, message}."""
    try:
        return RUNTIME.connections.test(type_id)
    except ConnectionSetupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


@app.delete("/connections/{type_id}", status_code=204)
def delete_connection(type_id: str) -> None:
    try:
        RUNTIME.connections.remove(type_id)
    except ConnectionSetupError as exc:
        raise HTTPException(status_code=exc.status_code, detail=exc.message)


def _resolve_provider_choice(req: ChatRequest) -> tuple[str, str, str | None]:
    """Returns (provider_name, api_key, model). Falls back to the default
    Provider saved in Settings when the request doesn't specify one."""
    if req.provider and req.api_key:
        return req.provider, req.api_key, req.model

    default = RUNTIME.settings.get_default_provider(reveal_key=True)
    if default is None:
        raise HTTPException(
            status_code=400,
            detail="No provider/api_key given and no default provider configured in Settings.",
        )
    return default["provider_name"], default["api_key"], req.model or default["model_name"]


# -- settings: providers ---------------------------------------------------


@app.get("/settings/providers")
def list_providers() -> dict[str, Any]:
    return {"providers": RUNTIME.settings.list_providers()}


@app.post("/settings/providers", status_code=201)
def create_provider(body: ProviderIn) -> ProviderOut:
    return RUNTIME.settings.create_provider(**body.model_dump())


class ProviderKeyIn(BaseModel):
    provider_name: str
    api_key: str


# Listing models costs no tokens and needs a valid key.
_KEY_CHECKS = {
    "claude": ("https://api.anthropic.com/v1/models", "x-api-key", "{}"),
    "gemini": ("https://generativelanguage.googleapis.com/v1beta/models", "x-goog-api-key", "{}"),
    "groq": ("https://api.groq.com/openai/v1/models", "Authorization", "Bearer {}"),
}


@app.post("/settings/providers/check", status_code=204)
def check_provider_key(body: ProviderKeyIn) -> None:
    """Reject a wrong key before it is saved. Being offline or a provider outage does not block saving."""
    check = _KEY_CHECKS.get(body.provider_name)
    if not check:
        return
    url, header, value = check
    try:
        response = httpx.get(
            url, headers={header: value.format(body.api_key), "anthropic-version": "2023-06-01"}, timeout=8.0
        )
    except (httpx.HTTPError, UnicodeError, ValueError):
        logger.warning("could not check the %s API key", body.provider_name)
        return
    if response.status_code in (401, 403) or "api key not valid" in response.text.lower():
        raise HTTPException(status_code=400, detail="The provider rejected this API key.")


@app.patch("/settings/providers/{provider_id}")
def update_provider(provider_id: int, body: ProviderUpdate) -> ProviderOut:
    try:
        return RUNTIME.settings.update_provider(provider_id, **body.model_dump(exclude_unset=True))
    except ProviderNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.delete("/settings/providers/{provider_id}", status_code=204)
def delete_provider(provider_id: int) -> None:
    try:
        RUNTIME.settings.delete_provider(provider_id)
    except ProviderNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


# -- settings: system prompt ------------------------------------------------


@app.get("/settings/system-prompt")
def get_system_prompt() -> SystemPromptOut:
    custom = RUNTIME.settings.get_system_prompt()
    return SystemPromptOut(custom_instructions=custom, resolved_preview=RUNTIME.settings.build_resolved_system_prompt())


@app.put("/settings/system-prompt")
def update_system_prompt(body: SystemPromptIn) -> SystemPromptOut:
    RUNTIME.settings.update_system_prompt(body.custom_instructions)
    return SystemPromptOut(
        custom_instructions=body.custom_instructions,
        resolved_preview=RUNTIME.settings.build_resolved_system_prompt(),
    )


# -- settings: data source mapping ------------------------------------------


@app.get("/settings/data-sources")
def list_data_sources() -> dict[str, Any]:
    return {"data_sources": RUNTIME.settings.list_data_source_mappings()}


@app.post("/settings/data-sources", status_code=201)
def create_data_source(body: DataSourceMappingIn) -> DataSourceMappingOut:
    return RUNTIME.settings.create_data_source_mapping(**body.model_dump())


@app.patch("/settings/data-sources/{mapping_id}")
def update_data_source(mapping_id: int, body: DataSourceMappingUpdate) -> DataSourceMappingOut:
    try:
        return RUNTIME.settings.update_data_source_mapping(mapping_id, **body.model_dump(exclude_unset=True))
    except MappingNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


@app.delete("/settings/data-sources/{mapping_id}", status_code=204)
def delete_data_source(mapping_id: int) -> None:
    try:
        RUNTIME.settings.delete_data_source_mapping(mapping_id)
    except MappingNotFoundError as e:
        raise HTTPException(status_code=404, detail=str(e)) from e


def _make_provider(req: ChatRequest):
    provider_name, api_key, model = _resolve_provider_choice(req)
    provider_cls = provider_class(provider_name)
    kwargs: dict[str, Any] = {"api_key": api_key}
    if model:
        kwargs["model"] = model
    return provider_cls(**kwargs)


def _usage_labels(req: "ChatRequest", provider: Any) -> tuple[str, str]:
    """(provider, model) names for the usage log. Never raises: a label problem must not stop a chat."""
    try:
        name, _, requested = _resolve_provider_choice(req)
    except Exception:  # noqa: BLE001
        name, requested = type(provider).__name__.removesuffix("Provider").lower() or "unknown", None
    return str(name), str(getattr(provider, "_model", None) or requested or "default")


def _sse(event: str, data: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _swallow_task_result(task: "asyncio.Future[Any]") -> None:
    """Mark a worker's outcome as retrieved so an abandoned run doesn't log noise."""
    if not task.cancelled():
        task.exception()


@app.post("/chat")
async def chat(req: ChatRequest, request: Request) -> StreamingResponse:
    try:
        provider = _make_provider(req)
    except Exception as e:  # noqa: BLE001 - surfaced to the frontend as a normal HTTP error
        raise HTTPException(status_code=400, detail=f"Could not initialize provider: {e}") from e

    # req.system, if given, is a one-off override for this message; the
    # normal path is no system override from the frontend at all â€” the
    # agent always gets the user's saved custom instructions plus a fresh
    # data-source-mapping block built from what's registered right now.
    small_talk = req.system is None and not req.history and is_small_talk(req.message)
    if small_talk:
        resolved_system = SMALL_TALK_SYSTEM
    else:
        resolved_system = req.system if req.system is not None else build_chat_system()
    if req.system is None and not small_talk and _WHY.search(req.message):
        resolved_system = f"{resolved_system}\n\n{WHY_SYSTEM}"
    context = ConversationContext(system=resolved_system)
    for m in trim_history(req.history):
        if m.role == "user":
            context.add_user(m.content or "")
        elif m.role == "assistant":
            context.add_assistant(content=m.content)
    context.add_user(req.message)

    # Only the everyday tools go to the model by default; the rest it loads on request
    # (see desktop_runtime/tool_groups.py), which keeps every model call small.
    if small_talk:
        core_tools, tool_groups_ = [], {}  # a greeting needs no tools
    else:
        core_tools, tool_groups_ = split_tools(tool_specs_from_gateway(GATEWAY))
    loop = AgentLoop(
        provider=provider,
        tool_executor=GATEWAY,
        tools=core_tools,
        tool_groups=tool_groups_,
        max_iterations=MAX_AGENT_STEPS,
        max_total_tokens=MAX_RUN_TOKENS,
    )

    run = _Run()
    run_id = uuid.uuid4().hex
    provider_name, model_name = _usage_labels(req, provider)

    # The agent loop blocks (model calls + tool runs), so it runs in its own thread and
    # appends SSE frames to the run as they happen: token (model text), retry (discard
    # streamed text), tool_call, tool_result, then final (or error).
    def emit(kind: str, data: dict[str, Any] | None) -> None:
        run.frames.append(_sse(kind, data or {}))

    def on_event(kind: str, data: dict[str, Any]) -> None:
        if kind == "llm_usage":
            try:
                USAGE.record(
                    run_id=run_id,
                    chat_id=req.chat_id,
                    provider=provider_name,
                    model=model_name,
                    input_tokens=data.get("input_tokens", 0),
                    output_tokens=data.get("output_tokens", 0),
                    seconds=data.get("seconds", 0.0),
                    waited_seconds=data.get("waited_seconds", 0.0),
                    tool_calls=data.get("tool_calls", 0),
                )
            except Exception:  # noqa: BLE001 - a usage log problem must never break a chat
                logger.warning("could not record usage", exc_info=True)
        emit(kind, data)

    def work() -> None:
        try:
            final = loop.run(context, should_cancel=run.cancel.is_set, on_event=on_event)
            emit("final", {"content": final.content})
        except AgentCancelled:
            pass
        except Exception as e:  # noqa: BLE001 - boundary: never let the SSE stream die silently
            logger.exception("chat stream failed")
            emit("error", {"message": friendly_error_message(e), "code": error_code(e)})
        finally:
            run.done = True

    if req.chat_id:
        _keep_run(req.chat_id, run)
    threading.Thread(target=work, daemon=True).start()
    # A run with a chat id keeps going when the page goes away (the UI reattaches to it);
    # without one nobody could ever come back for the answer, so it stops.
    return StreamingResponse(
        _follow(run, request, cancel_on_leave=not req.chat_id), media_type="text/event-stream"
    )


class _Run:
    def __init__(self) -> None:
        self.frames: list[str] = []
        self.done = False
        self.cancel = threading.Event()


RUNS: dict[str, _Run] = {}
MAX_KEPT_RUNS = 20  # finished answers held in memory for a page that comes back


def _keep_run(chat_id: str, run: _Run) -> None:
    previous = RUNS.pop(chat_id, None)
    if previous:
        previous.cancel.set()
    for old in [k for k, r in RUNS.items() if r.done][: max(0, len(RUNS) + 1 - MAX_KEPT_RUNS)]:
        del RUNS[old]
    RUNS[chat_id] = run


async def _follow(run: _Run, request: Request, *, cancel_on_leave: bool):
    """Replay the run's frames from the start, then follow it until it ends."""
    sent = 0
    try:
        while True:
            done = run.done  # read before the frames, so the last ones are not missed
            while sent < len(run.frames):
                yield run.frames[sent]
                sent += 1
            if done or await request.is_disconnected():
                return
            await asyncio.sleep(0.05)
    finally:
        if cancel_on_leave:
            run.cancel.set()


@app.get("/chat/runs/{chat_id}")
async def follow_chat_run(chat_id: str, request: Request) -> StreamingResponse:
    run = RUNS.get(chat_id)
    if run is None:
        raise HTTPException(status_code=404, detail="No answer is running for this chat.")
    return StreamingResponse(_follow(run, request, cancel_on_leave=False), media_type="text/event-stream")


@app.post("/chat/runs/{chat_id}/cancel", status_code=204)
def cancel_chat_run(chat_id: str) -> None:
    run = RUNS.get(chat_id)
    if run:
        run.cancel.set()


def main() -> None:
    import uvicorn

    # When the desktop shell started us, exit with it (see lifecycle.py).
    watch_parent_if_requested()
    uvicorn.run(app, host="127.0.0.1", port=8765, log_level="info")


if __name__ == "__main__":
    main()
