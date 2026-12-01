"""The guarded school clear through the migrate handler (go-live plan U3, R29).

Run with the stack up:

    RUN_INTEGRATION=1 ../.venv/bin/python -m pytest tests/integration/test_school_clear.py -q

The ``clear-school`` action runs in-process against the local database as the
master role, exactly as the migrate Lambda runs it (the retention and
gps-purge precedent): no API route exists, by design. Every world here is two
fresh schools with unique names — school A is cleared, school B shares a
parent and a driver with it — so the seeded schools are never touched.

The action refuses every call after 2026-12-19 23:59 UTC. The module pins the
action's clock before that date, so the suite keeps passing during the freeze;
the disarm test moves it past the date.

Covers: a dry run reports per-table counts (cascaded children included) and
the masked account list and changes nothing; an apply with the dry run's
expectation removes exactly that — the school row, its codes and settings and
the kept director stay — and a second dry run reports zeros; AE4 (a parent and
a driver shared with school B keep their identity and their B rows); a parent
linked only at A goes despite its parent role, an unrelated parent and a
provider stay; a disabled director like the demo admin goes, and its audit row
at B stays with a null actor; school B's rows are identical before and after
but for that actor; provider-global audit stays, and one naming A's support
session keeps its row with a null link (counted under ``elsewhere``); the
apply writes one ``ops_job_runs`` row with the snapshot name, a dry run none.
Refusals: a student added between dry run and apply, two account fates
swapped with every count equal (the digest alone), a school row held by
another transaction (no wait), an open run, an active step-in, a keep id
that is not active staff, a keep list that differs from the dry run, an
unknown school (no migrations run), an apply without a snapshot or an
expectation, a call after the disarm date. No full email reaches the answer
or the logs. Every table that references ``live_schools`` is in the counted
list.
"""

import json
import logging
import os
import re
import time
import uuid
from datetime import UTC, date, datetime, timedelta

import psycopg
import pytest
from psycopg.rows import dict_row

from conftest import DSN

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="needs the local stack; set RUN_INTEGRATION=1",
)

# Before the disarm date: the suite must pass on any day it is run.
BEFORE_DISARM = datetime(2026, 12, 1, 12, 0, tzinfo=UTC)
SNAPSHOT = "saferide-pre-clear-it-20261201"
MASKED = re.compile(r"^[a-z0-9]?\*\*\*@[a-z0-9]?\*\*\*(\.[a-z]+)?$")


def db():
    return psycopg.connect(DSN, autocommit=True, row_factory=dict_row)


@pytest.fixture(scope="module", autouse=True)
def action_env():
    """The handler reads DATABASE_URL; the action's clock sits before the
    disarm date. Module scope, so the world fixtures can call the action."""
    from app.dao import school_clear_dao

    patch = pytest.MonkeyPatch()
    patch.setenv("DATABASE_URL", DSN)
    patch.setattr(school_clear_dao, "utcnow", lambda: BEFORE_DISARM)
    yield
    patch.undo()


def clear(school_id: str, mode: str = "dry-run", **extra) -> dict:
    from app import migrate_handler

    return migrate_handler.handler(
        {"action": "clear-school", "mode": mode, "school_id": school_id, **extra}
    )


def apply_from(dry: dict, snapshot: str = SNAPSHOT) -> dict:
    return clear(
        dry["school"]["id"], "apply",
        keep_user_ids=dry["keep_user_ids"],
        expect={"counts": dry["counts"], "digest": dry["digest"]},
        snapshot=snapshot,
    )


# --- the world: two schools sharing a parent and a driver ------------------------


class World(dict):
    """ids by label; ``accounts`` and ``emails`` by account label."""


def _school(conn, marker: str, letter: str) -> str:
    return str(conn.execute(
        "insert into live_schools (name, code, lat, lng, morning_bell, custody_threshold_m,"
        " position_retention_days) values (%s, %s, -1.29, 36.82, '07:30', 150, 30)"
        " returning id",
        (f"IT Clear {letter} {marker}", f"ITC{letter}-{marker.upper()}"),
    ).fetchone()["id"])


def _account(conn, world: World, label: str, *, role: str | None, disabled: bool = False,
             pin_signed_in: bool = False) -> str:
    email = f"it-clear-{world['marker']}-{label}@saferide.test"
    user_id = str(conn.execute(
        "insert into app_users (email, password_hash, full_name, disabled_at, pin_hash,"
        " last_pin_sign_in_at)"
        " values (%s, 'pbkdf2_sha256$200000$x$y', %s, case when %s then now() end,"
        " case when %s then %s end, case when %s then now() - interval '2 days' end)"
        " returning id",
        (email, f"IT Clear {label}", disabled, pin_signed_in, f"it-clear-pin-{email}",
         pin_signed_in),
    ).fetchone()["id"])
    if role:
        conn.execute("insert into app_user_roles (user_id, role) values (%s, %s)", (user_id, role))
    world["accounts"][label] = user_id
    world["emails"][label] = email
    return user_id


def _membership(conn, user_id: str, school_id: str, role: str, *, removed: bool = False) -> None:
    conn.execute(
        "insert into school_memberships (user_id, school_id, role, state, accepted_at, removed_at)"
        " values (%s, %s, %s, 'active', now(), case when %s then now() end)",
        (user_id, school_id, role, removed),
    )


def _id(conn, sql: str, params: tuple) -> str:
    return str(conn.execute(sql, params).fetchone()["id"])


