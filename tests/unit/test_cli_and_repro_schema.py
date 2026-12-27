import json

from undoproof import CITED_REPORTS
from undoproof.cli import build_parser
from undoproof.repro import run_repro  # noqa: F401
from undoproof.scenarios import AGENTS


def test_cli_parser_commands():
    p = build_parser()
    ns = p.parse_args(["scan", ".", "--agent", "gemini", "--json"])
    assert ns.command == "scan" and ns.agent == "gemini" and ns.json
    ns = p.parse_args(["run", "--limit", "2", "--agents", "opencode"])
    assert ns.command == "run" and ns.limit == 2
    ns = p.parse_args(["repro", "--all"])
    assert ns.command == "repro" and ns.all


def test_cited_reports_list():
    ids = [r["id"] for r in CITED_REPORTS]
    assert len(ids) == 6
    assert len(set(ids)) == 6
    assert {r["agent"] for r in CITED_REPORTS} == set(AGENTS)
    json.dumps(CITED_REPORTS)
