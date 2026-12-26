-- SCIP staging · Phase 1 · step 02 · company matching and entity separation
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_02_company_register_and_entity_links
--
-- Finding: 0 of 18 premise-company links matched public.companies. Cause is coverage:
-- public.companies is a 668-row postcode extract (41 of its numbers also lost leading
-- zeros) and public.scip_companies is empty, so group companies registered outside
-- Worthing cannot be found there by any matching rule.
-- Fix: a staging company register keyed by normalised Companies House number, a
-- link_role so the four kinds of link are recorded separately, explicit disputed /
-- unresolved statuses, and views whose status is computed by rule (never by picking).
-- CAVEAT: Companies House could not be reached from the engineering session, so every
-- register row says registry_check = 'staged_not_reconfirmed'.

set local lock_timeout = '5s';

create or replace function scip_staging.norm_company_no(p text)
returns text language sql immutable parallel safe set search_path = ''
as $$
  select case
    when x is null or x = '' then null
    when x ~ '^[0-9]{1,8}$' then lpad(x, 8, '0')
    when x ~ '^[A-Z]{2}[0-9]{1,6}$' then substr(x, 1, 2) || lpad(substr(x, 3), 6, '0')
    else x end
  from (select upper(regexp_replace(coalesce(p,''), '[^A-Za-z0-9]', '', 'g')) as x) s
$$;
comment on function scip_staging.norm_company_no(text) is 'Companies House number as 8 characters: restores leading zeros lost in imports (296492 -> 00296492; SC1234 -> SC001234).';

create or replace function scip_staging.norm_legal_name(p text)
returns text language sql immutable parallel safe set search_path = ''
as $$
  select nullif(btrim(regexp_replace(
           regexp_replace(
             regexp_replace(
               regexp_replace(upper(coalesce(p,'')), '&', ' AND ', 'g'),
               '[^A-Z0-9 ]', ' ', 'g'),
             '\mLIMITED\M', 'LTD', 'g'),
           '\s+', ' ', 'g')), '')
$$;
comment on function scip_staging.norm_legal_name(text) is 'Comparison form of a legal name: upper case, & -> AND, punctuation removed, LIMITED -> LTD, single spaces. For comparing names only; never display it.';

create table scip_staging.company_register (
  company_no text primary key check (company_no ~ '^[A-Z0-9]{8}$'),
  legal_name text not null,
  legal_name_norm text generated always as (scip_staging.norm_legal_name(legal_name)) stored,
  registry_status text,
  registered_office_postcode text,
  register_source text not null check (register_source in ('staged_by_agent','companies_house')),
  registry_check text not null default 'staged_not_reconfirmed'
    check (registry_check in ('confirmed_on_companies_house','staged_not_reconfirmed','not_found_on_companies_house')),
  evidence_id bigint references scip_staging.evidence(evidence_id),
  register_url text generated always as ('https://find-and-update.company-information.service.gov.uk/company/' || company_no) stored,
  checked_on date,
  recorded_by text not null,
  notes text,
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);
comment on table scip_staging.company_register is 'Staging register of the legal entities SCIP links to, keyed by Companies House number. public.companies is a 668-row postcode extract and public.scip_companies is empty, so neither can hold group companies registered outside Worthing. registry_check says whether the entry has been reconfirmed on Companies House itself.';

insert into scip_staging.company_register (company_no, legal_name, registry_status, register_source, registry_check, evidence_id, checked_on, recorded_by, notes)
select distinct on (company_no) company_no, legal_name, registry_status, 'staged_by_agent', 'staged_not_reconfirmed', evidence_id, checked_on,
       'ENG (Claude Code session, 2026-12-26)',
       'Seeded from ' || src || '. Not reconfirmed on Companies House: that site was unreachable from the engineering session on 2026-12-26.'
from (
  select scip_staging.norm_company_no(m.candidate_company_no) as company_no, m.candidate_legal_name as legal_name, null::text as registry_status,
         m.evidence_id, m.updated_at::date as checked_on, 'scip_staging.entity_matching #' || m.match_id as src, 1 as pref
  from scip_staging.entity_matching m where m.candidate_company_no is not null and m.candidate_legal_name is not null
  union all
  select scip_staging.norm_company_no(pc.company_no), pc.legal_name, pc.registry_status, null::bigint, pc.check_date, 'public.scip_premise_companies (' || pc.slug || ')', 2
  from public.scip_premise_companies pc
) s
where company_no ~ '^[A-Z0-9]{8}$'
order by company_no, pref
on conflict (company_no) do nothing;

