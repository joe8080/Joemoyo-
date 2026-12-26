# SCIP agent database protocol (staging)

Paste this block into the instructions of every SCIP agent that writes to
`scip_staging` (SCIP-01 to SCIP-05, the Slack poller, the daily report).
The scripts for those agents are not in this repository, so the database now
enforces the rules below itself. Following the block keeps agents from hitting
those rules by accident.

All of this applies to the Worthing project, schema `scip_staging` only.
Nothing here writes to `public`.

---

## 1. Say who you are (once per transaction)

```sql
set local role scip_research_role;            -- SCIP-05 uses scip_verifier_role
set local scip.agent_code = 'SCIP-03';
set local scip.run_id     = 'scip03-20261227-0100';
```

The audit trail (`change_history`) records the role, agent and run on every
change. Without these lines the change is still recorded, but only by role.

## 2. Log every run

```sql
select scip_staging.run_start('scip01-slack-20261227-0930', 'slack_poll', 'SCIP-01', 'schedule');
-- ... the work ...
select scip_staging.run_complete('scip01-slack-20261227-0930', 'completed', 3);  -- 3 = handoffs processed
```

- `automation` is one of: `slack_poll`, `daily_report`, `report`, `research`,
  `verification`, `coordination`, `maintenance`, `other`.
- A poll that finds nothing still calls `run_start` and `run_complete(..., 'completed', 0)`.
  A silent poller and an idle poller must look different.
- If the run fails: `select scip_staging.run_complete(run_id, 'failed', null, 'what went wrong');`
- Agents that only insert into `agent_activity` with a `run_id` are still logged
  (the database derives the run), but explicit start and complete is the proof
  that a run finished.
- Read the log: `select * from scip_staging.v_automation_run_log where automation = 'slack_poll';`

## 3. Make every write through `try_write`

```sql
select scip_staging.try_write(
  $q$ insert into scip_staging.proposed_facts (entity_key, fact_category, fact_key, fact_value,
        classification, retrieved_on, proposed_by, verification_status, is_unknown)
      values ('premise:smugglers', 'space', 'quiet_slot_capacity', '...', 'UNVERIFIED',
              current_date, 'SCIP-03', 'pending', false) $q$,
  'scip03-20261227-0100',            -- run_id
  'SCIP-03',                         -- agent
  'scip_staging.proposed_facts');    -- table, for the report
```

- Returns `{"ok": true, "rows": 1}` on success.
- On an error, or when a statement changes 0 rows, it returns `{"ok": false, ...}`,
  records the failure in `failed_writes`, and the failure appears in the next
  daily report until someone resolves it. It does not raise, so the run carries on.
- Send each `try_write` as its own statement. A failed write that is rolled back
  together with its own failure record cannot be reported.
- If you cannot use `try_write`, report the failure yourself straight after it:
  `select scip_staging.log_failed_write(run_id, agent, table, statement, sqlstate, message);`
- Close a failure once fixed: `select scip_staging.resolve_failed_write(failure_id, 'what was done');`

## 4. Verification: only SCIP-05, never your own facts

- Research agents write facts as `pending`, `candidate` or `unknown`. They cannot
  set `verified`: the database refuses it.
- SCIP-05 signs a fact off like this, and only while running as the verifier role:

```sql
set local role scip_verifier_role;
update scip_staging.proposed_facts
   set verification_status = 'verified', verified_by = 'SCIP-05'
 where fact_id = 711;
```

- SCIP-05 cannot sign off a fact it proposed itself.
- A verified fact is locked. To change it, move it to `challenged` or `pending`
  in the same statement, then it is re-checked.
- Never delete a challenged or contrary fact. Leave it on record.
- SCIP-05 work list, in order: `select * from scip_staging.v_verification_queue order by queue_position;`
  One line per business: `scip_staging.v_verification_queue_summary`.

## 5. Company identity: four separate links, disputes stay open

- Each `entity_matching` row carries a `link_role`: `branch_premises`,
  `local_operator`, `registered_entity` or `parent_group`. One row, one role.
- Where two companies are named for the same role, add the second as its own row.
  Do not overwrite the first. The business then shows as `disputed`
  (`scip_staging.v_entity_links`, `scip_staging.v_entity_role_status`).
- Open disputes today: MOTEST (03567586 vs 10551892) and Adams (05827389 vs 08286736).
- Only SCIP-05 may mark a match verified, and not one it proposed.

## 6. One task per business

`research_task_queue` holds one row per `entity_key`, on purpose. To deepen
research, raise `research_level` on the existing row and add facts under the
same `entity_key`. Do not insert a second task row.

## 7. The daily report

Insert the report into `executive_reports` as before. For `daily_0700` and
`weekly_review` the database appends an "Escalations" section and a
`kpis.escalations_auto` list by itself: open failed writes, failed runs, runs
that never finished, scheduled agents that went silent, and a silent Slack poller.
Preview it any time: `select * from scip_staging.v_daily_report_escalations;`

## 8. Standing limits

- Staging only. No writes to `public`.
- No outreach, bookings, webhooks to live users, new bots or paid API calls.
- Map and totals: use `scip_staging.v_premises_geo` and
  `scip_staging.v_premises_district_totals`. Never add Worthing and Adur together.