def _audit(conn, school_id: str | None, actor: str, email: str, *, kind: str = "staff",
           support_session: str | None = None) -> str:
    return _id(conn,
        "insert into live_admin_audit (actor_id, actor_name, actor_email, action, school_id,"
        " actor_kind, support_session_id) values (%s, 'IT Clear', %s, 'bus-updated', %s, %s, %s)"
        " returning id",
        (actor, email, school_id, kind, support_session),
    )


def _school_rows(conn, world: World, school_id: str, *, assigned: bool) -> dict:
    """A bus, a morning route with two stops, a student and a completed run
    with stops, participation and a trail. The shared driver drives both
    runs; a driver is assigned to one bus only, school A's."""
    driver = world["accounts"]["driver_shared"]
    bus = _id(conn, "insert into live_buses (name, school_id, driver_id) values (%s, %s, %s)"
              " returning id",
              (f"IT Clear Bus {world['marker']}", school_id, driver if assigned else None))
    route = _id(conn, "insert into live_routes (name, school_id, type, bus_id)"
                " values (%s, %s, 'morning', %s) returning id",
                (f"IT Clear Route {world['marker']}", school_id, bus))
    student = _id(conn, "insert into live_students (name, school_id, bus_id) values (%s, %s, %s)"
                  " returning id", (f"IT Clear Student {world['marker']}", school_id, bus))
    run = _id(conn,
        "insert into live_runs (school_id, bus_id, route_id, driver_id, date, status, type,"
        " total_stops) values (%s, %s, %s, %s, current_date - 3, 'completed', 'morning', 2)"
        " returning id",
        (school_id, bus, route, driver),
    )
    for order in (1, 2):
        conn.execute(
            "insert into live_route_stops (route_id, name, stop_order, school_id, student_id)"
            " values (%s, %s, %s, %s, %s)",
            (route, f"IT Stop {order}", order, school_id, student if order == 1 else None),
        )
        conn.execute(
            "insert into run_stops (run_id, stop_order, name, school_id) values (%s, %s, %s, %s)",
            (run, order, f"IT Stop {order}", school_id),
        )
    conn.execute(
        "insert into run_participation (run_id, student_name, school_id, student_id)"
        " values (%s, 'IT Clear Student', %s, %s)", (run, school_id, student),
    )
    for minutes in (1, 2, 3):
        conn.execute(
            "insert into run_positions (school_id, run_id, bus_id, source, lat, lng, captured_at)"
            " values (%s, %s, %s, 'checkpoint', -1.29, 36.82, now() - make_interval(mins => %s))",
            (school_id, run, bus, minutes),
        )
    return {"bus": bus, "route": route, "student": student, "run": run}


def build_world() -> World:
    marker = uuid.uuid4().hex[:8]
    world = World(marker=marker, accounts={}, emails={}, rows={}, school_a=None, school_b=None,
                  global_audit=None, support_audit=None)
    try:
        _populate(world)
    except Exception:
        drop_world(world)
        raise
    return world


