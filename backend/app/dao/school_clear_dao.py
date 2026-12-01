"""The guarded clear of one school's records (go-live plan U3, R29).

The migrate Lambda's ``clear-school`` action (``migrate_handler``) runs this
as the master role: no row level security applies, so every statement names
exactly the rows it may touch. It is the only operator tool that deletes a
school's history, so it is built to remove what the operator saw and
confirmed, or nothing:

- **One transaction**, repeatable read, under the migrations' lock and
  statement timeouts. The school row is locked ``for update nowait`` first:
  every school-owned table's foreign key to it takes a key-share lock on
  insert, so nothing new can land at the school while the clear runs. It does
  not wait for the lock: a clear queued behind a school write would run on a
  snapshot taken before that write committed and miss its rows, so a busy
  school is refused ("nothing was deleted, run it again") instead.
- **A dry run** runs the very same deletes, then rolls back structurally — a
  sentinel raised inside the transaction block — never through a flag that
  decides whether to commit.
- **Counts are ``count(*)`` before and after**, per table, over a fixed list
  (``SCHOOL_TABLES`` plus the deleted accounts' own rows). A statement's row
  count would miss the cascades. The integration test fails when a table that
  references ``live_schools`` is missing from the list.
- **An apply** carries the dry run's counts and digest, recomputes both inside
  the transaction and commits only when they match, recording one
  ``ops_job_runs`` row (``job = 'clear-school'``) with the snapshot name.

What goes: every row carrying the school's id or reachable from one (a feed
row or a parent link through its student or run), every membership but the
kept staff's live ones, and the candidate accounts with nothing left. The
candidates are collected before any delete — every account with a membership
here in any state, or a parent link here — and judged after the school's rows
are gone: an account goes when it has no ``school_memberships`` row anywhere,
in any state, no ``provider_accounts`` row and no ``live_parent_students``
row. A parent role alone does not keep it. Kept: the school row (name, codes,
settings), the kept staff and their live memberships here, and provider-global
audit rows (no school). An audit row outside the school that names one of its
support sessions stays with a null link, counted under ``elsewhere``.

Refused, as an answer and never a raise (a raise would trip the migrate
function's errors alarm): any call after ``DISARM_AFTER``, an unknown school,
an open run or a live provider step-in at the school, a keep id that is not
active staff here, an apply without a snapshot name or an expectation, an
apply whose recomputed counts or digest differ.

No full email leaves the database: account lines carry a masked address
computed in SQL (``masked_email_sql``).
"""

from __future__ import annotations

import hashlib
import json
import logging
import re
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
from psycopg import errors as pg_errors
from psycopg.types.json import Jsonb

from app.dao.provider_dao import SUPPORT_SESSION_HOURS
from app.dao.retention_dao import ACCOUNT_OWN_ROWS, USER_REFERENCES

logger = logging.getLogger("saferide.clear_school")

ACTION = "clear-school"
JOB = "clear-school"
DRY_RUN = "dry-run"
APPLY = "apply"

# From go-live (4 January 2027) a mistyped school id must not be able to wipe
# a paying school: the action refuses every call after this instant, with no
# deploy or setting needed. The code goes in the January follow-up.
DISARM_AFTER = datetime(2026, 12, 19, 23, 59, 59, tzinfo=UTC)

# Migrations 015-018's bounds: a busy row fails fast instead of queueing the
# API behind the clear; the whole clear is a few seconds on pilot-sized data.
LOCK_TIMEOUT = "5s"
STATEMENT_TIMEOUT = "90s"

STAFF_ROLES = ("director", "coordinator")
SHORT_ID_LENGTH = 8

# RDS snapshot identifiers: a letter, then letters, digits and hyphens.
_SNAPSHOT_NAME = re.compile(r"[A-Za-z][A-Za-z0-9-]{0,254}")
_SHORT_ID = re.compile(r"[0-9a-f]{8}")
_DIGEST = re.compile(r"[0-9a-f]{64}")

# The verify handler's demo-identity predicate (its ``_DEMO_IDENTITY``, read
# by tenancy-preflight's demo-identities check): the seed's demo addresses,
# plus whichever addresses the production data move recorded as disabled.
# Kept identical by tests/core/test_migrate_steps.py.
DEMO_IDENTITY_SQL = (
    "(u.email in ('admin@test.com', 'francis@saferide.test', 'mary@saferide.test')"
    " or u.email in (select jsonb_array_elements_text(l.detail -> 'demo_disabled')"
    " from tenancy_move_log l where l.phase = 'move'))"
)

