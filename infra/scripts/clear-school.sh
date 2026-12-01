#!/usr/bin/env bash
# Clear one school's records and orphaned accounts through the migrate
# Lambda's guarded `clear-school` action (go-live plan U3, R29; the rules are
# in backend/app/dao/school_clear_dao.py). The database is private: this is
# the sanctioned door, invoked through IAM by the operator's admin identity.
# The action refuses every call after 2026-12-19 23:59:59 UTC.
#
# Usage:
#   infra/scripts/clear-school.sh dry-run <school-uuid> [--keep <id>[,<id>...]] [--out <file>]
#   infra/scripts/clear-school.sh apply   <school-uuid> --from <saved-dry-run.json> \
#       --snapshot <manual-snapshot-name> [--out <file>]
#
# A dry run deletes nothing. It answers the rows per table, the account list
# (masked emails, each account's fate) and a digest. --keep names the staff
# logins to keep: full user ids, or the 8-character short ids a dry run shows.
#
# An apply sends the SAVED dry run's keep list, counts and digest; the action
# commits only when it recomputes the same, so it removes what the dry run
# showed, or nothing. Before invoking, the script refuses unless the saved dry
# run is the newest successful dry run of the school in infra/.state, and the
# named snapshot is a manual snapshot, `available`, of the stack's own
# database instance (its `Database` resource), created after the saved dry
# run and at most 60 minutes ago. It then prints the saved dry run's school,
# keep list, account fates and row totals. Take the snapshot right before the
# apply, after the confirmed dry run:
#
#   aws rds create-db-snapshot --region af-south-1 --db-instance-identifier <instance> \
#     --db-snapshot-identifier <name>
#   aws rds wait db-snapshot-available --region af-south-1 --db-snapshot-identifier <name>
#
# The answer is saved raw to --out (default
# infra/.state/clear-school-<mode>-<school prefix>-<UTC time>.json; an existing
# file is never overwritten) and then printed. It carries masked emails only;
# the printout masks any full email and any 12-digit account id regardless.
#
# Before invoking, the script checks that the migrate function writes this
# stack's database (verify_target_guard, config.sh): a function left pointing
# at a scratch restore is never taken for production. The restore rehearsal's
# waiver (ALLOW_VERIFY_TARGET_MISMATCH=1) never applies here.
#
# The invoke is made once (AWS_MAX_ATTEMPTS=1): the CLI never re-sends it. When
# an apply's invoke fails, or its answer is not a JSON object, the apply may
# have committed: the script says so, and a dry run of the school tells (zeros
# mean it did). Never re-run the apply before knowing.
#
# Exit status:
#   0  the action answered status "ok"
#   1  the migrate function is missing, or failed (FunctionError)
#   2  usage, including an apply without --snapshot or --from, --keep on an
#      apply, or an --out file that already exists; nothing is invoked
#   3  the answer's status is not "ok" (a refusal: disarmed, unknown school, an
#      open run, a step-in, a keep id, counts that differ, a busy school), or
#      it is not a JSON object
#   5  the migrate function does not write this stack's database; nothing is
#      invoked
#   6  an apply refused before invoking: the saved dry run is unusable, for
#      another school, or superseded by a newer dry run of the school, or the
#      snapshot is missing, not manual, not available, of another instance,
#      not newer than the dry run, or more than 60 minutes old
#   other  the `aws lambda invoke` call itself failed: the AWS CLI's exit code
set -euo pipefail
source "$(dirname "${BASH_SOURCE[0]}")/config.sh"
export AWS_PAGER=""

USAGE="usage: $0 dry-run <school-uuid> [--keep <id>[,<id>...]] [--out <file>]
       $0 apply <school-uuid> --from <saved-dry-run.json> --snapshot <name> [--out <file>]"
usage() {
  echo "$USAGE" >&2
  exit 2
}

