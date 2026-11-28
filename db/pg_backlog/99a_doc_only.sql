-- Closure of document / analysis deliveries (owner order 2026-11-28), phase `doc_only`: scripts/mig/backlog/migrate_backlog_v2.py --phase doc_only (dry run by default; ONE transaction).
--
-- Until now no closing value fitted a ticket whose delivery is documents only: CODE_FIX / DATA_FIX claim tested code (T-RECEIPT-SCOPE refuses them for documents), REJECTED / DUPLICATED /
-- WORKAROUND say something else. This phase adds the solution `DOC_ONLY` and its one door.
--
--   1. The check of backlog.BACKLOG.solution_type accepts DOC_ONLY.
--   2. backlog.sp_close_doc_only: a HUMAN actor closes a READY_FOR_DEPLOY ticket that carries a log row starting "Owner sign-off". The open prerequisites, holds and review flags still block it
--      (the delivery gate); the closing-condition probes (NO_PROBES / STALE_PROBES) and the test receipts do not apply: nothing ran. No deployment_ts: nothing was deployed.
-- What the database cannot see (that every commit citing the ticket changes documents only and is published) is checked by scripts/gov/backlog/close_release.py --solution DOC_ONLY
-- (shared/backlog_release.doc_only_gate), as the audit-incident gate is. sp_transition, sp_agent_transition and sp_auto_transition are NOT changed: they keep refusing DOC_ONLY.

-- BEGIN backlog_doc_only
DO $$
DECLARE c record;
BEGIN
    FOR c IN SELECT conname FROM pg_constraint
              WHERE conrelid = 'backlog.backlog'::regclass AND contype = 'c' AND pg_get_constraintdef(oid) LIKE '%solution_type%'
                AND pg_get_constraintdef(oid) LIKE '%DUPLICATED%' AND pg_get_constraintdef(oid) NOT LIKE '%DOC_ONLY%'
    LOOP
        EXECUTE format('ALTER TABLE backlog.backlog DROP CONSTRAINT %I', c.conname);
        ALTER TABLE backlog.backlog ADD CONSTRAINT backlog_solution_type_check
            CHECK (solution_type IS NULL OR solution_type IN ('CODE_FIX', 'DATA_FIX', 'WORKAROUND', 'REJECTED', 'DUPLICATED', 'DOC_ONLY'));
    END LOOP;
END $$;

CREATE OR REPLACE FUNCTION backlog.sp_close_doc_only(p_ap_id text, p_actor text, p_session_id text, p_release_version text, p_comment text) RETURNS bigint
LANGUAGE plpgsql SECURITY DEFINER SET search_path = pg_catalog, backlog SET backlog.via_proc = 'on' AS $$
DECLARE
    t       record;
    v_mode  text;
    v_gate  jsonb := '[]'::jsonb;
    v_event bigint;
BEGIN
    IF NOT backlog.fn_actor_ok(p_actor) OR p_actor NOT LIKE 'human:%' THEN
        RAISE EXCEPTION 'sp_close_doc_only: DOC_ONLY is closed by a human actor only (got %)', p_actor USING ERRCODE = '42501';
    END IF;
    IF NOT backlog.fn_actor_authorized(p_actor) THEN
        RAISE EXCEPTION 'sp_close_doc_only: actor % is not authorized from this connection', p_actor USING ERRCODE = '42501';
    END IF;
    IF p_session_id IS NULL OR p_session_id !~ '^[A-Z0-9]+_[0-9]{8}_(WKSH|DEV|REVB|SYNC|ANL)_[A-Za-z0-9_-]+$' THEN
        RAISE EXCEPTION 'sp_close_doc_only: session id % must look like FND_20261026_DEV_TOPIC', p_session_id USING ERRCODE = '22023';
    END IF;
    IF p_release_version IS NULL OR p_release_version !~ '^R[0-9]{4}[.][0-9]{2}-[A-Z0-9][A-Z0-9-]*$' THEN
        RAISE EXCEPTION 'sp_close_doc_only: a release label R<yyyy>.<mm>-<TAG> is required (got %)', p_release_version USING ERRCODE = '22023';
    END IF;
    IF btrim(coalesce(p_comment, '')) = '' THEN
        RAISE EXCEPTION 'sp_close_doc_only: a comment is required' USING ERRCODE = '22023';
    END IF;
    SELECT * INTO t FROM backlog.BACKLOG WHERE action_point_id = p_ap_id FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'sp_close_doc_only: ticket % does not exist', p_ap_id USING ERRCODE = '22023';
    END IF;
    IF t.status <> 'READY_FOR_DEPLOY' THEN
        RAISE EXCEPTION 'sp_close_doc_only: % is %, a DOC_ONLY closure comes from READY_FOR_DEPLOY', p_ap_id, t.status USING ERRCODE = '22023';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM backlog.BACKLOG_LOGS l WHERE l.action_point_id = p_ap_id AND l.comment ~* '^[[:space:]]*owner sign-off') THEN
        RAISE EXCEPTION 'sp_close_doc_only: % has no log row starting "Owner sign-off"', p_ap_id USING ERRCODE = '22023';
    END IF;
    v_mode := backlog.fn_gate_mode('DELIVERY');
    IF v_mode <> 'OFF' THEN
        v_gate := backlog.fn_gate_blockers(p_ap_id, 'READY_FOR_DEPLOY', false);      -- prerequisites, holds, review flags; never the code probes
        IF v_mode = 'ENFORCE' AND jsonb_array_length(v_gate) > 0 THEN
            RAISE EXCEPTION 'sp_close_doc_only: % is refused by the delivery gate: %', p_ap_id, v_gate::text USING ERRCODE = '22023';
        END IF;
    END IF;
    UPDATE backlog.BACKLOG
       SET status = 'CLOSED', closure_ts = now(), solution_type = 'DOC_ONLY', release_version = p_release_version
     WHERE action_point_id = p_ap_id;
    INSERT INTO backlog.BACKLOG_LOGS (action_point_id, username, comment) VALUES (p_ap_id, p_actor, p_comment);
    INSERT INTO backlog.status_event (action_point_id, from_status, to_status, actor, session_id, reason, forced, detail)
    VALUES (p_ap_id, t.status, 'CLOSED', p_actor, p_session_id, left(p_comment, 500), false,
            jsonb_build_object('solution_type', 'DOC_ONLY', 'release_version', p_release_version)
            || CASE WHEN jsonb_array_length(v_gate) > 0 THEN jsonb_build_object('gate_audit', v_gate) ELSE '{}'::jsonb END)
    RETURNING event_id INTO v_event;
    IF v_mode <> 'OFF' THEN
        PERFORM backlog.fn_gate_record(p_ap_id, 'CLOSED', false, v_gate, v_mode, p_actor, false);
    END IF;
    PERFORM backlog.fn_raise_review_flags(p_ap_id, 'CLOSED', p_actor);
    RETURN v_event;
END;
$$;

ALTER FUNCTION backlog.sp_close_doc_only(text, text, text, text, text) OWNER TO backlog_owner;
REVOKE EXECUTE ON FUNCTION backlog.sp_close_doc_only(text, text, text, text, text) FROM PUBLIC;
DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'backlog_human') THEN
        GRANT EXECUTE ON FUNCTION backlog.sp_close_doc_only(text, text, text, text, text) TO backlog_human;
    END IF;
END $$;
-- END backlog_doc_only
