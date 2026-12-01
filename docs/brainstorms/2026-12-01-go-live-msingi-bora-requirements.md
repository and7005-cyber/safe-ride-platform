---
date: 2026-12-01
topic: go-live-msingi-bora
---

# Go-Live for Msingi Bora on 4 January 2027 — Requirements

## Executive Summary

Msingi Bora, the pilot school, becomes the first paying customer on Monday 4 January 2027. That is its first route day with real children. Today production still holds pilot placeholders, the hardening plan's Release 2 has not started, and no one has run a sustained test of a full school day.

The path:
- **Release 2, cut down:** the safe spreadsheet import and the package upgrades that have fixes. Live by Thursday 3 December.
- **The rehearsal:** Kuumbai sets up Voluntari Academy, the test school, from the provider console, exactly as it will set up Msingi Bora.
- **The test:** two people test there from 7 to 18 December against five go checks: 10 clean runs, no missed alerts, sign-ins working every day, the bus on the map, and the onboarding done correctly.
- **Msingi Bora:** every fake record is deleted, Kuumbai loads the real data, and drivers and parents are set up over the holidays.
- **Readiness:** a check on Wednesday 30 December decides go.

**Main trade-off:** removing Firebase, enforcing the content-security policy and adding GitHub checks wait until after go-live. In exchange, the test runs on the exact build that goes live.

**Effort and risk:** effort is high in calendar terms (three parallel tracks in five weeks) and low in code (one small release). The risk sits outside the code: paperwork, real data arriving on time, and the one-time deletes in production.

**Cost:** no new paid resources. Real use adds per-request cost within the existing SafeRide budget of USD 100 a month.

**Asks of Kuumbai this week:**
- ODPC registration filed and the contract with its data-processing agreement signed by Friday 11 December.
- The privacy and terms text: by Wednesday 2 December to ship in Release 2, and by Friday 11 December at the latest.
- Msingi Bora's real data by Friday 11 December.

A no-go on 30 December means the school runs its first week on paper and switches to the app on Monday 11 January.

---

## Charts and Diagrams

```mermaid
gantt
  title Path to Msingi Bora's first route day
  dateFormat YYYY-MM-DD
  axisFormat %d %b
  excludes weekends, 2026-12-25, 2027-01-01
  section Release 2
  Build, certify, review            :r2a, 2026-12-01, 2d
  Release 2 live                    :milestone, r2m, 2026-12-03, 0d
  Sign-up-only legal release (if text is late) :r21, 2026-12-14, 3d
  section Voluntari Academy (test school)
  Clear the test school             :vc, 2026-12-03, 1d
  Kuumbai rehearses onboarding      :vr, 2026-12-04, 1d
  Test runs (10 clean needed)       :vt, 2026-12-07, 10d
  Test go or no-go                  :milestone, vg, 2026-12-18, 0d
  section Msingi Bora
  Paperwork signed, real data in hand :mp, 2026-12-01, 9d
  Remove fake records               :mr, 2026-12-09, 2d
  Kuumbai loads real data           :ml, 2026-12-14, 5d
  Drivers briefed, parents sign up  :ms, 2026-12-21, 6d
  Readiness check                   :milestone, mc, 2026-12-30, 0d
  First route day                   :milestone, mf, 2027-01-04, 0d
  section Freeze
  Code freeze (incident fixes only) :fz, 2026-12-21, 2027-01-04
```

The three tracks run in parallel and meet at the readiness check. Weekends, Christmas Day and New Year's Day are excluded.

```mermaid
flowchart TB
  A[Release 2 live by Thu 3 Dec] --> B[Voluntari Academy cleared]
  B --> C[Kuumbai sets up Voluntari from the provider console]
  C --> D{"Go checks met by Fri 18 Dec?"}
  D -- no --> D2[Fix, redeploy, keep testing]
  D2 --> D
  D -- yes --> G
  P[Paperwork signed and real data in hand by Fri 11 Dec] --> E
  R[Msingi Bora fake records and demo admin removed] --> E
  E["Kuumbai loads Msingi Bora's real data"] --> F["Drivers briefed with code and PIN, parents sign up"]
  F --> G{Readiness check Wed 30 Dec}
  G -- go --> H[First route day Mon 4 Jan]
  G -- no-go --> I[Paper first week, app from Mon 11 Jan]
```

