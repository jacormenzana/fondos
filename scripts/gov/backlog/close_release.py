#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""
close_release.py -- close deployed backlog tickets through backlog.sp_close_release, with the audit-incident gate (FND-0264, GOV-05).

    python scripts/gov/backlog/close_release.py --release R2026.10-GOV-05 --tickets FND-0264,FND-0275 --log "what was deployed, where verified"
    ... --apply        # without it: DRY RUN, everything is checked and rolled back

One transaction in gestion.backlog: every ticket must exist, be IN_PROGRESS or READY_FOR_DEPLOY and carry no release yet; the release label
must be unused; each ticket gets the same log (append-only) and the label; sp_close_release closes them; the result must be EXACTLY the
requested tickets, CLOSED. Before any of it, the INCIDENT GATE: a ticket linked to a control.audit_incident that is not CERTIFIED (by a later
re-audit run) or ACCEPTED (by an active residual) cannot be closed -- no CRITICAL defect closes by a claim or by a recompute alone. The
backlog and fondos are different databases, so no SQL constraint can express this: it lives here, in the one tool that closes releases.
After the commit, the closed tickets' CERTIFIED / ACCEPTED incidents are marked CLOSED in fondos (best effort, reported).

Nothing here closes a ticket as REJECTED / DUPLICATED / WORKAROUND without a deployment: that is a plain, logged status change.
Backlog v2 Phase A (FND-0331): the move to READY_FOR_DEPLOY goes through backlog.sp_transition and the closing through backlog.sp_close_release, with the identity given
by --actor (or FONDOS_ACTOR). The raw UPDATE of the pre-Phase-A form was REMOVED (owner order 2026-10-28): without step A-1 (db/pg_backlog/30_transitions.sql) the script refuses
with exit code 2 and writes nothing.
Exit codes: 0 ok (or dry run), 1 refused by a check (message says which), 2 usage or connection error (also: step A-1 not applied).
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))

from shared import backlog_release as rel  # noqa: E402

AP_RE = re.compile(r"^FND-\d{4}$")
RELEASE_RE = re.compile(r"^R\d{4}\.\d{2}-[A-Z0-9][A-Z0-9-]*$")
CLOSABLE_STATUSES = ("IN_PROGRESS", "READY_FOR_DEPLOY")
MIN_LOG_CHARS = 40
RC_OK, RC_REFUSED, RC_USAGE = 0, 1, 2


def validate_args(release: str, tickets: list, log: str) -> list:
    """Problems with the arguments. Pure."""
    problems = []
    if not RELEASE_RE.match(release or ""):
        problems.append(f"--release {release!r} must look like R2026.10-GOV-05")
    if not tickets or any(not AP_RE.match(t) for t in tickets) or len(set(tickets)) != len(tickets):
        problems.append("--tickets must be distinct ids like FND-0264")
    if len((log or "").strip()) < MIN_LOG_CHARS:
        problems.append(f"--log must say what was deployed and where it was verified (>= {MIN_LOG_CHARS} characters)")
    return problems


def check_tickets(rows: dict, tickets: list) -> list:
    """Reasons a ticket cannot be closed by a release. `rows` = {ap_id: (status, release_version)}. Pure (the rule lives in shared/backlog_release.py, shared with the autopilot)."""
    return rel.closable_by_release(rows, tickets, closable_statuses=CLOSABLE_STATUSES)


def incident_gate(tickets: list, incidents: list, table_present: bool, loop_enabled: bool) -> list:
    """Reasons the incident gate refuses. Fail closed: with the loop switch ON the store must exist. Pure (shared/backlog_release.py)."""
    return rel.incident_gate(tickets, incidents, table_present, loop_enabled)


