# Validation record — Release 2, the go-live cut

- **Status: deployed on Wednesday 2 December 2026**, a day ahead of the planned Thursday, from `release/2` (`1f71ecf`): backend 07:55:49–07:56:34Z, frontend 08:08:02–08:08:19Z. All Go items met; see "Deployed".
- **Plan:** `docs/plans/2026-12-01-001-feat-go-live-msingi-bora-plan.md`, U1–U5 (origin `docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md`, R1–R5 and R29–R31).
- **Branch:** `feat/go-live-r2`, cut from `main` `f9cc68f`, which includes PR #30.
- **Rollback target:**
  - backend: `release/1b.1`, which tags `6ea98e1`, the live backend with migration 018;
  - frontend: `release/1b` (`634224a`).
  - `release/1b.1` and `release/2` were created and pushed on 2026-12-01, after PR #32 merged.
- **Surface:**
  - **U1:** safe spreadsheet import.
  - **U2:** package upgrades.
  - **U3:** the guarded `clear-school` migrate action and `infra/scripts/clear-school.sh`.
  - **U4:** the read-only `golive` check set.
- **No migration and no template change.**

## Commits

| Commit | Unit |
|---|---|
| `91a09f0` | Requirements and plan |
| `f96b8b0` | U2: `react-router-dom` 6.30.6 and `postcss` 8.5.33 pinned; transitive fixes (`nanoid` 3.3.20, `source-map-js` 1.2.4, `postcss-selector-parser` 6.1.6, `protobufjs` 7.6.6), none published in the last 7 days |
| `5eb2685` | U4: `golive` check set |
| `1764a38` | U3: `clear-school` action and script |
| `ac6f021` | U1: safe import |
| `726706a` | Review: `golive` moved to `app/verify_golive.py` |
| `0927f2c` | Review: stale-tab refusal, validate deadline, pins kept, UTF-8 CSV |
| `1e1bff4` | Review: `clear-school` hardened |
| `cc0bf0c` | Runbook: "Release 2 (the go-live cut)" |

## Decisions taken during execution

- **SheetJS 0.20.3 is vendored, not installed from npm or the CDN at build time.**
  - It is committed as `frontend/vendor/xlsx-0.20.3.tgz` and installed with a `file:` specifier.
  - SHA-256 `8dc73fc3b00203e72d176e85b50938627c7b086e607c682e8d3c22c02bb99fe8`, matched across two separate downloads from `cdn.sheetjs.com` on 2026-12-01.
  - The lockfile integrity, `sha512-oLDq3jw7…+3AJA==`, matches the tarball.
  - The package has no dependencies and no install-time scripts, and its licence is Apache-2.0.
  - It fixes prototype pollution (below 0.19.3) and ReDoS (below 0.20.2).
  - `npm audit` cannot see a vendored file, so a manual SheetJS advisory check is on the after-go-live list.
- **CSV reading:**
  - CSV cells are read as literal text, because 0.20 type-guesses (`06:45` → 0.28125).
  - Real Excel cells are normalised: numbers become text with all their digits, and time and date-time cells become HH:MM.
  - CSV files are decoded as UTF-8 first, with a fallback for Windows-code-page exports.
- **The bulk commit no longer geocodes.** The dialog sends the coordinates the validate step found, and a commit without the new dialog's marker is refused with "This page is out of date…". Validate stops geocoding 12 s into the request.
- **`clear-school`:**
  - **Dry run:** real deletes in one transaction, always rolled back with a sentinel.
  - **Counts:** `count(*)` before and after over a fixed table list, guarded by a schema test.
  - **Apply:** pinned to the dry run's counts and digest.
  - **The school row is taken `for update nowait`.**
  - **Refusals return an error answer:** after 2026-12-19 23:59:59 UTC, an unknown school, an open run, an active step-in, a keep id that is not staff, or a mismatch.
  - **The script refuses an apply when:**
    - the snapshot is not manual, not `available`, not the stack's instance, not newer than the dry run, or older than 60 minutes;
    - a newer dry run of the same school is saved.

    It never retries an apply invoke, and it clears the read-only waiver before the target guard.
  - **Account rule:** a candidate account is deleted only when nothing holds it anywhere. A parent role alone holds nothing.

## Accepted advisories (`npm audit --omit=dev`, after U2 and U1)

