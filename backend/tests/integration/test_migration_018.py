"""Migration 018: the driver's last PIN sign-in, kept on the account
(``app_users.last_pin_sign_in_at``) so the nightly session purge cannot blank
the hardening check ``driver-last-sign-in-per-school``.

Every probe that writes runs inside a transaction that is rolled back, so the
shared local database is left exactly as the reset script made it. The
populated-apply rehearsal removes the column inside such a transaction,
inserts the rows 018 must backfill from, and applies 018 over them the way
the migrate Lambda does (the whole file through simple-query exec_). The
double-apply against the reset database runs in test_tenancy_schema.py with
the other re-apply checks.
"""

import os
from pathlib import Path

import psycopg
import pytest
from psycopg.pq import ExecStatus

from conftest import DSN, SCHOOL_A_ID

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="needs the local stack; set RUN_INTEGRATION=1",
)

MIGRATION_018 = (
    Path(__file__).resolve().parents[2] / "db/migrations/018_driver_last_pin_sign_in.sql"
)


@pytest.fixture()
def conn():
    with psycopg.connect(DSN, autocommit=True) as c:
        yield c


@pytest.fixture()
def tx():
    """A master-role transaction that is always rolled back."""
    with psycopg.connect(DSN) as c:
        try:
            yield c
        finally:
            c.rollback()


def _column(conn):
    return conn.execute(
        "select is_nullable, column_default, data_type from information_schema.columns"
        " where table_schema = 'public' and table_name = 'app_users'"
        " and column_name = 'last_pin_sign_in_at'"
    ).fetchone()


def _apply_018(tx):
    result = tx.pgconn.exec_(MIGRATION_018.read_text().encode())
    assert result.status in (
        ExecStatus.COMMAND_OK, ExecStatus.TUPLES_OK, ExecStatus.EMPTY_QUERY
    ), result.error_message.decode()


def test_the_column_is_nullable_with_no_default_and_the_runtime_role_writes_it(conn):
    assert _column(conn) == ("YES", None, "timestamp with time zone")
    assert conn.execute(
        "select has_column_privilege('saferide_app', 'public.app_users',"
        " 'last_pin_sign_in_at', 'update')"
    ).fetchone() == (True,)


def _user(tx, marker, role):
    user_id = tx.execute(
        "insert into app_users (email, password_hash, full_name)"
        " values (%s, 'not-a-hash', %s) returning id",
        (f"it-018-{marker}@saferide.test", f"IT 018 {marker}"),
    ).fetchone()[0]
    tx.execute("insert into app_user_roles (user_id, role) values (%s, %s)", (user_id, role))
    return user_id


def _session(tx, user_id, hours_ago, marker, school=None):
    """A session row as the code writes it: a PIN sign-in names its bound
    school (``school``); a password sign-in names none."""
    return tx.execute(
        "insert into auth_sessions (user_id, token_hash, expires_at, created_at, last_school_id)"
        " values (%s, %s, now() - make_interval(hours => %s) + interval '16 hours',"
        " now() - make_interval(hours => %s), %s) returning created_at",
        (user_id, f"it-018-{marker}", hours_ago, hours_ago, school),
    ).fetchone()[0]


def _membership(tx, user_id, role, *, removed=False):
    tx.execute(
        "insert into school_memberships"
        " (user_id, school_id, role, state, accepted_at, removed_at)"
        " values (%s, %s, %s, 'active', now(), case when %s then now() end)",
        (user_id, SCHOOL_A_ID, role, removed),
    )


def _stamps(tx, *user_ids):
    return [
        tx.execute(
            "select last_pin_sign_in_at from app_users where id = %s", (u,)
        ).fetchone()[0]
        for u in user_ids
    ]


def test_018_backfills_the_newest_pin_shaped_session_and_reapplies_as_a_noop(tx):
    tx.execute("set local lock_timeout = '5s'")
    tx.execute("alter table app_users drop column last_pin_sign_in_at")
    assert _column(tx) is None

    # Two PIN sign-ins and a later password sign-in: the newest PIN one wins.
    driver = _user(tx, "driver", "driver")
    _membership(tx, driver, "driver")
    _session(tx, driver, 72, "driver-old", SCHOOL_A_ID)
    newest_pin = _session(tx, driver, 3, "driver-new", SCHOOL_A_ID)
    _session(tx, driver, 1, "driver-password")
    # A removed driver membership still names a driver: the stamp is per
    # account, and the check filters to active memberships itself.
    former = _user(tx, "former", "driver")
    _membership(tx, former, "driver", removed=True)
    former_pin = _session(tx, former, 5, "former", SCHOOL_A_ID)
    # Signed in by password only: no PIN proven, no stamp.
    by_password = _user(tx, "by-password", "driver")
    _membership(tx, by_password, "driver")
    _session(tx, by_password, 2, "by-password")
    # A director who also drives: the staff guard writes last_school_id
    # too, so the session cannot be told apart and the account stays null.
    dual = _user(tx, "dual", "driver")
    _membership(tx, dual, "driver")
    _membership(tx, dual, "director")
    _session(tx, dual, 2, "dual", SCHOOL_A_ID)
    # A parent signed in, never by PIN; a driver with no session left.
    parent = _user(tx, "parent", "parent")
    _session(tx, parent, 1, "parent")
    unseen = _user(tx, "unseen", "driver")
    _membership(tx, unseen, "driver")
    everyone = (driver, former, by_password, dual, parent, unseen)

    _apply_018(tx)
    assert _column(tx) == ("YES", None, "timestamp with time zone")
    assert _stamps(tx, *everyone) == [newest_pin, former_pin, None, None, None, None]

    # A second apply only fills an empty stamp: newer sessions of either
    # kind never rewrite a stamp (the code keeps it current from here on).
    _session(tx, driver, 0, "driver-later-password")
    _session(tx, former, 0, "former-later-pin", SCHOOL_A_ID)
    after = _stamps(tx, *everyone)
    _apply_018(tx)
    assert _stamps(tx, *everyone) == after
