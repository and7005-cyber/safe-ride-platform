# Validation record — Release 2, the go-live cut

- **Status: not deployed.** This is the pre-deploy record. The deploy, Go and smoke sections are written on the day.
- **Plan:** `docs/plans/2026-12-01-001-feat-go-live-msingi-bora-plan.md`, U1–U5 (origin `docs/brainstorms/2026-12-01-go-live-msingi-bora-requirements.md`, R1–R5 and R29–R31).
- **Branch:** `feat/go-live-r2`, cut from `main` `f9cc68f`, which includes PR #30.
- **Rollback target:**
  - backend: `release/1b.1`, which tags `6ea98e1`, the live backend with migration 018;
  - frontend: `release/1b` (`634224a`).
  - Neither tag exists yet. Both are created and pushed on the user's go.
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

To be written on the deploy day.