alter table scip_staging.company_register enable row level security;
revoke all on scip_staging.company_register from public;
grant select, insert, update on scip_staging.company_register to scip_research_role, scip_verifier_role;
create policy scip_research_select on scip_staging.company_register for select to scip_research_role using (true);
create policy scip_research_insert on scip_staging.company_register for insert to scip_research_role with check (true);
create policy scip_research_update on scip_staging.company_register for update to scip_research_role using (true) with check (true);
create policy scip_verifier_select on scip_staging.company_register for select to scip_verifier_role using (true);
create policy scip_verifier_insert on scip_staging.company_register for insert to scip_verifier_role with check (true);
create policy scip_verifier_update on scip_staging.company_register for update to scip_verifier_role using (true) with check (true);
create trigger trg_audit_company_register after insert or update on scip_staging.company_register
  for each row execute function scip_staging.log_change_history();

-- Entity separation: each match row says which of the four distinct things it links to.
alter table scip_staging.entity_matching
  add column if not exists link_role text not null default 'registered_entity'
  check (link_role in ('branch_premises','local_operator','registered_entity','parent_group'));
comment on column scip_staging.entity_matching.link_role is 'What the candidate company is to this business: branch_premises (the site itself), local_operator (who runs the site day to day), registered_entity (the legal company responsible), parent_group (group or brand owner). Record each separately; never reuse one row for two roles.';

alter table scip_staging.entity_matching drop constraint entity_matching_match_status_check;
alter table scip_staging.entity_matching add constraint entity_matching_match_status_check
  check (match_status = any (array['verified_exact','verified_group_operator','candidate_approximate','multi_company_conflict','unlinked_non_corporate','unlinked_needs_check','rejected','disputed','unresolved']));
comment on column scip_staging.entity_matching.match_status is 'disputed = two or more sources name different companies and the question is open; unresolved = no credible candidate yet. Neither may be closed by picking a favourite: only an independent SCIP-05 check with evidence resolves them.';

create view scip_staging.v_entity_links with (security_invoker = true) as
with src as (
  select pc.slug as premise_slug, q.entity_key,
         scip_staging.norm_company_no(pc.company_no) as company_no,
         pc.legal_name as stated_legal_name,
         case when pc.link_basis ilike 'Group context only%' then 'parent_group' else 'registered_entity' end as link_role,
         'public.scip_premise_companies'::text as source_table,
         null::text as match_status, pc.link_basis as basis,
         null::text as checked_by, null::text as verified_by, pc.check_date as checked_on
  from public.scip_premise_companies pc
  left join scip_staging.research_task_queue q
    on q.source_ref = pc.slug and q.entity_type in ('prospect','trading_premise')
  union all
  select q.source_ref, m.entity_key,
         scip_staging.norm_company_no(m.candidate_company_no), m.candidate_legal_name, m.link_role,
         'scip_staging.entity_matching', m.match_status, m.match_basis, m.checked_by, m.verified_by, m.updated_at::date
  from scip_staging.entity_matching m
  left join scip_staging.research_task_queue q on q.entity_key = m.entity_key
),
merged as (
  select coalesce(premise_slug, entity_key) as subject_key,
         max(premise_slug) as premise_slug,
         max(entity_key) as entity_key,
         link_role, company_no,
         (array_agg(stated_legal_name order by (source_table = 'scip_staging.entity_matching') desc))[1] as stated_legal_name,
         array_agg(distinct source_table) as sources,
         coalesce(bool_or(match_status in ('verified_exact','verified_group_operator') and verified_by = 'SCIP-05' and verified_by is distinct from checked_by), false) as independently_verified,
         coalesce(bool_or(match_status in ('verified_exact','verified_group_operator') and verified_by is not null and (verified_by = checked_by or verified_by <> 'SCIP-05')), false) as verified_by_own_author,
         coalesce(bool_or(match_status = 'rejected'), false) as rejected,
         coalesce(bool_or(match_status in ('disputed','multi_company_conflict')), false) as flagged_disputed,
         coalesce(bool_or(match_status = 'verified_group_operator'), false) as group_operated,
         string_agg(distinct match_status, ', ') as match_statuses,
         string_agg(distinct basis, ' | ') as basis,
         max(checked_on) as last_checked_on
  from src
  group by coalesce(premise_slug, entity_key), link_role, company_no
),
counted as (
  select m.*,
         count(*) filter (where not m.rejected and m.company_no is not null)
           over (partition by m.subject_key, m.link_role) as live_candidates
  from merged m
)
select c.subject_key, c.premise_slug, c.entity_key, tp.trading_name,
       c.link_role, c.company_no, c.stated_legal_name,
       case when c.rejected then 'rejected'
            when c.company_no is null then 'unresolved'
            when c.flagged_disputed or c.live_candidates > 1 then 'disputed'
            when c.independently_verified then 'confirmed'
            else 'candidate' end as link_status,
       case when c.rejected then 'Rejected candidate, kept on record.'
            when c.company_no is null then 'No company number recorded.'
            when c.flagged_disputed or c.live_candidates > 1 then c.live_candidates || ' different companies are named for this role. Left open until SCIP-05 resolves it with evidence.'
            when c.independently_verified then 'Verified by SCIP-05, who did not author the match.'
            when c.verified_by_own_author then 'Marked verified by the same author who proposed it. Not independent, so treated as a candidate.'
            else 'Proposed, not yet independently verified.' end as status_reason,
       c.live_candidates, c.group_operated, c.independently_verified, c.verified_by_own_author,
       c.match_statuses, c.basis, c.sources, c.last_checked_on,
       (reg.company_no is not null) as on_staging_company_register,
       reg.registry_check,
       reg.legal_name as register_legal_name,
       (reg.legal_name_norm = scip_staging.norm_legal_name(c.stated_legal_name)) as legal_name_agrees,
       (pub.company_no is not null) as in_public_companies_extract,
       reg.register_url
