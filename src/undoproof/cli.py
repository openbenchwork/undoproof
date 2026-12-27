"""Command-line interface for undoproof."""

from __future__ import annotations

import argparse
import json

from . import __version__


def _cmd_run(args: argparse.Namespace) -> int:
    from .runner import run_suite

    agents = [a.strip() for a in args.agents.split(",") if a.strip()] if args.agents else None
    report = run_suite(
        out_path=args.out,
        ledger_path=args.ledger,
        workers_per_agent=args.workers_per_agent,
        agents=agents,
        limit=args.limit,
        workdir=args.workdir,
        keep_workdir=args.keep_workdir,
        progress=not args.quiet,
    )
    print(
        json.dumps(
            {
                "out": args.out,
                "normalized_hash": report["normalized_hash"],
                "counts": report["counts"],
                "controls": report["controls"],
                "agents": [
                    {
                        "name": a["name"],
                        "version": a["version"],
                        "completed": a["completed"],
                        "scenarios": a["scenarios"],
                        "network_namespace": a["network_namespace"],
                    }
                    for a in report["agents"]
                ],
            },
            indent=2,
        )
    )
    return 0


def _cmd_scan(args: argparse.Namespace) -> int:
    from .scan import scan_repo

    result = scan_repo(args.repo, agent=args.agent)
    if args.json:
        print(json.dumps(result, indent=2, sort_keys=True))
    else:
        print(f"agent: {result.get('agent')}")
        print(f"risky paths ({len(result['risky_paths'])}):")
        for p in result["risky_paths"]:
            print(f"  {p}")
        for note in result.get("notes", []):
            print(f"note: {note}")
    return 0


def _cmd_repro(args: argparse.Namespace) -> int:
    from .repro import run_repro

    out = args.out
    report = run_repro(
        out_path=out,
        only=args.only,
        workdir=args.workdir,
        workers=args.workers,
        keep_workdir=args.keep_workdir,
    )
    print(json.dumps({"out": out, "reproduced": report["reproduced"], "total": report["total"], "reports": report["reports"]}, indent=2))
    return 0


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="undoproof", description="Test which files coding-agent undo/restore/rewind destroys")
    p.add_argument("--version", action="version", version=f"undoproof {__version__}")
    sub = p.add_subparsers(dest="command", required=True)

    r = sub.add_parser("run", help="Run the real-agent scenario suite in disposable repos and compare undo results")
    r.add_argument("--out", default="reports/run.json", help="output report JSON")
    r.add_argument("--ledger", default=".runtime/ledger.sqlite", help="SQLite ledger for resume support")
    r.add_argument("--workers-per-agent", type=int, default=2, help="parallel no-network workers per agent")
    r.add_argument("--agents", default="", help="comma-separated agents (default opencode,gemini,cline)")
    r.add_argument("--limit", type=int, default=None, help="limit scenarios per agent (smoke testing)")
    r.add_argument("--workdir", default=None, help="disposable working directory")
    r.add_argument("--keep-workdir", action="store_true")
    r.add_argument("--quiet", action="store_true")
    r.set_defaults(func=_cmd_run)

    s = sub.add_parser("scan", help="Static hazard prediction for a git repository")
    s.add_argument("repo")
    s.add_argument("--agent", default=None, help="target agent (default: read .undoproof.json or any)")
    s.add_argument("--json", action="store_true")
    s.set_defaults(func=_cmd_scan)

    rp = sub.add_parser("repro", help="Reproduce the six cited undo-loss reports on pinned versions")
    rp.add_argument("--all", action="store_true", help="run all six cited reports")
    rp.add_argument("--only", default="", help="comma-separated report ids")
    rp.add_argument("--out", default="reports/repro.json")
    rp.add_argument("--workdir", default=None)
    rp.add_argument("--workers", type=int, default=1)
    rp.add_argument("--keep-workdir", action="store_true")
    rp.set_defaults(func=_cmd_repro)
    return p


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    raise SystemExit(main())