# AWS error text can quote an ARN; the account id never reaches the terminal.
mask() {
  python3 -c '
import re
import sys

text = sys.stdin.read()
sys.stdout.write(re.sub(r"(?<![0-9A-Za-z-])[0-9]{12}(?![0-9A-Za-z-])", "************", text))
'
}

MODE="${1:-}"
SCHOOL="${2:-}"
case "$MODE" in
  dry-run|apply) ;;
  *) usage ;;
esac
if [ -z "$SCHOOL" ] || [ "${SCHOOL#-}" != "$SCHOOL" ]; then
  usage
fi
shift 2
KEEP=""
OUT=""
FROM=""
SNAPSHOT=""
while [ "$#" -gt 0 ]; do
  [ "$#" -ge 2 ] || usage
  case "$1" in
    --keep) KEEP="$2" ;;
    --out) OUT="$2" ;;
    --from) FROM="$2" ;;
    --snapshot) SNAPSHOT="$2" ;;
    *) usage ;;
  esac
  shift 2
done
if [ "$MODE" = "dry-run" ]; then
  if [ -n "$FROM" ] || [ -n "$SNAPSHOT" ]; then
    usage
  fi
else
  if [ -n "$KEEP" ]; then
    echo "ERROR: an apply keeps exactly what its dry run kept; --keep belongs to the dry run." >&2
    exit 2
  fi
  if [ -z "$SNAPSHOT" ]; then
    echo "ERROR: an apply needs --snapshot: the manual snapshot taken after the dry run." >&2
    exit 2
  fi
  if [ -z "$FROM" ]; then
    echo "ERROR: an apply needs --from: the saved dry run the user confirmed." >&2
    exit 2
  fi
fi
if [ -z "$OUT" ]; then
  OUT="$STATE_DIR/clear-school-$MODE-$(printf '%s' "$SCHOOL" | cut -c1-8)-$(date -u +%Y%m%dT%H%M%SZ).json"
fi
if [ -e "$OUT" ]; then
  echo "ERROR: $OUT already exists; saved evidence is never overwritten. Name another --out." >&2
  exit 2
fi

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT

# The payload, built by python3 so no argument can break its quoting. An
# apply takes the keep list, counts and digest from the saved dry run, refuses
# one superseded by a newer dry run of the school in the state directory, and
# writes the summary printed before the invoke. (The program is written to a
# file first: bash 3.2 mis-parses a heredoc inside a command substitution.)
cat > "$WORK/payload.py" <<'PY'
import glob
import json
import os
import sys
import uuid
from datetime import datetime

mode, school, keep, source, snapshot, state_dir, summary = sys.argv[1:8]
payload = {"action": "clear-school", "mode": mode, "school_id": school}
if mode == "dry-run":
    payload["keep_user_ids"] = [entry.strip() for entry in keep.split(",") if entry.strip()]
    print(json.dumps(payload))
    sys.exit(0)


def refuse(message):
    print("ERROR: the saved dry run %s %s; nothing was invoked." % (source, message), file=sys.stderr)
    sys.exit(6)


def same_school(a, b):
    try:
        return uuid.UUID(str(a)) == uuid.UUID(str(b))
    except ValueError:
        return False


def school_id(answer):
    found = answer.get("school")
    return found.get("id") if isinstance(found, dict) else None


def instant(value):
    """A timezone-aware datetime, or None."""
    try:
        moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return moment if moment.tzinfo is not None else None


def is_dry_run_here(answer):
    return (isinstance(answer, dict) and answer.get("action") == "clear-school"
            and answer.get("status") == "ok" and answer.get("mode") == "dry-run"
            and same_school(school_id(answer), school))


try:
    with open(source, encoding="utf-8") as handle:
        saved = json.load(handle)
except (OSError, ValueError) as error:
    refuse("cannot be read as JSON (%s)" % type(error).__name__)
if not isinstance(saved, dict) or saved.get("action") != "clear-school":
    refuse("is not a clear-school answer")
if saved.get("status") != "ok" or saved.get("mode") != "dry-run":
    refuse("is not a successful dry run (status %r, mode %r)" % (saved.get("status"), saved.get("mode")))