def _populate(world: World) -> None:
    marker = world["marker"]
    with db() as conn:
        a, b = _school(conn, marker, "A"), _school(conn, marker, "B")
        world.update(school_a=a, school_b=b)
        acc = world["accounts"]
        _account(conn, world, "director_a", role="admin")
        _account(conn, world, "coordinator_a", role="admin")
        _account(conn, world, "removed_staff", role="admin")
        _account(conn, world, "demo_director", role="admin", disabled=True)
        _account(conn, world, "driver_shared", role="driver", pin_signed_in=True)
        _account(conn, world, "driver_a_only", role="driver", pin_signed_in=True)
        _account(conn, world, "parent_shared", role="parent")
        _account(conn, world, "parent_a_only", role="parent")
        _account(conn, world, "parent_pending_a", role="parent")
        _account(conn, world, "parent_unrelated", role="parent")
        _account(conn, world, "director_b", role="admin")
        provider = _account(conn, world, "provider", role=None)
        conn.execute(
            "insert into provider_accounts (user_id, totp_salt) values (%s, 'it-clear-salt')",
            (provider,),
        )

        # Memberships: the kept director also holds a removed coordinator row.
        _membership(conn, acc["director_a"], a, "director")
        _membership(conn, acc["director_a"], a, "coordinator", removed=True)
        _membership(conn, acc["coordinator_a"], a, "coordinator")
        _membership(conn, acc["removed_staff"], a, "coordinator", removed=True)
        _membership(conn, acc["demo_director"], a, "director")
        _membership(conn, acc["driver_shared"], a, "driver")
        _membership(conn, acc["driver_a_only"], a, "driver")
        _membership(conn, acc["director_b"], b, "director")
        _membership(conn, acc["driver_shared"], b, "driver")

        rows_a = _school_rows(conn, world, a, assigned=True)
        rows_b = _school_rows(conn, world, b, assigned=False)
        world["rows"] = {"a": rows_a, "b": rows_b}
        student_a1 = rows_a["student"]
        student_a2 = _id(conn, "insert into live_students (name, school_id) values (%s, %s)"
                         " returning id", (f"IT Clear Student 2 {marker}", a))
        conn.execute(
            "insert into live_student_routes (student_id, route_id, route_type, school_id)"
            " values (%s, %s, 'morning', %s)", (student_a1, rows_a["route"], a),
        )
        conn.execute(
            "insert into live_communicated_stops (student_id, route_type, school_id, stop_name)"
            " values (%s, 'morning', %s, 'IT Stop 1')", (student_a1, a),
        )
        conn.execute(
            "insert into live_student_absences (student_id, absence_date, school_id)"
            " values (%s, current_date + 1, %s)", (student_a1, a),
        )
        conn.execute(
            "insert into run_absences (run_id, student_name, school_id, student_id)"
            " values (%s, 'IT Clear Student 2', %s, %s)", (rows_a["run"], a, student_a2),
        )
        exception = _id(conn,
            "insert into run_exceptions (school_id, run_id, kind, student_id)"
            " values (%s, %s, 'absent-remote', %s) returning id", (a, rows_a["run"], student_a2),
        )
        conn.execute(
            "insert into run_exception_events (exception_id, school_id, run_id, student_id)"
            " values (%s, %s, %s, %s)", (exception, a, rows_a["run"], student_a2),
        )
        conn.execute(
            "insert into live_incidents (type, school_id, run_id, bus_id, driver_id)"
            " values ('traffic', %s, %s, %s, %s)",
            (a, rows_a["run"], rows_a["bus"], acc["driver_shared"]),
        )
        conn.execute(
            "insert into live_fleet_plans (school_id, status, created_by)"
            " values (%s, 'applied', %s)",
            (a, acc["demo_director"]),
        )
        conn.execute(
            "insert into live_fleet_plans (school_id, status, created_by)"
            " values (%s, 'applied', %s)",
            (b, acc["director_b"]),
        )
        for school in (a, a, b):
            conn.execute(
                "insert into pin_login_failures (school_id, source) values (%s, 'it-clear')",
                (school,),
            )
        conn.execute(
            "insert into driver_action_keys (school_id, driver_id, key, run_id, action,"
            " request_fingerprint) values (%s, %s, gen_random_uuid(), %s, 'arrive', 'it-clear')",
            (a, acc["driver_shared"], rows_a["run"]),
        )
        support = _id(conn,
            "insert into provider_support_sessions (provider_user_id, school_id, reason,"
            " started_at, ended_at, end_cause) values (%s, %s, 'IT clear rehearsal',"
            " now() - interval '1 day', now() - interval '23 hours', 'step-out') returning id",
            (provider, a),
        )
        world["support_session"] = support

        # Parent links: shared at both schools, only-at-A, pending at A, unrelated at B.
        for parent, student, school, status in (
            ("parent_shared", student_a1, a, "accepted"),
            ("parent_shared", rows_b["student"], b, "accepted"),
            ("parent_a_only", student_a1, a, "accepted"),
            ("parent_pending_a", student_a2, a, "pending"),
            ("parent_unrelated", rows_b["student"], b, "accepted"),
        ):
            conn.execute(
                "insert into live_parent_students (parent_id, student_id, status, school_id)"
                " values (%s, %s, %s, %s)", (acc[parent], student, status, school),
            )

        # Feed rows: at A (stamped, and one reachable only through its run),
        # at B, and account-level notices (no school).
        def note(user: str, school: str | None, student=None, run=None) -> str:
            return _id(conn,
                "insert into live_notifications (user_id, type, title, school_id, student_id,"
                " run_id) values (%s, 'custom', 'IT clear', %s, %s, %s) returning id",
                (acc[user], school, student, run),
            )

        note("parent_a_only", a, student_a1, rows_a["run"])
        note("parent_shared", a)
        note("parent_shared", None, run=rows_a["run"])
        world["shared_notice"] = note("parent_shared", None)
        note("parent_a_only", None)
        world["b_notice"] = note("parent_shared", b, rows_b["student"], rows_b["run"])

        # Audit at A (kept director, demo director, provider stepping in), at B
        # (director B, demo director) and one provider-global row.
        _audit(conn, a, acc["director_a"], world["emails"]["director_a"])
        _audit(conn, a, acc["demo_director"], world["emails"]["demo_director"])
        _audit(conn, a, provider, world["emails"]["provider"], kind="provider",
               support_session=support)
        _audit(conn, b, acc["director_b"], world["emails"]["director_b"])
        world["demo_audit_b"] = _audit(conn, b, acc["demo_director"],
                                       world["emails"]["demo_director"])
        world["global_audit"] = _id(conn,
            "insert into live_admin_audit (actor_id, actor_name, actor_email, action, school_id,"
            " actor_kind) values (%s, 'IT Clear', %s, 'provider-account-created', null,"
            " 'provider') returning id",
            (provider, world["emails"]["provider"]),
        )
        # A provider-global row naming the step-in at A: it stays, its link
        # goes null with the session, and the clear counts it as elsewhere.
        world["support_audit"] = _audit(conn, None, provider, world["emails"]["provider"],
                                        kind="provider", support_session=support)

        # The deleted accounts' own private rows.
        for user in ("parent_a_only", "coordinator_a"):
            conn.execute(
                "insert into auth_sessions (user_id, token_hash, expires_at, last_school_id)"
                " values (%s, %s, now() + interval '1 hour', %s)",
                (acc[user], f"it-clear-{marker}-{user}", a),
            )
        conn.execute(
            "insert into password_reset_tokens (user_id, token_hash, expires_at, purpose)"
            " values (%s, %s, now() + interval '1 hour', 'reset')",
            (acc["parent_a_only"], f"it-clear-{marker}-reset"),
        )
        conn.execute(
            "insert into live_push_subscriptions (user_id, endpoint) values (%s, %s)",
            (acc["parent_a_only"], f"https://push.example.test/it-clear-{marker}"),
        )


