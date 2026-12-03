# Go-live runbook: Msingi Bora, first route day Monday 4 January 2027

The operational half of the go-live plan (`docs/plans/2026-12-01-001-feat-go-live-msingi-bora-plan.md`, U7–U11; requirements `docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md`). Release steps live in `docs/runbooks/hardening-release-checklists.md`, "Release 2".

| When | What | Who |
|---|---|---|
| Wed 2 Dec | Voluntari Academy cleared (done, see the clear log) | operator, agent |
| Thu 3 – Fri 4 Dec | Onboarding rehearsal at Voluntari Academy | Kuumbai, operator observing |
| Mon 7 – Fri 18 Dec | Two-week test at Voluntari Academy | operator (office), test colleague (driver or parent) |
| Wed 9 – Thu 10 Dec | Msingi Bora cleared, demo admin removed | operator, agent |
| Fri 11 Dec | ODPC registration filed, contract and DPA signed, real data with Kuumbai | Kuumbai |
| Mon 14 – Fri 18 Dec | Kuumbai loads Msingi Bora's real data | Kuumbai |
| Mon 21 Dec | Freeze starts; drivers' phones and parent invites from here | everyone |
| Wed 30 Dec | Readiness check, go or no-go | operator, agent |

Records written along the way:
- the rehearsal log and the clear log (this file);
- `docs/validation/2026-12-18-go-live-test.md` (the daily test log);
- `docs/validation/2026-12-30-go-live-readiness.md`.

None of them may hold an account ID, a personal email, a driver's name or a child's name.

## 1. Clearing a school (`clear-school`)

The guarded migrate action from Release 2 deletes a school's set-up and history, and the accounts nothing else holds. It keeps the school record, its codes and the logins named in `--keep`. It refuses every call after **2026-12-19 23:59:59 UTC**. Run it only on a day with no open run at that school. From `infra/`:

1. **Dry run**, keeping the real staff logins (short ids from a first dry run are accepted):
   `./scripts/clear-school.sh dry-run <school-uuid> --keep <id>[,<id>...]`
   The answer is saved to `infra/.state/` (git-ignored) and lists:
   - the rows per table;
   - each account's fate (`keep`, `keep-other-access`, `delete`), with masked emails;
   - a digest.
2. **The user confirms the list in chat.** Nothing is deleted without that go. Before the apply, nobody signs in as an account on the delete list: a new session changes the counts and the apply refuses (safe, but it needs a fresh dry run).
3. **Snapshot**, after the confirmed dry run. The apply needs one that is manual, `available`, of the stack's own database instance, newer than the dry run and at most 60 minutes old:
   - `aws rds create-db-snapshot --region af-south-1 --db-instance-identifier <instance> --db-snapshot-identifier saferide-pre-clear-<school>-<yyyymmdd> --tags Key=project,Value=saferide Key=delete-after,Value=2027-01-15`
   - `aws rds wait db-snapshot-available --region af-south-1 --db-snapshot-identifier <name>`
   - The instance is the `Database` resource of `saferide-backend`.
4. **Apply**, from the saved dry run:
   `./scripts/clear-school.sh apply <school-uuid> --from .state/<dry-run>.json --snapshot <name>`
   The action recomputes the counts and digest and commits only when they match: it removes what the dry run showed, or nothing. The script never retries an apply. If the invoke fails, the clear **may have committed**: run a dry run before anything else.
5. **Verify:**
   - a second dry run with the same `--keep` lists no rows and only the kept accounts;
   - `./scripts/verify-db.sh golive <school-uuid>` shows the emptied inventory;
   - the other school's `golive` answer is unchanged;
   - `./scripts/verify-db.sh --strict hardening` exits 0;
   - alarms are `OK`.
6. **Record** below: times, snapshot name and its deletion date, and counts. No account ids or emails.

**Mistakes.**
- **A partial mistake** (one real login not kept) is repaired forward, by re-inviting or re-linking.
- **A wrong-school or wholesale clear**, found in the same session, is the only reason to restore the snapshot. A restore replaces the whole database and erases everything written since, test runs included (`infra/RESTORE.md`).

