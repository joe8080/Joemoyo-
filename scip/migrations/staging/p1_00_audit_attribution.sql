-- SCIP staging · Phase 1 · step 00 · audit attribution
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_00_audit_attribution
--
-- Problem: every one of the 1,178 change_history rows said changed_by = 'postgres',
-- because the audit function is SECURITY DEFINER and reported its own owner.
-- Fix: record the role the session was actually running as, plus the agent and run
-- when the session declares them. Existing rows are not touched (the table is append-only).

set local lock_timeout = '5s';

alter table scip_staging.change_history
  add column if not exists db_role text,
  add column if not exists session_login text,
  add column if not exists agent_code text,
  add column if not exists run_id text;

comment on column scip_staging.change_history.changed_by is 'Database role that made the change. Rows before 2026-12-26 all say postgres because the audit function reported its own owner; later rows carry the real role.';
comment on column scip_staging.change_history.db_role is 'Role in force for the session (SET ROLE value), e.g. scip_research_role or scip_verifier_role. NULL when no role was set.';
comment on column scip_staging.change_history.agent_code is 'Agent that declared itself with: set local scip.agent_code = ''SCIP-03''. NULL when not declared.';
comment on column scip_staging.change_history.run_id is 'Run declared with: set local scip.run_id = ''...''. NULL when not declared.';

create or replace function scip_staging.log_change_history()
returns trigger
language plpgsql
security definer
set search_path to 'scip_staging', 'pg_temp'
as $function$
declare
  v_new jsonb;
  v_old jsonb;
  v_pk text;
  v_role text := nullif(nullif(current_setting('role', true), 'none'), '');
  v_agent text := nullif(current_setting('scip.agent_code', true), '');
  v_run text := nullif(current_setting('scip.run_id', true), '');
  v_actor text;
begin
  v_actor := coalesce(v_role, session_user::text);
  if tg_op = 'INSERT' then
    v_new := to_jsonb(new);
  elsif tg_op = 'UPDATE' then
    v_new := to_jsonb(new);
    v_old := to_jsonb(old);
  else
    return null;
  end if;
  v_pk := coalesce(
    v_new->>'entity_key', v_new->>'agent_code', v_new->>'source_key',
    v_new->>'issue_code', v_new->>'task_id', v_new->>'assignment_id',
    v_new->>'relationship_id', v_new->>'duplicate_id', v_new->>'failure_id',
    v_new->>'report_id', v_new->>'opportunity_id', v_new->>'fact_id',
    v_new->>'evidence_id', v_new->>'match_id', v_new->>'verification_id',
    v_new->>'score_id', v_new->>'postcode_key', v_new->>'company_no',
    v_new->>'run_id', v_new->>'priority_id', v_new->>'website_id', 'unknown'
  );
  insert into scip_staging.change_history(table_name, operation, record_pk, changed_by, old_data, new_data, db_role, session_login, agent_code, run_id)
  values (tg_table_name, tg_op, v_pk, v_actor, v_old, v_new, v_role, session_user::text, v_agent, v_run);
  return new;
end;
$function$;