def drop_world(world: World) -> None:
    """Teardown only: every row the world (or a failed clear) left behind."""
    schools = [school for school in (world["school_a"], world["school_b"]) if school]
    accounts = list(world["accounts"].values())
    with db() as conn:
        conn.execute(
            "delete from live_notifications where school_id = any(%s::uuid[])"
            " or user_id = any(%s::uuid[])", (schools, accounts),
        )
        for table in (
            "live_incidents", "driver_action_keys", "live_fleet_plans", "run_exception_events",
            "run_exceptions", "run_positions", "run_participation", "run_absences", "run_stops",
            "live_runs", "live_parent_students", "live_student_absences",
            "live_communicated_stops", "live_student_routes", "live_route_stops",
            "live_students", "live_routes", "live_buses", "live_admin_audit",
            "provider_support_sessions", "pin_login_failures", "school_memberships",
        ):
            conn.execute(
                f"delete from {table} where school_id = any(%s::uuid[])",  # noqa: S608
                (schools,),
            )
        conn.execute(
            "delete from live_admin_audit where id = any(%s::uuid[])",
            ([row for row in (world["global_audit"], world["support_audit"]) if row],),
        )
        conn.execute(
            "delete from ops_job_runs where job = 'clear-school'"
            " and counts ->> 'school_id' = any(%s)", (schools,),
        )
        conn.execute("delete from live_schools where id = any(%s::uuid[])", (schools,))
        conn.execute("delete from app_users where id = any(%s::uuid[])", (accounts,))


# --- reading the world back ------------------------------------------------------


def school_table_names() -> list[str]:
    from app.dao import school_clear_dao

    return [table for table, _ in school_clear_dao.SCHOOL_TABLES]


def counts_at(school_id: str) -> dict[str, int]:
    """Rows per counted table carrying the school's id (a link or a feed row
    may carry it only through its student)."""
    with db() as conn:
        return {
            table: conn.execute(
                f"select count(*) as n from {table} where school_id = %s",  # noqa: S608
                (school_id,),
            ).fetchone()["n"]
            for table in school_table_names()
        }


def dump_at(school_id: str) -> dict[str, list]:
    """Every row carrying the school's id, per counted table, in a fixed order."""
    with db() as conn:
        return {
            table: [
                row["r"] for row in conn.execute(
                    f"select to_jsonb(t) as r from {table} t where school_id = %s"  # noqa: S608
                    " order by to_jsonb(t)::text",
                    (school_id,),
                ).fetchall()
            ]
            for table in school_table_names()
        }


def school_row(school_id: str) -> dict | None:
    with db() as conn:
        row = conn.execute(
            "select to_jsonb(s) as r from live_schools s where id = %s", (school_id,)
        ).fetchone()
    return row["r"] if row else None


def audit_row(audit_id: str) -> dict:
    with db() as conn:
        return conn.execute(
            "select to_jsonb(e) as r from live_admin_audit e where id = %s", (audit_id,)
        ).fetchone()["r"]


def account_exists(user_id: str) -> bool:
    with db() as conn:
        return conn.execute(
            "select exists (select 1 from app_users where id = %s) as e", (user_id,)
        ).fetchone()["e"]


def job_rows(school_id: str) -> list[dict]:
    with db() as conn:
        return conn.execute(
            "select * from ops_job_runs where job = 'clear-school' and counts ->> 'school_id' = %s",
            (school_id,),
        ).fetchall()


def fates(answer: dict, world: World) -> dict[str, str]:
    by_short = {line["short_id"]: line["fate"] for line in answer["accounts"]}
    return {
        label: by_short[user_id[:8]]
        for label, user_id in world["accounts"].items()
        if user_id[:8] in by_short
    }


def assert_no_full_email(text: str, world: World) -> None:
    for email in world["emails"].values():
        assert email not in text
    assert "it-clear-" not in text


# --- the dry run -----------------------------------------------------------------


@pytest.fixture(scope="module")
def world():
    built = build_world()
    try:
        yield built
    finally:
        drop_world(built)


