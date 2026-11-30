-- 018: the driver's last PIN sign-in, kept on the account (the Release 1b
-- finding on driver-last-sign-in-per-school, in
-- docs/validation/2026-12-04-hardening-release-1b.md).
--
-- The hardening check read max(auth_sessions.created_at), and Release 1b's
-- nightly retention job deletes a session 7 days after it expires (sessions
-- last 16 hours), so a driver whose last sign-in was more than about a week
-- ago read null: the same as a driver who never signed in. From the code
-- that ships with this file, a PIN sign-in stamps
-- app_users.last_pin_sign_in_at in the session's own transaction, and the
-- check reads the stamp. The retention job never touches it; it goes with
-- the account. One overwritten time per account, written only by a PIN
-- sign-in (a password sign-in proves no PIN), never logged or served by the
-- API: the read-only verify Lambda shows it next to ids only.
--
-- One nullable column with no default: a catalogue-only change, no table
-- rewrite, but app_users is read by every request (the session lookup), so
-- the ACCESS EXCLUSIVE lock is bounded by lock_timeout: a busy table fails
-- the migrate step loudly instead of queueing every request behind it (the
-- lock is then held through the small backfill, under statement_timeout).
--
-- The backfill fills an empty stamp from the newest surviving session that
-- has the shape of a PIN sign-in: auth_sessions stores no PIN marker, but
-- since Release 1b a PIN sign-in writes the bound school as the session's
-- last_school_id, and the only other writer of that column is the staff
-- guard (permissions.py). So it copies sessions whose last_school_id is a
-- school where the account holds a driver membership (removed ones
-- included: the stamp is per account and the check filters to active
-- memberships itself), and skips any account that also holds a staff
-- membership, whose sessions cannot be told apart: that account stays
-- null, which the check reads as "reach this driver", the safe direction.
-- A driver's password session never counts. The backfill can only copy
-- what the retention job has not deleted yet: a sign-in more than about
-- 8 days before 018 applies stays null.
--
-- Runtime-role privileges: the table-level grants (013, and the migrate
-- Lambda's role sync) cover a new column; nothing to grant.
--
-- Deploy window: deploy-backend.sh swaps the API code before it migrates
-- (its NOTE), and the new code's PIN sign-in writes this column, so a PIN
-- sign-in in the seconds before 018 applies fails (500) and is retried.
-- A FAILED 018 leaves the new code live and every PIN sign-in failing
-- until 018 applies: re-run the deploy at once (with no stack changes it
-- goes straight to the migrate step), and if 018 still cannot take its
-- lock, redeploy the previous release tag, which never touches the column.
-- Deploy with no runs open, as every deploy is.
--
-- The migrate runner executes this file as ONE implicit transaction
-- (pgconn.exec_), so SET LOCAL is correct here. Rollback-neutral: older
-- code neither reads nor writes the column (a rollback to it stamps
-- nothing, and 018 does not run again on the way forward). Double-apply is
-- a no-op: the column is added only if missing, and the backfill only
-- fills an empty stamp, so a stamp the code wrote is never rewritten.

set local lock_timeout = '5s';
set local statement_timeout = '90s';

alter table app_users add column if not exists last_pin_sign_in_at timestamptz;

update app_users u
set last_pin_sign_in_at = s.newest
from (
  select a.user_id, max(a.created_at) as newest
  from auth_sessions a
  where a.last_school_id is not null
    and exists (
      select 1 from school_memberships m
      where m.user_id = a.user_id and m.school_id = a.last_school_id
        and m.role = 'driver'
    )
    and not exists (
      select 1 from school_memberships o
      where o.user_id = a.user_id and o.role <> 'driver'
    )
  group by a.user_id
) s
where u.id = s.user_id
  and u.last_pin_sign_in_at is null;
