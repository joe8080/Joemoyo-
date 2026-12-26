-- SCIP staging · Phase 1 · step 04 · separation of duties + SCIP-05 verification queue
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_04_verification_separation_of_duties_and_queue
--
-- Finding: proposed_facts had no record of who verified a fact, and the research role's
-- policy let it set verification_status = 'verified' on its own facts.
-- Fix: verified_by / verified_at, a CHECK that verifier <> author, and a trigger so a
-- fact can only be signed off as SCIP-05 from a session running as scip_verifier_role.
-- A verified fact is then locked until it is challenged. The same rule covers company
-- matches. The 197 facts verified before today are left exactly as they were
-- (verified_by NULL = signed off before attribution existed).

set local lock_timeout = '5s';

alter table scip_staging.proposed_facts
  add column if not exists verified_by text references scip_staging.agent_registry(agent_code),
  add column if not exists verified_at timestamptz;
comment on column scip_staging.proposed_facts.verified_by is 'Who signed the fact off. Must be SCIP-05, must differ from proposed_by, and must be written while running as scip_verifier_role. NULL on facts verified before 2026-12-26: those sign-offs were never attributed and cannot be reconstructed.';

alter table scip_staging.proposed_facts
  add constraint proposed_facts_no_self_verification check (verified_by is null or verified_by <> proposed_by);

create or replace function scip_staging.enforce_fact_verification()
returns trigger language plpgsql set search_path = ''
as $function$
begin
  if new.verification_status = 'verified'
     and (tg_op = 'INSERT' or old.verification_status is distinct from 'verified') then
    -- A fact is being signed off now.
    if new.verified_by is null then
      raise exception 'SCIP separation of duties: fact % cannot be marked verified without verified_by.', coalesce(new.fact_id::text, '(new)')
        using errcode = 'check_violation',
              hint = 'Only SCIP-05 signs facts off. In the same statement set verified_by = ''SCIP-05'', and run it as scip_verifier_role (SET LOCAL ROLE scip_verifier_role).';
    end if;
    if new.verified_by = new.proposed_by then
      raise exception 'SCIP separation of duties: % proposed fact % and cannot sign it off.', new.proposed_by, coalesce(new.fact_id::text, '(new)')
        using errcode = 'check_violation',
              hint = 'Leave the fact pending. It needs an independent check by a different verifier.';
    end if;
    if new.verified_by <> 'SCIP-05' then
      raise exception 'SCIP separation of duties: only SCIP-05 may sign facts off (got %).', new.verified_by
        using errcode = 'check_violation',
              hint = 'Leave verification_status as pending or candidate and let SCIP-05 review it from scip_staging.v_verification_queue.';
    end if;
    if current_user <> 'scip_verifier_role' then
      raise exception 'SCIP separation of duties: a fact can only be signed off by a session running as scip_verifier_role (this one is %).', current_user
        using errcode = 'insufficient_privilege',
              hint = 'Research sessions cannot verify. SCIP-05 should run: SET LOCAL ROLE scip_verifier_role.';
    end if;
    new.verified_at := now();
  elsif new.verification_status = 'verified' then
    -- The fact was already verified and stays verified.
    if new.verified_by is distinct from old.verified_by or new.verified_at is distinct from old.verified_at then
      raise exception 'SCIP separation of duties: the sign-off record of verified fact % cannot be edited.', old.fact_id
        using errcode = 'check_violation',
              hint = 'To re-verify, first move the fact to challenged or pending, then have SCIP-05 sign it off again.';
    end if;
    if current_user <> 'scip_verifier_role'
       and (new.fact_value is distinct from old.fact_value
            or new.fact_key is distinct from old.fact_key
            or new.fact_category is distinct from old.fact_category
            or new.classification is distinct from old.classification
            or new.source_url is distinct from old.source_url
            or new.evidence_id is distinct from old.evidence_id
            or new.entity_key is distinct from old.entity_key) then
      raise exception 'SCIP separation of duties: verified fact % is locked. Its content cannot change while it stays verified.', old.fact_id
        using errcode = 'check_violation',
              hint = 'If the fact is wrong or out of date, set verification_status = ''challenged'' (or ''pending'') in the same statement so it is re-checked.';
    end if;
  else
    -- Not verified (pending, candidate, challenged, rejected, unknown): it carries no sign-off.
    new.verified_by := null;
    new.verified_at := null;
  end if;
  return new;