def test_a_dry_run_reports_counts_and_accounts_and_changes_nothing(world, caplog, capsys):
    a, b = world["school_a"], world["school_b"]
    before_a, before_b, school_before = dump_at(a), dump_at(b), school_row(a)
    with caplog.at_level(logging.DEBUG):
        dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])

    assert dry["status"] == "ok", dry
    assert dry["mode"] == "dry-run" and dry["committed"] is False
    assert dry["school"] == {"id": a, "name": f"IT Clear A {world['marker']}"}
    assert re.fullmatch(r"[0-9a-f]{64}", dry["digest"])
    school = dry["counts"]["school"]
    # Cascaded children are counted, not only the rows the deletes name.
    assert school["live_runs"] == 1
    assert school["run_stops"] == 2
    assert school["run_positions"] == 3
    assert school["run_participation"] == 1
    assert school["run_absences"] == 1
    assert school["run_exceptions"] == 1
    assert school["run_exception_events"] == 1
    assert school["live_buses"] == 1 and school["live_routes"] == 1
    assert school["live_route_stops"] == 2
    assert school["live_students"] == 2
    assert school["live_student_routes"] == 1
    assert school["live_communicated_stops"] == 1
    assert school["live_student_absences"] == 1
    assert school["live_parent_students"] == 3
    assert school["live_notifications"] == 3  # two stamped, one through its run only
    assert school["live_incidents"] == 1
    assert school["live_fleet_plans"] == 1
    assert school["live_admin_audit"] == 3
    assert school["provider_support_sessions"] == 1
    assert school["pin_login_failures"] == 2
    assert school["driver_action_keys"] == 1
    assert school["school_memberships"] == 6  # all but the kept director's live row
    assert dry["remaining"]["school_memberships"] == 1
    assert {t: n for t, n in dry["remaining"].items() if t != "school_memberships"} == {
        t: 0 for t in school_table_names() if t != "school_memberships"
    }

    accounts = dry["counts"]["accounts"]
    assert accounts["app_users"] == 6
    assert accounts["app_user_roles"] == 6
    assert accounts["auth_sessions"] == 2
    assert accounts["password_reset_tokens"] == 1
    assert accounts["live_push_subscriptions"] == 1
    assert accounts["live_notifications"] == 1  # the account-level notice; A's are above
    assert dry["counts"]["elsewhere"]["live_admin_audit.actor_id"] == 1
    # The provider-global audit row naming A's support session.
    assert dry["counts"]["elsewhere"]["live_admin_audit.support_session_id"] == 1
    assert sum(dry["counts"]["elsewhere"].values()) == 2

    assert fates(dry, world) == {
        "director_a": "keep",
        "coordinator_a": "delete",
        "removed_staff": "delete",
        "demo_director": "delete",
        "driver_shared": "keep-other-access",
        "driver_a_only": "delete",
        "parent_shared": "keep-other-access",
        "parent_a_only": "delete",
        "parent_pending_a": "delete",
    }
    assert dry["warnings"] == []

    lines = {line["short_id"]: line for line in dry["accounts"]}
    demo = lines[world["accounts"]["demo_director"][:8]]
    assert demo["disabled"] is True
    assert demo["memberships_here"] == ["director:active"]
    assert demo["email"] == "i***@s***.test"
    driver = lines[world["accounts"]["driver_a_only"][:8]]
    assert driver["role"] == "driver"
    assert date.fromisoformat(driver["last_pin_sign_in"]) >= date.today() - timedelta(days=3)
    assert driver["created"] == date.today().isoformat()
    shared = lines[world["accounts"]["parent_shared"][:8]]
    assert shared["other_access"] == ["parent-link"]
    assert lines[world["accounts"]["driver_shared"][:8]]["other_access"] == ["membership"]
    for line in dry["accounts"]:
        assert MASKED.fullmatch(line["email"]), line["email"]
        assert line["demo"] is False
        assert len(line["short_id"]) == 8

    # Nothing changed, nothing was recorded, nothing leaked.
    assert dump_at(a) == before_a and dump_at(b) == before_b
    assert school_row(a) == school_before
    assert all(account_exists(user) for user in world["accounts"].values())
    assert job_rows(a) == []
    assert_no_full_email(json.dumps(dry), world)
    out = capsys.readouterr()
    assert_no_full_email(caplog.text + out.out + out.err, world)


def test_without_a_kept_director_the_dry_run_warns(world):
    dry = clear(world["school_a"])
    assert dry["status"] == "ok", dry
    assert dry["warnings"] == ["no director kept"]
    assert fates(dry, world)["director_a"] == "delete"
    coordinator_kept = clear(world["school_a"], keep_user_ids=[world["accounts"]["coordinator_a"]])
    assert coordinator_kept["warnings"] == ["no director kept"]


def test_a_keep_id_may_be_the_short_id_the_dry_run_shows(world):
    full = clear(world["school_a"], keep_user_ids=[world["accounts"]["director_a"]])
    short = clear(world["school_a"], keep_user_ids=[world["accounts"]["director_a"][:8]])
    assert short["status"] == "ok", short
    assert short["digest"] == full["digest"]
    assert short["counts"] == full["counts"]


def test_the_demo_flag_reads_the_same_source_as_tenancy_preflight(world):
    """mary@saferide.test is one of the seed's demo addresses (the verify
    handler's demo-identities list). A removed membership of hers at this
    world's school A makes her a candidate for one dry run, then goes."""
    with db() as conn:
        mary = conn.execute(
            "select id from app_users where email = 'mary@saferide.test'"
        ).fetchone()
        if mary is None:
            pytest.skip("the local seed's demo driver is not present")
        membership = _id(conn,
            "insert into school_memberships (user_id, school_id, role, state, removed_at)"
            " values (%s, %s, 'driver', 'active', now()) returning id",
            (mary["id"], world["school_a"]),
        )
    try:
        dry = clear(world["school_a"], keep_user_ids=[world["accounts"]["director_a"]])
    finally:
        with db() as conn:
            conn.execute("delete from school_memberships where id = %s", (membership,))
    assert dry["status"] == "ok", dry
    [line] = [line for line in dry["accounts"] if line["short_id"] == str(mary["id"])[:8]]
    assert line["demo"] is True
    assert line["email"] == "m***@s***.test"
    assert line["fate"] == "keep-other-access"  # her seeded membership elsewhere keeps her


# --- refusals --------------------------------------------------------------------


def test_a_student_added_after_the_dry_run_refuses_the_apply_and_changes_nothing(world):
    a = world["school_a"]
    dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])
    with db() as conn:
        extra = _id(conn, "insert into live_students (name, school_id) values (%s, %s)"
                    " returning id", ("IT Clear late student", a))
    try:
        before = dump_at(a), dump_at(world["school_b"])
        refused = apply_from(dry)
        assert refused["status"] == "error"
        assert "differ" in refused["reason"]
        assert refused["differences"]["school.live_students"] == {"expected": 2, "now": 3}
        assert (dump_at(a), dump_at(world["school_b"])) == before
        assert job_rows(a) == []
    finally:
        with db() as conn:
            conn.execute("delete from live_students where id = %s", (extra,))


