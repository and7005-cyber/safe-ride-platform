---
title: "feat: Go-live for Msingi Bora on 4 January 2027"
type: feat
date: 2026-12-01
origin: docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md
---

# feat: Go-live for Msingi Bora on 4 January 2027

## Executive Summary

Msingi Bora, the pilot school, goes live as the first paying customer on Monday 4 January 2027. Production still holds pilot placeholders. Release 2 has not started, and nobody has run a sustained test of a full school day. The plan has three parts:
- **Release 2 (code), by Thursday 3 December:**
  - a safe spreadsheet import;
  - the package upgrades that have fixes;
  - two operator tools: a guarded "clear a school" action, and a read-only scorecard for test runs and readiness.
- **Testing:** two weeks at Voluntari Academy (7–18 December), after Kuumbai rehearses the onboarding there.
- **The school:** the fake records are cleared, Kuumbai loads Msingi Bora's real data, and a readiness check on 30 December decides go. A no-go means a paper first week and the app from Monday 11 January.

**Main trade-off:** removing Firebase, enforcing the content-security policy, the GitHub checks and react-router 7 all move to after go-live. In exchange, the test runs on the exact build that goes live.

**Effort and risk:**
- **Code:** about two days of focused work, but a tight Thursday deadline.
- **The production deletes:** a dry run, a snapshot, pinned counts and your go in chat.
- **Paperwork and data:** they depend on Kuumbai, whose deadline is Friday 11 December.

**Cost:** no new paid resources. Real use adds per-request cost inside the USD 100 SafeRide budget. Two manual database snapshots add a small storage charge that has not been priced.

**Decisions needed:**
- Your go for each deploy and each delete.
- Your mark on which Msingi Bora staff logins are real.
- One consequence of the counting rule: a privacy-and-terms release that misses Release 2 must ship by Wednesday 16 December, so Kuumbai's text is due by Friday 11 December.

---

## Charts and Diagrams

```mermaid
gantt
  title Go-live plan, 1 Dec 2026 to 4 Jan 2027
  dateFormat YYYY-MM-DD
  axisFormat %d %b
  excludes weekends, 2026-12-25, 2027-01-01
  section Release 2 (code)
  U1-U4 build, certify, review     :c1, 2026-12-01, 2d
  U5 tag and deploy                :milestone, c2, 2026-12-03, 0d
  U6 legal release if text is late :c3, 2026-12-14, 3d
  section Voluntari Academy
  U7 clear + Kuumbai rehearsal     :v1, 2026-12-03, 2d
  U8 test runs (10 clean needed)   :v2, 2026-12-07, 10d
  Test go or no-go                 :milestone, v3, 2026-12-18, 0d
  section Msingi Bora
  Paperwork + real data (Kuumbai)  :m1, 2026-12-01, 9d
  U9 clear school + demo admin     :m2, 2026-12-09, 2d
  U10 Kuumbai loads real data      :m3, 2026-12-14, 5d
  U10 drivers + parents set up     :m4, 2026-12-21, 6d
  U11 readiness check              :milestone, m5, 2026-12-30, 0d
  First route day                  :milestone, m6, 2027-01-04, 0d
  section Freeze
  Incident fixes only              :f1, 2026-12-21, 2027-01-04
```

The code track ends on Thursday 3 December. After that, everything except a late legal release is operations. The tracks meet at the readiness check.

```mermaid
flowchart TB
  A[Dry run: clear-school with apply off] --> B[Counts per table and accounts with masked emails]
  B --> C{User confirms the list in chat}
  C -- no --> X[Stop, nothing deleted]
  C -- yes --> D[Manual snapshot taken and available]
  D --> E[Apply with the dry run's counts pinned]
  E --> F{Counts recomputed inside the transaction match?}
  F -- no --> G[Roll back, report the difference]
  F -- yes --> H[Commit and write an ops record]
  H --> I[Second dry run shows zeros, record written]
```

This is the guarded delete used for Voluntari Academy (U7) and Msingi Bora (U9). The apply step can only remove what the user saw and confirmed.

```mermaid
flowchart LR
  U1[U1 Safe import] --> U5
  U2[U2 Package upgrades] --> U5
  U3[U3 Clear-school action] --> U5
  U4[U4 Golive check set] --> U5
  U6[U6 Legal, if text] -.-> U5
  U6 -.-> U10
  U5[U5 Release 2 live] --> U7[U7 Clear Voluntari, rehearsal]
  U7 --> U8[U8 Two-week test]
  U7 --> U9[U9 Clear Msingi Bora]
  U9 --> U10[U10 Onboard Msingi Bora]
  U8 --> U11[U11 Readiness, go-live]
  U10 --> U11
```

The units' dependencies. U6 joins Release 2 only if the text arrives by Wednesday 2 December. Otherwise it ships alone, before the last four counted runs. Either way, no parent is invited (U10) before U6 is live.

---

## Detailed Discussion

### Summary

The plan ships one small release that gives the operator what the go-live needs: a safe import for Kuumbai's real files, and the fixable package upgrades. It adds two tools: a delete that can only remove what the user confirmed, and a read-only scorecard for each school. Everything after Thursday 3 December runs as dated operations, each with a validation record.

### Problem Frame