| Package | Severity | Why accepted | Until |
|---|---|---|---|
| `firebase`, `@firebase/firestore`, `@firebase/firestore-compat`, `@grpc/grpc-js` | high | The app loads only Firebase's app and messaging parts, and only when Firebase is configured, which production never is. The Firestore/gRPC code is never loaded. | Firebase removal (hardening U14), second half of January 2027 |
| `react-router` / `react-router-dom` GHSA-337j-9hxr-rhxg | moderate | Server-rendered hydration only; the app is client-rendered. | react-router 7.18+, second half of January 2027 |
| `react-router` / `react-router-dom` GHSA-wrjc-x8rr-h8h6 | moderate | Needs a user-supplied value to reach `<Link>`/`navigate`. A search of every navigation target found none. | react-router 7.18+, second half of January 2027 |

Published after this list was made, found by the audit re-run on the deploy day (2026-12-02), and accepted by the user before the frontend deploy. The audit then read 7 entries (5 high, 1 moderate, 1 critical). The live 1b frontend carried all three too.

| Package | Severity | Why accepted | Until |
|---|---|---|---|
| `websocket-driver` 0.7.5 (GHSA-v36f-rjg3-3v46 and four related) | critical | Reached only through `firebase` → `@firebase/database` → `faye-websocket`, a Node-only client. The app imports only Firebase's app and messaging parts. The built bundle holds no `websocket-driver` or `faye-websocket` code (searched on 2026-12-02). Every fixed version (0.8.1–0.8.3) was under 7 days old. | Firebase removal (hardening U14), second half of January 2027 |
| `react-router` GHSA-7m2v-44vx-v55w | moderate | An open redirect through `redirect()` in loaders and actions. The app never calls `redirect()`. | react-router **7.18.3** or later, second half of January 2027 |
| `react-router` GHSA-x8j4-g9rr-8j87 | high | Polynomial-time matching on URLs with many trailing slashes. A crafted link can freeze the tab of whoever opens it. No server, data or other-user impact, and no 6.x release fixes it. | react-router **7.18.3** or later, second half of January 2027 |

The react-router 7 upgrade after go-live must land on **7.18.3 or later**, not just 7.18.

## Code review

Twelve reviewers ran (run `20261201-132739-6e0f9de2`): correctness, testing, maintainability, project standards, security, adversarial, reliability, performance, API contract, data migration, agent-native and learnings. There were no P0 findings. The P1 was the size of `verify_handler.py`, fixed by the split.

Fixed after review:
- **Import:**
  - stale-tab commits refused;
  - validate bounded at 12 s;
  - pins kept on update, and half pins dropped;
  - UTF-8 CSV.
- **Clear action:**
  - newer-dry-run and snapshot-age refusals;
  - no retried apply, with the "may have committed" warning;
  - the waiver cleared before the target guard;
  - `nowait` lock;
  - support-session links elsewhere counted;
  - digest-only and contention tests added.
- **Scorecard:** moved into its own module, and `verify-db.sh` usage updated.

Residuals accepted:
- **The snapshot check lives only in the script.** The Lambda has no RDS permissions, and invoking it is restricted by IAM.
- **The disarm date is fixed in code.** If Msingi Bora's clear slips past 19 December, a code change is needed.
- **Dry runs can be refused.** A sign-in or a nightly purge between dry run and apply changes the counts, and the apply refuses, which is the safe outcome. So the dry run, snapshot and apply happen in one sitting.
- **Large `.xlsx` files are parsed in the browser's main thread** (at most 2 MB).
- **`auth_sessions.support_session_id`** goes null when a step-in session is deleted. It is not counted.

## Test evidence

- **Per unit:**
  - U3: `test_school_clear.py` 30 passed; script, migrate and deploy-guard unit tests 175 passed.
  - U4: `golive` and verify integration tests 30 passed; registry and script tests 46 passed.
  - U1: students and isolation integration tests 50 passed; vitest for the dialog, spreadsheet and planner 37 passed. The CSV bulk-upload e2e spec passed on a rerun, after the free geocoder flaked once.
- **Certification at `cc0bf0c`** (`scripts/certify.sh`, 13:52–14:04Z on 2026-12-01, from a freshly reset seed, Mac kept awake): exit 0.
  - backend unit: 1098 passed;
  - API integration: 697 passed;
  - typecheck: clean;
  - vitest: 500 passed;
  - build: passes;
  - Playwright: 111 passed (5.9 min).