def test_a_keep_list_other_than_the_dry_runs_refuses_the_apply(world):
    a = world["school_a"]
    dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])
    before = dump_at(a)
    refused = clear(
        a, "apply", keep_user_ids=[world["accounts"]["coordinator_a"]],
        expect={"counts": dry["counts"], "digest": dry["digest"]}, snapshot=SNAPSHOT,
    )
    assert refused["status"] == "error"
    assert "differ" in refused["reason"]
    assert dump_at(a) == before


def test_a_fate_that_flips_with_equal_counts_refuses_the_apply_on_the_digest(world):
    """Two parents linked at A: X only there, Y also at B. Moving Y's B link
    to X between dry run and apply swaps their fates (X kept, Y deleted)
    while every count stays the same: only the digest tells them apart."""
    a, b = world["school_a"], world["school_b"]
    student_a, student_b = world["rows"]["a"]["student"], world["rows"]["b"]["student"]
    with db() as conn:
        x = _account(conn, world, "swap_x", role="parent")
        y = _account(conn, world, "swap_y", role="parent")
        for parent, student, school in ((x, student_a, a), (y, student_a, a), (y, student_b, b)):
            conn.execute(
                "insert into live_parent_students (parent_id, student_id, status, school_id)"
                " values (%s, %s, 'accepted', %s)", (parent, student, school),
            )
    try:
        dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])
        assert dry["status"] == "ok", dry
        assert {k: v for k, v in fates(dry, world).items() if k.startswith("swap_")} == {
            "swap_x": "delete", "swap_y": "keep-other-access",
        }
        with db() as conn:
            conn.execute(
                "update live_parent_students set parent_id = %s"
                " where parent_id = %s and school_id = %s", (x, y, b),
            )
        before = dump_at(a), dump_at(b)
        refused = apply_from(dry)
        assert refused["status"] == "error", refused
        assert "differ" in refused["reason"]
        assert refused["differences"] == {}
        assert refused["digest_matches"] is False
        assert (dump_at(a), dump_at(b)) == before
        assert account_exists(x) and account_exists(y)
        assert job_rows(a) == []
    finally:
        with db() as conn:
            conn.execute(
                "delete from live_parent_students where parent_id = any(%s::uuid[])", ([x, y],),
            )
            conn.execute("delete from app_users where id = any(%s::uuid[])", ([x, y],))
        for label in ("swap_x", "swap_y"):
            world["accounts"].pop(label)
            world["emails"].pop(label)


def test_a_school_row_held_by_another_transaction_refuses_without_waiting(world):
    """The clear takes the school row with ``for update nowait``: a school
    write still open (here a held row lock) refuses both modes at once, as
    an answer, and nothing is deleted."""
    a = world["school_a"]
    dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])
    assert dry["status"] == "ok", dry
    before = dump_at(a), dump_at(world["school_b"]), school_row(a)
    holder = psycopg.connect(DSN, row_factory=dict_row)
    try:
        holder.execute("select id from live_schools where id = %s for update", (a,))
        for call in (lambda: clear(a), lambda: apply_from(dry)):
            started = time.monotonic()
            answer = call()
            waited = time.monotonic() - started
            assert answer["status"] == "error", answer
            assert "LockNotAvailable" in answer["reason"]
            assert "nothing was deleted, run it again" in answer["reason"]
            # Well under the 5 s lock timeout: the clear never queued for the row.
            assert waited < 3, waited
    finally:
        holder.rollback()
        holder.close()
    assert (dump_at(a), dump_at(world["school_b"]), school_row(a)) == before
    assert all(account_exists(user) for user in world["accounts"].values())
    assert job_rows(a) == []


def test_an_open_run_refuses_both_modes(world):
    a, run = world["school_a"], world["rows"]["a"]["run"]
    dry = clear(a, keep_user_ids=[world["accounts"]["director_a"]])
    with db() as conn:
        conn.execute("update live_runs set status = 'in-progress' where id = %s", (run,))
    try:
        for answer in (clear(a), apply_from(dry)):
            assert answer["status"] == "error"
            assert "open run" in answer["reason"]
    finally:
        with db() as conn:
            conn.execute("update live_runs set status = 'completed' where id = %s", (run,))


def test_an_active_provider_step_in_refuses(world):
    a = world["school_a"]
    with db() as conn:
        session = _id(conn,
            "insert into provider_support_sessions (provider_user_id, school_id, reason)"
            " values (%s, %s, 'IT clear live step-in') returning id",
            (world["accounts"]["provider"], a),
        )
    try:
        answer = clear(a)
        assert answer["status"] == "error"
        assert "step-in" in answer["reason"]
    finally:
        with db() as conn:
            conn.execute("delete from provider_support_sessions where id = %s", (session,))


def test_a_step_in_past_its_four_hours_does_not_refuse(world):
    """An unended row older than the step-in's hard lifetime is no access
    (auth_dao.get_session_user hides it); it is counted and cleared."""
    a = world["school_a"]
    with db() as conn:
        session = _id(conn,
            "insert into provider_support_sessions (provider_user_id, school_id, reason,"
            " started_at) values (%s, %s, 'IT clear stale', now() - interval '5 hours')"
            " returning id",
            (world["accounts"]["provider"], a),
        )
    try:
        answer = clear(a)
        assert answer["status"] == "ok", answer
        assert answer["counts"]["school"]["provider_support_sessions"] == 2
    finally:
        with db() as conn:
            conn.execute("delete from provider_support_sessions where id = %s", (session,))