# --- what is counted and deleted -------------------------------------------------
# Predicates bind %(school)s and the id arrays collected before any delete
# (%(students)s, %(runs)s, %(buses)s), so each one names the same rows before
# and after the deletes. A row reachable only through its student or run is
# deleted before the run's SET NULL could hide it.
_AT_SCHOOL = "school_id = %(school)s"
_LINK_HERE = (
    "coalesce(school_id = %(school)s or student_id = any(%(students)s::uuid[]), false)"
)
_NOTICE_HERE = (
    "coalesce(school_id = %(school)s or student_id = any(%(students)s::uuid[])"
    " or run_id = any(%(runs)s::uuid[]) or bus_id = any(%(buses)s::uuid[]), false)"
)

# Every table carrying a live school id, in delete order: feed rows first
# (their run reference is SET NULL), the run and student children before
# their parents (they would cascade anyway; deleting them by school id keeps
# the clear independent of the key shape), memberships last.
SCHOOL_TABLES: tuple[tuple[str, str], ...] = (
    ("live_notifications", _NOTICE_HERE),
    ("live_incidents", _AT_SCHOOL),
    ("driver_action_keys", _AT_SCHOOL),
    ("live_fleet_plans", _AT_SCHOOL),
    ("run_exception_events", _AT_SCHOOL),
    ("run_exceptions", _AT_SCHOOL),
    ("run_positions", _AT_SCHOOL),
    ("run_participation", _AT_SCHOOL),
    ("run_absences", _AT_SCHOOL),
    ("run_stops", _AT_SCHOOL),
    ("live_runs", _AT_SCHOOL),
    ("live_parent_students", _LINK_HERE),
    ("live_student_absences", _AT_SCHOOL),
    ("live_communicated_stops", _AT_SCHOOL),
    ("live_student_routes", _AT_SCHOOL),
    ("live_route_stops", _AT_SCHOOL),
    ("live_students", _AT_SCHOOL),
    ("live_routes", _AT_SCHOOL),
    ("live_buses", _AT_SCHOOL),
    ("live_admin_audit", _AT_SCHOOL),
    ("provider_support_sessions", _AT_SCHOOL),
    ("pin_login_failures", _AT_SCHOOL),
    ("school_memberships", _AT_SCHOOL),
)
_SCHOOL_PREDICATES = dict(SCHOOL_TABLES)
# The kept staff's live memberships stay; their removed rows are history.
_MEMBERSHIP_KEPT = "user_id = any(%(keep)s::uuid[]) and removed_at is null"

# Tables that reference live_schools without being school data. A session's
# last school is a hint the scope check validates against live memberships on
# every request (app/core/scope.py); sessions go with their account.
SCHOOL_REFERENCES_NOT_CLEARED: dict[str, str] = {"auth_sessions": "last_school_id"}

# The deleted accounts' own rows: the account itself and what cascades with it
# (retention_dao.ACCOUNT_OWN_ROWS). A row already counted as the school's is
# not counted again here.
ACCOUNT_TABLES: tuple[tuple[str, str], ...] = (("app_users", "id"), *ACCOUNT_OWN_ROWS)

# Rows outside the school that point at a deleted account: SET NULL columns
# that the delete blanks, and the two id columns with no key that keep a
# dangling id (retention_dao.USER_REFERENCES). The account rule's own three
# tables never hold a deleted account.
_RULE_TABLES = {"live_parent_students", "school_memberships", "provider_accounts"}
ELSEWHERE_REFERENCES: tuple[tuple[str, str], ...] = tuple(
    (table, column)
    for table, column in USER_REFERENCES
    if not (table in _RULE_TABLES and column in ("parent_id", "user_id"))
)
# Audit rows outside the school (another school's, or provider-global) that
# name one of the school's support sessions: deleting the session blanks the
# link (ON DELETE SET NULL). Counted before the deletes, while it still holds.
SUPPORT_SESSION_LINKS = "live_admin_audit.support_session_id"

KEEP = "keep"
KEEP_OTHER_ACCESS = "keep-other-access"
DELETE = "delete"
_FATE_ORDER = {KEEP: 0, KEEP_OTHER_ACCESS: 1, DELETE: 2}