- **`npm audit --omit=dev`:** 6 advisories (4 high, 2 moderate), exactly the accepted list below. The installed `xlsx` is 0.20.3 and `react-router-dom` is 6.30.6.
- **Earlier certification at `ac6f021`, before review:** backend unit 1083 passed. Integration had 6 failures and 25 errors, all at sign-in of the seeded test parent, whose local account was missing.
  - After `reset-local-db.sh`, each new integration file left the seeded accounts intact. The account had been deleted earlier in the day, most likely by an intermediate version of the clear tests while U3 was built test-first.
  - The final tests include "an unrelated parent account is untouched", and the run at `cc0bf0c` starts from a fresh reset.

## Cost

None. There is no new resource or service. Running two manual snapshots (U7, U9) until 2027-01-15 adds a small storage charge, which has not been priced.

## Deployed

Wednesday 2 December 2026, on the user's go. Each step used a checkout of `main` = `origin/main` = `release/2` (`1f71ecf`). No run was open at either school, and neither school had a run that day.

### Before (07:43–07:50Z)

- Health showed `6ea98e1`.
- `verify-db.sh --strict hardening` exited 0, and `tenancy-preflight` exited 0. Both answers were saved as the baseline:
  - `open-runs` 0;
  - users by role: admin 1, driver 5, parent 8, none 5;
  - audit rows: Msingi Bora 72, Voluntari Academy 58.
- Alarms: 18 of 18 `OK` in af-south-1.
- Overrides: `MAIL_ENABLED=true` and `CONCURRENCY_ALARM_THRESHOLD=800`. `API_TIMEOUT_MS` and every `ALLOW_*` variable were unset.

### Backend (07:44–07:56:34Z)

- The containerized build packaged version `1f71ecf`. The `open-runs` guard read 0 before the build and again before execute.
- The change set matched the expected table: six `Modify`, no `Add` or `Remove`, no `Replacement` and no `WARN` line.

  | Action | LogicalResourceId | ResourceType | Replacement | Changed |
  |---|---|---|---|---|
  | Modify | `ApiFunction` | `AWS::Lambda::Function` | `False` | `Code`, `Environment` |
  | Modify | `HttpApi` | `AWS::ApiGatewayV2::Api` | `False` | `Body` (dynamic) |
  | Modify | `MigrateFunction` | `AWS::Lambda::Function` | `False` | `Code` |
  | Modify | `RetentionSchedulerRole` | `AWS::IAM::Role` | `False` | `Policies` (dynamic) |
  | Modify | `RetentionSchedule` | `AWS::Scheduler::Schedule` | `False` | `Target` (dynamic) |
  | Modify | `VerifyFunction` | `AWS::Lambda::Function` | `False` | `Code` |

- `describe-change-set --include-property-values` left only the three function rows:
  - the same code object for all three functions;
  - `ApiFunction`'s only environment change was `APP_VERSION` `6ea98e1` → `1f71ecf`.
- The user answered `y` at 07:55:49Z. The stack reached `UPDATE_COMPLETE` by 07:56:34Z.
- Migrate: `applied` was empty and 001–018 were skipped; seeds were skipped (`APP_ENV=production`), `app_role` synced, and provider bootstrap was already applied.

### Frontend (08:08:02–08:08:19Z)

