"""Which tools the model sees by default, and which it must switch on with `load_tools`.

The model gets the definition of every tool on every step, so the list is a fixed cost per
call (about 4,000 tokens for all 29 tools). A normal analysis needs five of them, so only
those go in by default; the rest are grouped and loaded on request (see agent_core.loop).

A tool that is in no group is a core tool, so a newly registered tool is never silently hidden.
"""
from __future__ import annotations

import os

from agent_core.loop import ToolGroup
from agent_core.messages import ToolSpec

# Set CAUSLY_ALL_TOOLS=1 to send every tool on every call (to compare, or as a fallback).
ENV_ALL_TOOLS = "CAUSLY_ALL_TOOLS"

GROUPS: dict[str, tuple[str, tuple[str, ...]]] = {
    "charts_reports": (
        "draw charts, export files, build PDF reports, save or list artifacts",
        (
            "generate_chart",
            "finalize_artifact",
            "regenerate_artifact",
            "list_artifacts",
            "export_dataset",
            "generate_report",
            "materialize_dataset",
        ),
    ),
    "quality": (
        "data-quality checks: missing values, duplicates, schema, formats, date gaps, invalid values",
        (
            "assess_data_quality",
            "check_missing",
            "check_duplicates",
            "check_schema",
            "check_invalid_values",
            "check_format_consistency",
            "check_date_coverage",
        ),
    ),
    "catalog": (
        "browse the data catalog (sources, entities, schema, search); free a dataset",
        ("list_sources", "inspect_source", "inspect_schema", "find_data", "release_dataset"),
    ),
    "investigate": (
        "track hypotheses and evidence, drill down into drivers, compare two segments",
        (
            "create_hypothesis",
            "test_hypothesis",
            "evaluate_evidence",
            "verify_finding",
            "drill_down",
            "compare_segments",
        ),
    ),
}


def split_tools(specs: list[ToolSpec]) -> tuple[list[ToolSpec], dict[str, ToolGroup]]:
    """(core tools, groups to load on request). With CAUSLY_ALL_TOOLS=1 everything is core."""
    if os.environ.get(ENV_ALL_TOOLS) == "1":
        return list(specs), {}
    grouped = {name for _, names in GROUPS.values() for name in names}
    core = [s for s in specs if s.name not in grouped]
    groups = {
        group: ToolGroup(description=description, tools=[s for s in specs if s.name in names])
        for group, (description, names) in GROUPS.items()
    }
    return core, groups