def masked_email_sql(alias: str) -> str:
    """First character, ``***@``, the domain's first character, ``***`` and
    the top-level domain: ``director.a@saferide.test`` -> ``d***@s***.test``."""
    local = f"split_part({alias}.email, '@', 1)"
    domain = f"split_part({alias}.email, '@', 2)"
    return (
        f"left({local}, 1) || '***@' || left({domain}, 1) || '***'"
        f" || coalesce('.' || substring({domain} from '\\.([^.]+)$'), '')"
    )


def utcnow() -> datetime:
    return datetime.now(UTC)


# --- the request -----------------------------------------------------------------


@dataclass(frozen=True)
class ClearRequest:
    mode: str
    school_id: str
    keep: tuple[str, ...]
    snapshot: str | None = None
    expect_counts: dict[str, Any] | None = None
    expect_digest: str | None = None


def _refusal(reason: str, **extra: Any) -> dict[str, Any]:
    return {"status": "error", "action": ACTION, "reason": reason, **extra}


def _keep_entry(raw: Any) -> str | None:
    """A full uuid (normalised) or the 8-character short id a dry run shows."""
    if not isinstance(raw, str):
        return None
    value = raw.strip().lower()
    if _SHORT_ID.fullmatch(value):
        return value
    try:
        return str(uuid.UUID(value))
    except ValueError:
        return None


def parse_request(event: dict[str, Any], now: datetime | None = None) -> ClearRequest | dict:
    """The validated request, or the refusal answer. Runs before any
    connection opens, so a refused call never reaches the database."""
    if (now or utcnow()) > DISARM_AFTER:
        return _refusal(f"clear-school is disarmed since {DISARM_AFTER.isoformat()}")
    mode = event.get("mode")
    if mode not in (DRY_RUN, APPLY):
        return _refusal(f"mode must be {DRY_RUN!r} or {APPLY!r}")
    try:
        school_id = str(uuid.UUID(str(event.get("school_id"))))
    except ValueError:
        return _refusal("school_id must be a uuid")
    raw_keep = event.get("keep_user_ids", [])
    if not isinstance(raw_keep, list):
        return _refusal("keep_user_ids must be a list of user ids")
    keep: list[str] = []
    for raw in raw_keep:
        entry = _keep_entry(raw)
        if entry is None:
            return _refusal("keep_user_ids must hold uuids or 8-character short ids")
        if entry not in keep:
            keep.append(entry)
    if mode == DRY_RUN:
        return ClearRequest(mode=mode, school_id=school_id, keep=tuple(keep))

    snapshot = event.get("snapshot")
    if not isinstance(snapshot, str) or not _SNAPSHOT_NAME.fullmatch(snapshot):
        return _refusal("an apply needs the snapshot name taken before it (snapshot)")
    expect = event.get("expect")
    if (
        not isinstance(expect, dict)
        or not isinstance(expect.get("counts"), dict)
        or not isinstance(expect.get("digest"), str)
        or not _DIGEST.fullmatch(expect["digest"])
    ):
        return _refusal("an apply needs the dry run's counts and digest (expect)")
    return ClearRequest(
        mode=mode, school_id=school_id, keep=tuple(keep), snapshot=snapshot,
        expect_counts=expect["counts"], expect_digest=expect["digest"],
    )


# --- the run ---------------------------------------------------------------------


class _Rollback(Exception):
    """Raised inside the transaction block to roll it back; carries the answer."""

    def __init__(self, answer: dict[str, Any]):
        super().__init__(answer.get("reason") or answer.get("mode"))
        self.answer = answer


def run(conn: psycopg.Connection, request: ClearRequest) -> dict[str, Any]:
    """Run the clear on an autocommit connection with ``dict_row`` rows."""
    try:
        with conn.transaction():
            answer = _clear(conn, request)
    except _Rollback as rollback:
        answer = rollback.answer
    except (
        pg_errors.LockNotAvailable,
        pg_errors.QueryCanceled,
        pg_errors.SerializationFailure,
        pg_errors.DeadlockDetected,
    ) as error:
        # Contention, not a fault: the transaction rolled back whole.
        answer = _refusal(
            f"the clear did not finish ({type(error).__name__}); nothing was deleted, run it again"
        )
    logger.info(
        "clear-school mode=%s school=%s status=%s committed=%s",
        request.mode, request.school_id, answer["status"], answer.get("committed", False),
    )
    return answer