The flowchart shows the gates. The test decides whether the build is fit: 10 clean runs with the last 4 on the final build, no missed alert, sign-ins working every day, the bus on the map, and every onboarding step correct. The readiness check decides whether the school is ready.

---

## Detailed Discussion

### Problem Frame

Releases 1a and 1b of the production-hardening plan are live, and so is migration 018. Alarms, backups, a restore rehearsal, parent recovery by email and school-bound driver PINs are all in place. What has not happened is a sustained, realistic school day. September–October traffic showed the pilot was not using the app daily, and every production run since has been a deploy-day check.

Production still carries the pilot's placeholders. Msingi Bora has 4 driver accounts nobody holds and 8 students and 8 parents from the pilot. It also has 2 buses, 4 routes, 4 fleet plans, 21 past runs and 70 audit entries. The seeded demo admin login from June still exists. Voluntari Academy, the user's test school, carries its own history of 6 runs and 56 audit entries. A paying school should not open its console to someone else's test data, and the readiness check cannot tell real drivers from placeholders.

The hardening plan's Release 2 was planned for 18 December with a freeze on 19 December. That leaves no time to test it before the holidays. Its parts differ in urgency:
- **Firebase removal:** production does not load the vulnerable Firebase code at all.
- **The spreadsheet parser:** it has known flaws with no fix, and Kuumbai will import real school files through it.
- **The legal surfaces:** they depend on text that has not been approved.

Kenyan Term 1 starts on Monday 4 January. Christmas and New Year fall in the last two working weeks.

### Actors

- A1. Operator (the user): approves every deploy and production delete, and plays the office (director) during the test.
- A2. Test colleague: plays the driver or the parent during the test, on their own phone.
- A3. Kuumbai Kenya, the provider: onboards both schools from the provider console. It also gives the drivers' GPS briefing and hands over to the office.
- A4. Msingi Bora office (director, coordinator): receives the school at handover and runs it from term start.
- A5. Msingi Bora drivers: set up their phones with the driver code and their PIN.
- A6. Msingi Bora parents: sign up, verify their email and follow the bus.
- A7. The agent: builds and certifies Release 2, prepares and verifies the deletes, runs the read-only checks and writes the records.

### Key Flows

- F1. Ship Release 2
  - **Trigger:** today.
  - **Actors:** A1, A7.
  - **Steps:** build the safe import and the package upgrades; certify; review; tag; deploy backend and frontend through the existing gates on the user's go; smoke.
  - **Outcome:** Release 2 live by Thu 3 Dec.
  - **Covered by:** R1–R5.
- F2. Rehearse onboarding on the test school
  - **Trigger:** Release 2 live.
  - **Actors:** A1, A3, A7.
  - **Steps:** clear Voluntari Academy's history and set-up records; Kuumbai steps in and sets the school up from the guides alone (buses, routes and stops, student import, parents, a driver with a PIN, the driver code); every step that needed help is fixed in the guide or the app before Msingi Bora.
  - **Outcome:** a test school set up the way Msingi Bora will be.
  - **Covered by:** R6–R8, R16.
- F3. A test day
  - **Trigger:** a weekday from 7 to 18 Dec.
  - **Actors:** A1, A2.
  - **Steps:** the driver signs in by PIN; morning run; afternoon run; the parent follows on Track and receives each alert; the office watches the Fleet Map; each run is scored against the clean-run definition and logged.
  - **Outcome:** a daily log toward the go checks.
  - **Covered by:** R9–R14.
- F4. Remove fake records
  - **Trigger:** Voluntari cleared (the same method, proven first).
  - **Actors:** A1, A7.
  - **Steps:** manual snapshot; list every row and account to be deleted; the user confirms the list; delete; verify counts; record.
  - **Outcome:** Msingi Bora has its school record, codes and real staff logins, and nothing else.
  - **Covered by:** R15–R20.
