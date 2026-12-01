"""infra/scripts/clear-school.sh (go-live plan U3) against a fake `aws`
(tests/core/fake_cli.py) — no AWS call is ever made.

A dry run sends the school and keep list to the migrate function in
af-south-1 with no CLI read timeout and one attempt, saves the raw answer and
prints it. An apply sends the SAVED dry run's keep list, counts and digest
with the snapshot name, and is refused before anything is invoked (exit 6)
unless no newer successful dry run of the school sits in the state directory
and the snapshot is manual, `available`, of the stack's `Database` instance,
newer than the dry run and at most 60 minutes old; without a snapshot name it
is a usage error (exit 2). Before invoking, an apply prints the saved dry
run's school, keep list, fates and row totals; when its invoke fails or the
answer is not a JSON object, it says the apply may have committed. A refusal
answer exits 3, a migrate function on a scratch restore exits 5 before
invoking, whatever ALLOW_VERIFY_TARGET_MISMATCH says. Printed output never
carries a full email or a 12-digit account id; saved evidence is never
overwritten.
"""

import json
from datetime import UTC, datetime, timedelta

import pytest

from tests.core.fake_cli import (
    DB_ENDPOINT,
    MIGRATE_FN,
    SCRATCH_ENDPOINT,
    VERIFY_URL_PASSWORD,
    FakeCli,
    database_url,
)

SCRIPT = "infra/scripts/clear-school.sh"
SCHOOL = "5cae0000-0000-0000-0000-00000000c1ea"
INSTANCE = "saferide-backend-database-1a2b3c4d"
SNAPSHOT = "saferide-pre-clear-20261203"
# The snapshot must be at most 60 minutes old when the script runs, so every
# instant is relative to the clock: the dry run 30 minutes ago, the snapshot 10.
NOW = datetime.now(UTC)


def ago(minutes: float) -> str:
    return (NOW - timedelta(minutes=minutes)).isoformat()


DRY_AT = ago(30)
COUNTS = {"school": {"live_runs": 21, "run_stops": 84}, "accounts": {"app_users": 12},
          "elsewhere": {"live_admin_audit.actor_id": 0, "live_admin_audit.support_session_id": 2}}
DIGEST = "d" * 64
LINE = {"short_id": "1a2b3c4d", "role": "parent", "email": "p***@e***.org", "fate": "delete"}
MAY_HAVE_COMMITTED = (
    "The apply may have committed. Run a dry run for this school: zeros mean it did."
    " Do not re-run the apply until you know."
)


def dry_answer(**overrides):
    answer = {
        "status": "ok", "action": "clear-school", "mode": "dry-run", "committed": False,
        "school": {"id": SCHOOL, "name": "Test School"}, "generated_at": DRY_AT,
        "keep_user_ids": ["9f8e7d6c"], "counts": COUNTS, "digest": DIGEST,
        "accounts": [LINE], "warnings": [],
    }
    answer.update(overrides)
    return answer


def snapshot(**overrides):
    entry = {
        "DBSnapshotIdentifier": SNAPSHOT, "DBInstanceIdentifier": INSTANCE,
        "SnapshotType": "manual", "Status": "available",
        "SnapshotCreateTime": ago(10),
    }
    entry.update(overrides)
    return entry


@pytest.fixture
def fake(tmp_path):
    cli = FakeCli(tmp_path, stubs=("aws",))
    cli.world["stack"] = {"status": "UPDATE_COMPLETE",
                          "outputs": {"MigrateFunctionName": MIGRATE_FN, "DbEndpoint": DB_ENDPOINT}}
    cli.world["lambda_config"] = {MIGRATE_FN: {"DATABASE_URL": database_url()}}
    cli.world["stack_resources"] = {"Database": INSTANCE}
    cli.world["db_snapshots"] = {SNAPSHOT: snapshot()}
    cli.world["lambda"] = {MIGRATE_FN: {"payload": dry_answer(), "function_error": None}}
    return cli


@pytest.fixture
def saved(tmp_path):
    """The confirmed dry run, as the operator saved it."""
    path = tmp_path / "dry-run.json"
    path.write_text(json.dumps(dry_answer()), encoding="utf-8")
    return path


def _answer(fake, payload, function_error=None):
    fake.world["lambda"] = {MIGRATE_FN: {"payload": payload, "function_error": function_error}}