def _clear(conn: psycopg.Connection, request: ClearRequest) -> dict[str, Any]:
    conn.execute("set transaction isolation level repeatable read")
    conn.execute(f"set local lock_timeout = '{LOCK_TIMEOUT}'")
    conn.execute(f"set local statement_timeout = '{STATEMENT_TIMEOUT}'")
    school_id = request.school_id
    school = conn.execute(
        "select id::text as id, name, now() as generated_at from live_schools"
        " where id = %s for update nowait",
        (school_id,),
    ).fetchone()
    if school is None:
        raise _Rollback(_refusal("unknown school"))
    open_runs = _scalar(
        conn, "select count(*) from live_runs where school_id = %s and status <> 'completed'",
        (school_id,),
    )
    if open_runs:
        raise _Rollback(_refusal(f"the school has {open_runs} open run(s); end them first"))
    step_ins = _scalar(
        conn,
        "select count(*) from provider_support_sessions where school_id = %s"
        " and ended_at is null and started_at > now() - make_interval(hours => %s)",
        (school_id, SUPPORT_SESSION_HOURS),
    )
    if step_ins:
        raise _Rollback(_refusal("a provider step-in is active at the school; step out first"))
    keep_ids = _resolve_keep(conn, school_id, request.keep)

    params: dict[str, Any] = {
        "school": school_id,
        "keep": list(keep_ids),
        "students": _ids(conn, "select id from live_students where school_id = %s", school_id),
        "runs": _ids(conn, "select id from live_runs where school_id = %s", school_id),
        "buses": _ids(conn, "select id from live_buses where school_id = %s", school_id),
        "support_sessions": _ids(
            conn, "select id from provider_support_sessions where school_id = %s", school_id,
        ),
    }
    params["candidates"] = _ids(
        conn,
        "select user_id from school_memberships where school_id = %(school)s"
        f" union select parent_id from live_parent_students where {_LINK_HERE}",
        params,
    )
    lines = _account_lines(conn, params)
    before_school = _school_counts(conn, params)
    before_accounts = _account_counts_by_user(conn, params)
    support_links = _scalar(
        conn,
        "select count(*) from live_admin_audit where school_id is distinct from %(school)s"
        " and support_session_id = any(%(support_sessions)s::uuid[])",
        params,
    )

    for table, predicate in SCHOOL_TABLES:
        if table == "school_memberships":
            predicate = f"{predicate} and not ({_MEMBERSHIP_KEPT})"
        conn.execute(f"delete from {table} where {predicate}", params)  # noqa: S608

    fates, other_access = _judge(conn, params, keep_ids)
    deleted = sorted(user for user, fate in fates.items() if fate == DELETE)
    params["deleted"] = deleted
    elsewhere = {SUPPORT_SESSION_LINKS: support_links} | {
        f"{table}.{column}": _scalar(
            conn, f"select count(*) from {table} where {column} = any(%s::uuid[])",  # noqa: S608
            (deleted,),
        )
        for table, column in ELSEWHERE_REFERENCES
    }
    conn.execute("delete from app_users where id = any(%(deleted)s::uuid[])", params)

    after_school = _school_counts(conn, params)
    after_accounts = _account_counts(conn, params)
    counts = {
        "school": {t: before_school[t] - after_school[t] for t in before_school},
        "accounts": {
            t: sum(before_accounts[t].get(user, 0) for user in deleted) - after_accounts[t]
            for t in before_accounts
        },
        "elsewhere": elsewhere,
    }
    digest = _digest(school_id, counts, fates)
    answer: dict[str, Any] = {
        "status": "ok",
        "action": ACTION,
        "mode": request.mode,
        "committed": False,
        "school": {"id": school["id"], "name": school["name"]},
        "generated_at": school["generated_at"].astimezone(UTC).isoformat(),
        "keep_user_ids": list(request.keep),
        "counts": counts,
        "remaining": after_school,
        "digest": digest,
        "accounts": _lines_with_fates(lines, fates, other_access),
        "warnings": _warnings(conn, school_id, keep_ids),
    }
    if request.mode == DRY_RUN:
        raise _Rollback(answer)

    differences = _differences(request.expect_counts or {}, counts)
    if differences or digest != request.expect_digest:
        raise _Rollback(_refusal(
            "the school's rows or account fates differ from the dry run; nothing was deleted,"
            " run a new dry run",
            differences=differences,
            digest_matches=digest == request.expect_digest,
        ))
    answer["snapshot"] = request.snapshot
    answer["job_run_id"] = conn.execute(
        "insert into ops_job_runs (job, status, finished_at, counts)"
        " values (%s, 'ok', now(), %s) returning id",
        (JOB, Jsonb({
            "school_id": school_id,
            "snapshot": request.snapshot,
            "digest": digest,
            "kept_staff": len(keep_ids),
            "accounts_deleted": len(deleted),
            "counts": counts,
        })),
    ).fetchone()["id"]
    answer["committed"] = True
    return answer