@pytest.mark.parametrize("label", ["driver_shared", "removed_staff", "parent_a_only", "director_b"])
def test_a_keep_id_that_is_not_active_staff_here_refuses(world, label):
    answer = clear(world["school_a"], keep_user_ids=[world["accounts"][label]])
    assert answer["status"] == "error"
    assert "not active staff" in answer["reason"]


def test_an_unknown_keep_id_refuses(world):
    answer = clear(world["school_a"], keep_user_ids=[str(uuid.uuid4())])
    assert answer["status"] == "error"
    assert "not active staff" in answer["reason"]


def test_an_unknown_school_is_an_error_and_no_migration_runs(monkeypatch):
    from app import migrate_handler

    def never(*args, **kwargs):
        raise AssertionError("migrations must not run on an action")

    monkeypatch.setattr(migrate_handler, "_apply_dir", never)
    answer = clear(str(uuid.uuid4()))
    assert answer == {
        "status": "error", "action": "clear-school", "reason": "unknown school",
    }


def test_an_apply_without_a_snapshot_or_an_expectation_is_refused(world):
    dry = clear(world["school_a"], keep_user_ids=[world["accounts"]["director_a"]])
    expect = {"counts": dry["counts"], "digest": dry["digest"]}
    keep = dry["keep_user_ids"]
    no_snapshot = clear(world["school_a"], "apply", keep_user_ids=keep, expect=expect)
    no_expect = clear(world["school_a"], "apply", keep_user_ids=keep, snapshot=SNAPSHOT)
    assert no_snapshot["status"] == "error" and "snapshot" in no_snapshot["reason"]
    assert no_expect["status"] == "error" and "expect" in no_expect["reason"]
    assert job_rows(world["school_a"]) == []


def test_after_the_disarm_date_both_modes_are_refused(world, monkeypatch):
    from app.dao import school_clear_dao

    dry = clear(world["school_a"], keep_user_ids=[world["accounts"]["director_a"]])
    monkeypatch.setattr(
        school_clear_dao, "utcnow", lambda: datetime(2026, 12, 20, 0, 0, tzinfo=UTC)
    )
    for answer in (clear(world["school_a"]), apply_from(dry)):
        assert answer["status"] == "error"
        assert "disarmed" in answer["reason"]
    assert account_exists(world["accounts"]["coordinator_a"])


# --- the apply -------------------------------------------------------------------


@pytest.fixture(scope="module")
def applied():
    """A fresh world, read, dry-run, applied and dry-run again."""
    built = build_world()
    a, b = built["school_a"], built["school_b"]
    try:
        state = {
            "world": built,
            "dump_b": dump_at(b),
            "counts_b": counts_at(b),
            "school_a": school_row(a),
            "global_audit": audit_row(built["global_audit"]),
            "support_audit": audit_row(built["support_audit"]),
        }
        state["dry"] = clear(a, keep_user_ids=[built["accounts"]["director_a"]])
        assert state["dry"]["status"] == "ok", state["dry"]
        state["apply"] = apply_from(state["dry"])
        assert state["apply"]["status"] == "ok", state["apply"]
        state["second"] = clear(a, keep_user_ids=[built["accounts"]["director_a"]])
        yield state
    finally:
        drop_world(built)


def test_the_apply_commits_what_the_dry_run_showed(applied):
    dry, done = applied["dry"], applied["apply"]
    assert done["mode"] == "apply" and done["committed"] is True
    assert done["counts"] == dry["counts"]
    assert done["digest"] == dry["digest"]
    assert done["snapshot"] == SNAPSHOT
    a = applied["world"]["school_a"]
    remaining = counts_at(a)
    assert remaining["school_memberships"] == 1
    assert {t: n for t, n in remaining.items() if t != "school_memberships"} == {
        t: 0 for t in school_table_names() if t != "school_memberships"
    }
    with db() as conn:
        # Nothing reachable from the school's students or runs survives either.
        assert conn.execute(
            "select count(*) as n from live_parent_students where student_id = any(%s::uuid[])",
            ([applied["world"]["rows"]["a"]["student"]],),
        ).fetchone()["n"] == 0
    assert_no_full_email(json.dumps(done), applied["world"])


def test_the_school_row_codes_settings_and_kept_director_stay(applied):
    world = applied["world"]
    a = world["school_a"]
    assert school_row(a) == applied["school_a"]
    with db() as conn:
        kept = conn.execute(
            "select user_id::text as user_id, role, removed_at from school_memberships"
            " where school_id = %s", (a,),
        ).fetchall()
    assert kept == [{"user_id": world["accounts"]["director_a"], "role": "director",
                     "removed_at": None}]
    assert account_exists(world["accounts"]["director_a"])


def test_a_second_dry_run_reports_zeros(applied):
    second = applied["second"]
    assert second["status"] == "ok", second
    for section in ("school", "accounts", "elsewhere"):
        assert set(second["counts"][section].values()) == {0}, second["counts"][section]
    assert fates(second, applied["world"]) == {"director_a": "keep"}


def test_ae4_a_parent_and_a_driver_shared_with_school_b_keep_their_identity(applied):
    world = applied["world"]
    acc = world["accounts"]
    assert account_exists(acc["parent_shared"]) and account_exists(acc["driver_shared"])
    with db() as conn:
        links = conn.execute(
            "select school_id::text as school_id from live_parent_students where parent_id = %s",
            (acc["parent_shared"],),
        ).fetchall()
        memberships = conn.execute(
            "select school_id::text as school_id from school_memberships where user_id = %s",
            (acc["driver_shared"],),
        ).fetchall()
        notices = {
            str(row["id"]) for row in conn.execute(
                "select id from live_notifications where user_id = %s", (acc["parent_shared"],)
            ).fetchall()
        }
    assert links == [{"school_id": world["school_b"]}]
    assert memberships == [{"school_id": world["school_b"]}]
    # Its account-level notice and school B's feed row stay; A's went.
    assert notices == {world["shared_notice"], world["b_notice"]}