if not same_school(school_id(saved), school):
    refuse("is for another school")
if not isinstance(saved.get("counts"), dict) or not isinstance(saved.get("digest"), str) \
        or not isinstance(saved.get("keep_user_ids"), list):
    refuse("has no counts, digest or keep list")
if not isinstance(saved.get("accounts"), list):
    refuse("has no account list")
generated_at = instant(saved.get("generated_at"))
if generated_at is None:
    refuse("has no readable generated_at")

# The operator confirms the newest list: a newer successful dry run of this
# school in the state directory supersedes the saved one.
newer = []
for path in glob.glob(os.path.join(state_dir, "*.json")):
    if os.path.realpath(path) == os.path.realpath(source):
        continue
    try:
        with open(path, encoding="utf-8") as handle:
            other = json.load(handle)
    except (OSError, ValueError):
        continue  # not an answer this script saved
    at = instant(other.get("generated_at")) if is_dry_run_here(other) else None
    if at is not None and at > generated_at:
        newer.append((at, path))
if newer:
    at, path = max(newer)
    refuse("(generated %s) is superseded by a newer dry run of this school, %s (generated %s);"
           " confirm that one and apply it with --from" % (generated_at.isoformat(), path, at.isoformat()))

fates = {"keep": 0, "keep-other-access": 0, "delete": 0}
for line in saved["accounts"]:
    fate = line.get("fate") if isinstance(line, dict) else None
    fates[str(fate)] = fates.get(str(fate), 0) + 1
totals = [
    "%s %d" % (group, sum(n for n in rows.values() if isinstance(n, int)))
    for group, rows in saved["counts"].items() if isinstance(rows, dict)
]
with open(summary, "w", encoding="utf-8") as handle:
    handle.write(
        "apply: school %s (%s), from the dry run generated %s\n"
        "  keep (short ids): %s\n"
        "  accounts: %s\n"
        "  rows removed or blanked: %s\n" % (
            (saved.get("school") or {}).get("name"), school_id(saved), generated_at.isoformat(),
            ", ".join(str(entry)[:8] for entry in saved["keep_user_ids"]) or "none",
            ", ".join("%s %d" % item for item in fates.items()),
            ", ".join(totals),
        )
    )
payload.update(
    keep_user_ids=saved["keep_user_ids"],
    expect={"counts": saved["counts"], "digest": saved["digest"]},
    snapshot=snapshot,
)
print(json.dumps(payload))
PY
PAYLOAD_RC=0
PAYLOAD="$(python3 "$WORK/payload.py" "$MODE" "$SCHOOL" "$KEEP" "$FROM" "$SNAPSHOT" \
  "$STATE_DIR" "$WORK/summary.txt")" || PAYLOAD_RC=$?
if [ "$PAYLOAD_RC" -ne 0 ]; then
  exit "$PAYLOAD_RC"
fi

MIGRATE_FN="$(cfn_output "$BACKEND_STACK" "$BACKEND_REGION" MigrateFunctionName || true)"
if [ -z "$MIGRATE_FN" ] || [ "$MIGRATE_FN" = "None" ]; then
  echo "ERROR: MigrateFunctionName not found on stack $BACKEND_STACK ($BACKEND_REGION)." >&2
  exit 1
fi
# The waiver is cleared for this call: a rehearsal's exported
# ALLOW_VERIFY_TARGET_MISMATCH=1 must never point a clear at a scratch
# database. The guard's wording is the verify function's; its waiver hint is
# dropped here.
GUARD_RC=0
ALLOW_VERIFY_TARGET_MISMATCH= verify_target_guard "$MIGRATE_FN" 2>"$WORK/guard.err" || GUARD_RC=$?
sed -e '/ALLOW_VERIFY_TARGET_MISMATCH/d' -e 's/the verify function/the migrate function/' \
  "$WORK/guard.err" | mask >&2