# --- helpers -----------------------------------------------------------------------


def _scalar(conn, sql: str, params: Any = ()) -> int:
    row = conn.execute(sql, params).fetchone()
    return int(next(iter(row.values())))


def _ids(conn, sql: str, params: Any) -> list[str]:
    if isinstance(params, str):
        params = (params,)
    return [str(next(iter(row.values()))) for row in conn.execute(sql, params).fetchall()]


def _resolve_keep(conn, school_id: str, keep: tuple[str, ...]) -> tuple[str, ...]:
    """Each keep entry names exactly one active director or coordinator here."""
    staff = _ids(
        conn,
        "select distinct user_id from school_memberships where school_id = %s"
        " and role = any(%s) and state = 'active' and removed_at is null",
        (school_id, list(STAFF_ROLES)),
    )
    resolved: list[str] = []
    for entry in keep:
        matches = [user for user in staff if user == entry or user.startswith(entry)]
        if len(entry) < 36 and len(matches) > 1:
            raise _Rollback(_refusal(f"keep id {entry} matches more than one staff account"))
        if len(matches) != 1:
            raise _Rollback(_refusal(f"keep id {entry} is not active staff at this school"))
        if matches[0] not in resolved:
            resolved.append(matches[0])
    return tuple(resolved)


def _school_counts(conn, params: dict[str, Any]) -> dict[str, int]:
    return {
        table: _scalar(
            conn, f"select count(*) from {table} where {predicate}", params  # noqa: S608
        )
        for table, predicate in SCHOOL_TABLES
    }


def _account_filter(table: str) -> str:
    """Rows of a school table were counted as the school's already."""
    if table in _SCHOOL_PREDICATES:
        return f" and not {_SCHOOL_PREDICATES[table]}"
    return ""


def _account_counts_by_user(conn, params: dict[str, Any]) -> dict[str, dict[str, int]]:
    """Each candidate's own rows before any delete; summed later over the
    accounts the rule deletes."""
    counts: dict[str, dict[str, int]] = {}
    for table, column in ACCOUNT_TABLES:
        rows = conn.execute(
            f"select {column}::text as user_id, count(*) as n from {table}"  # noqa: S608
            f" where {column} = any(%(candidates)s::uuid[]){_account_filter(table)}"
            f" group by {column}",
            params,
        ).fetchall()
        counts[table] = {row["user_id"]: int(row["n"]) for row in rows}
    return counts


def _account_counts(conn, params: dict[str, Any]) -> dict[str, int]:
    return {
        table: _scalar(
            conn,
            f"select count(*) from {table} where {column} = any(%(deleted)s::uuid[])"  # noqa: S608
            f"{_account_filter(table)}",
            params,
        )
        for table, column in ACCOUNT_TABLES
    }


def _judge(
    conn, params: dict[str, Any], keep_ids: tuple[str, ...],
) -> tuple[dict[str, str], dict[str, list[str]]]:
    """The account rule, read after the school's rows are gone: each
    candidate's fate, and what keeps a kept-for-other-access account."""
    rows = conn.execute(
        """
        select c.id::text as user_id,
               exists (select 1 from school_memberships m where m.user_id = c.id) as membership,
               exists (select 1 from live_parent_students l where l.parent_id = c.id)
                   as parent_link,
               exists (select 1 from provider_accounts p where p.user_id = c.id) as provider
        from unnest(%(candidates)s::uuid[]) as c(id)
        """,
        params,
    ).fetchall()
    fates: dict[str, str] = {}
    other_access: dict[str, list[str]] = {}
    for row in rows:
        user = row["user_id"]
        held = [
            name for name, key in (
                ("membership", "membership"), ("parent-link", "parent_link"),
                ("provider", "provider"),
            ) if row[key]
        ]
        if user in keep_ids:
            fates[user] = KEEP
        elif held:
            fates[user] = KEEP_OTHER_ACCESS
            other_access[user] = held
        else:
            fates[user] = DELETE
    return fates, other_access