The requirements doc frames the situation (see origin: `docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md`). Research added four constraints:
- **No safe way to delete or measure yet:**
  - The database is private. One-off writes are named actions on the migrate Lambda (`backend/app/migrate_handler.py`, for example `purge-verify-tokens`). None of them has a dry run or a count guard today.
  - The verify Lambda is read-only. It has no per-school inventory and no run scorecard.
- **Deleting a school's rows is uneven:**
  - Children of runs, students, routes and buses cascade (migrations 015 and 016).
  - Incidents, notifications, fleet plans, audit, support sessions, memberships and driver action keys need explicit `where school_id =` deletes.
  - Deleting an account sets `actor_id` to null on surviving audit rows (`backend/app/dao/retention_dao.py` `USER_REFERENCES`).
- **The import has no limits:**
  - Neither dialog caps file size or rows. `.xls` is accepted.
  - `bulk_validate` geocodes every row synchronously behind the API's 30-second timeout (`backend/app/api/students_live.py`).
  - `xlsx` 0.18.5 has two high advisories that npm cannot fix. The fixed releases (0.19.3 and later) are published only on SheetJS's own site.
- **react-router 6.30.6 is the last 6.x release.** Two advisories need 7.18:
  - GHSA-337j-9hxr-rhxg affects server-rendered hydration only, which this single-page app doesn't use.
  - GHSA-wrjc-x8rr-h8h6 matters only when a user-supplied value reaches `<Link>` or `navigate`.

### Requirements

The origin's R1–R28 carry over, with one amendment: R2 now accepts react-router's two version-7-only advisories alongside the Firebase chain, and the origin is updated to match. Each unit cites the requirements it advances. Planning adds these:

**Operator tools**

- R29. Every production delete runs through one action. A dry run reports what would be deleted: rows per table, and accounts with masked emails and their fate. An apply removes exactly that, or nothing.
- R30. A read-only check set for each school scores test runs and reports readiness counts. It reads only tables that keep their rows for longer than the two-week test.

**Timing consequence**

- R31. A privacy-and-terms release that misses Release 2 ships by Wednesday 16 December, so that at least 4 clean runs follow it (origin R4 and R13). Kuumbai's text is due by Friday 11 December.

### Key Technical Decisions

- **Keep SheetJS at the vendor's 0.20.3 release instead of switching to `read-excel-file` and `papaparse`:**
  - 0.20.3 fixes both advisories (prototype pollution below 0.19.3, ReDoS below 0.20.2). It has no dependencies, uses the Apache-2.0 licence, and keeps the current parse calls.
  - `read-excel-file` 9.x brings in two single-maintainer packages created in 2026, and it changed 12 times in November.
  - The tarball is downloaded once from `cdn.sheetjs.com` and committed under `frontend/vendor/`, installed with a `file:` specifier. The lockfile's integrity hash is the pin, so builds never need the vendor's site.
  - The release record stores the tarball's SHA-256, matched against a second download, and confirms the package declares no install scripts. `npm audit` does not cover a vendored file, so a manual SheetJS advisory check joins the after-go-live list.
- **Caps follow the hardening plan's U15.**
  - **On the phone:** 2 MB and 500 rows, checked before any request. The import validates in chunks of 50, merges the results, then commits once.
  - **On the server:** 50 rows per validate and 500 per commit, enforced by an explicit length check that raises `BadRequestError` (a 400 with a readable message). A pydantic list limit would answer 422 with a list-shaped detail the client cannot show.
  - **The commit no longer geocodes.** Today the dialog sends the file's rows and `bulk_upload` geocodes every row again, one after another, which cannot fit 500 rows in the 30-second API timeout. The commit now carries the coordinates the validate step found, and rows that failed to resolve import without a pin, as the dialog already says.
  - **Merged chunks keep their row numbers.** The server numbers each chunk from 0, so the dialog adds each chunk's start offset before merging.
  - `.xls` is refused. The planner dialog keeps its cap of 24 stops and gets the same file guards.
- **react-router-dom goes to 6.30.6, pinned exactly. Version 7 waits until after go-live.**
  - If a user-supplied redirect target turns up during implementation (`next`, `returnTo`, `redirect` or a search parameter fed to `navigate`), it is restricted to same-app paths in the same unit.
  - Otherwise the remaining advisory is recorded as accepted.
- **Transitive fixes come from in-range updates only:**
  - `postcss` brings in `nanoid` and `source-map-js`; tailwind brings in `postcss-selector-parser`; the Firebase chain brings in `protobufjs`.
  - These come from updating the lockfile within range, not from `--force`.
  - The remaining advisories go in the Release 2 record as accepted, each with its reason: the four high ones in the Firebase chain, and react-router's two version-7-only ones.
- **Clearing a school is a named migrate action, `clear-school`, not a migration file:**
  - **The dry run** runs the same deletes inside a transaction that is always rolled back, by raising a sentinel rather than by a flag-controlled commit.
  - **Counts come from `count(*)` before and after, per table,** over a fixed list: every table with a `school_id` column, plus the deleted accounts' own rows (`ACCOUNT_OWN_ROWS`). A statement's row count would miss the cascades. A test fails when a table that references `live_schools` is missing from the list.
  - **The apply** takes the dry run's counts and its account list digest. It recomputes both inside the transaction and commits only if they match.
  - **Why not a migration file:** one would also run on every local database.
  - **Precedent:** migration 014's pinned preconditions and `purge-verify-tokens`.