- F5. Onboard Msingi Bora
  - **Trigger:** paperwork signed and real data in hand.
  - **Actors:** A3, A4, A5, A6.
  - **Steps:** Kuumbai loads the real data as rehearsed; regenerates the driver code; briefs each driver and hands over code and PIN; the office invites parents, who sign up and verify; the readiness check runs on 30 Dec.
  - **Outcome:** go or no-go for 4 Jan.
  - **Covered by:** R21–R28.

### Key Decisions

- **Release 2 is cut to the safe spreadsheet import and the package upgrades with available fixes.** Kuumbai will import real school files, and the current parser has known flaws with no fix. The upgrades close the fixable findings, among them two of `react-router`'s open-redirect issues, one of which can lead to cross-site scripting. Two more need react-router 7 and wait until after go-live: one applies only to server rendering, the other only to user-supplied redirect targets, which the app does not take. *Why:* this is the exposure a paying school actually meets. A smaller release can ship by 3 December and be tested for two full weeks.
- **Firebase removal, the content-security policy's enforcement and the GitHub checks move to after go-live.** The app loads only Firebase's app and messaging parts, and only when Firebase is configured, which production never is. So the 4 high audit findings in Firestore and gRPC are in code production never runs. The policy stays in report-only mode. *Why:* removing Firebase touches the push code just before a test whose go checks include alerts. The other two are protective but not customer-facing.
- **The test runs on the build that goes live.** Release 2 deploys before the first counted run. A fix during the test counts only if at least the last 4 of the 10 clean runs come after it. *Why:* the go checks only mean something on the code that will run on 4 January.
- **The onboarding rehearsal starts from an empty school.** Voluntari Academy keeps its school record, school code, driver code and director login. Its buses, routes, students, parent links, driver accounts and history go, so Kuumbai sets it up from nothing. *Why:* a rehearsal on a school that is already set up proves none of the onboarding steps.
- **Fake records are deleted, not hidden behind a fresh school record.** Msingi Bora keeps its school record and code and its real staff logins. Everything else from the pilot goes, including the run history, alerts, positions, incidents and audit entries. *Why:* the school should start term with nothing that isn't theirs. The deletion is recorded in the validation record, because the audit rows that would have shown the pilot go with it.
- **Parent sign-up waits for the privacy and terms text.** Parents are invited only once the privacy notice, the terms and the consent tick are live. Late text therefore delays the parents, not the drivers or the office. *Why:* the user chose consent from the first parent over the hardening plan's fallback of signing up without it.
- **A no-go means a paper first week, not a partial start.** On a no-go at the readiness check, Msingi Bora starts term on its current manual process and switches to SafeRide on Monday 11 January. *Why:* a half-working first morning costs the school's trust more than a planned one-week delay.
- **Kuumbai onboards from the provider console with director powers.** Every step is in the school's audit as "SafeRide". *Why:* the user chose it. It is also the only path that proves the provider guide before a paying school depends on it.
- **The freeze starts on Monday 21 December.** From then until 4 January only incident fixes cross it, using the existing incident-fix path. *Why:* the test ends on 18 December, and onboarding data work is not code.

### Requirements

**Release 2 (by Thursday 3 December)**

- R1. Bulk import reads `.xlsx` and `.csv` with a maintained parser, refuses `.xls`, and caps file size and row count, as in the hardening plan's U15.
- R2. Every fixable production-dependency finding is upgraded away. Only the Firebase chain and react-router's two version-7-only advisories remain, and the record lists them as accepted until Firebase removal and the react-router 7 upgrade.
- R3. Release 2 ships through the existing deploy gates: clean checkout, release tag, change-set review, open-runs guard, mail kept on, and a rollback target.
- R4. Privacy and terms with consent at sign-up ship in Release 2 only if the text is approved by Wednesday 2 December. Otherwise they ship as a sign-up-only release by Wednesday 16 December, so at least 4 clean runs follow it (R13); that needs the text by Friday 11 December.
- R5. Firebase removal, enforcing the content-security policy and the GitHub checks are scheduled for after go-live, with a target date in the Release 2 record.