if [ "$GUARD_RC" -ne 0 ]; then
  echo "ERROR: not invoking clear-school: the migrate function $MIGRATE_FN must write ${BACKEND_STACK}'s database." >&2
  echo "       No waiver applies to a clear (ALLOW_VERIFY_TARGET_MISMATCH is ignored)." >&2
  exit 5
fi

if [ "$MODE" = "apply" ]; then
  INSTANCE_RC=0
  INSTANCE="$(aws cloudformation describe-stack-resource --region "$BACKEND_REGION" \
    --stack-name "$BACKEND_STACK" --logical-resource-id Database \
    --query StackResourceDetail.PhysicalResourceId --output text 2>"$WORK/instance.err")" || INSTANCE_RC=$?
  if [ "$INSTANCE_RC" -ne 0 ] || [ -z "$INSTANCE" ] || [ "$INSTANCE" = "None" ]; then
    mask < "$WORK/instance.err" >&2
    echo "ERROR: could not read the Database instance of stack $BACKEND_STACK (aws exit $INSTANCE_RC); nothing was invoked." >&2
    exit 6
  fi
  SNAP_RC=0
  aws rds describe-db-snapshots --region "$BACKEND_REGION" --db-snapshot-identifier "$SNAPSHOT" \
    --output json >"$WORK/snapshot.json" 2>"$WORK/snapshot.err" || SNAP_RC=$?
  if [ "$SNAP_RC" -ne 0 ]; then
    mask < "$WORK/snapshot.err" >&2
    echo "ERROR: snapshot $SNAPSHOT could not be read in $BACKEND_REGION (aws exit $SNAP_RC); nothing was invoked." >&2
    exit 6
  fi
  python3 - "$WORK/snapshot.json" "$SNAPSHOT" "$INSTANCE" "$FROM" <<'PY'
import json
import sys
from datetime import datetime, timedelta, timezone

path, name, instance, source = sys.argv[1:5]
MAX_AGE = timedelta(minutes=60)


def instant(value):
    moment = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    if moment.tzinfo is None:
        raise ValueError("no time zone")
    return moment


def refuse(message):
    print("ERROR: snapshot %s %s; nothing was invoked." % (name, message), file=sys.stderr)
    sys.exit(6)


with open(path, encoding="utf-8") as handle:
    found = [s for s in json.load(handle).get("DBSnapshots") or [] if s.get("DBSnapshotIdentifier") == name]
with open(source, encoding="utf-8") as handle:
    generated_at = instant(json.load(handle)["generated_at"])
if len(found) != 1:
    refuse("was not found")
snapshot = found[0]
if snapshot.get("SnapshotType") != "manual":
    refuse("is not a manual snapshot (type %r)" % snapshot.get("SnapshotType"))
if snapshot.get("Status") != "available":
    refuse("is not available yet (status %r); wait for it" % snapshot.get("Status"))
if snapshot.get("DBInstanceIdentifier") != instance:
    refuse("belongs to instance %r, not the stack's database %r" % (snapshot.get("DBInstanceIdentifier"), instance))
try:
    created = instant(snapshot.get("SnapshotCreateTime"))
except (TypeError, ValueError):
    refuse("has no readable SnapshotCreateTime")
if created <= generated_at:
    refuse("was created at %s, not after the dry run (%s); take a new one" % (
        created.isoformat(), generated_at.isoformat()))