end;
$function$;

create trigger trg_enforce_fact_verification
  before insert or update on scip_staging.proposed_facts
  for each row execute function scip_staging.enforce_fact_verification();

create or replace function scip_staging.enforce_match_verification()
returns trigger language plpgsql set search_path = ''
as $function$
begin
  if new.match_status in ('verified_exact','verified_group_operator')
     and (tg_op = 'INSERT'
          or old.match_status is distinct from new.match_status
          or old.verified_by is distinct from new.verified_by) then
    if new.verified_by is null or new.verified_by = new.checked_by or new.verified_by <> 'SCIP-05' then
      raise exception 'SCIP separation of duties: a company match can only be marked verified by SCIP-05, and not by the agent who proposed it (checked_by %, verified_by %).', new.checked_by, coalesce(new.verified_by, 'none')
        using errcode = 'check_violation',
              hint = 'Use candidate_approximate, or disputed when two companies are named, and leave verification to SCIP-05.';
    end if;
    if current_user <> 'scip_verifier_role' then
      raise exception 'SCIP separation of duties: a company match can only be verified by a session running as scip_verifier_role (this one is %).', current_user
        using errcode = 'insufficient_privilege';
    end if;
  end if;
  return new;
end;
$function$;

create trigger trg_enforce_match_verification
  before insert or update on scip_staging.entity_matching
  for each row execute function scip_staging.enforce_match_verification();

create table scip_staging.verification_priority (
  priority_id bigint generated always as identity primary key,
  entity_key text not null unique,
  priority_rank smallint not null check (priority_rank between 1 and 9),
  decision_blocking boolean not null default true,
  reason text not null,
  related_ref text,
  focus_fact_id_from bigint,
  focus_fact_id_to bigint,
  active boolean not null default true,
  set_by text not null,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  check (focus_fact_id_from is null or focus_fact_id_to >= focus_fact_id_from)
);
comment on table scip_staging.verification_priority is 'Which businesses SCIP-05 should verify first, and why. Lower priority_rank is checked first. Set active = false when the decision it blocks has been taken; do not delete rows.';

insert into scip_staging.verification_priority (entity_key, priority_rank, decision_blocking, reason, related_ref, focus_fact_id_from, focus_fact_id_to, set_by)
values
 ('smugglers:brighton-road-motors', 1, true, 'First paid-service test. SCIP-03''s video sample (8 website vehicle pages, 10 Auto Trader listings) has not been independently reviewed, and the GBP 195 trial offer depends on it.', 'opportunity #64, task #24', 711, 726, 'ENG from founder brief 2026-12-26'),
 ('smugglers:motest', 2, true, 'Contracting entity disputed: 03567586 MOTEST U.K. Limited vs 10551892 Motest Southern Limited. Keep open until evidence settles it.', 'assignment #24', null, null, 'ENG from founder brief 2026-12-26'),
 ('smugglers:ford', 3, true, 'Returned to verification by SCIP-05 on 26 Dec. Branch authority to commit is unconfirmed.', 'task #1', null, null, 'ENG from founder brief 2026-12-26'),
 ('smugglers:fth', 3, true, 'Returned to verification by SCIP-05 on 26 Dec. Local depot authority vs group office is unconfirmed.', 'task #2', null, null, 'ENG from founder brief 2026-12-26'),
 ('smugglers:m-tech', 3, true, 'Returned to verification by SCIP-05 on 26 Dec. Includes the fact #106 conflict.', 'task #3', null, null, 'ENG from founder brief 2026-12-26'),
 ('smugglers:rossetts', 3, true, 'Returned to verification by SCIP-05 on 26 Dec. Authority to use the company name is unconfirmed.', 'task #5', null, null, 'ENG from founder brief 2026-12-26'),
 ('smugglers:sussex-tiles', 3, true, 'Under review: the operating legal entity is unconfirmed (verification result #5 challenge is open).', 'task #9', null, null, 'ENG from founder brief 2026-12-26')
on conflict (entity_key) do nothing;