- `npm ci` installed from the lockfile:
  - `xlsx` 0.20.3 (the tarball's SHA-256 matched the record);
  - `react-router-dom` 6.30.6;
  - `postcss` 8.5.33.
- The production audit then read 7 entries (see "Accepted advisories"). The user accepted the three new ones before this step.
- The stack showed "No changes to deploy". The iCloud-copy check passed.
- The S3 sync uploaded the new bundle and deleted the old `index-DJ0EAJZ3.js`. The CloudFront `/*` invalidation was created.
- The site served `assets/index-C9IYWjYA.js`. `content-security-policy-report-only` was unchanged, as was HSTS.

### Go (08:08–08:27Z)

| Item | Result |
|---|---|
| Health | `{"status":"ok","db":"ok","version":"1f71ecf"}` |
| `hardening --strict` | Exit 0. Differs from the baseline only by time: `stale-sessions` expired-over-7-days 8 → 9, and `last-retention-run` age. |
| `tenancy-preflight` | Exit 0. Every count matches the baseline. `demo-identities` lists 2 rows instead of 3: the dropped row is the operator's own Voluntari Academy director identity. It was never a demo account and is not disabled. PR #30 (`b92f206`) moved the check from an inline address list to the 014 move log's disabled list. That commit said production output would not change; it did, and the new output is the correct one. Not a data change. |
| `verify-db.sh golive` | Both schools answer `ok`. Voluntari Academy: 2 runs scored, 3 students, 1 active driver with a PIN. Msingi Bora: no runs in the window, 8 students, 4 placeholder drivers, none ever signed in. |
| `clear-school.sh dry-run` | Voluntari Academy (08:09:58–08:10:07Z): `committed: false`. Counts came back for every listed table: 5 accounts, all `delete`, with masked emails, and the warning "no director kept", as expected with no `--keep`. The `golive` answer read straight after was identical, so nothing was deleted. The output is not in `infra/.state`, so it cannot stand in for U7's own dry run. |
| 120-row import | A synthetic `.xlsx` (pins included, placeholder contacts) in the director's browser. Three `POST /api/students/bulk/validate`, all 200, at 08:23:13Z, one after another (50, 50, 20; Lambda 30, 19 and 19 ms). Triage: "120 located · 0 to confirm · 0 not located". The dialog was closed with **Done**: no commit was sent, and the school still lists 3 students. |
| Timed 50-row validate against the production geocoder | 50 real Nairobi-area places with no pins: one validate, 200, **Lambda 12,258 ms**. It stopped at the 12 s deadline as designed, with no error. Triage: **17 located · 0 to confirm · 33 not located**, and the 33 read "Not checked in time". Google answers about 0.7 s per address, called one after another, so a 50-row chunk of unpinned addresses cannot finish. See "Findings". |
| Test driver PIN sign-in | Done by the user on the phone at 08:26:46Z: `POST /api/auth/pin-login` 200. Voluntari Academy's `last_pin_sign_in_at` moved from 2026-11-30 12:59:02Z to 2026-12-02 08:26:46Z. |
| Demo admin | Cannot sign in: `tenancy-post-move` `disabled-identities` shows it disabled. A Msingi Bora `clear-school` dry run (rolled back; `golive` identical after) shows it still holds an active director membership at Msingi Bora, as before this deploy. U9's Msingi Bora clear removes it, so the plan's "holds no active membership" half of this item is met by U9, not U5. |
| Errors and alarms | 0 `ERROR`/`Traceback`/timeout lines in the three functions since 07:55Z. Alarms 18 of 18 `OK` (af-south-1), 4 of 4 `OK` (us-east-1). |

### Findings

- **Bulk geocoding throughput.**
  - **What happens:** with the production geocoder, one 50-row validate of unpinned addresses locates about 17 rows before the 12 s deadline. The rest come back "Not checked in time" and import without a pin, or get placed by hand.
  - **Why it matters:** this is safe, but a real school list would arrive about two-thirds unpinned.
  - **Fixed the same day** by `release/2.1` (below), on the user's go.
- **The npm audit drifts between certification and the deploy:** three advisories appeared overnight. Re-run `npm audit --omit=dev` on the deploy day before the frontend step, as this deploy did.
- **The test files are synthetic and nothing was imported.** The `example.com` addresses and `+2547000000xx`-style placeholder numbers were never sent anything.

### After it

- Testers and Kuumbai: close the app completely and reopen it. The new backend refuses a bulk commit from a tab opened before this deploy ("This page is out of date…").
- The rollback window is open until the first Voluntari test run on 7 December:
  - redeploy `release/1b.1`, then `release/1b`;
  - no `clear-school` apply has run, so a redeploy loses nothing.

## Release 2.1 (deployed 2026-12-02)

- **Change:** the import dialog checks 10 rows per validate instead of 50 (`VALIDATE_CHUNK_ROWS`). The server caps are unchanged (50 per check, 500 per commit). Frontend only: the backend's one change is a comment, so it was not redeployed and health still reports `1f71ecf`.
- **Code:** PR #33 (`340fcf9`), merged 2026-12-02 08:45:39Z as `c4bde41`, tree identical. Tag `release/2.1` = `c4bde41`, replacing `release/2` for the frontend.
- **Tests:**
  - the dialog test was changed first and seen failing (twelve 10-row checks, row 51 opening chunk 6 and row 101 chunk 11), then passed;
  - `scripts/certify.sh` from a freshly reset seed exited 0 at 08:43Z: backend unit 1098 passed, integration 697 passed, typecheck clean, vitest 500 passed, build passes, Playwright 111 passed (5.8 min).
- **Before the deploy:** `npm ci`. `npm audit --omit=dev` showed the same 7 entries as Release 2's accepted list, and nothing new.
- **Frontend deploy:** 08:46:02–08:46:20Z. "No changes to deploy", sync, invalidation. The site serves `assets/index-B1XsHG3u.js`; `index-C9IYWjYA.js` was removed.
- **Go**, in the director's browser after a reload onto the new bundle:

  | Item | Result |
  |---|---|
  | 50 real Nairobi-area addresses, no pins | Five validates, 200, Lambda 6,607 / 6,099 / 7,271 / 6,536 / 6,838 ms (about 34 s in all). Triage: **50 located** · 0 to confirm · 0 not located, with no "Not checked in time". |
  | 120-row file with pins | Twelve validates, 200, 08:57:07–08:57:09Z (9–43 ms each). Triage: 120 located. |
  | Nothing imported | Closed with **Done**. No `POST /api/students/bulk`; the school still lists 3 students. |
  | Errors and alarms | 0 `ERROR`/`Traceback` lines. Alarms 18 of 18 `OK` (af-south-1), 4 of 4 `OK` (us-east-1). Health `1f71ecf`. |

- **Rollback:** redeploy the frontend from `release/2`, or both stacks from `release/1b.1` then `release/1b` as above.

## Release 2.2 (deployed 2026-12-03)

- **Why:** entry 2 of the onboarding rehearsal log (`docs/runbooks/go-live-msingi-bora.md`). Kuumbai's import stalled on "missing required field (name, grade, parent name)", which didn't say which field, and "invalid parent 1 phone" for a UK number.
- **Change:** the import's own row checks, which decide what the office reads, now:
  - name the blank fields ("grade is missing");
  - quote a refused phone or email, saying a phone must be a Kenyan mobile;
  - say the listed rows are left out, and to fix the file and choose it again.

  The dialog's intro and the admin guide state the phone rule. Frontend only: the server's messages are unchanged, nothing on the backend was redeployed, and health still reports `1f71ecf`.
- **Code:** PR #35 (`89eb752`), merged 2026-12-03 as `9225d89`, tree identical. Tag `release/2.2` = `9225d89`, replacing `release/2.1` for the frontend.
- **Tests:**
  - vitest 504 passed, 4 new: blank fields named, a UK mobile and a long cell quoted, Kenyan spreadsheet forms accepted, and the dialog sending only the good row;
  - `scripts/certify.sh`: backend unit 1098, integration 697, typecheck, vitest 504 and build all passed. Playwright had 110 of 111: `driver-pings.spec.ts:405` failed with `socket hang up` on the local API during a login, in a flow this change doesn't touch;
  - after a seed reset, the full Playwright suite passed 111 of 111 (5.9 min), and the seed was reset again.
- **Before the deploy:** `npm ci`. `npm audit --omit=dev` lists the same 7 packages as the accepted list. `websocket-driver` now lists one more related advisory, with the same reasoning: the built bundle holds no `websocket-driver`, `faye-websocket` or `@grpc` code (searched 2026-12-03). The user accepted it before the deploy.
- **Frontend deploy:** 12:17:44–12:18:01Z. "No changes to deploy", sync, invalidation. The site serves `assets/index-CT8heRw4.js`, which holds the new wording and no "missing required field"; `index-B1XsHG3u.js` was removed.
- **Go**, in the director's browser after reopening the app, with the 3-row synthetic file (one good row with coordinates, one UK mobile, one blank grade):

  | Item | Result |
  |---|---|
  | Row errors | 2, under "These rows are left out…": the UK number quoted as not a Kenyan mobile, and "grade is missing". Seen by the user. |
  | Check | One `POST /api/students/bulk/validate` at 12:21:52Z, 200, 21 ms. Triage: 1 located. |
  | Nothing imported | Closed with **Done**. No `POST /api/students/bulk`; the school still lists 3 students. |
  | Errors and alarms | 0 `ERROR`/`Traceback` lines since the deploy. Alarms 18 of 18 `OK` (af-south-1) and 4 of 4 `OK` (us-east-1). Health `1f71ecf`. |

- **Rollback:** redeploy the frontend from `release/2.1`.
