"""Command line: python -m pandasbench --provider groq --data <olist folder>"""
from __future__ import annotations

import argparse
import contextlib
import datetime as dt
import json
import os
import sys
from pathlib import Path

from pandasbench import __version__
from pandasbench.client import chat
from pandasbench.report import summarize, to_markdown
from pandasbench.runner import CaseResult, load_cases, run_suite, select
from pandasbench.spawn import REPO_ROOT, spawn_runtime
from pandasbench.suites import olist

DEFAULT_KEY_ENV = "PANDASBENCH_API_KEY"


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="pandasbench", description="Benchmark the Causly Analyst agent on real data.")
    p.add_argument("--suite", default="olist", choices=["olist"])
    p.add_argument("--data", default=os.environ.get("PANDASBENCH_OLIST_DIR"), help="folder with the Olist CSV files (or $PANDASBENCH_OLIST_DIR)")
    p.add_argument("--provider", choices=["groq", "gemini", "claude"], help="model provider")
    p.add_argument("--model", help="model name (provider default if omitted)")
    p.add_argument("--api-key-env", default=DEFAULT_KEY_ENV, help=f"environment variable holding the API key (default {DEFAULT_KEY_ENV})")
    p.add_argument("--base-url", help="use an already running runtime instead of starting a private one")
    p.add_argument("--only", nargs="*", help="case ids or id prefixes, e.g. basic-01 join")
    p.add_argument("--category", nargs="*", help="only these categories")
    p.add_argument("--delay", type=float, default=8, help="seconds to wait between questions (free tiers rate-limit)")
    p.add_argument("--out", default=str(REPO_ROOT / "pandasbench" / "results"), help="where to write the report")
    p.add_argument("--list", action="store_true", help="list cases and exit")
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    cases = select(load_cases(args.suite), args.only, args.category)

    if args.list:
        for c in cases:
            print(f"{c['id']:<14} {c['category']:<10} {c['difficulty']:<7} {c['question'][:90]}")
        print(f"{len(cases)} cases")
        return 0

    if not args.provider:
        print("error: --provider is required (groq, gemini or claude)", file=sys.stderr)
        return 2
    api_key = os.environ.get(args.api_key_env)
    if not api_key:
        print(f"error: set the API key in the environment variable {args.api_key_env}", file=sys.stderr)
        return 2
    if not args.data or not Path(args.data).is_dir():
        print("error: --data must point to the folder with the Olist CSV files", file=sys.stderr)
        return 2
    missing = olist.missing_files(args.data)
    if missing:
        print(f"error: missing files in {args.data}: {', '.join(missing)}", file=sys.stderr)
        return 2
    if not cases:
        print("error: no cases selected", file=sys.stderr)
        return 2

    keys = olist.compute_keys(args.data)
    started = dt.datetime.now()
    meta = {
        "suite": args.suite,
        "provider": args.provider,
        "model": args.model,
        "date": started.strftime("%Y-%m-%d %H:%M"),
        "version": __version__,
        "cases_selected": len(cases),
    }
    out = Path(args.out)
    out.mkdir(parents=True, exist_ok=True)
    stem = f"{started:%Y%m%d-%H%M%S}_{args.suite}_{args.provider}"
    done: list[CaseResult] = []

    def save() -> dict:
        """Write the report after every case, so a stopped run still leaves results."""
        summary = summarize(done, meta)
        (out / f"{stem}.json").write_text(json.dumps(summary, indent=2), encoding="utf-8")
        (out / f"{stem}.md").write_text(to_markdown(summary), encoding="utf-8")
        return summary

    def show(r: CaseResult) -> None:
        done.append(r)
        save()
        print(f"  {'PASS' if r.passed else 'FAIL'}  {r.id:<14} {r.seconds:>6.1f}s  tools={len(r.tools)}", flush=True)

    print(f"pandasbench {__version__}: {len(cases)} cases, provider={args.provider}, model={args.model or 'default'}", flush=True)
    with contextlib.ExitStack() as stack:
        base_url = args.base_url or stack.enter_context(spawn_runtime(args.data))

        def ask(question: str):
            payload = {"provider": args.provider, "api_key": api_key, "message": question}
            if args.model:
                payload["model"] = args.model
            return chat(base_url, payload)

        results = run_suite(cases, keys, ask, delay=args.delay, on_result=show)

    summary = save()
    if len(results) < len(cases):
        print(f"\nStopped early after repeated errors (often a daily token limit): ran {len(results)} of {len(cases)} cases.")
    print(f"Accuracy on the cases that ran: {summary['passed']}/{summary['total']} ({summary['accuracy']}%)")
    print(f"Report: {out / (stem + '.md')}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