- **What clearing keeps:**
  - the school row (name, school code, driver code and settings);
  - the staff accounts the operator lists to keep;
  - provider-global audit rows, which carry no `school_id`.
- **What clearing removes:**
  - every other row carrying the school's id or reachable from one, including audit rows, support sessions and PIN failures;
  - every membership not kept;
  - the school's accounts that have nothing left. The candidates are collected before any delete: every account with a membership (in any state) or a parent link at this school. After the school's rows go, a candidate is deleted when it has no `school_memberships` row at any school, in any state, no `provider_accounts` row and no `live_parent_students` row. A parent role on its own does not keep an account. (`delete_driver` counts the parent role as "holding something", so copying it would keep all 8 pilot parents.)
- **Clearing refuses when:**
  - the school has an open run;
  - a provider step-in is active there;
  - a kept id is not on the school's staff.

  The dry run warns when no director is kept. Kuumbai then adds one by stepping in.
- **The clear disarms itself before go-live.** The action refuses every call after 2026-12-19 23:59 UTC, a date fixed in code. It needs no deploy or setting to turn off, and the code is removed in the January follow-up. The apply payload must also carry the snapshot name, which the action records. Only the operator's admin identity, the one that deploys, may invoke the migrate function. *Why:* from 4 January a mistyped school id must not be able to wipe a paying school.
- **A clear is recorded in `ops_job_runs` (`job = 'clear-school'`, counts in `counts`), not as an audit row.** The audit CHECK allows only listed actions, and widening it needs a migration. `ops_job_runs.job` is free text (migration 017).
- **A wrapper script, `infra/scripts/clear-school.sh`, drives the action.** It reuses `verify_target_guard`. It refuses an apply unless the named manual snapshot is `available`, belongs to the stack's production database instance, and was created after the saved dry run. It saves the dry-run output next to the operator's evidence, and it calls the function with `--cli-read-timeout 0`, as `verify-db.sh` does.
- **Masking happens inside the action.** No full email leaves the database tier. Each account line carries a short id, the role, a masked email, the created date, the last sign-in, whether it is disabled, a demo-identity flag (from the same source as `tenancy-preflight`), and its fate. The handler never logs the account list.
- **The scorecard is a `golive` check set on the verify Lambda, with a `SCHOOL` parameter.** It sits next to `gps` and `hardening`, so `verify-db.sh golive <school_id>` needs no script change.
  - It reads runs, run stops, participation, notifications and positions, plus `app_users.last_pin_sign_in_at`.
  - It never reads sessions or PIN failures, which are purged within a week (`docs/solutions/logic-errors/verify-check-read-a-table-the-retention-job-purges.md`).