def delivery_facts(log_text: str, tickets: list, paths_of) -> dict:
    """{ticket: (delivering commit, paths)} from `git log --format=%H%x1f%B%x1e` text (newest first): the commits whose Refs: / Closes: trailers cite the ticket. `paths` = the files of every such commit; the delivering
    commit = the newest of them that changed a code or data path (None when none did, which T-RECEIPT-SCOPE reads as a documents-only delivery). A ticket no commit cites is absent. Pure given `paths_of(sha)`."""
    from shared import backlog_gate as gate
    from shared.backlog_autopilot import is_code_path
    cites: dict = {t: [] for t in tickets}
    for rec in str(log_text or "").split("\x1e"):
        sha, _sep, body = rec.strip().partition("\x1f")
        if not sha:
            continue
        m = gate.parse_message(body)
        for t in tickets:
            if t in m.refs or t in m.closes:
                cites[t].append(sha)
    out: dict = {}
    for t, shas in cites.items():
        if not shas:
            continue
        files = {sha: list(paths_of(sha)) for sha in shas}
        coded = [sha for sha in shas if any(is_code_path(p) for p in files[sha])]
        out[t] = (coded[0] if coded else None, sorted({p for f in files.values() for p in f}))
    return out


def receipt_scope_gate(tickets: list, facts: dict, receipts: list, tree_of) -> list:
    """Control T-RECEIPT-SCOPE (FND-0388): reasons, as `FND-nnnn: reason`, that a CODE_FIX closure is refused (this tool closes as CODE_FIX). A ticket no commit cites is not evaluated here (an operational or analysis
    closure has no delivering commit to judge). Pure (the rule is shared.delivery_receipt.closure_blockers, the one the autopilot applies)."""
    from shared import delivery_receipt as dr
    why = []
    for t in tickets:
        if t not in facts:
            continue
        sha, paths = facts[t]
        why += [f"{t}: {r}" for r in dr.closure_blockers("CODE_FIX", sha or "", paths, receipts, tree_of)]
    return why


def citing_commits(log_text: str, tickets: list) -> dict:
    """{ticket: [sha]} from `git log --format=%H%x1f%B%x1e` text: the commits whose Refs: / Closes: trailers cite the ticket (a mention in the body is not a citation). Pure."""
    from shared import backlog_gate as gate
    out: dict = {t: [] for t in tickets}
    for rec in str(log_text or "").split("\x1e"):
        sha, _sep, body = rec.strip().partition("\x1f")
        if not sha:
            continue
        m = gate.parse_message(body)
        for t in tickets:
            if t in m.refs or t in m.closes:
                out[t].append(sha)
    return out


def doc_only_commits(tickets: list) -> dict:
    """{ticket: [(sha, paths, published)]} of every commit of ANY local ref that cites the ticket; published = it is an ancestor of origin/master. Raises if git cannot be read."""
    import subprocess

    def run(*a, check=True):
        return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", check=check)
    cited = citing_commits(run("log", "--all", "--format=%H%x1f%B%x1e").stdout, tickets)
    return {t: [(sha, [p for p in run("show", "--name-only", "--format=", "-m", "--first-parent", sha).stdout.splitlines() if p],
                 run("merge-base", "--is-ancestor", sha, "origin/master", check=False).returncode == 0) for sha in shas] for t, shas in cited.items()}


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--release", required=True)
    ap.add_argument("--tickets", required=True, help="comma-separated, e.g. FND-0264,FND-0275")
    ap.add_argument("--log", required=True)
    ap.add_argument("--actor", default=None, help="canonical identity (agent:<model> | human:<login> | system:<name>) used once Phase A is applied; "
                                                  "default FONDOS_ACTOR; never guessed from the OS user")
    ap.add_argument("--apply", action="store_true")
    ap.add_argument("--solution", choices=("CODE_FIX", "DOC_ONLY"), default="CODE_FIX",
                    help="CODE_FIX (default) needs the test receipts; DOC_ONLY closes a documents-only delivery: a human actor, an 'Owner sign-off' log row, every citing commit published and "
                         "changing documentation only")
    return ap


