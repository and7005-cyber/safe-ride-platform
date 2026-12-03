# Validation: demo identities on the reserved .test domain

Date: 2026-12-01. Branch `claude/fervent-stonebraker-4abc95` (base `main` 03372c8). Not committed yet.

## Summary

Real mailbox addresses that served as the local demo parent and driver were removed
from the tracked tree. The demo accounts now use `parent@saferide.test` and
`driver@saferide.test` (reserved `.test` domain, RFC 6761), with ids, password
hashes and the PIN unchanged. Out of scope: `backend/app/verify_handler.py`
and `backend/app/core/tenancy.py`, which another branch changes. Production
data and behaviour are unaffected.

## Changes

| Area | Files | Change |
|---|---|---|
| Demo seeds | `backend/db/seeds/002_live_demo_seed.sql`, `003_local_snapshot.sql` | Parent and driver user rows, header comment, students' `parent_email` |
| Tests | 12 files in `backend/tests/integration/`, `frontend/tests/e2e/helpers.ts`, `parent-pending-link.spec.ts` | Sign in with the new demo logins; rehearsal fixture renamed |
| Agent notes | `agent-implementation-instructions.md` | Demo logins |
| Migration 014 | `backend/db/migrations/014_tenancy_data_move.sql` | `demo_disable` names the new demo addresses; dated "text only" amendment comment |
| Records | `docs/validation/2026-09-20-multi-tenant-release-{1,2,3}.md` | Addresses replaced with neutral wording; facts kept |

### Why editing applied migration 014 is safe

- Both trackers record migrations by file id only, with no checksum: the migrate
  Lambda (`public.saferide_migrations`, `migrate_handler._apply_dir`) and the local
  scripts (`saferide_local_migrations`). An applied file is never reopened.
- 014's act is unreachable outside its rehearsal: production exits on M (a
  `tenancy_move_log` 'move' row exists), local on L, fresh databases on E.
- The address production actually disabled is recorded in its move-log row.
- `tests/integration/test_data_move_rehearsal.py` runs the act against a
  scratch database. It now seeds and asserts the new driver address.

### VAPID subject default (approved by the owner 2026-12-01)

- `infra/backend/template.yaml` `VapidSubject` default changed from a personal
  `mailto:` to `https://saferidelive.co.ke`, an RFC 8292 `https:` subject that
  needs no mailbox. `py_vapid._check_sub` accepts it.
- No production effect today: `infra/scripts/deploy-backend.sh` passes
  `VapidSubject` from SSM `/saferide/vapid-subject` whenever that parameter
  exists, and it exists in af-south-1 (checked by metadata only; value not
  read). The default applies only if that parameter is removed.

## Validation

Local stack shared via `COMPOSE_PROJECT_NAME=safe-ride-platform`. The db config
hash matched the running container, so it was not recreated. `.venv` and
`backend/.env` were symlinked from the main checkout; `frontend/node_modules`
was an APFS clone.

| Check | Result |
|---|---|
| `git grep -n -I -E '@(gmail\.com\|yahoo\.it)'` excluding the two out-of-scope files | No matches |
| Template and deploy tests after the VAPID change (`tests/core/test_deploy_params.py`, `test_deploy_guards.py`, `test_backend_stack.py`, `test_metric_filters.py`, `test_frontend_stack.py`) | 172 passed. `cfn-lint` is not installed, so it did not run |
| `git diff --check` | Clean |
| `scripts/reset-local-db.sh` | Pass; seeded parent/driver are the `.test` addresses; 0 gmail/yahoo rows in `app_users` and `live_students` |
| `scripts/certify.sh` (exit 0) | Backend unit 1026 passed / 646 skipped (integration, gated). Integration 646 passed / 2 skipped (the two unconditional `@pytest.mark.skip` in `test_parent_feeds.py`, from July). Frontend typecheck clean; unit 470/470; production build OK; Playwright 111 passed (6.1 min). Canonical seed restored |
| DB after certify's final reseed | Demo parent/driver are `parent@saferide.test` / `driver@saferide.test` |

## Follow-on effects

- The shared local DB now carries the `.test` seed. Integration or e2e runs
  from a branch without this change need `scripts/reset-local-db.sh` from that
  branch first.
- Git history still contains the old addresses. Rewriting history is the
  owner's decision.
