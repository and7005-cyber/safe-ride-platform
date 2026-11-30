---
title: A verify check read sessions that the retention job purges
date: 2026-11-30
category: logic-errors
module: hardening verify checks and the nightly retention job
problem_type: logic_error
component: database
symptoms:
  - "After the first nightly retention run every driver read null in driver-last-sign-in-per-school"
  - The release checklist read that null as "never signed in"
root_cause: logic_error
resolution_type: migration
severity: medium
tags: [verify-db, retention, auth-sessions, driver-pin, migration-018, observability]
---

# A verify check read sessions that the retention job purges

## Problem

The read-only hardening check `driver-last-sign-in-per-school` answered "when did
this driver last sign in?" from `max(auth_sessions.created_at)`. Release 1b added a
nightly retention job that deletes sessions 7 days after they expire. From the
first run onward, any driver whose last sign-in was more than about 8 days old
read `null`, the same value as a driver who had never signed in. The January
readiness check depended on that answer.

## Symptoms

- On the 1b deploy day, after the rehearsal's retention run, every driver at
  the pilot school read `null`.
- The checklist told the operator a `null` meant "never signed in, reach them
  by name", which would have sent the offices chasing drivers who were fine.

## What Didn't Work

- Rewording the checklist alone ("null means no session in the last week")
  keeps the check honest but cannot answer the question it exists for:
  "has this driver proved their new PIN since the re-issue?", asked weeks
  later, after a school holiday.
- Keeping each user's newest session out of the purge would weaken a
  data-minimisation control (a token-hash row kept indefinitely), and
  `stale-sessions` would never reach 0.

## Solution

Migration 018 (`backend/db/migrations/018_driver_last_pin_sign_in.sql`) adds
`app_users.last_pin_sign_in_at`, which is nullable with no default. A PIN sign-in
stamps it with `now()` in the session's own transaction:
`AuthDao.create_session(..., pin_sign_in=True)`, set by `AuthService._issue_session`
for PIN sign-ins only. The check now reads the stamp:

```sql
select m.school_id, m.user_id, u.last_pin_sign_in_at
from school_memberships m join app_users u on u.id = m.user_id
where m.role = 'driver' and m.state = 'active' and m.removed_at is null
order by m.school_id, u.last_pin_sign_in_at nulls first, m.user_id
```

The backfill fills only empty stamps, and only from sessions shaped like a PIN
sign-in: `last_school_id` is set at one of the account's driver schools, and
staff accounts are skipped, because the staff guard also writes that column. A
password sign-in never counts.

## Why This Works

The question has a horizon of weeks, while the table answering it kept rows for
about 8 days. The retention job never touches the stamp: it lives on the account
and goes with the account. The stamp equals the session's `created_at`, because
both are written in one transaction.

## Prevention

- When adding a retention delete, grep for every reader of the table: verify
  check sets in `backend/app/verify_handler.py`, runbook steps and dashboards.
  A reader whose question spans longer than the retention window needs its own
  durable field.
- A regression test should run the retention job's own statement over the
  fixture and then read the check (`test_the_last_pin_sign_in_survives_the_nightly_session_purge`
  in `backend/tests/integration/test_driver_pin_scoping.py`).
- A `null` in a check should mean one thing. If it can mean "never" or "purged",
  the check is lying to the operator.

## Related Issues

- Finding recorded in `docs/validation/2026-12-04-hardening-release-1b.md`
  ("Findings and follow-ups").
- Deploy steps: "Shipping the driver-last-sign-in fix" in
  `docs/runbooks/hardening-release-checklists.md`.