from counted c
left join public.trading_premises tp on tp.slug = c.premise_slug
left join scip_staging.company_register reg on reg.company_no = c.company_no
left join lateral (
  select scip_staging.norm_company_no(pc.company_number) as company_no
  from public.companies pc
  where scip_staging.norm_company_no(pc.company_number) = c.company_no
  limit 1) pub on true;
comment on view scip_staging.v_entity_links is 'One row per business, role and candidate company, combining public.scip_premise_companies and scip_staging.entity_matching without altering either. link_status is computed: confirmed only when SCIP-05 verified a match it did not author; disputed whenever two live candidates exist for one role; rejected rows stay visible.';

create view scip_staging.v_entity_role_status with (security_invoker = true) as
select l.subject_key,
       max(l.premise_slug) as premise_slug,
       max(l.entity_key) as entity_key,
       max(l.trading_name) as trading_name,
       case when max(l.trading_name) is not null then 'confirmed' else 'unresolved' end as branch_premises_status,
       case when bool_or(l.link_role = 'local_operator' and l.link_status = 'disputed') then 'disputed'
            when bool_or(l.link_role = 'local_operator' and l.link_status = 'confirmed') then 'confirmed'
            when bool_or(l.link_role = 'local_operator' and l.link_status = 'candidate') then 'candidate'
            else 'unresolved' end as local_operator_status,
       case when bool_or(l.link_role = 'registered_entity' and l.link_status = 'disputed') then 'disputed'
            when bool_or(l.link_role = 'registered_entity' and l.link_status = 'confirmed') then 'confirmed'
            when bool_or(l.link_role = 'registered_entity' and l.link_status = 'candidate') then 'candidate'
            else 'unresolved' end as registered_entity_status,
       case when bool_or(l.link_role = 'parent_group' and l.link_status = 'disputed') then 'disputed'
            when bool_or(l.link_role = 'parent_group' and l.link_status = 'confirmed') then 'confirmed'
            when bool_or(l.link_role = 'parent_group' and l.link_status = 'candidate') then 'candidate'
            else 'unresolved' end as parent_group_status,
       bool_or(l.link_status = 'disputed') as has_open_dispute,
       string_agg(distinct l.company_no, ', ') filter (where l.link_status = 'disputed') as disputed_company_nos
from scip_staging.v_entity_links l
group by l.subject_key;
comment on view scip_staging.v_entity_role_status is 'Per business: the status of each of the four distinct links (site, local operator, registered entity, parent group). unresolved means nothing credible is recorded; it is not a failure and must not be filled by guessing.';

revoke all on scip_staging.v_entity_links, scip_staging.v_entity_role_status from public;
grant select on scip_staging.v_entity_links, scip_staging.v_entity_role_status to scip_research_role, scip_verifier_role;