**The internal test (Voluntari Academy, 7–18 December)**

- R6. Voluntari Academy is cleared to an empty school (Key Decisions) before Kuumbai's rehearsal, using the same method later used on Msingi Bora.
- R7. Kuumbai sets the test school up from the provider console using only the provider and admin guides: buses, routes and stops, a student import, parent emails, a driver with a PIN, and the driver code.
- R8. Every onboarding step that needed help, went wrong or differed from the guide is logged. It is fixed in the guide or the app before Msingi Bora's onboarding starts.
- R9. Two testers run the school on real roads: the driver on one phone and the parent on another, with the office on a computer.
- R10. A run is clean when all of the following hold:
  - the driver started it after a PIN sign-in that worked first time;
  - every stop was arrived at and every child has an outcome;
  - every alert the parent should get arrived on the parent's phone and in the feed;
  - the bus moved on the office's Fleet Map and the parent's Track for the whole run;
  - the driver ended the run;
  - no error line belongs to it.
- R11. Every test run is logged the same day with its score against R10 and the reason for any failure.
- R12. Sign-in works every test day for the driver (PIN), the parent and the office.
- R13. Test go: by Friday 18 December there are at least 10 clean runs, the last 4 after the final fix, with no missed alert and no failed onboarding step left unfixed.
- R14. A test no-go means a fix is deployed and testing continues. The go-live decision moves to the readiness check with the shortfall stated.

**Removing fake records**

- R15. A manual database snapshot is taken immediately before each delete.
- R16. Each delete is preceded by a list of what it will remove: rows per table per school, and accounts shown without their full email. The user confirms the list in chat, and nothing is deleted without that go.
- R17. Msingi Bora loses everything from the pilot except its school record, school code and real staff logins. That means its placeholder drivers, students, parents, buses, routes, fleet plans, runs, alerts, positions, incidents and audit entries.
- R18. An account is deleted only if it has no access left anywhere else. A parent or driver identity that also belongs to Voluntari Academy keeps its account and loses only its Msingi Bora links.
- R19. The seeded demo admin login is removed.
- R20. Counts after each delete match the confirmed list. The validation record holds the before and after counts, the snapshot name and the time.

**Onboarding Msingi Bora**

- R21. Kuumbai files ODPC registration and signs the contract and its data-processing agreement with Msingi Bora by Friday 11 December. No real child's data goes in before both are done.
- R22. Msingi Bora's real data reaches Kuumbai by Friday 11 December: buses, routes and stops, students, parent emails, and drivers with phone numbers.
- R23. Kuumbai loads the real data from the provider console the way it rehearsed (R7), between 14 and 18 December.
- R24. The driver code is regenerated before the real drivers receive it.
- R25. Every real driver is taken through the driver GPS briefing and receives the driver code and their PIN by name. Their phone is set up with the code first and the PIN second.
- R26. Parents are invited to sign up after the privacy and terms with consent are live.

**Readiness and go-live**

- R27. On Wednesday 30 December the readiness check confirms all of the following:
  - every real driver has signed in by PIN at Msingi Bora since onboarding, or has been contacted;
  - no driver is without a PIN;
  - parents are verified and linked, and the remaining ones have been reviewed with the office;
  - alarms are OK and the nightly retention run is healthy;
  - the certificates, the database storage and the maintenance window are clear of route days;
  - mail is on;
  - Release 2 and its record are complete.
- R28. A go on 30 December means Kuumbai confirms the first route day with the office. A no-go means a paper first week and the app from Monday 11 January.

### Acceptance Examples