age = datetime.now(timezone.utc) - created
if age > MAX_AGE:
    refuse("was created at %s, %d minutes ago (more than 60); take a fresh snapshot right"
           " before the apply" % (created.isoformat(), age.total_seconds() // 60))
print("snapshot %s: manual, available, instance %s, created %s (after the dry run, %d minutes ago)" % (
    name, instance, created.isoformat(), age.total_seconds() // 60), file=sys.stderr)
PY
fi

umask 077
mkdir -p "$(dirname "$OUT")"
MAY_HAVE_COMMITTED="The apply may have committed. Run a dry run for this school: zeros mean it did. Do not re-run the apply until you know."
if [ "$MODE" = "apply" ]; then
  mask < "$WORK/summary.txt" >&2
fi
# --cli-read-timeout 0: the CLI's default 60 s read timeout is shorter than
# the migrate function's, so a slow clear would time the CLI out. One attempt
# (AWS_MAX_ATTEMPTS=1): the CLI never re-sends the invoke, so an apply is
# never sent twice.
AWS_RC=0
STATUS="$(AWS_MAX_ATTEMPTS=1 AWS_RETRY_MODE=standard aws lambda invoke --region "$BACKEND_REGION" \
  --function-name "$MIGRATE_FN" --cli-read-timeout 0 --cli-binary-format raw-in-base64-out \
  --payload "$PAYLOAD" "$OUT" --query 'FunctionError' --output text 2>"$WORK/invoke.err")" || AWS_RC=$?
if [ "$AWS_RC" -ne 0 ]; then
  mask < "$WORK/invoke.err" >&2
  if [ -s "$OUT" ]; then
    echo "ERROR: aws lambda invoke failed (aws exit $AWS_RC, see the AWS error above); what it wrote is saved in $OUT." >&2
  else
    rm -f "$OUT"
    echo "ERROR: aws lambda invoke failed (aws exit $AWS_RC, see the AWS error above): no answer was read." >&2
  fi
  if [ "$MODE" = "apply" ]; then
    echo "$MAY_HAVE_COMMITTED" >&2
  fi
  exit "$AWS_RC"
fi
if [ "$STATUS" != "None" ]; then
  echo "ERROR: migrate Lambda failed ($STATUS); its answer is saved in $OUT:" >&2
  mask < "$OUT" >&2
  echo >&2
  # A timeout can land after the commit.
  if [ "$MODE" = "apply" ]; then
    echo "$MAY_HAVE_COMMITTED" >&2
  fi
  exit 1
fi

# Print the answer, masked, then the exit status. Raw JSON stays in $OUT.
python3 - "$OUT" "$MODE" "$SCHOOL" "$MAY_HAVE_COMMITTED" <<'PY'
import json
import re
import sys

path, mode, school, may_have_committed = sys.argv[1:5]
ACCOUNT_ID = re.compile(r"(?<![0-9A-Za-z-])[0-9]{12}(?![0-9A-Za-z-])")
EMAIL = re.compile(r"([A-Za-z0-9._%+-])[A-Za-z0-9._%+-]*@([A-Za-z0-9])[A-Za-z0-9-]*(?:\.[A-Za-z0-9-]+)*\.([A-Za-z]{2,})")


def masked(text):
    text = EMAIL.sub(lambda m: "%s***@%s***.%s" % (m.group(1), m.group(2), m.group(3)), text)
    return ACCOUNT_ID.sub("************", text)


with open(path, encoding="utf-8") as handle:
    text = handle.read()
try:
    payload = json.loads(text)
except ValueError:
    payload = None
    print(masked(text))
else:
    print(masked(json.dumps(payload, indent=4)))
if not isinstance(payload, dict):
    print("clear-school: the answer is not a JSON object (saved in %s)" % path, file=sys.stderr)
    if mode == "apply":
        print(may_have_committed, file=sys.stderr)
    sys.exit(3)
print("clear-school: answer saved in %s" % path, file=sys.stderr)
if payload.get("status") != "ok":
    reason = payload.get("reason")
    print("clear-school: status is not 'ok'%s" % (": " + masked(str(reason)) if reason else ""), file=sys.stderr)
    sys.exit(3)
if mode == "dry-run":
    print("next: confirm the list in chat, take a manual snapshot (it must be under 60 minutes\n"
          "old when the apply runs), then\n"
          "  infra/scripts/clear-school.sh apply %s --from %s --snapshot <name>" % (school, path),
          file=sys.stderr)
else:
    print("next: a second dry run of the same school should report zeros", file=sys.stderr)
PY
