-- Rollback of phase `doc_only`: scripts/mig/backlog/migrate_backlog_v2.py --phase doc_only --down (dry run by default; ONE transaction).
-- Drops the door, so no ticket can be closed as DOC_ONLY any more. KEEPS the widened check of solution_type: tickets already closed as DOC_ONLY are history and could not satisfy a narrower one.

-- BEGIN backlog_doc_only_down
DROP FUNCTION IF EXISTS backlog.sp_close_doc_only(text, text, text, text, text);
-- END backlog_doc_only_down
