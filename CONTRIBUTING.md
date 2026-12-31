# Contributing to Causly Analyst

V1 is meant to be ready to use. Taking it from there to something a company can rely on is more than one person can do, and that is where you come in.

## Before you start

- **Small fix** (typo, bug, copy): open a pull request directly.
- **Bigger change** (new connector, new page, change to the agent): open an issue first and wait for a yes, so nobody builds the same thing twice.
- **Security problem:** do not open an issue. See [SECURITY.md](SECURITY.md).

## Where to help

| Area | Where it lives | What a good pull request includes |
|---|---|---|
| Connector | `connectors/` | Code, tests, docs, and whether it was tried on a real account |
| Agent quality | `agent_core/`, `desktop_runtime/` | The failing question, the result before and after, how many runs |
| Desktop app | `desktop-app/` | Screenshot or short recording |
| Landing page | `website/src/app/(home)/`, `website/src/components/landing/` | Screenshots on desktop and phone width |
| Docs | `website/content/docs/` | What was unclear or wrong, and the fix |
| Module notes | `docs/` | Updated spec, tasks and progress for the module |

## Setup

Python 3.12 or newer and Node.js 20.9 or newer. Rust is only needed to build the desktop app.

```bash
pip install -r requirements.txt
python -m pytest                      # runtime
cd desktop-app && npm ci && npm run dev   # app
cd website && npm ci && npm run dev       # landing page and docs
```

To run the app in a browser, start the runtime (`python -m desktop_runtime.main`, port 8765) and then `npm run dev` in `desktop-app/` (port 3000).

To build the Windows app (needs Rust):

```powershell
.\desktop-app\scripts\build-sidecar.ps1   # rebuild after any Python change
cd desktop-app
npx tauri dev                              # or: npx tauri build --bundles nsis
```

Settings and data live in `~/.causly-analyst`; set `CAUSLY_APP_DIR` or `CAUSLY_DATA_DIR` to use other folders.

More detail: [development docs](website/content/docs/contributing/development.mdx) and [runtime API](website/content/docs/reference/runtime-api.mdx).

## Add a connector

1. Create `connectors/<name>_connector.py` with a subclass of `Connector` ([connectors/base.py](connectors/base.py)): `test_connection`, `list_entities`, `get_schema`, `fetch`.
2. Raise `ConnectionFailedError` with a message the user can act on. Never log or return a secret.
3. Register it in `desktop_runtime/connections.py` with its form fields. Mark keys and passwords as `secret`.
4. Add `tests/test_connectors_<name>.py` with a mocked API. Tests must not need a real account.
5. Add setup steps to `website/content/docs/guides/connector-setup.mdx`.
6. In the pull request, say **tested on a real account** or **mocks only**. A mock-only connector is listed as Beta.

Ask for read-only access from the service wherever it offers it.

## Improve the landing page or docs

- Claim only what the app does today. Numbers need a source a reader can check.
- No invented testimonials, users or logos.
- The website is a separate app and must never add to the installer size.
- Run `npm run types:check`, `npm run lint` and `npm run build` in `website/`.

## Improve the agent

- Never hardcode the answer to a test question or a demo.
- Numbers must come from code, not from the model.
- Model output varies, so report several runs, including the failures.
- Say what it costs in extra tokens or steps.

## Pull requests

- One change per pull request, branched from `main`.
- Stage specific files. Do not use `git add .`.
- CI must be green.
- Explain what changed and why, and say what you did not test.
- A maintainer reviews and merges. Releases are made by the maintainer.

## Towards enterprise

Open areas, none of them built yet. Open an issue to discuss one before starting.

- Code signing for the installer
- macOS and Linux builds
- A stronger sandbox
- Live verification of the Beta connectors
- Exportable audit log, single sign-on and team sharing

## Conduct

Everyone taking part follows the [code of conduct](CODE_OF_CONDUCT.md). Contributions are released under the [Apache License 2.0](LICENSE).