- AE1. **Covers R4, R26.** **Given** the legal text is approved on 9 December, **when** Release 2 has already shipped without it, **then** a sign-up-only release ships by 16 December and parents are invited only after it is live.
- AE2. **Covers R10, R13.** **Given** 8 clean runs by 14 December and a fix deployed on 15 December, **when** 4 more clean runs follow on 15–17 December, **then** the test passes. **Given** only 2 clean runs follow the fix by 18 December, **then** the test is a no-go (R14).
- AE3. **Covers R10.** **Given** a run where the parent's drop-off alert reached the feed but not the phone, **then** the run is not clean and the cause is logged before the next run.
- AE4. **Covers R18.** **Given** a pilot parent account that is also linked to a Voluntari Academy student, **when** Msingi Bora is cleared, **then** the account keeps its Voluntari link and loses only its Msingi Bora links.
- AE5. **Covers R8.** **Given** Kuumbai could not attach parent emails during the student import without help, **then** the guide or the import is fixed and the step re-run on the test school before 14 December.
- AE6. **Covers R21, R23.** **Given** the data-processing agreement is not signed on 11 December, **then** no real data is loaded and the date of Msingi Bora's onboarding moves; the test continues.
- AE7. **Covers R4, R26, R28.** **Given** the legal text is approved on 22 December, **then** no parent is invited before the freeze ends. The readiness check is a no-go for parents, the school runs a paper first week, and the sign-up-only release ships in the week of 4 January.

### Success Criteria

- Msingi Bora's office opens its console on 4 January to its own buses, routes, students and drivers, and nothing from the pilot or the demo.
- The five go checks are met on the build that goes live: 10 clean runs, no missed alerts, daily sign-ins, the bus on the map, and the onboarding done correctly.
- Kuumbai onboarded the real school without the agent's help.
- Every deploy and delete is in a validation record that contains no account ID, personal email or driver name.

### Scope Boundaries

- **After go-live:** Firebase removal (U14), enforcing the content-security policy (U17), continuous integration (U19), and the Samsung Internet check that precedes U17.
- **Not in this plan:** Msingi Bora's sister school, hardware GPS trackers, billing, SMS or WhatsApp for parents, bulk import of buses, drivers or staff, and school offboarding or deletion features.
- **Not changed:** Voluntari Academy stays in production as the test school after go-live.

### Dependencies / Assumptions

- Kuumbai owns ODPC registration and the contract with its data-processing agreement, due Friday 11 December. Nobody has confirmed the state of the privacy and terms text or the real data, so both are treated as open.
- Kuumbai has working provider accounts with authenticator codes, and can give the rehearsal a working day on Friday 4 December.
- The two testers can drive or simulate realistic routes on 10 weekdays between 7 and 18 December.
- SES production access and mail stay on. The certificates were renewed to June 2027 (read 2026-12-01).
- Msingi Bora's 4 driver accounts are placeholders. Their PINs were given to no one on 2026-11-26 (Release 1b record).

### Outstanding Questions

**Deferred to Planning**

- How the one-time deletes run in production (a reviewed script through the existing migrate or verify path), and how they are proven on a restored copy first.
- Which fixable upgrades change behaviour and need extra checks (for example a `react-router` major version).
- Whether Msingi Bora's director and coordinator join the test's second week as the office.
- Which of Msingi Bora's staff logins are real people. The deletion list (R16) shows them, and the user marks any that are not.

### Sources

- `docs/plans/2026-11-16-001-feat-production-hardening-plan.md`: U14, U15, U17–U20, the freeze readiness check, and the incident-fix path.
- `docs/brainstorms/2026-11-16-production-hardening-requirements.md`: the legal and non-code workstreams.
- `docs/validation/2026-12-04-hardening-release-1b.md`: the placeholder drivers, the driver code and migration 018.
- `docs/user-manual/provider-guide.md`: school creation, stepping in and the handover. Also `docs/user-manual/admin-guide.md` (getting started, the driver code) and `docs/user-manual/driver-gps-briefing.md`.
- Production reads from 2026-11-30 and 2026-12-01: the school, account and record counts from the `tenancy-preflight` check set; `npm audit --omit=dev` (8 high, 5 moderate; 4 high in the Firebase chain); the certificate expiry dates.