alter table scip_staging.verification_priority enable row level security;
revoke all on scip_staging.verification_priority from public;
grant select, insert, update on scip_staging.verification_priority to scip_research_role, scip_verifier_role;
create policy scip_research_select on scip_staging.verification_priority for select to scip_research_role using (true);
create policy scip_research_insert on scip_staging.verification_priority for insert to scip_research_role with check (true);
create policy scip_research_update on scip_staging.verification_priority for update to scip_research_role using (true) with check (true);
create policy scip_verifier_select on scip_staging.verification_priority for select to scip_verifier_role using (true);
create policy scip_verifier_insert on scip_staging.verification_priority for insert to scip_verifier_role with check (true);
create policy scip_verifier_update on scip_staging.verification_priority for update to scip_verifier_role using (true) with check (true);
create trigger trg_audit_verification_priority after insert or update on scip_staging.verification_priority
  for each row execute function scip_staging.log_change_history();

create view scip_staging.v_verification_queue with (security_invoker = true) as
select
  row_number() over (
    order by coalesce(vp.priority_rank, 9),
             (f.fact_id between vp.focus_fact_id_from and vp.focus_fact_id_to) desc nulls last,
             case f.verification_status when 'challenged' then 1 when 'candidate' then 2 else 3 end,
             q.priority nulls last, f.created_at, f.fact_id) as queue_position,
  coalesce(vp.priority_rank, 9) as priority_rank,
  coalesce(vp.decision_blocking, false) as decision_blocking,
  vp.reason as priority_reason,
  vp.related_ref,
  coalesce(f.fact_id between vp.focus_fact_id_from and vp.focus_fact_id_to, false) as in_priority_sample,
  f.entity_key,
  q.display_name,
  f.fact_id,
  f.fact_category,
  f.fact_key,
  left(f.fact_value, 240) as fact_value,
  f.classification,
  f.verification_status,
  f.is_unknown,
  f.proposed_by,
  'SCIP-05'::text as required_verifier,
  (f.proposed_by = 'SCIP-05') as verifier_is_author,
  f.evidence_id,
  (f.evidence_id is not null) as has_evidence,
  f.source_url,
  f.retrieved_on,
  f.created_at,
  round(extract(epoch from (now() - f.created_at)) / 3600)::int as age_hours
from scip_staging.proposed_facts f
left join scip_staging.research_task_queue q on q.entity_key = f.entity_key
left join scip_staging.verification_priority vp on vp.entity_key = f.entity_key and vp.active
where f.verification_status in ('pending','candidate','challenged');
comment on view scip_staging.v_verification_queue is 'SCIP-05 work list: every fact still awaiting a decision (pending, candidate, challenged), decision-blocking businesses first. Read it in queue_position order. verifier_is_author = true means SCIP-05 proposed the fact and someone else must check it.';

create view scip_staging.v_verification_queue_summary with (security_invoker = true) as
select coalesce(vp.priority_rank, 9) as priority_rank,
       coalesce(vp.decision_blocking, false) as decision_blocking,
       f.entity_key,
       max(q.display_name) as display_name,
       count(*) filter (where f.verification_status in ('pending','candidate','challenged')) as awaiting_decision,
       count(*) filter (where f.verification_status = 'challenged') as challenged,
       count(*) filter (where f.verification_status = 'candidate') as candidate,
       count(*) filter (where f.verification_status = 'pending') as pending,
       count(*) filter (where f.verification_status = 'verified') as verified,
       count(*) filter (where f.verification_status = 'verified' and f.verified_by is null) as verified_before_attribution,
       count(*) filter (where f.verification_status = 'unknown') as recorded_unknowns,
       max(vp.reason) as priority_reason
from scip_staging.proposed_facts f
left join scip_staging.research_task_queue q on q.entity_key = f.entity_key
left join scip_staging.verification_priority vp on vp.entity_key = f.entity_key and vp.active
group by coalesce(vp.priority_rank, 9), coalesce(vp.decision_blocking, false), f.entity_key;
comment on view scip_staging.v_verification_queue_summary is 'One line per business: how many facts await a decision, in priority order. verified_before_attribution counts sign-offs made before verified_by existed.';

revoke all on scip_staging.v_verification_queue, scip_staging.v_verification_queue_summary from public;
grant select on scip_staging.v_verification_queue, scip_staging.v_verification_queue_summary to scip_research_role, scip_verifier_role;