def test_a_parent_linked_only_here_goes_despite_its_parent_role(applied):
    acc = applied["world"]["accounts"]
    assert not account_exists(acc["parent_a_only"])
    assert not account_exists(acc["parent_pending_a"])
    assert not account_exists(acc["coordinator_a"])
    assert not account_exists(acc["removed_staff"])
    assert not account_exists(acc["driver_a_only"])
    with db() as conn:
        for table in ("app_user_roles", "auth_sessions", "password_reset_tokens",
                      "live_push_subscriptions", "live_notifications"):
            assert conn.execute(
                f"select count(*) as n from {table} where user_id = %s",  # noqa: S608
                (acc["parent_a_only"],),
            ).fetchone()["n"] == 0, table


def test_an_unrelated_parent_and_the_provider_are_untouched(applied):
    world = applied["world"]
    acc = world["accounts"]
    assert account_exists(acc["parent_unrelated"])
    assert account_exists(acc["provider"])
    assert account_exists(acc["director_b"])
    with db() as conn:
        assert conn.execute(
            "select count(*) as n from live_parent_students where parent_id = %s",
            (acc["parent_unrelated"],),
        ).fetchone()["n"] == 1
    assert audit_row(world["global_audit"]) == applied["global_audit"]


def test_an_audit_row_elsewhere_keeps_its_row_and_loses_the_support_session_link(applied):
    world = applied["world"]
    before = applied["support_audit"]
    assert before["support_session_id"] == world["support_session"]
    assert applied["dry"]["counts"]["elsewhere"]["live_admin_audit.support_session_id"] == 1
    assert audit_row(world["support_audit"]) == {**before, "support_session_id": None}


def test_the_disabled_director_goes_and_its_audit_at_b_keeps_a_null_actor(applied):
    world = applied["world"]
    assert not account_exists(world["accounts"]["demo_director"])
    with db() as conn:
        row = conn.execute(
            "select actor_id, school_id::text as school_id from live_admin_audit where id = %s",
            (world["demo_audit_b"],),
        ).fetchone()
    assert row == {"actor_id": None, "school_id": world["school_b"]}


def test_school_bs_rows_are_identical_but_for_the_deleted_actor(applied):
    world = applied["world"]
    b = world["school_b"]
    assert counts_at(b) == applied["counts_b"]
    expected = applied["dump_b"]
    deleted_actor = world["accounts"]["demo_director"]
    expected["live_admin_audit"] = sorted(
        (
            {**row, "actor_id": None} if row["actor_id"] == deleted_actor else row
            for row in expected["live_admin_audit"]
        ),
        key=lambda row: json.dumps(row, sort_keys=True),
    )
    after = dump_at(b)
    after["live_admin_audit"] = sorted(
        after["live_admin_audit"], key=lambda row: json.dumps(row, sort_keys=True)
    )
    assert after == expected


def test_only_the_apply_writes_a_job_row_with_the_snapshot_name(applied):
    a = applied["world"]["school_a"]
    [row] = job_rows(a)
    assert row["status"] == "ok" and row["finished_at"] is not None
    assert row["id"] == applied["apply"]["job_run_id"]
    assert row["counts"]["snapshot"] == SNAPSHOT
    assert row["counts"]["school_id"] == a
    assert row["counts"]["digest"] == applied["dry"]["digest"]
    assert row["counts"]["counts"] == applied["dry"]["counts"]
    assert_no_full_email(json.dumps(row["counts"]), applied["world"])


# --- the counted list covers the schema ------------------------------------------


def test_every_table_that_references_live_schools_is_counted():
    """A new table pointing at live_schools must join the clear's list (or be
    named as not school data), or this fails."""
    from app.dao import school_clear_dao

    with db() as conn:
        referencing = {
            row["tbl"] for row in conn.execute(
                "select distinct c.conrelid::regclass::text as tbl from pg_constraint c"
                " where c.confrelid = 'public.live_schools'::regclass and c.contype = 'f'"
            ).fetchall()
        }
        school_id_tables = conn.execute(
            "select c.table_name, f.confrelid::regclass::text as target"
            " from information_schema.columns c"
            " join information_schema.tables t on t.table_schema = c.table_schema"
            "  and t.table_name = c.table_name and t.table_type = 'BASE TABLE'"
            " left join pg_constraint f on f.conrelid = (c.table_schema || '.' || c.table_name)"
            "::regclass and f.contype = 'f' and f.conkey = array[("
            "  select attnum from pg_attribute where attrelid = f.conrelid"
            "  and attname = 'school_id')]"
            " where c.table_schema = 'public' and c.column_name = 'school_id'"
        ).fetchall()
    counted = set(school_table_names())
    named = set(school_clear_dao.SCHOOL_REFERENCES_NOT_CLEARED)
    assert not (referencing - counted - named), sorted(referencing - counted - named)
    # Every other school_id column belongs to the pre-live legacy schema,
    # whose ids are `schools` rows, never live_schools ones.
    others = {(row["table_name"], row["target"]) for row in school_id_tables
              if row["table_name"] not in counted}
    assert {target for _, target in others} <= {"schools"}, sorted(others)
    # Every counted table exists and carries a school_id column.
    assert counted <= {row["table_name"] for row in school_id_tables}