def main(argv: "list | None" = None) -> int:
    args = build_parser().parse_args(argv)
    doc_only = args.solution == "DOC_ONLY"
    tickets = [t.strip().upper() for t in args.tickets.split(",") if t.strip()]
    problems = validate_args(args.release, tickets, args.log)
    if problems:
        for p in problems:
            print(f"error: {p}", file=sys.stderr)
        return RC_USAGE


    import shared.config as cfg  # (loads the repo .env)
    from shared import backlog_client as bc
    from shared.db import get_connection
    from shared.statistical_audit import incidents as inc
    from shared.statistical_audit import persistence as ps
    import psycopg

    dsn = os.environ.get("FONDOS_BACKLOG_PG_DSN")
    if not dsn:
        print("error: FONDOS_BACKLOG_PG_DSN is not set", file=sys.stderr)
        return RC_USAGE
    try:             # a human actor writes through the owner-only connection (FND-0337); everyone else through the shared one
        dsn = bc.dsn_for_actor(bc.resolve_actor(args.actor)) or dsn
    except bc.ActorUnknown:
        pass         # no actor given: reported below only if the Phase A routines need one
    except bc.HumanDsnMissing as exc:
        print(f"error: {exc}", file=sys.stderr)
        return RC_USAGE

    if doc_only:
        try:
            who = bc.resolve_actor(args.actor)
        except bc.ActorUnknown:
            who = ""
        if not who.startswith("human:"):
            print("REFUSED: DOC_ONLY is closed by a human actor only (set FONDOS_ACTOR=human:<login>)")
            return RC_REFUSED

    rc_live = bc.require_live_write_cli(dsn)          # a dry run writes and rolls back (it burns ids): the same gate applies; exit code 1, nothing touched
    if rc_live:
        return rc_live

    present, incidents = rel.read_incident_facts()
    refusal = incident_gate(tickets, incidents, present, cfg.AUDIT_INCIDENT_LOOP_ENABLED)
    if refusal:
        print("REFUSED by the incident gate:")
        for r in refusal:
            print(f"  - {r}")
        return RC_REFUSED

    commits: dict = {}
    if doc_only:                                                  # T-DOC-ONLY: documents only, published; the code receipts and probes do not apply
        try:
            commits = doc_only_commits(tickets)
        except Exception as exc:                                  # noqa: BLE001 -- cannot read git: fail closed
            print(f"REFUSED: the commits citing the tickets could not be read ({type(exc).__name__}: {str(exc)[:120]})")
            return RC_REFUSED
    elif not cfg.BACKLOG_GITHUB_EVIDENCE_ENABLED:                  # local delivery mode: the receipts are the evidence (FND-0388, T-RECEIPT-SCOPE)
        import subprocess
        sys.path.insert(0, str(ROOT / "scripts" / "gov" / "delivery"))
        import delivery_attest as da

        def _git(*a):
            return subprocess.run(["git", "-C", str(ROOT), *a], capture_output=True, text=True, encoding="utf-8", check=True).stdout
        try:
            facts = delivery_facts(_git("log", "--first-parent", "-n", "600", "--format=%H%x1f%B%x1e", "HEAD"), tickets,
                                   lambda sha: [p for p in _git("show", "--name-only", "--format=", sha).splitlines() if p])
            refusal = receipt_scope_gate(tickets, facts, da.read_receipts(da.RECEIPTS), da.tree_of(ROOT))
        except Exception as exc:                                 # noqa: BLE001 -- cannot read git or the receipts: fail closed
            refusal = [f"the delivery commits or the local receipts could not be read ({type(exc).__name__}: {str(exc)[:120]})"]
        if refusal:
            print("REFUSED by the receipt-scope control (T-RECEIPT-SCOPE):")
            for r in refusal:
                print(f"  - {r}")
            return RC_REFUSED
        for t in tickets:
            if t not in facts:
                print(f"  note: no commit cites {t}: T-RECEIPT-SCOPE not evaluated for it")

    with psycopg.connect(dsn) as conn:
        cur = conn.cursor()
        if not bc.transitions_store_present(conn=conn):          # the routines are the only door: without step A-1 there is nothing to write through
            print("error: Backlog v2 step A-1 (backlog.sp_transition) is not applied; this script no longer has a raw-SQL form", file=sys.stderr)
            conn.rollback()
            return RC_USAGE
        try:
            actor = bc.resolve_actor(args.actor)                 # explicit identity; FONDOS_ACTOR as the validated alternative; never guessed
        except bc.ActorUnknown as exc:
            print(f"error: {exc}; pass --actor agent:<model> or human:<login>", file=sys.stderr)
            conn.rollback()
            return RC_USAGE
        rows = {r[0]: (r[1], r[2]) for r in cur.execute(
            "SELECT action_point_id, status, release_version FROM backlog.backlog WHERE action_point_id = ANY(%s)", (tickets,)).fetchall()}
        why = check_tickets(rows, tickets)
        used = cur.execute("SELECT count(*) FROM backlog.backlog WHERE release_version = %s", (args.release,)).fetchone()[0]
        if used:
            why.append(f"release label {args.release} is already used by {used} ticket(s)")
        if why:
            print("REFUSED:")
            for r in why:
                print(f"  - {r}")
            conn.rollback()
            return RC_REFUSED
        door = "backlog.sp_close_doc_only" if doc_only else "backlog.sp_close_release"
        if doc_only:
            if cur.execute("SELECT to_regprocedure('backlog.sp_close_doc_only(text,text,text,text,text)') IS NULL").fetchone()[0]:
                print("error: phase doc_only is not applied yet (db/pg_backlog/99a_doc_only.sql): the deploy watcher applies it after master is published", file=sys.stderr)
                conn.rollback()
                return RC_USAGE
            signed = {r[0] for r in cur.execute("SELECT action_point_id FROM backlog.backlog_logs WHERE action_point_id = ANY(%s) AND comment ~* '^[[:space:]]*owner sign-off'",
                                                (tickets,)).fetchall()}
            why = rel.doc_only_gate(tickets, commits, signed)
            if why:
                print("REFUSED by the documents-only control (T-DOC-ONLY):")
                for r in why:
                    print(f"  - {r}")
                conn.rollback()
                return RC_REFUSED
        note = f"Release {args.release}: {args.log.strip()} Closed through {door}."
        # Backlog v2 Phase A: the move to READY_FOR_DEPLOY (with the release label) goes through sp_transition, with an explicit canonical actor.
        try:
            for t_ in tickets:
                bc.transition(t_, "READY_FOR_DEPLOY", session_id=bc.make_session_id("RELEASE", "SYNC"), comment=note, actor=actor,
                              release_version=args.release, conn=conn)
        except psycopg.Error as exc:
            conn.rollback()
            print(f"REFUSED by the backlog routine: {exc}")
            return RC_REFUSED
        try:
            if doc_only:
                for t_ in tickets:
                    cur.execute("SELECT backlog.sp_close_doc_only(%s, %s, %s, %s, %s)", (t_, actor, bc.make_session_id("RELEASE", "SYNC"), args.release, note))
            else:
                cur.execute("CALL backlog.sp_close_release(%s, %s)", (args.release, actor))
        except psycopg.Error as exc:
            conn.rollback()
            print(f"REFUSED by the backlog routine: {exc}")
            return RC_REFUSED
        closed = cur.execute("SELECT action_point_id, status, solution_type FROM backlog.backlog WHERE release_version = %s ORDER BY 1",
                             (args.release,)).fetchall()
        print("closed by the release:", [tuple(c) for c in closed])
        if sorted(c[0] for c in closed) != sorted(tickets) or any(c[1] != "CLOSED" or (doc_only and c[2] != "DOC_ONLY") for c in closed):
            print("REFUSED: the release did not close exactly the requested tickets; rolled back")
            conn.rollback()
            return RC_REFUSED
        if not args.apply:
            conn.rollback()
            print("DRY RUN (rolled back). Add --apply.")
            return RC_OK
        conn.commit()
        print("APPLIED")

    to_close = [r for r in incidents if r.get("ap_id") in tickets and r["state"] in (inc.STATE_CERTIFIED, inc.STATE_ACCEPTED)]
    if to_close:
        fconn = get_connection()
        try:
            for r in to_close:
                try:
                    ps.close_incident(fconn, r["incident_id"])
                    print(f"  incident #{r['incident_id']} CLOSED")
                except Exception as exc:                         # noqa: BLE001 -- the ticket is closed; say the incident was not
                    print(f"  WARNING: incident #{r['incident_id']} not marked CLOSED ({type(exc).__name__}): "
                          "scripts/audit/stat/audit_incident.py --close", file=sys.stderr)
        finally:
            fconn.close()
    return RC_OK


if __name__ == "__main__":
    sys.exit(main())
