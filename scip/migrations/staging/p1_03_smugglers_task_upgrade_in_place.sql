-- SCIP staging · Phase 1 · step 03 · unblock the Smugglers Return investigation
-- Applied to worthing (scip_staging only) on 2026-12-26 as migration
--   scip_staging_p1_03_smugglers_task_upgrade_in_place
--
-- Finding: task #16 (premise:smugglers) was a finished level-1 discovery record.
-- UNIQUE(entity_key) on research_task_queue blocked a second task for the same venue.
-- Decision: keep the unique key (the app views and desk feed join one row per entity,
-- so a second row would double every Smugglers line) and upgrade the existing task in
-- place. The previous state of the row is kept in scip_staging.change_history by the
-- audit trigger, and every earlier fact, evidence row and assignment stays attached.

set local lock_timeout = '5s';
select set_config('scip.agent_code', 'ENG', true);
select set_config('scip.run_id', 'eng-p1-03-smugglers-upgrade-20261226', true);

do $guard$
begin
  if not exists (
    select 1 from scip_staging.research_task_queue
    where task_id = 16 and entity_key = 'premise:smugglers'
      and research_level = 'level_1_discovery' and status = 'verified_staged') then
    raise exception 'Task 16 is not in the expected state (premise:smugglers, level_1_discovery, verified_staged). Nothing changed.';
  end if;
end $guard$;

update scip_staging.research_task_queue
set research_level = 'level_3_investigation',
    status = 'queued',
    assigned_agent = 'SCIP-01',
    started_at = null,
    completed_at = null,
    updated_at = now(),
    notes = coalesce(notes, '') ||
      ' | [ENG 2026-12-26: upgraded in place from level_1_discovery / verified_staged to level_3_investigation / queued. Reason: UNIQUE(entity_key) blocked a second task for this venue (audit fact #710). The discovery result (fact #619, evidence #85) stands. Level 3 scope: (1) who can approve an event and the Craft Union approval route, (2) space and capacity in the quiet slot, (3) staffing on the night, (4) baseline sales for comparison. Record findings as proposed_facts on entity_key premise:smugglers. Agents make no contact: the landlord conversation is Joe''s.]'
where task_id = 16;

comment on constraint research_task_queue_entity_key_key on scip_staging.research_task_queue is
  'One queue row per entity, on purpose: the app views and desk feed join one row per entity_key. To deepen research on an entity, raise research_level on its existing row (history is kept in change_history) and add research_assignments; do not insert a second row.';