def _run(fake, *args, **env):
    result = fake.run(SCRIPT, *args, **env)
    assert list(fake.tmpdir.iterdir()) == []  # the work files are removed
    for text in (VERIFY_URL_PASSWORD, "postgresql://", "000000000000"):
        assert text not in result.stdout and text not in result.stderr
    return result


def _invokes(fake):
    return [call for call in fake.calls("aws") if call[:2] == ["lambda", "invoke"]]


def _invoke_env(fake) -> dict:
    """The AWS_* environment the one invoke ran with."""
    [env] = [env for call, env in zip(fake.calls("aws"), fake.call_envs("aws"), strict=True)
             if call[:2] == ["lambda", "invoke"]]
    return env


def _sent(fake) -> dict:
    [invoke] = _invokes(fake)
    assert invoke[invoke.index("--function-name") + 1] == MIGRATE_FN
    assert invoke[invoke.index("--region") + 1] == "af-south-1"
    assert invoke[invoke.index("--cli-read-timeout") + 1] == "0"
    # One attempt: the CLI never re-sends the invoke.
    env = _invoke_env(fake)
    assert env["AWS_MAX_ATTEMPTS"] == "1" and env["AWS_RETRY_MODE"] == "standard"
    return json.loads(invoke[invoke.index("--payload") + 1])


def _state(fake, name, answer):
    """An answer saved in the script's state directory (infra/.state)."""
    path = fake.repo / "infra" / ".state" / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(answer if isinstance(answer, str) else json.dumps(answer), encoding="utf-8")
    return path


def _apply(fake, saved, tmp_path, *extra):
    return _run(fake, "apply", SCHOOL, "--from", str(saved), "--snapshot", SNAPSHOT,
                "--out", str(tmp_path / "apply.json"), *extra)


# --- the dry run -----------------------------------------------------------------


def test_a_dry_run_sends_the_school_and_keep_list_and_saves_the_raw_answer(fake, tmp_path):
    out = tmp_path / "evidence" / "dry.json"
    result = _run(fake, "dry-run", SCHOOL, "--keep", "9f8e7d6c, 0a1b2c3d", "--out", str(out))
    assert result.returncode == 0, result.stderr
    assert _sent(fake) == {"action": "clear-school", "mode": "dry-run", "school_id": SCHOOL,
                           "keep_user_ids": ["9f8e7d6c", "0a1b2c3d"]}
    assert json.loads(out.read_text(encoding="utf-8")) == dry_answer()
    assert oct(out.stat().st_mode & 0o777) == "0o600"
    assert json.loads(result.stdout) == dry_answer()
    assert f"answer saved in {out}" in result.stderr
    # A dry run never reads snapshots or the stack's instance.
    assert not [c for c in fake.calls("aws") if c[:1] == ["rds"]]


def test_a_dry_run_without_out_saves_under_the_state_directory(fake):
    result = _run(fake, "dry-run", SCHOOL)
    assert result.returncode == 0, result.stderr
    [saved] = list((fake.repo / "infra" / ".state").glob("clear-school-dry-run-5cae0000-*.json"))
    assert json.loads(saved.read_text(encoding="utf-8"))["digest"] == DIGEST


def test_an_existing_out_file_is_never_overwritten(fake, saved):
    before = saved.read_text(encoding="utf-8")
    result = _run(fake, "dry-run", SCHOOL, "--out", str(saved))
    assert result.returncode == 2
    assert "never overwritten" in result.stderr
    assert saved.read_text(encoding="utf-8") == before
    assert not _invokes(fake)


@pytest.mark.parametrize("args", [
    (), ("dry-run",), ("wipe", SCHOOL), ("dry-run", "--keep", "x"),
    ("dry-run", SCHOOL, "--keep"), ("dry-run", SCHOOL, "--force", "1"),
    ("dry-run", SCHOOL, "--snapshot", SNAPSHOT),
])
def test_usage_errors_exit_two_without_invoking(fake, args):
    result = _run(fake, *args)
    assert result.returncode == 2
    assert "usage:" in result.stderr
    assert not _invokes(fake)


def test_a_refusal_answer_exits_three_after_printing(fake, tmp_path):
    _answer(fake, {"status": "error", "action": "clear-school",
                   "reason": "the school has 1 open run(s); end them first"})
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 3
    assert json.loads(result.stdout)["status"] == "error"
    assert "open run" in result.stderr


