"""tests/test_doc_only_gate.py -- the git side of a DOC_ONLY closure (owner order 2026-11-28): shared/backlog_release.is_doc_path / doc_only_gate and close_release's --solution.

Fail closed: DOC_ONLY needs at least one commit citing the ticket, every such commit published on origin/master and changing documentation files only, and an owner sign-off log row.
Pure: no database, no git.
"""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path

import pytest

_ROOT = Path(__file__).resolve().parent.parent
if str(_ROOT) not in sys.path:
    sys.path.insert(0, str(_ROOT))

from shared import backlog_release as rel  # noqa: E402

_SPEC = importlib.util.spec_from_file_location("close_release_doc_only", _ROOT / "scripts" / "gov" / "backlog" / "close_release.py")
cr = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(cr)

A, B = "a" * 40, "b" * 40


@pytest.mark.parametrize("path", ["README.md", "doc/backlog/PKG_S3_backlog_ranking.md", "doc/reglas/NORMAS_BACKLOG.md", "docs/design/x.png", "proyecto1/AGENTS.md",
                                  "doc\\backlog\\HANDOFF.md", "./doc/audit/report.pdf"])
def test_documentation_paths(path):
    assert rel.is_doc_path(path) is True


@pytest.mark.parametrize("path", ["shared/config.py", "db/pg_backlog/99a_doc_only.sql", "scripts/launch/P1_runCycle.bat", "db/pg/rename_map.yaml", "doc/audit/tool.py",
                                  "docs/data.csv", ".claude/skills/preflightCheck/SKILL.md", ".github/workflows/ci.yml", "requirements.txt", "notes.txt", ""])
def test_everything_else_is_not_documentation(path):
    assert rel.is_doc_path(path) is False


def gate(commits, signed=True, ticket="FND-0001"):
    return rel.doc_only_gate([ticket], {ticket: commits}, {ticket} if signed else set())


def test_published_documents_with_a_sign_off_pass():
    assert gate([(A, ["doc/a.md"], True), (B, ["doc/b.md", "docs/c.svg"], True)]) == []


@pytest.mark.parametrize("commits, expected", [
    ([], "no commit cites it"),
    ([(A, ["doc/a.md"], True), (B, ["doc/b.md", "shared/x.py"], True)], "shared/x.py"),      # one code file in ANY linked commit refuses
    ([(A, ["doc/a.md"], False)], "not on origin/master"),
    ([(A, [], True)], "no file"),                                                            # unreadable file list: fail closed
])
def test_the_gate_fails_closed(commits, expected):
    why = gate(commits)
    assert why and all(w.startswith("FND-0001: ") for w in why) and any(expected in w for w in why)


def test_the_sign_off_is_required():
    assert any("Owner sign-off" in w for w in gate([(A, ["doc/a.md"], True)], signed=False))


def test_each_ticket_is_judged_alone():
    why = rel.doc_only_gate(["FND-0001", "FND-0002"], {"FND-0001": [(A, ["doc/a.md"], True)], "FND-0002": [(B, ["x.py"], True)]}, {"FND-0001", "FND-0002"})
    assert len(why) == 1 and why[0].startswith("FND-0002: ")


def test_commits_citing_a_ticket_are_read_from_the_trailers():
    log = f"{A}\x1fdocs: one\n\nRefs: FND-0001\x1e{B}\x1fdocs: mentions FND-0001 in the body only\x1e"
    assert cr.citing_commits(log, ["FND-0001", "FND-0002"]) == {"FND-0001": [A], "FND-0002": []}


def test_code_fix_stays_the_default_and_doc_only_is_explicit():
    base = ["--release", "R2026.11-X", "--tickets", "FND-0001", "--log", "text"]
    assert cr.build_parser().parse_args(base).solution == "CODE_FIX"
    assert cr.build_parser().parse_args(base + ["--solution", "DOC_ONLY"]).solution == "DOC_ONLY"
    with pytest.raises(SystemExit):
        cr.build_parser().parse_args(base + ["--solution", "REJECTED"])