**Snapshots.** Each pre-clear snapshot still holds the deleted personal data. Delete it on **2027-01-15**:
`aws rds delete-db-snapshot --region af-south-1 --db-snapshot-identifier <name>`

### Clear log

| School | Dry run (UTC) | Snapshot (delete on 2027-01-15) | Apply (UTC) | Removed | Checks after |
|---|---|---|---|---|---|
| Voluntari Academy | 2026-12-02 09:00:45, keeping the director; confirmed by the user in chat | `saferide-pre-clear-voluntari-20261202`, manual, encrypted, created 09:12:49, available 09:15:20 | 09:15:35–09:15:45, `committed: true`, digest equal to the dry run's | 465 school rows, including 1 bus, 2 routes, 8 stops, 3 students, 6 runs, 195 positions, 31 notifications, 30 incidents and 58 audit rows. 4 logins (the test driver and three test parents) with 21 account rows. 0 rows elsewhere. | Second dry run: no rows, only the director. `golive`: 0 buses, routes, students and drivers; 1 director. Msingi Bora's `golive` identical to before. Hardening `--strict` exit 0. 18 of 18 alarms `OK`. `MigrateFunction` errors 0. |
| Msingi Bora | U9, 9–10 December | | | | |

## 2. Onboarding rehearsal at Voluntari Academy (U7, Thu 3 – Fri 4 December)

Kuumbai sets the empty test school up the way it will set up Msingi Bora:
- it works from the provider console, stepping in;
- it uses **only** `docs/user-manual/provider-guide.md` and `docs/user-manual/admin-guide.md`.

The operator watches and helps only when Kuumbai is stuck. Every hesitation, error, or step that differs from the guide goes into the log below. Each entry is fixed in the guide or the app before 14 December. A fix to the app ships as the next `release/2.N`, and the step is re-run here.

Before starting:
- Kuumbai has a provider account and its authenticator.
- Everyone closes the app completely and reopens it, so no tab predates Release 2.1.
- A few 401 and 403 answers during step-ins count toward `ApiClientErrorsBurst`. Expect them; don't chase them.

**The test colleague's parent account.** The test colleague signs up as a parent at Voluntari as an internal tester. This assumes R26 (parents wait for the privacy and terms text) covers Msingi Bora's real parents, not the testers.

**Checklist.** The guide sections are in brackets.
1. Step into Voluntari Academy with a reason the school would understand (provider guide, "Stepping into a school").
2. Check School Settings: the gate location and bell times (admin guide, "First-time setup, in order" and "School Settings").
3. Add the test driver, with a six-digit PIN, on the phone of whichever tester drives (admin guide, "Drivers").
4. Add the bus and assign the driver (admin guide, "Buses").
5. Import the students from a spreadsheet:
   - two or three pretend children whose homes are real stops on the testers' roads;
   - the test parent's email on at least one of them;
   - the guide section is admin guide, "Bulk upload".
6. Create the morning and afternoon routes with their stops (admin guide, "Routes", "Fleet Plan" or "Route planner").
7. Share the driver code with the driver (admin guide, "Share the driver code"). The phone is set up with the **code first, then the PIN**.
8. The tester signs up as a parent with the email from step 5 and confirms it. The Parents page shows them **Registered** (admin guide, "Parents"). The tester then turns on push notifications (parent guide, "Turning on push notifications"; on an iPhone, Add to Home Screen first).
9. Dry run: the driver signs in and sees the bus and route on Home, and the parent sees the child on Track.
10. Step out (provider guide).

**Done when:**
- `./scripts/verify-db.sh golive ddca34b6-d72a-4a8b-aa29-6aa86d610dd4` shows the rehearsed set-up: buses, routes, stops, students, linked parents, and a driver with a PIN;
- every log entry below is closed before 14 December.

### Rehearsal log