def test_a_function_error_exits_one_and_masks_the_account_id(fake, tmp_path):
    _answer(fake, {"errorMessage": "denied for arn:aws:rds:af-south-1:123456789012:db:x",
                   "errorType": "RuntimeError"}, function_error="Unhandled")
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 1
    assert "123456789012" not in result.stderr
    assert "af-south-1:************:db:x" in result.stderr


def test_a_full_email_in_an_answer_is_masked_in_the_printout(fake, tmp_path):
    leaked = dict(LINE, email="jane.doe@example.org")
    _answer(fake, dry_answer(accounts=[leaked, LINE]))
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 0, result.stderr
    assert "jane.doe@example.org" not in result.stdout
    emails = [line["email"] for line in json.loads(result.stdout)["accounts"]]
    assert emails == ["j***@e***.org", "p***@e***.org"]
    # The uuids and the digest are printed untouched.
    assert json.loads(result.stdout)["school"]["id"] == SCHOOL


def test_a_migrate_function_on_a_scratch_restore_exits_five_without_invoking(fake, tmp_path):
    fake.world["lambda_config"][MIGRATE_FN]["DATABASE_URL"] = database_url(SCRATCH_ENDPOINT)
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 5
    assert f"not invoking clear-school: the migrate function {MIGRATE_FN}" in result.stderr
    assert "the verify function" not in result.stderr
    assert not _invokes(fake)


@pytest.mark.parametrize("mode", ["dry-run", "apply"])
def test_the_restore_rehearsals_waiver_never_applies_to_a_clear(fake, saved, tmp_path, mode):
    """An ALLOW_VERIFY_TARGET_MISMATCH=1 left exported from a restore
    rehearsal must not point a clear at the scratch database."""
    fake.world["lambda_config"][MIGRATE_FN]["DATABASE_URL"] = database_url(SCRATCH_ENDPOINT)
    args = ["--from", str(saved), "--snapshot", SNAPSHOT] if mode == "apply" else []
    result = _run(fake, mode, SCHOOL, *args, "--out", str(tmp_path / "out.json"),
                  ALLOW_VERIFY_TARGET_MISMATCH="1")
    assert result.returncode == 5, result.stderr
    assert "not invoking clear-school" in result.stderr
    assert "No waiver applies to a clear" in result.stderr
    assert "WARNING" not in result.stderr and "reads it anyway" not in result.stderr
    assert not _invokes(fake)
    assert not (tmp_path / "out.json").exists()


def test_a_stack_without_the_migrate_function_exits_one(fake, tmp_path):
    del fake.world["stack"]["outputs"]["MigrateFunctionName"]
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 1
    assert "MigrateFunctionName not found" in result.stderr
    assert not _invokes(fake)


# --- the apply -------------------------------------------------------------------


def test_an_apply_sends_the_saved_dry_runs_expectation_and_the_snapshot(fake, saved, tmp_path):
    _answer(fake, dry_answer(mode="apply", committed=True, snapshot=SNAPSHOT, job_run_id=7))
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 0, result.stderr
    assert _sent(fake) == {
        "action": "clear-school", "mode": "apply", "school_id": SCHOOL,
        "keep_user_ids": ["9f8e7d6c"], "expect": {"counts": COUNTS, "digest": DIGEST},
        "snapshot": SNAPSHOT,
    }
    [resource] = [
        c for c in fake.calls("aws") if c[:2] == ["cloudformation", "describe-stack-resource"]
    ]
    assert resource[resource.index("--logical-resource-id") + 1] == "Database"
    assert resource[resource.index("--stack-name") + 1] == "saferide-backend"
    [read] = [c for c in fake.calls("aws") if c[:2] == ["rds", "describe-db-snapshots"]]
    assert read[read.index("--db-snapshot-identifier") + 1] == SNAPSHOT
    assert read[read.index("--region") + 1] == "af-south-1"
    order = [c[:2] for c in fake.calls("aws")]
    assert order.index(["rds", "describe-db-snapshots"]) < order.index(["lambda", "invoke"])
    assert "a second dry run" in result.stderr
    # What is about to go, from the saved dry run, printed before the invoke.
    assert f"apply: school Test School ({SCHOOL}), from the dry run generated {DRY_AT}" in result.stderr
    assert "keep (short ids): 9f8e7d6c" in result.stderr
    assert "accounts: keep 0, keep-other-access 0, delete 1" in result.stderr
    assert "rows removed or blanked: school 105, accounts 12, elsewhere 2" in result.stderr
    assert MAY_HAVE_COMMITTED not in result.stderr