- **There is no separate gate dry run the day before.** Release 2 changes no template. The backend change set is expected to be the same six `Modify` rows as migration 018: three function codes (`ApiFunction`'s row also carries `APP_VERSION`) and three dynamic rows. The deploy's own confirmation step shows that table before anything runs.
- **Backend deploys first, then the frontend in the same window.** No one imports in between. The 1b frontend sends a whole file to validate, so a file over 50 rows would get a 400 on the new backend.
- **Release 2 is cut from `origin/main`, which holds PR #30.** Its `VerifyFunction` row is expected, and `tenancy-preflight` must read the same before and after.
- **The npm supply-chain settings wait (`.npmrc`: exact versions, scripts off, a minimum release age).** Changing install behaviour two days before a release adds risk. Every package touched now is pinned exactly.

### High-Level Technical Design

The Charts and Diagrams section carries the timeline, the guarded delete and the unit dependencies. The table below sets out what `clear-school` does to each group of rows. It is a direction for the implementer, not a specification.

| Row group | How it goes | Note |
|---|---|---|
| Runs and their stops, absences, participation, positions and exceptions | Delete the school's runs; children cascade | 015 and 016 composite keys |
| Students and their routes, absences, communicated stops, parent links and notifications | Delete the school's students; children cascade | |
| Routes and stops; buses | Delete; children cascade | |
| Incidents, notifications with `school_id`, driver action keys, fleet plans | Explicit delete by `school_id` | These survive the cascades as null |
| `live_admin_audit` rows with this `school_id` | Explicit delete | Provider-global rows (null school) stay |
| `provider_support_sessions`, `pin_login_failures` | Explicit delete by `school_id` | |
| `school_memberships` not kept | Delete | Includes removed (historical) rows |
| Candidate accounts with nothing left (rule in the Key Technical Decisions) | Delete; their own rows cascade, and `USER_REFERENCES` columns go null | Shared accounts keep their other links |
| School row, codes, settings, kept staff | Kept | |

The exact delete order, any batching, and how the account list digest is formed are left to implementation.

### Implementation Units

#### Phase A: Release 2, live by Thursday 3 December

### U1. Safe spreadsheet import

- **Goal:** Kuumbai can import real school files through a fixed parser, within limits the API can serve.
- **Requirements:** R1; supports R7 and R23.
- **Dependencies:** none.
- **Files:**
  - Create: `frontend/vendor/xlsx-0.20.3.tgz` (the vendor tarball).
  - Modify: `frontend/package.json`, `frontend/package-lock.json`, `frontend/src/features/admin/components/BulkUploadDialog.tsx`, `frontend/src/features/admin/components/PlannerCsvDialog.tsx`, `backend/app/api/students_live.py` (`BulkPayload` limits), `docs/user-manual/admin-guide.md` (the limits).
  - Create: `frontend/src/lib/spreadsheet.ts` (file guards and parse).
  - Tests: `frontend/tests/unit/spreadsheet.test.ts` (new), `frontend/tests/unit/plannerCsv.test.ts`, `backend/tests/integration/test_students_parents.py`, `frontend/tests/e2e/admin-crud.spec.ts`.
- **Approach:**
  - Replace the dependency with the vendor tarball for 0.20.3.
  - Move file reading into one helper. It checks extension, size and row count before handing rows to each dialog's existing normalisation.
  - The bulk dialog validates in chunks of 50, adds each chunk's start offset to its row numbers, and merges the triage results before its single commit.
  - The commit carries the validate step's coordinates for every resolved row, and `bulk_upload` stops geocoding.
  - Server caps are explicit length checks that raise `BadRequestError` naming the cap.
- **Execution note:** write the server-cap integration tests first; they fail on today's unbounded payload.
- **Patterns to follow:**
  - `handleFile` normalisation and `bulkStudentRowError` in the bulk dialog;
  - `importPlannerRows` in the planner dialog.
- **Test scenarios:**
  - A 120-row `.xlsx` makes three validate requests (50, 50, 20) and one commit. Triage shows all 120 rows. A pin confirmed on row 51 and a skip chosen on row 101 reach those rows in the commit payload.
  - A commit of resolved rows makes zero geocoder calls. A failed row imports without a pin.
  - A 501-row sheet and a 3 MB file are refused before any request, with the cap in the message.
  - An `.xls` file is refused with "Save the file as .xlsx or .csv first".
  - A CSV with a BOM and quoted commas parses to the same rows as the matching `.xlsx`.
  - Parsing a workbook whose sheet or cell names include `__proto__` leaves `Object.prototype` unchanged.
  - Server: a 51-row validate returns 400 naming the cap. A 501-row commit returns 400. A 50-row validate and a 500-row commit are accepted.
  - The planner dialog: a `.csv` and an `.xlsx` route file still import, `.xls` is refused, and the 24-stop cap is unchanged.
  - End to end: the existing CSV bulk upload still passes.
- **Verification:**
  - vitest, integration and e2e are green.
  - `npm audit --omit=dev` no longer lists `xlsx`, and the installed `xlsx` package reports 0.20.3.
  - A 500-row import completes on the local stack with the geocoder stubbed.

### U2. Package upgrades that have fixes

- **Goal:** every fixable production-package advisory is gone, and the rest are recorded with a reason.
- **Requirements:** R2.
- **Dependencies:** none. It shares the lockfile with U1, so land them in sequence.
- **Files:**
  - Modify: `frontend/package.json`, `frontend/package-lock.json`.
  - Modify only if a user-supplied redirect target exists: the route or sign-in component that reads it.
  - Tests: the existing vitest and e2e suites. Add a unit test only if a redirect guard is added.
- **Approach:**
  - Pin `react-router-dom` to 6.30.6.
  - Pin `postcss` to the newest 8.5.x release that is at least a week old.
  - Update the lockfile within range for the transitive packages.
  - Search for `navigate`/`<Link>` targets taken from search parameters or stored values.
- **Patterns to follow:** existing exact pins in `frontend/package.json` where present.
- **Test scenarios:**
  - If a redirect parameter exists, a value such as `/\evil.example` or `//evil.example` lands on the app's home page, not off-site.
  - Otherwise: `Test expectation: none -- dependency bump covered by the existing route and e2e suites`.
- **Verification:**
  - `npm audit --omit=dev` lists only the Firebase chain and react-router's two version-7-only advisories.
  - The full suite and the build are green.

### U3. Clear-school action

- **Goal:** one guarded way to delete a school's records and orphaned accounts in production.
- **Requirements:** R29; enables R6 and R15–R20.
- **Dependencies:** none.
- **Files:**
  - Create: `backend/app/dao/school_clear_dao.py`, `infra/scripts/clear-school.sh`, `backend/tests/integration/test_school_clear.py`, `backend/tests/core/test_clear_school_script.py`.
  - Modify: `backend/app/migrate_handler.py` (dispatch `clear-school`), `backend/tests/core/test_migrate_steps.py`.
- **Approach:**
  - The action takes a school id, a list of staff to keep, and either a dry-run flag or the dry run's expected counts plus account digest.
  - One transaction, with a lock timeout and a statement timeout.
  - The order follows the High-Level Technical Design table.
  - Candidate accounts are collected before the deletes and judged after them, by the rule in the Key Technical Decisions.
  - Account output is masked inside the action, as the Key Technical Decisions describe.
  - The action refuses every call after 2026-12-19 23:59 UTC, and an apply without a snapshot name.
  - The apply writes an `ops_job_runs` row.
  - The script refuses an apply unless the snapshot is `available`, belongs to the production instance, and is newer than the saved dry run. It saves the raw dry-run JSON, which carries no full emails.
- **Execution note:** test-first. Build a two-school fixture with a shared parent and a shared driver before writing the action.
- **Patterns to follow:**
  - `purge-verify-tokens` dispatch and tests;
  - the retention job's `ops_job_runs` record;
  - migration 014's pinned preconditions;
  - `verify-db.sh` for the script's guards and exit codes.
- **Test scenarios:**
  - **Dry run** on a populated school: it returns counts per table and the account list, and every table count is unchanged afterwards.
  - **Apply with the dry run's expectation:**
    - it removes exactly those rows;
    - the school row, school code, driver code, settings and kept staff remain;
    - a second dry run reports zeros.
  - Covers AE4. A parent linked at both schools keeps the account and the other school's link. A driver with a membership at the other school keeps the identity.
  - A parent linked only at the cleared school loses the account, although it holds a parent role. A parent account with no link to the cleared school is untouched.
  - A disabled director like the demo admin, not on the keep list: the membership and identity are deleted, and any audit rows it left at the other school keep their row with a null actor.
  - **Refusals:**
    - a student added between dry run and apply: refused, and nothing changes;
    - an open run, or an active provider step-in, at the school: refused;
    - a keep id that is not on the school's staff: refused;
    - an unknown school: an error, and no migrations run.
  - The other school's row counts are identical before and after. Provider-global audit rows are untouched.
  - The apply writes one `clear-school` row with counts and the snapshot name. A dry run writes none.
  - Counts include cascaded rows: a dry run on a school with runs reports run stops, positions and participation, not just runs.
  - After 2026-12-19 23:59 UTC (clock injected in the test), both a dry run and an apply are refused.
  - No full email appears in the response or in the captured log output.
  - **Script:**
    - an apply without a snapshot name, with a snapshot that is not `available`, from another instance, or older than the saved dry run, exits non-zero before invoking;
    - emails in the output are masked.
- **Verification:** the integration suite is green. On the local stack, a dump of the other seeded school's rows from every table, filtered by its school id and ordered by id, is identical before and after the clear. The only allowed difference is `actor_id` set to null on audit rows written by deleted accounts.

### U4. Golive check set

- **Goal:** a read-only scorecard of the test runs and readiness counts for one school.
- **Requirements:** R30; supports R10, R11 and R27.
- **Dependencies:** none.
- **Files:**
  - Modify: `backend/app/verify_handler.py`.
  - Tests: `backend/tests/core/test_verify_registry.py`, `backend/tests/integration/test_verify_handler.py`.
- **Approach:** a `golive` set with `SCHOOL` kind and three checks:
  - **A run scorecard,** one row per run in the last 21 days: route, type, start and end, stops planned and arrived, children expected and with an outcome, notifications created, position count, largest gap between positions, and open exceptions.
  - **A school inventory:** buses, routes, stops, students, parents linked and verified, staff by role, and active drivers with a PIN.
  - **Driver readiness:** for each active driver, whether a PIN is set, the last PIN sign-in and the bus assigned.
- **Patterns to follow:** the `gps` and `hardening` sets; the `driver-last-sign-in-per-school` reader.
- **Test scenarios:**
  - A completed fixture run with every stop arrived and every child given an outcome scores full counts. A run with one child left without an outcome shows the shortfall.
  - The largest position gap equals the fixture's longest interval. A run with no positions shows 0 and an empty gap.
  - Only the named school's runs appear.
  - The inventory and driver readiness match the fixture. A driver who never signed in shows null.
  - The registry test pins the `golive` set as `SCHOOL` kind with no write statement.
- **Verification:** `verify-db.sh golive <school>` on the local stack prints the three checks, and the reads match the seed.

### U5. Release 2: certify, review, tag, deploy

- **Goal:** Release 2 is live by Thursday 3 December, with a record.
- **Requirements:** R3 and R5; origin F1.
- **Dependencies:** U1–U4, and U6 if the text has arrived.
- **Files:**
  - Create: `docs/validation/2026-12-03-go-live-release-2.md`.
  - Modify: `docs/runbooks/hardening-release-checklists.md`, adding a short "Release 2 (go-live cut)" section with the expected tables.
- **Approach:**
  1. Branch from `origin/main`. Run `ce-code-review` and the full `scripts/certify.sh`, keeping the Mac awake.
  2. Open a PR. Merge on the user's go.
  3. On the user's go, tag the live backend commit `6ea98e1` (migration 018, untagged) as `release/1b.1`: it is Release 2's rollback target. Then tag `release/2` on the merge commit and push both tags.
  - Every later deploy (U6 alone, a test fix, a freeze incident fix) is cut from `main`, tagged `release/2.1`, `release/2.2` and so on in order, and each record names the tag it deployed and the one it replaced.
  4. **Backend deploy** from the tag: export `MAIL_ENABLED=true` and `CONCURRENCY_ALARM_THRESHOLD=800`, unset `API_TIMEOUT_MS`, and confirm the change-set table against the expected six `Modify`.
  5. **Frontend deploy** right after it, with `npm ci` first because the lockfile changed, then the dist check.
  6. **Smoke:**
     - health shows the release version;
     - `hardening --strict` and `tenancy-preflight` are unchanged;
     - `verify-db.sh golive` runs for both schools;
     - a `clear-school` dry run for Voluntari Academy returns a list, and nothing is applied;
     - a 120-row import at Voluntari Academy validates in three chunks, and one 50-row validate of real Kenyan addresses against the production geocoder is timed and recorded next to the cap;
     - the test driver's PIN sign-in still works;
     - the demo admin cannot sign in and holds no active membership at either school.
- **Test expectation:** none. This is a release unit; U1–U4 carry the tests.
- **Verification:**
  - The record holds the certify results, the change-set tables, the deploy times and the smoke results.
  - It lists the accepted advisories with reasons.
  - It gives the after-go-live dates for removing Firebase, enforcing the policy, the GitHub checks, react-router 7 and `.npmrc`.

#### Phase B: Legal surfaces, conditional on Kuumbai's text

### U6. Privacy notice, terms and consent at sign-up

- **Goal:** parents can sign up only after accepting the current privacy notice and terms.
- **Requirements:** origin R4 and R26; R31.
- **Dependencies:**
  - Kuumbai's approved text.
  - **By Wednesday 2 December:** it ships in U5.
  - **By Friday 11 December:** it ships alone by Wednesday 16 December, through the U5 deploy steps, as the next `release/2.N`.
  - If the text arrives on 2 December but U1–U4 are not certified by that evening, U6 takes the 16 December path rather than joining Release 2.
  - **Later:** the AE7 path in the origin.
- **Files:** as in the hardening plan's U18 (`docs/plans/2026-11-16-001-feat-production-hardening-plan.md`):
  - Create: `frontend/src/features/legal/PrivacyPage.tsx`, `TermsPage.tsx`, `legalVersion.ts`, `backend/app/core/legal.py`.
  - Modify: `frontend/src/app/routes.tsx`, `frontend/src/features/auth/AuthPage.tsx`, the three layouts, `backend/app/schemas/auth.py`, `backend/app/services/auth_service.py`, `backend/app/dao/auth_dao.py`, `docs/user-manual/parent-guide.md`.
  - Tests: `frontend/tests/unit/legalPages.test.ts`, `backend/tests/services/test_auth_service.py`, `frontend/tests/e2e/parent-flow.spec.ts`.
- **Approach:**
  - Follow the hardening plan's U18.
  - Consent is required once the unit ships, because parents wait for it (origin decision).
  - Migration 017's `consent_version` and `consented_at` columns already exist, so no migration is needed.
- **Execution note:** without approved text the unit is not committed. A placeholder marker fails its unit test.
- **Patterns to follow:** `NotFoundPage` for a public page; the sign-up fields in `AuthPage`.
- **Test scenarios:**
  - Sign-up without the tick is refused, and no account is created.
  - With the tick, the account stores the version and the time.
  - A stale version is refused.
  - Both pages render without sign-in, and the links appear on the sign-in screen and in each layout.
  - The privacy text names the four retention terms.
- **Verification:**
  - `consent-state` shows the current version on a new test account.
  - Kuumbai confirms the text in the release record.

#### Phase C: Operations, Thursday 3 December to Monday 4 January

### U7. Clear Voluntari Academy and the onboarding rehearsal

- **Goal:** the test school starts empty, and Kuumbai sets it up the way it will set up Msingi Bora.
- **Requirements:** origin R6–R8; F2; AE5.
- **Dependencies:** U5.
- **Files:**
  - Create: `docs/runbooks/go-live-msingi-bora.md`. It covers the clear procedure, the rehearsal checklist, the daily test protocol, the readiness check and the freeze path.
  - Modify: `docs/user-manual/provider-guide.md` and `docs/user-manual/admin-guide.md`, for steps that went wrong.
- **Approach:**
  1. Dry-run the clear, keeping the director login. The user confirms the list.
  2. Take a snapshot, apply, and run a second dry run. Record the snapshot's deletion date, 2027-01-15, because it still holds the deleted personal data.
  - A partial mistake, such as one real login not kept, is repaired forward by re-inviting or re-linking. Restoring the snapshot replaces the whole database and is kept for a wrong-school or wholesale clear found in the same session.
  3. Kuumbai steps in with a reason and works from the guides alone. Every hesitation or error goes into the rehearsal log and is fixed in the guide or the app.
  4. Confirm the result with `verify-db.sh golive` for Voluntari Academy.
- **Test expectation:** none. This unit is operational; U3 and U4 carry the tests.
- **Verification:**
  - The clear's counts match the confirmed list.
  - The golive inventory shows the rehearsed set-up: buses, routes, stops, students, linked parents, and a driver with a PIN.
  - Every rehearsal log entry is closed before 14 December.

### U8. The two-week test

- **Goal:** the go checks are proven on the build that goes live.
- **Requirements:** origin R9–R14; F3; AE2 and AE3.
- **Dependencies:** U7.
- **Files:** create `docs/validation/2026-12-18-go-live-test.md`, holding a daily log and the go/no-go.
- **Approach:**
  - **Each test day:** morning and afternoon runs. The parent tester records alerts as they arrive on the phone, and the office watches the Fleet Map.
  - **The same evening,** the `golive` scorecard and the API's error and push lines are read. Each run is scored against the clean-run definition.
  - **After any deploy,** testers close the app completely and reopen it.
  - **Fixes** go through the U5 steps as the next `release/2.N`, and the count of runs after the last fix starts again.
- **Test expectation:** none. This unit is operational.
- **Verification:**
  - By 18 December, at least 10 clean runs, with the last 4 after the final deploy.
  - No missed alert, sign-in working every day, and every rehearsal step closed.
  - The go or no-go is written in the record.

### U9. Clear Msingi Bora and remove the demo admin

- **Goal:** Msingi Bora keeps only its school record, codes and real staff.
- **Requirements:** origin R15–R20; F4; AE4.
- **Dependencies:** U7, whose clear proved the method in production.
- **Files:** create `docs/validation/2026-12-10-msingi-bora-clear.md`.
- **Approach:**
  1. Dry run with an empty keep list, so the user sees every staff login.
  2. The user marks the real ones.
  3. Dry run again with the keep list. The user confirms.
  4. After that day's test runs, take a snapshot and apply. The demo admin goes with the non-kept staff. Record the snapshot's deletion date, 2027-01-15. Undoing this clear would restore the whole database and erase that day's Voluntari test runs too.
  5. If no real director is kept, Kuumbai adds one by stepping in before U10.
- **Test expectation:** none. This unit is operational.
- **Verification:**
  - The second dry run reports zeros.
  - The `golive` inventory shows no buses, routes, students, parents or drivers.
  - `tenancy-preflight` no longer lists the demo admin.
  - The record holds the before and after counts and the snapshot name, with no full email and no name.

### U10. Onboard Msingi Bora

- **Goal:** the real school is set up, its drivers are ready and its parents are signed up.
- **Requirements:** origin R21–R26; F5; AE6.
- **Dependencies:** U9, Kuumbai's paperwork and data by 11 December, and U6 live before any parent invite.
- **Files:** modify `docs/runbooks/go-live-msingi-bora.md` to add the onboarding log.
- **Approach:**
  0. Before any real data goes in, the operator records in the onboarding log the date ODPC registration was filed and the date the data-processing agreement was signed. The log holds no document contents.
  1. Kuumbai repeats the rehearsed set-up between 14 and 18 December.
  2. Kuumbai regenerates the driver code and briefs each driver with the driver GPS briefing.
  3. Each driver gets the code, then the PIN. Phones are set up from 21 December.
  4. The office invites parents only once privacy and terms are live.
  5. The agent reads `golive` daily to track drivers who have signed in and parents linked.
- **Test expectation:** none. This unit is operational.
- **Verification:** the `golive` inventory shows every real driver with a PIN, and the readiness counts trend toward complete by 30 December.

### U11. Readiness check, freeze and go-live

- **Goal:** a written go or no-go on 30 December, and a protected first route day.
- **Requirements:** origin R27 and R28.
- **Dependencies:** U8 and U10.
- **Files:** create `docs/validation/2026-12-30-go-live-readiness.md`. At the freeze, update the README's freeze note.
- **Approach:**
  - From 21 December, only incident fixes, branched from the newest deployed `release/2.N` tag, certified and tagged with the next number, through the same deploy steps.
  - On 30 December, run the origin R27 list. It reads:
    - `golive` and `hardening`;
    - alarms;
    - the last retention run;
    - certificate days (renewed to June 2027 on 2026-12-01);
    - storage headroom and pending maintenance;
    - the mail state;
    - the ODPC and data-processing agreement dates from the onboarding log;
    - the clear action refusing calls (its 19 December cut-off has passed).
  - Then the go or no-go.
- **Test expectation:** none. This unit is operational.
- **Verification:**
  - The record states go, or the no-go and its fallback (a paper first week and the app from 11 January).
  - Kuumbai confirms the first route day with the office.

---

### Scope Boundaries

- **Carried from the origin:** Msingi Bora's sister school, hardware GPS trackers, billing, SMS or WhatsApp, bulk import of buses, drivers or staff, school offboarding features and in-app deletion are not in this plan. The one exception is U3's operator-only clear action, which disarms itself before go-live. Voluntari Academy stays as the test school.
- **Not built:** no in-app "clear school" screen. The action is operator-only, invoked through IAM.

#### Deferred to Follow-Up Work

- Removing Firebase (hardening U14), enforcing the content-security policy (U17) after the Samsung Internet check, and continuous integration (U19). Target: the second half of January 2027.
- react-router 7.18 or later, which clears GHSA-wrjc and GHSA-337j.
- Removing the clear-school action's code, and a manual SheetJS advisory check (npm audit does not cover a vendored file).
- The `.npmrc` supply-chain settings (save-exact, ignore-scripts, minimum release age), and a Node version pin.
- `push_service` logs the web-push error text, which may contain the subscription endpoint URL (an open push item in the validation records).
- Capturing the clear-school pattern and the SheetJS vendor install with `ce-compound` after U9.

---

### System-Wide Impact

- **Data lifecycle:** the clear action is the first operator tool that deletes a school's history. It is invoked only through IAM by the operator's admin identity, never through the API, refuses every call after 19 December, and every apply leaves an `ops_job_runs` row and a validation record. The two pre-clear snapshots hold the deleted data until their recorded deletion date.
- **Accounts across schools:** the clear deletes an account only when it holds nothing else. A person shared with Voluntari Academy keeps that access.
- **Deploy surface:** Release 2 changes the code of all three functions. The frontend installs one dependency from a committed vendor tarball instead of the npm registry.
- **Users during the test:** after each frontend deploy, testers and Kuumbai must close the app completely, because a stale tab keeps the old screens.
- **Alarms:** Kuumbai's step-ins and step-outs during the rehearsal produce a few 401 and 403 answers that count toward `ApiClientErrorsBurst`. Expect them, and don't chase them.

---

### Risks & Dependencies

| Risk | Mitigation |
|---|---|
| Release 2 misses Thursday | U1–U4 are independent and small. If one slips, ship the others and move it to a separate deploy before 7 December. All four are needed before the first counted run on 7 December. |
| A clear removes something real | Dry run first, the user confirms the list, a fresh production snapshot is required, the apply is pinned to the dry run's counts, and a second dry run checks zeros. Small mistakes are repaired forward. Restoring the snapshot (`infra/RESTORE.md`) replaces the whole database, so it is kept for a wholesale error found in the same session. |
| The vendored SheetJS tarball is tampered with or stale | It is committed with its SHA-256 recorded and matched against a second download, it declares no install scripts, and a manual advisory check is on the after-go-live list. |
| Kuumbai's paperwork, text or data are late | U9 can run regardless. Late paperwork moves U10 (origin AE6). Late text moves parents (AE7). The readiness check records either. |
| Push never used on real devices in production | U8 is its first real exercise, and the clean-run definition counts phone delivery, not just a notification row. |
| A test fix late in week two | The counting rule needs 4 clean runs after the last deploy. Keep fixes small and deploy early in the day. |
| Mac sleep or a stale vite server breaks certify | Keep the Mac awake, and check `:5173` before certify (`certify-browser-suite-gotchas`). |
| Christmas week availability | Driver phone set-up and parent invites run from 21 to 23 and 28 to 30 December. The readiness check is on 30 December. Only incident fixes ship in that window, with no clean-run count after them, so each is smoke-tested on the test school before the record closes. |

---

### Documentation / Operational Notes

- **Runbook:** `docs/runbooks/go-live-msingi-bora.md` (U7) holds the clear procedure, the rehearsal checklist, the daily test protocol with the clean-run definition, the readiness list and the incident-fix path.
- **Validation records:**
  - Release 2: `docs/validation/2026-12-03-go-live-release-2.md`;
  - the test: `docs/validation/2026-12-18-go-live-test.md`;
  - the Msingi Bora clear: `docs/validation/2026-12-10-msingi-bora-clear.md`;
  - readiness: `docs/validation/2026-12-30-go-live-readiness.md`.

  None of them may contain the AWS account ID, personal emails, driver names or the short account ids from the dry-run output.
- **Snapshots:** the two pre-clear snapshots are deleted on 2027-01-15, after the first two route weeks, and the deletion is recorded.
- **Guides:**
  - the admin guide gains the import limits (U1);
  - the provider and admin guides get the fixes the rehearsal shows (U7);
  - the parent guide gets the consent step (U6).
- **The migration 018 retention read** happens on 9 December, after the 8 December 22:30 UTC run, separately from this plan.

---

### Open Questions

**Deferred to Implementation**

- The exact masking format, and how the account digest the apply pins is formed.
- The exact `postcss` version: the newest 8.5.x release that is at least a week old on the day.
- Whether any route takes a user-supplied redirect target, including `location.state` and stored values (U2). The feasibility review found none.
- The batching inside `clear-school` if a table turns out larger than the fixtures suggest.

---

### Sources & Research

- Origin: `docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md`.
- Hardening plan U15, U18 and U20: `docs/plans/2026-11-16-001-feat-production-hardening-plan.md`.
- Ops-action and check-set patterns:
  - `backend/app/migrate_handler.py`: `retention`, `purge-verify-tokens`;
  - `backend/app/verify_handler.py`: `_CHECK_SETS`, `SCHOOL` kind;
  - `infra/scripts/verify-db.sh`.
- Delete paths:
  - `backend/app/dao/retention_dao.py`: `USER_REFERENCES`, `ACCOUNT_OWN_ROWS`;
  - `backend/app/dao/account_dao.py`: `delete_driver`;
  - migrations 014, 015, 016 and 017.
- Learnings:
  - `docs/solutions/logic-errors/verify-check-read-a-table-the-retention-job-purges.md`;
  - the 1b record's "Findings and follow-ups";
  - `docs/runbooks/hardening-release-checklists.md` (the expected change-set rows, the 018 section).
- Registry facts, read 2026-12-01:
  - SheetJS 0.20.3 on `cdn.sheetjs.com`: Apache-2.0, no dependencies.
  - `read-excel-file` 9.3.20 depends on `worker-f` (created 2026-07) and `unzipper-esm` (created 2026-06).
  - `react-router-dom` 6.30.6 is the last 6.x release (2026-08-18).
  - Production `npm audit --omit=dev`: 8 high and 5 moderate. Its advisory ranges are quoted in the Key Technical Decisions.
