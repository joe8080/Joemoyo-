-- SCIP staging · Phase 1 · step 05 · run log + failed-write escalation
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_05_run_log_and_failed_write_escalation
--
-- Finding: no run log existed, failed_tasks was empty, and the Slack poller and daily
-- report scripts are not in this repository or on this Claude account (they run from
-- another tool), so they could not be edited. The fix is therefore enforced inside the
-- database, where every agent write already lands:
--   * automation_runs      one row per unattended run, written only by the database
--   * failed_writes        every caught failed write, open until resolved
--   * try_write()          run a write; on error or 0 rows it is logged and escalated
--   * trigger on agent_activity   derives runs from the run_id agents already send
--   * trigger on executive_reports   appends open escalations to every daily report
-- LIMIT: a failed write is only caught automatically when it goes through try_write()
-- or is reported with log_failed_write(). See scip/agents/AGENT_DB_PROTOCOL.md.

set local lock_timeout = '5s';

create table scip_staging.automation_runs (
  run_id text primary key,
  automation text not null check (automation in ('slack_poll','daily_report','report','research','verification','coordination','maintenance','other')),
  agent_code text,
  trigger_source text,
  started_at timestamptz not null,
  started_at_uk timestamp not null,
  completed_at timestamptz,
  completed_at_uk timestamp,
  status text not null check (status in ('running','completed','completed_with_errors','failed','abandoned')),
  completion_basis text check (completion_basis in ('explicit_run_complete','implicit_ok_activity_no_run_start','run_complete_api','error_activity','report_row_inserted','marked_abandoned')),
  has_run_start boolean not null default false,
  handoffs_processed integer not null default 0 check (handoffs_processed >= 0),
  handoff_refs jsonb not null default '[]'::jsonb,
  writes_failed integer not null default 0 check (writes_failed >= 0),
  error_detail text,
  activity_count integer not null default 0,
  first_activity_id bigint,
  last_activity_id bigint,
  executed_as_role text,
  recorded_via text not null check (recorded_via in ('derived_from_agent_activity','backfill_from_agent_activity','run_api','derived_from_executive_reports','backfill_from_executive_reports')),
  metadata jsonb not null default '{}'::jsonb,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
comment on table scip_staging.automation_runs is 'One row per unattended run (Slack poll, research, verification, report). Written only by the database: derived from scip_staging.agent_activity rows that carry a run_id, from executive_reports inserts, or through run_start()/run_complete(). Agents cannot edit it directly, so it can be audited independently of what a run says about itself.';
comment on column scip_staging.automation_runs.completion_basis is 'How completion was established. implicit_ok_activity_no_run_start means the run logged a single ok activity and never an explicit run_start/run_complete pair.';

create table scip_staging.failed_writes (
  failure_id bigint generated always as identity primary key,
  occurred_at timestamptz not null default now(),
  occurred_at_uk timestamp not null default (now() at time zone 'Europe/London'),
  run_id text,
  agent_code text,
  db_role text,
  session_login text,
  target_table text,
  statement text,
  sqlstate text,
  error_message text not null,
  error_detail text,
  error_hint text,
  source text not null check (source in ('try_write','log_failed_write','run_log_trigger','report_trigger')),
  is_test boolean not null default false,
  escalation_status text not null default 'open' check (escalation_status in ('open','acknowledged','resolved')),
  resolved_at timestamptz,
  resolved_by text,
  resolution_note text
);
comment on table scip_staging.failed_writes is 'Every database write that failed and was caught. Rows with escalation_status = open appear automatically in the daily report until resolved. Rows are never deleted.';

alter table scip_staging.automation_runs enable row level security;
alter table scip_staging.failed_writes enable row level security;
revoke all on scip_staging.automation_runs, scip_staging.failed_writes from public;
grant select on scip_staging.automation_runs, scip_staging.failed_writes to scip_research_role, scip_verifier_role;
create policy scip_research_select on scip_staging.automation_runs for select to scip_research_role using (true);
create policy scip_verifier_select on scip_staging.automation_runs for select to scip_verifier_role using (true);
create policy scip_research_select on scip_staging.failed_writes for select to scip_research_role using (true);
create policy scip_verifier_select on scip_staging.failed_writes for select to scip_verifier_role using (true);

create or replace function scip_staging.apply_activity_to_run(a scip_staging.agent_activity, p_via text)
returns void language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
declare
  v_auto text;
  v_run scip_staging.automation_runs;
  v_ts text := nullif(a.metrics->>'slack_ts', '');
  v_declared int;
begin
  if a.run_id is null or btrim(a.run_id) = '' then return; end if;
  v_auto := case
    when a.metrics->>'automation' in ('slack_poll','daily_report','report','research','verification','coordination','maintenance','other') then a.metrics->>'automation'
    when a.run_id ~* 'slack' or v_ts is not null or a.metrics->>'trigger' = 'message.received' then 'slack_poll'
    when a.activity_type = 'permission_test' then 'maintenance'
    when a.executed_as_role = 'scip_verifier_role' then 'verification'
    else 'research' end;

  insert into automation_runs as r
    (run_id, automation, agent_code, trigger_source, started_at, started_at_uk, status, has_run_start,
     activity_count, first_activity_id, last_activity_id, executed_as_role, recorded_via)
  values
    (a.run_id, v_auto, a.agent_code, nullif(a.metrics->>'trigger', ''), a.created_at, a.created_at at time zone 'Europe/London', 'running',
     a.activity_type = 'run_start', 1, a.activity_id, a.activity_id, a.executed_as_role, p_via)
  on conflict (run_id) do update
    set activity_count = r.activity_count + 1,
        first_activity_id = coalesce(r.first_activity_id, excluded.first_activity_id),
        last_activity_id = greatest(coalesce(r.last_activity_id, 0), excluded.last_activity_id),
        has_run_start = r.has_run_start or excluded.has_run_start,
        automation = case when excluded.automation = 'slack_poll' then 'slack_poll' else r.automation end,
        agent_code = coalesce(r.agent_code, excluded.agent_code),
        trigger_source = coalesce(r.trigger_source, excluded.trigger_source),
        executed_as_role = coalesce(r.executed_as_role, excluded.executed_as_role),
        updated_at = now()
  returning * into v_run;

  if v_ts is not null and not (v_run.handoff_refs @> to_jsonb(array[v_ts])) then
    update automation_runs
    set handoff_refs = handoff_refs || to_jsonb(v_ts),
        handoffs_processed = greatest(handoffs_processed, jsonb_array_length(handoff_refs) + 1)
    where run_id = a.run_id;
  end if;
  if (a.metrics->>'handoffs_processed') ~ '^[0-9]+$' then
    v_declared := (a.metrics->>'handoffs_processed')::int;
    update automation_runs set handoffs_processed = greatest(handoffs_processed, v_declared) where run_id = a.run_id;
  end if;

  if a.activity_type = 'error' or a.status = 'error' then
    update automation_runs
    set status = case when status in ('completed','completed_with_errors') then 'completed_with_errors' else 'failed' end,
        error_detail = concat_ws(' | ', error_detail, left(a.summary, 800)),
        completed_at = coalesce(completed_at, a.created_at),
        completed_at_uk = coalesce(completed_at_uk, a.created_at at time zone 'Europe/London'),
        completion_basis = coalesce(completion_basis, 'error_activity'),
        updated_at = now()
    where run_id = a.run_id;
  elsif a.activity_type = 'run_complete' then
    update automation_runs
    set status = case when writes_failed > 0 or status = 'failed' then 'completed_with_errors' else 'completed' end,
        completed_at = a.created_at,
        completed_at_uk = a.created_at at time zone 'Europe/London',
        completion_basis = 'explicit_run_complete',
        updated_at = now()
    where run_id = a.run_id;
  elsif a.status in ('ok','warn') and not v_run.has_run_start and v_run.status = 'running'
        and a.activity_type in ('task_update','audit','permission_test') then
    update automation_runs
    set status = case when writes_failed > 0 then 'completed_with_errors' else 'completed' end,
        completed_at = a.created_at,
        completed_at_uk = a.created_at at time zone 'Europe/London',
        completion_basis = 'implicit_ok_activity_no_run_start',
        updated_at = now()
    where run_id = a.run_id;
  end if;
end;
$function$;

create or replace function scip_staging.trg_run_log_from_activity()
returns trigger language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
begin
  begin
    perform scip_staging.apply_activity_to_run(new, 'derived_from_agent_activity');
  exception when others then
    -- Never block an agent's own activity write because the run log failed.
    begin
      insert into scip_staging.failed_writes (run_id, agent_code, target_table, statement, sqlstate, error_message, source)
      values (new.run_id, new.agent_code, 'scip_staging.automation_runs', 'run log update for agent_activity #' || new.activity_id, sqlstate, sqlerrm, 'run_log_trigger');
    exception when others then null;
    end;
  end;
  return new;
end;
$function$;

create trigger trg_run_log_from_activity after insert on scip_staging.agent_activity
  for each row execute function scip_staging.trg_run_log_from_activity();

create or replace function scip_staging.log_failed_write(
  p_run_id text, p_agent_code text, p_target_table text, p_statement text,
  p_sqlstate text, p_error_message text, p_error_detail text default null, p_error_hint text default null,
  p_source text default 'log_failed_write', p_is_test boolean default false)
returns bigint language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
declare v_id bigint;
begin
  insert into failed_writes (run_id, agent_code, db_role, session_login, target_table, statement, sqlstate, error_message, error_detail, error_hint, source, is_test)
  values (nullif(p_run_id, ''), nullif(p_agent_code, ''), nullif(nullif(current_setting('role', true), 'none'), ''), session_user::text,
          p_target_table, left(p_statement, 4000), p_sqlstate, coalesce(nullif(p_error_message, ''), 'unspecified error'), p_error_detail, p_error_hint,
          case when p_source in ('try_write','log_failed_write','run_log_trigger','report_trigger') then p_source else 'log_failed_write' end, coalesce(p_is_test, false))
  returning failure_id into v_id;
  if nullif(p_run_id, '') is not null then
    update automation_runs
    set writes_failed = writes_failed + 1,
        status = case when status = 'completed' then 'completed_with_errors' else status end,
        updated_at = now()
    where run_id = p_run_id;
  end if;
  return v_id;
end;
$function$;
comment on function scip_staging.log_failed_write(text,text,text,text,text,text,text,text,text,boolean) is 'Record a database write that failed. Call it as a separate statement straight after any failed write, or use try_write() which calls it for you.';

create or replace function scip_staging.try_write(
  p_sql text, p_run_id text default null, p_agent_code text default null,
  p_target_table text default null, p_expect_rows boolean default true, p_is_test boolean default false)
returns jsonb language plpgsql
as $function$
declare v_rows bigint; v_state text; v_msg text; v_detail text; v_hint text; v_id bigint;
begin
  begin
    execute p_sql;
    get diagnostics v_rows = row_count;
  exception when others then
    get stacked diagnostics v_state = returned_sqlstate, v_msg = message_text, v_detail = pg_exception_detail, v_hint = pg_exception_hint;
    v_id := scip_staging.log_failed_write(p_run_id, p_agent_code, p_target_table, p_sql, v_state, v_msg, v_detail, v_hint, 'try_write', p_is_test);
    return jsonb_build_object('ok', false, 'failure_id', v_id, 'sqlstate', v_state, 'message', v_msg, 'hint', v_hint, 'escalated', true);
  end;
  if p_expect_rows and v_rows = 0 then
    v_id := scip_staging.log_failed_write(p_run_id, p_agent_code, p_target_table, p_sql, 'SCIP0', 'The statement ran without error but changed 0 rows.', null,
                                          'Check the WHERE clause and that this role is allowed to see the row.', 'try_write', p_is_test);
    return jsonb_build_object('ok', false, 'failure_id', v_id, 'sqlstate', 'SCIP0', 'message', 'The statement ran without error but changed 0 rows.', 'rows', 0, 'escalated', true);
  end if;
  return jsonb_build_object('ok', true, 'rows', v_rows);
end;
$function$;
comment on function scip_staging.try_write(text,text,text,text,boolean,boolean) is 'Run one write statement with the caller''s own permissions. If it errors, or changes 0 rows when rows were expected, the failure is recorded in failed_writes and escalated in the daily report, and {"ok": false, ...} is returned instead of an exception. Run each try_write as its own statement so the failure record is kept.';

create or replace function scip_staging.run_start(
  p_run_id text, p_automation text, p_agent_code text, p_trigger_source text default null, p_metadata jsonb default '{}'::jsonb)
returns text language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
begin
  if p_run_id is null or btrim(p_run_id) = '' then raise exception 'run_id is required'; end if;
  insert into automation_runs (run_id, automation, agent_code, trigger_source, started_at, started_at_uk, status, has_run_start, executed_as_role, recorded_via, metadata)
  values (p_run_id,
          case when p_automation in ('slack_poll','daily_report','report','research','verification','coordination','maintenance','other') then p_automation else 'other' end,
          nullif(p_agent_code, ''), p_trigger_source, now(), now() at time zone 'Europe/London', 'running', true,
          nullif(nullif(current_setting('role', true), 'none'), ''), 'run_api', coalesce(p_metadata, '{}'::jsonb))
  on conflict (run_id) do update set has_run_start = true, updated_at = now();
  return p_run_id;
end;
$function$;

create or replace function scip_staging.run_complete(
  p_run_id text, p_status text default 'completed', p_handoffs_processed integer default null,
  p_error_detail text default null, p_metadata jsonb default null)
returns jsonb language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
declare v scip_staging.automation_runs; v_status text;
begin
  if p_status not in ('completed','completed_with_errors','failed','abandoned') then
    raise exception 'status must be completed, completed_with_errors, failed or abandoned';
  end if;
  if not exists (select 1 from automation_runs where run_id = p_run_id) then
    insert into automation_runs (run_id, automation, started_at, started_at_uk, status, recorded_via, metadata)
    values (p_run_id, 'other', now(), now() at time zone 'Europe/London', 'running', 'run_api', jsonb_build_object('note', 'run_complete called with no earlier start'));
  end if;
  update automation_runs r
  set status = case when p_status = 'completed' and (r.writes_failed > 0 or r.status = 'failed') then 'completed_with_errors' else p_status end,
      completed_at = now(),
      completed_at_uk = now() at time zone 'Europe/London',
      completion_basis = case when p_status = 'abandoned' then 'marked_abandoned' else 'run_complete_api' end,
      handoffs_processed = greatest(r.handoffs_processed, coalesce(p_handoffs_processed, 0)),
      error_detail = case when p_error_detail is null then r.error_detail else concat_ws(' | ', r.error_detail, left(p_error_detail, 800)) end,
      metadata = r.metadata || coalesce(p_metadata, '{}'::jsonb),
      updated_at = now()
  where r.run_id = p_run_id
  returning * into v;
  return jsonb_build_object('run_id', v.run_id, 'status', v.status, 'started_at_uk', v.started_at_uk, 'completed_at_uk', v.completed_at_uk,
                            'handoffs_processed', v.handoffs_processed, 'writes_failed', v.writes_failed);
end;
$function$;

create or replace function scip_staging.resolve_failed_write(p_failure_id bigint, p_note text, p_status text default 'resolved')
returns text language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
begin
  if p_status not in ('acknowledged','resolved') then raise exception 'status must be acknowledged or resolved'; end if;
  if coalesce(btrim(p_note), '') = '' then raise exception 'a note is required'; end if;
  update failed_writes
  set escalation_status = p_status,
      resolved_at = now(),
      resolved_by = coalesce(nullif(current_setting('scip.agent_code', true), ''), nullif(nullif(current_setting('role', true), 'none'), ''), session_user::text),
      resolution_note = p_note
  where failure_id = p_failure_id;
  if not found then raise exception 'failed_write % not found', p_failure_id; end if;
  return p_status;
end;
$function$;

create view scip_staging.v_automation_run_log with (security_invoker = true) as
select run_id, automation, agent_code, trigger_source, started_at_uk, completed_at_uk, status, completion_basis,
       handoffs_processed, handoff_refs, writes_failed, error_detail, activity_count,
       round(extract(epoch from (completed_at - started_at)))::int as duration_seconds,
       executed_as_role, recorded_via, started_at, completed_at
from scip_staging.automation_runs
order by started_at desc;
comment on view scip_staging.v_automation_run_log is 'Run history, newest first. Filter automation = ''slack_poll'' to audit unattended Slack polling: one row per poll, with UK start and finish times, status, handoffs_processed and error_detail.';

create view scip_staging.v_daily_report_escalations with (security_invoker = true) as
select 1 as severity_rank, 'high'::text as severity, 'failed_database_write'::text as kind,
       'failed_write #' || fw.failure_id as ref, fw.agent_code, fw.run_id, fw.occurred_at_uk as since_uk,
       left(coalesce(fw.target_table, 'unknown table') || ': ' || fw.error_message, 400) as detail,
       'Fix or re-run the write, then close it with scip_staging.resolve_failed_write(id, note).'::text as next_step
from scip_staging.failed_writes fw
where fw.escalation_status = 'open' and not fw.is_test
union all
select 1, 'high', 'run_failed', 'run ' || r.run_id, r.agent_code, r.run_id, coalesce(r.completed_at_uk, r.started_at_uk),
       left(coalesce(r.error_detail, 'Run ended as ' || r.status || ' with ' || r.writes_failed || ' failed write(s).'), 400),
       'Check what the run left undone and re-run it.'
from scip_staging.automation_runs r
where r.status in ('failed','completed_with_errors') and r.started_at > now() - interval '48 hours'
union all
select 2, 'medium', 'run_never_finished', 'run ' || r.run_id, r.agent_code, r.run_id, r.started_at_uk,
       'Started ' || to_char(r.started_at_uk, 'DD Mon HH24:MI') || ' UK and never reported completion.',
       'Confirm whether it finished. If it did not, mark it with scip_staging.run_complete(run_id, ''abandoned'') and re-run.'
from scip_staging.automation_runs r
where r.status = 'running' and r.started_at < now() - interval '2 hours'
union all
select 2, 'medium', 'agent_silent', 'agent ' || a.agent_code, a.agent_code, null,
       (select max(r.started_at_uk) from scip_staging.automation_runs r where r.agent_code = a.agent_code),
       a.agent_name || ' is scheduled (' || a.schedule_cron || ') but logged no run in the last 26 hours.',
       'Check the scheduler for this agent.'
from scip_staging.agent_registry a
where a.status = 'active' and a.schedule_cron is not null
  and not exists (select 1 from scip_staging.automation_runs r where r.agent_code = a.agent_code and r.started_at > now() - interval '26 hours')
union all
select 2, 'medium', 'slack_poll_silent', 'slack_poll', null, null,
       (select max(r.started_at_uk) from scip_staging.automation_runs r where r.automation = 'slack_poll'),
       'No Slack polling run has been logged in the last 24 hours.',
       'Check the Slack poller: handoffs may be going unread.'
where not exists (select 1 from scip_staging.automation_runs r where r.automation = 'slack_poll' and r.started_at > now() - interval '24 hours');
comment on view scip_staging.v_daily_report_escalations is 'Everything the daily report must escalate: open failed database writes, failed runs (last 48h), runs that never finished, scheduled agents that went silent, and a silent Slack poller. The database appends this to every daily_0700 and weekly_review report automatically.';

create or replace function scip_staging.inject_report_escalations()
returns trigger language plpgsql security definer set search_path = scip_staging, pg_temp
as $function$
declare v_esc jsonb; v_n int; v_md text;
begin
  if new.report_type in ('daily_0700','weekly_review') then
    begin
      select coalesce(jsonb_agg(to_jsonb(e) order by e.severity_rank, e.since_uk), '[]'::jsonb), count(*),
             string_agg('- [' || e.severity || '] ' || e.kind || ' (' || e.ref || coalesce(', ' || e.agent_code, '') || '): ' || e.detail, E'\n' order by e.severity_rank, e.since_uk)
        into v_esc, v_n, v_md
      from scip_staging.v_daily_report_escalations e;
      new.kpis := coalesce(new.kpis, '{}'::jsonb) || jsonb_build_object(
        'escalations_auto', v_esc,
        'escalation_count_auto', v_n,
        'escalations_generated_at_uk', to_char(now() at time zone 'Europe/London', 'YYYY-MM-DD HH24:MI'));
      new.summary_markdown := new.summary_markdown || E'\n\n## Escalations (added automatically by the database)\n'
        || case when v_n = 0 then 'None open: no failed database writes, failed runs, unfinished runs or silent agents.' else v_md end;
    exception when others then
      new.summary_markdown := new.summary_markdown || E'\n\n## Escalations (added automatically by the database)\nCould not be generated: ' || sqlerrm;
    end;
  end if;
  begin
    insert into scip_staging.automation_runs (run_id, automation, agent_code, started_at, started_at_uk, completed_at, completed_at_uk, status, completion_basis, recorded_via, metadata)
    values ('report-' || new.report_type || '-' || new.report_date || '-' || new.report_id,
            case when new.report_type = 'daily_0700' then 'daily_report' else 'report' end,
            new.authored_by, new.created_at, new.created_at at time zone 'Europe/London', new.created_at, new.created_at at time zone 'Europe/London',
            'completed', 'report_row_inserted', 'derived_from_executive_reports',
            jsonb_build_object('report_id', new.report_id, 'report_type', new.report_type, 'report_date', new.report_date))
    on conflict (run_id) do nothing;
  exception when others then null;
  end;
  return new;
end;
$function$;

create trigger trg_inject_report_escalations before insert on scip_staging.executive_reports
  for each row execute function scip_staging.inject_report_escalations();

revoke all on function scip_staging.apply_activity_to_run(scip_staging.agent_activity, text) from public;
revoke all on function scip_staging.trg_run_log_from_activity() from public;
revoke all on function scip_staging.inject_report_escalations() from public;
revoke all on function scip_staging.log_failed_write(text,text,text,text,text,text,text,text,text,boolean) from public;
revoke all on function scip_staging.try_write(text,text,text,text,boolean,boolean) from public;
revoke all on function scip_staging.run_start(text,text,text,text,jsonb) from public;
revoke all on function scip_staging.run_complete(text,text,integer,text,jsonb) from public;
revoke all on function scip_staging.resolve_failed_write(bigint,text,text) from public;
grant execute on function scip_staging.log_failed_write(text,text,text,text,text,text,text,text,text,boolean) to scip_research_role, scip_verifier_role;
grant execute on function scip_staging.try_write(text,text,text,text,boolean,boolean) to scip_research_role, scip_verifier_role;
grant execute on function scip_staging.run_start(text,text,text,text,jsonb) to scip_research_role, scip_verifier_role;
grant execute on function scip_staging.run_complete(text,text,integer,text,jsonb) to scip_research_role, scip_verifier_role;
grant execute on function scip_staging.resolve_failed_write(bigint,text,text) to scip_research_role, scip_verifier_role;
revoke all on scip_staging.v_automation_run_log, scip_staging.v_daily_report_escalations from public;
grant select on scip_staging.v_automation_run_log, scip_staging.v_daily_report_escalations to scip_research_role, scip_verifier_role;

-- Backfill the run log from activity and reports already recorded.
-- Nothing is invented: each run row is derived from existing rows.
do $backfill$
declare rec scip_staging.agent_activity%rowtype; rep record;
begin
  for rec in select * from scip_staging.agent_activity where run_id is not null order by activity_id loop
    perform scip_staging.apply_activity_to_run(rec, 'backfill_from_agent_activity');
  end loop;
  for rep in select * from scip_staging.executive_reports order by report_id loop
    insert into scip_staging.automation_runs (run_id, automation, agent_code, started_at, started_at_uk, completed_at, completed_at_uk, status, completion_basis, recorded_via, metadata)
    values ('report-' || rep.report_type || '-' || rep.report_date || '-' || rep.report_id,
            case when rep.report_type = 'daily_0700' then 'daily_report' else 'report' end,
            rep.authored_by, rep.created_at, rep.created_at at time zone 'Europe/London', rep.created_at, rep.created_at at time zone 'Europe/London',
            'completed', 'report_row_inserted', 'backfill_from_executive_reports',
            jsonb_build_object('report_id', rep.report_id, 'report_type', rep.report_type, 'report_date', rep.report_date))
    on conflict (run_id) do nothing;
  end loop;
end $backfill$;