def test_an_apply_without_a_snapshot_name_exits_before_invoking(fake, saved, tmp_path):
    result = _run(fake, "apply", SCHOOL, "--from", str(saved), "--out", str(tmp_path / "a.json"))
    assert result.returncode == 2
    assert "needs --snapshot" in result.stderr
    assert not _invokes(fake)


def test_an_apply_without_the_saved_dry_run_or_with_keep_exits_before_invoking(
    fake, saved, tmp_path,
):
    no_from = _run(fake, "apply", SCHOOL, "--snapshot", SNAPSHOT)
    with_keep = _apply(fake, saved, tmp_path, "--keep", "9f8e7d6c")
    assert no_from.returncode == 2 and "needs --from" in no_from.stderr
    assert with_keep.returncode == 2 and "--keep belongs to the dry run" in with_keep.stderr
    assert not _invokes(fake)


@pytest.mark.parametrize("change,message", [
    ({"Status": "creating"}, "is not available yet"),
    ({"DBInstanceIdentifier": "saferide-restore-test"}, "belongs to instance"),
    ({"SnapshotCreateTime": ago(35)}, "not after the dry run"),
    ({"SnapshotCreateTime": DRY_AT}, "not after the dry run"),
    ({"SnapshotType": "automated"}, "is not a manual snapshot"),
    ({"SnapshotCreateTime": NOW.replace(tzinfo=None).isoformat()},
     "has no readable SnapshotCreateTime"),
])
def test_an_unusable_snapshot_exits_six_before_invoking(fake, saved, tmp_path, change, message):
    fake.world["db_snapshots"][SNAPSHOT] = snapshot(**change)
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert message in result.stderr
    assert not _invokes(fake)
    assert not (tmp_path / "apply.json").exists()


def test_a_missing_snapshot_exits_six_before_invoking(fake, saved, tmp_path):
    fake.world["db_snapshots"] = {}
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert "DBSnapshotNotFound" in result.stderr
    assert not _invokes(fake)


def test_a_stack_without_its_database_resource_exits_six_before_invoking(fake, saved, tmp_path):
    fake.world["stack_resources"] = {}
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert "could not read the Database instance" in result.stderr
    assert not _invokes(fake)


@pytest.mark.parametrize("content,message", [
    ("not json", "cannot be read as JSON"),
    (json.dumps(dry_answer(school={"id": "5cae0000-0000-0000-0000-000000000002"})),
     "is for another school"),
    (json.dumps(dry_answer(mode="apply")), "is not a successful dry run"),
    (json.dumps({"status": "error", "action": "clear-school", "reason": "unknown school"}),
     "is not a successful dry run"),
    (json.dumps({"status": "ok", "checks": "golive"}), "is not a clear-school answer"),
    (json.dumps(dry_answer(digest=None)), "has no counts, digest or keep list"),
    (json.dumps(dry_answer(accounts=None)), "has no account list"),
    (json.dumps(dry_answer(generated_at="yesterday")), "has no readable generated_at"),
    (json.dumps(dry_answer(generated_at=NOW.replace(tzinfo=None).isoformat())),
     "has no readable generated_at"),
])
def test_an_unusable_saved_dry_run_exits_six_before_invoking(
    fake, saved, tmp_path, content, message,
):
    saved.write_text(content, encoding="utf-8")
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert message in result.stderr
    assert not _invokes(fake)


def test_the_school_argument_matches_the_saved_dry_run_in_any_case(fake, saved, tmp_path):
    _answer(fake, dry_answer(mode="apply", committed=True))
    result = _run(fake, "apply", SCHOOL.upper(), "--from", str(saved), "--snapshot", SNAPSHOT,
                  "--out", str(tmp_path / "apply.json"))
    assert result.returncode == 0, result.stderr


def test_a_snapshot_older_than_sixty_minutes_exits_six_before_invoking(fake, saved, tmp_path):
    saved.write_text(json.dumps(dry_answer(generated_at=ago(120))), encoding="utf-8")
    fake.world["db_snapshots"][SNAPSHOT] = snapshot(SnapshotCreateTime=ago(61))
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert "more than 60" in result.stderr
    assert "take a fresh snapshot right before the apply" in result.stderr
    assert not _invokes(fake)
    assert not (tmp_path / "apply.json").exists()


# --- a superseded dry run ----------------------------------------------------------