**Rehearsal 1, Thu 3 Dec, 11:01–11:33 UTC (32 minutes):** sign-in and step-in 11:01, settings 11:02, driver 11:04, bus 11:05, import 11:17, Fleet Plan applied 11:21 (2 routes), driver PIN sign-in 11:24, parent signed up and confirmed by 11:30, step-out 11:33.
- **Done when: met.** The `golive` answer after it: 1 bus, 2 routes, 8 stops, 3 students, 1 parent linked and verified, 1 driver with a PIN who has signed in. Msingi Bora's `golive` is identical to its reading after the clear.
- **Dry run.** The driver also ran the morning route from a desk (11:31–11:33):
  - 4 of 4 stops, 3 of 3 children with an outcome;
  - 4 alerts in the parent's feed;
  - 3 exceptions: repeated coordinates, two unverified stops and one child away. They are the expected result of a run from a desk, not faults.
  - The office marks them reviewed in Run History, so the first test day starts clean.
- **Server.** 835 requests answered 2xx and 0 answered 5xx. The 11 4xx answers are entries 1 and 4, plus 6 × 403 at the step-out (expected). One `WARNING` at 11:19: a database connection retried, as about every other day since 24 November, with no failed request. 18 of 18 alarms `OK` after it.

| # | Step | Guide section | What happened | Fix (guide or app, with the PR or release) | Closed |
|---|---|---|---|---|---|
| 1 | 3 | Admin guide, "Adding a driver and the PIN" | The first **Add Driver** was refused by the server (400, 11:04:20) and the second try went through 16 s later. The cause is still to be confirmed with Kuumbai. The server refuses an email that is already in use, a phone that isn't a Kenyan mobile, and a password under 6 characters. The guide never says the phone must be a Kenyan mobile. | The form blocks a bad email, phone, PIN or short password before sending, so the refusal was almost certainly "That email is already in use", which the guide already covers. The guide now also says the driver's phone is an optional Kenyan mobile (release/2.2, PR #35). | 2026-12-03 |
| 2 | 5 | Admin guide, "Bulk upload" | All three rows were stopped before the check. One said "invalid parent 1 phone" and two said "missing required field (name, grade, parent name)". The message doesn't say *which* field is missing (each row has a name, so the grade or the parent name was blank). Neither the phone message nor the guide says the phone must be a Kenyan mobile. The second try fixed the blank fields and the first row's phone, then located that row, but the other two rows still said "invalid parent 1 phone". A third try with Kenyan mobiles imported all 3. | App: `release/2.2` (PR #35, deployed 2026-12-03 12:18 UTC). The row errors now name the blank fields, quote a refused phone or email with the Kenyan-mobile rule, and say the rows are left out. Guide: a new "What each row needs" paragraph. The step was re-run on the new build with a 3-row file (record: `docs/validation/2026-12-03-go-live-release-2.md`, "Release 2.2"). | 2026-12-03 |
| 3 | 8–9 | Parent guide, "Turning on push notifications" | The parent signed up and confirmed, but didn't turn on push notifications. All 4 dry-run alerts reached the Alerts feed, and the server logged "no devices" for each push. A test run is clean only if the alerts also arrive on the phone. | Runbook: step 8 now includes turning on notifications. The test parent turns them on before Mon 7 Dec (on an iPhone, Add to Home Screen first). | |
| 4 | 6 | (server log only) | After **Apply**, the Fleet Plan page asked for the applied draft's review 4 times and got 404 each time. Nothing showed on screen as far as we know, and 404s don't count toward the client-error alarm. | Not needed before go-live; on the after-go-live list. | 2026-12-03 |

## 3. The two-week test (U8, Mon 7 – Fri 18 December)

The roles:
- the office (the operator) works on a computer;
- the driver and the parent are each on their own phone;
- the roads are real.

The test runs on the build that goes live.

**Each test day:**
1. The driver signs in by PIN. Note whether it worked first time.
2. **Morning run:**
   - the parent tester notes each alert as it arrives on the phone, with its time, and checks the Alerts feed;
   - the office watches the bus on the Fleet Map.
3. **Afternoon run:** the same.
4. **The same evening,** the agent reads:
   - `./scripts/verify-db.sh golive <Voluntari id>`, the run scorecard (stops, outcomes, notifications by type, positions, the largest gap, exceptions);
   - the API's `ERROR` and push lines for the run's window.
5. Each run is scored against the clean-run definition and logged in `docs/validation/2026-12-18-go-live-test.md`, with the reason for any failure.

**A run is clean** when all of these hold:
- the driver started it after a PIN sign-in that worked first time;
- every stop was arrived at, and every child has an outcome;
- every alert the parent should get arrived on the phone **and** in the feed;
- the bus moved on the Fleet Map and on Track for the whole run;
- the driver ended the run;
- no error line belongs to it.

**Go by Friday 18 December:**
- at least 10 clean runs, the last 4 after the final deploy;
- no missed alert;
- sign-in working every day for the driver, the parent and the office;
- every rehearsal log entry closed.

On a no-go, a fix ships and testing continues. The go-live decision moves to the readiness check, with the shortfall stated.

**Fixes.** Each fix ships through the release steps as the next `release/2.N`, and the count of runs after the last fix starts again. Ship small fixes early in the day. After any deploy, the testers and Kuumbai close the app completely and reopen it.

## 4. Clearing Msingi Bora (U9, Wed 9 – Thu 10 December)

Section 1's procedure, after that day's test runs. The rules:
- **The keep list:** Msingi Bora's real staff logins only. The user and Kuumbai name them before the dry run.
- **The demo admin goes** with the non-kept staff, and so do the placeholder drivers.
- **Shared accounts:** an account shared with Voluntari Academy keeps that access (`keep-other-access`).
- **The record:** the before and after counts go in the clear log and the validation record. The pilot's audit rows go with the clear, so the record is the only trace of what was removed.
- **Restoring:** a restore would also erase that day's Voluntari test runs.
- **Deadline:** the action disarms after 19 December. A clear that slips past it needs a code change.

**Verify:**
- `tenancy-preflight` no longer lists the demo admin;
- Msingi Bora's `golive` shows only the school record and the kept staff.

## 5. Onboarding Msingi Bora (U10, from Mon 14 December)

**Before any real data goes in,** the operator records two dates below:
- the date the ODPC registration was filed;
- the date the data-processing agreement was signed.

No document contents go in this file. If either is missing on 11 December, no real data is loaded and onboarding moves; the test continues.

**The steps:**
1. Kuumbai repeats the rehearsed set-up (section 2) with the real data, 14–18 December.
2. Kuumbai regenerates the driver code before any real driver receives it.
3. Kuumbai takes each driver through `docs/user-manual/driver-gps-briefing.md`, then gives the code and then the PIN, by name. Phones are set up from 21 December.
4. The office invites parents only once the privacy notice, terms and consent tick are live.
5. The agent reads `golive` daily: the drivers who have signed in, and the parents linked.

### Onboarding log

| Date | Item | Note |
|---|---|---|
| | ODPC registration filed | |
| | Contract and data-processing agreement signed | |

## 6. Readiness check (U11, Wednesday 30 December)

Written to `docs/validation/2026-12-30-go-live-readiness.md`:

- **Drivers:** every real driver has signed in by PIN at Msingi Bora since onboarding, or has been contacted. No driver is without a PIN (`golive` `driver-readiness`).
- **Parents:** verified and linked; the rest are reviewed with the office (`golive` `school-inventory`).
- **Health:**
  - alarms are `OK`;
  - the last nightly retention run is `ok` (`hardening` `last-retention-run`);
  - `./scripts/verify-db.sh --strict hardening` exits 0;
  - the API's database connection warnings (`error connecting in 'pool-1'`, about one every other day since 24 November) still match no failed request.
- **Infrastructure:**
  - certificates run to June 2027 (renewed 2026-12-01);
  - database storage has headroom;
  - no pending maintenance falls on a route day.
- **Mail:** on.
- **Paperwork:** both onboarding-log dates are filled in.
- **Records:** Release 2 and its records are complete. `clear-school` refuses calls (its 19 December cut-off has passed).

**The outcome:**
- **Go:** Kuumbai confirms the first route day with the office.
- **No-go:** a paper first week, and the app from Monday 11 January.

## 7. Freeze (Mon 21 December – Mon 4 January)

Only incident fixes cross the freeze:
- branched from the newest deployed `release/2.N` tag;
- certified and tagged with the next number;
- deployed through the same release steps.

No clean-run count follows them, so each is smoke-tested on Voluntari Academy before its record closes. At the freeze, update the README's freeze note.