def _account_lines(conn, params: dict[str, Any]) -> dict[str, dict[str, Any]]:
    """What the operator judges each candidate by, read before any delete.
    The address is masked here, in SQL. ``last_pin_sign_in`` is durable
    (app_users, migration 018); ``last_session`` is the newest session row,
    which the retention job purges a week after it expires, so null means
    none recently, not never."""
    rows = conn.execute(
        f"""
        select u.id::text as user_id,
               {masked_email_sql("u")} as email,
               r.role,
               u.created_at,
               u.last_pin_sign_in_at,
               (select max(s.created_at) from auth_sessions s where s.user_id = u.id)
                   as last_session_at,
               u.disabled_at is not null as disabled,
               {DEMO_IDENTITY_SQL} as demo,
               (select coalesce(array_agg(
                    m.role || ':' || case when m.removed_at is null then m.state else 'removed' end
                    order by m.role, m.removed_at nulls first), '{{}}')
                from school_memberships m
                where m.user_id = u.id and m.school_id = %(school)s) as memberships_here,
               (select count(*) from live_parent_students l
                where l.parent_id = u.id and {_LINK_HERE}) as parent_links_here
        from app_users u
        left join app_user_roles r on r.user_id = u.id
        where u.id = any(%(candidates)s::uuid[])
        """,
        params,
    ).fetchall()
    return {
        row["user_id"]: {
            "short_id": row["user_id"][:SHORT_ID_LENGTH],
            "role": row["role"],
            "memberships_here": list(row["memberships_here"]),
            "parent_links_here": int(row["parent_links_here"]),
            "email": row["email"],
            "created": _day(row["created_at"]),
            "last_pin_sign_in": _day(row["last_pin_sign_in_at"]),
            "last_session": _day(row["last_session_at"]),
            "disabled": row["disabled"],
            "demo": row["demo"],
        }
        for row in rows
    }


def _day(value: datetime | None) -> str | None:
    return value.astimezone(UTC).date().isoformat() if value else None


def _lines_with_fates(
    lines: dict[str, dict[str, Any]],
    fates: dict[str, str],
    other_access: dict[str, list[str]],
) -> list[dict[str, Any]]:
    out = [
        {**line, "fate": fates[user], "other_access": other_access.get(user, [])}
        for user, line in lines.items()
    ]
    return sorted(out, key=lambda line: (_FATE_ORDER[line["fate"]], line["short_id"]))


def _warnings(conn, school_id: str, keep_ids: tuple[str, ...]) -> list[str]:
    directors = _scalar(
        conn,
        "select count(*) from school_memberships where school_id = %s"
        " and user_id = any(%s::uuid[]) and role = 'director' and state = 'active'"
        " and removed_at is null",
        (school_id, list(keep_ids)),
    )
    return [] if directors else ["no director kept"]


def _digest(school_id: str, counts: dict[str, Any], fates: dict[str, str]) -> str:
    """What an apply pins: the school, every count and every account's fate,
    by full id. Only the hex digest is ever returned."""
    canonical = json.dumps(
        {
            "school_id": school_id,
            "counts": counts,
            "accounts": sorted([user, fate] for user, fate in fates.items()),
        },
        sort_keys=True,
        separators=(",", ":"),
    )
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _differences(expected: dict[str, Any], counts: dict[str, Any]) -> dict[str, dict[str, Any]]:
    out: dict[str, dict[str, Any]] = {}
    for section in sorted(set(expected) | set(counts)):
        want = expected.get(section)
        have = counts.get(section)
        if not isinstance(want, dict) or not isinstance(have, dict):
            if want != have:
                out[section] = {"expected": want, "now": have}
            continue
        for table in sorted(set(want) | set(have)):
            if want.get(table) != have.get(table):
                out[f"{section}.{table}"] = {"expected": want.get(table), "now": have.get(table)}
    return out