def test_a_newer_dry_run_of_the_school_supersedes_the_saved_one(fake, saved, tmp_path):
    newer = _state(fake, "clear-school-dry-run-5cae0000-later.json",
                   dry_answer(generated_at=ago(5), digest="e" * 64))
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 6
    assert "is superseded by a newer dry run of this school" in result.stderr
    assert str(newer) in result.stderr
    assert "nothing was invoked" in result.stderr
    assert not _invokes(fake)
    assert not (tmp_path / "apply.json").exists()


def test_only_a_newer_successful_dry_run_of_the_same_school_supersedes(fake, saved, tmp_path):
    other_school = {"id": "5cae0000-0000-0000-0000-000000000002", "name": "Other"}
    _state(fake, "older.json", dry_answer(generated_at=ago(45)))
    _state(fake, "other-school.json", dry_answer(generated_at=ago(5), school=other_school))
    _state(fake, "refused.json", dry_answer(generated_at=ago(5), status="error"))
    _state(fake, "applied.json", dry_answer(generated_at=ago(5), mode="apply"))
    _state(fake, "migrate-out.json", "not json")
    _state(fake, "saved-copy.json", saved.read_text(encoding="utf-8"))
    _answer(fake, dry_answer(mode="apply", committed=True))
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 0, result.stderr
    assert len(_invokes(fake)) == 1


def test_the_saved_dry_run_may_sit_in_the_state_directory(fake, tmp_path):
    inside = _state(fake, "clear-school-dry-run-5cae0000-confirmed.json", dry_answer())
    _answer(fake, dry_answer(mode="apply", committed=True))
    result = _apply(fake, inside, tmp_path)
    assert result.returncode == 0, result.stderr


# --- an apply whose outcome is unknown -------------------------------------------


def test_a_failed_apply_invoke_says_the_apply_may_have_committed(fake, saved, tmp_path):
    _answer(fake, None)
    fake.world["lambda"][MIGRATE_FN]["cli_error"] = {
        "exit": 255, "message": "Connection was closed before we received a valid response",
    }
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 255
    assert MAY_HAVE_COMMITTED in result.stderr
    assert "no answer was read" in result.stderr
    assert not (tmp_path / "apply.json").exists()
    assert len(_invokes(fake)) == 1  # sent once, never retried by the script
    env = _invoke_env(fake)
    assert env["AWS_MAX_ATTEMPTS"] == "1" and env["AWS_RETRY_MODE"] == "standard"


def test_a_failed_apply_invoke_keeps_what_it_wrote(fake, saved, tmp_path):
    _answer(fake, None)
    fake.world["lambda"][MIGRATE_FN]["cli_error"] = {
        "exit": 255, "message": "Read timeout on endpoint URL", "partial": '{"status": "ok"',
    }
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 255
    assert MAY_HAVE_COMMITTED in result.stderr
    assert f"saved in {tmp_path / 'apply.json'}" in result.stderr
    assert (tmp_path / "apply.json").read_text(encoding="utf-8") == '{"status": "ok"'


@pytest.mark.parametrize("raw", ["Internal Server Error", '"done"'])
def test_an_apply_answer_that_is_not_a_json_object_may_have_committed(fake, saved, tmp_path, raw):
    fake.world["lambda"] = {MIGRATE_FN: {"raw": raw, "function_error": None}}
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 3
    assert "not a JSON object" in result.stderr
    assert MAY_HAVE_COMMITTED in result.stderr
    assert (tmp_path / "apply.json").read_text(encoding="utf-8") == raw


def test_an_apply_function_error_may_have_committed(fake, saved, tmp_path):
    _answer(fake, {"errorMessage": "Task timed out after 300.00 seconds"}, function_error="Unhandled")
    result = _apply(fake, saved, tmp_path)
    assert result.returncode == 1
    assert MAY_HAVE_COMMITTED in result.stderr


def test_a_failed_dry_run_invoke_does_not_warn_of_a_commit(fake, tmp_path):
    _answer(fake, None)
    fake.world["lambda"][MIGRATE_FN]["cli_error"] = {"exit": 255, "message": "Connection reset"}
    result = _run(fake, "dry-run", SCHOOL, "--out", str(tmp_path / "dry.json"))
    assert result.returncode == 255
    assert MAY_HAVE_COMMITTED not in result.stderr
    assert not (tmp_path / "dry.json").exists()
    assert _invoke_env(fake)["AWS_MAX_ATTEMPTS"] == "1"
