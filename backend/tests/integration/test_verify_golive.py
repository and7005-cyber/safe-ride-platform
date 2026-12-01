"""The `golive` check set (go-live plan U4): the run scorecard, the school
inventory and driver readiness, read in-process against the local stack's
database like the other verify suites.

The fixture builds two throwaway schools by SQL — the Lambda reads rows, so
the rows are the contract — with runs whose counts are known by construction,
then removes everything it made. The seeded demo schools are never touched.
"""

import json
import os
import uuid

import psycopg
import pytest

from conftest import DSN

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_INTEGRATION") != "1",
    reason="needs the local stack; set RUN_INTEGRATION=1",
)

DAY = 86_400
# Seconds after Start Run at which run 1's trail rows arrive: the longest
# interval is 45 s -> 165 s.
RUN1_TRAIL = (0, 30, 45, 165, 195)
RUN1_LONGEST_GAP = 120.0


@pytest.fixture()
def verify(monkeypatch):
    monkeypatch.setenv("DATABASE_URL", DSN)
    from app import verify_handler

    return verify_handler


class _World:
    def __init__(self, pg: psycopg.Connection, marker: str):
        self.pg = pg
        self.marker = marker
        self.schools: list[str] = []
        self.users: list[str] = []

    def one(self, sql: str, params: tuple = ()) -> str:
        return str(self.pg.execute(sql, params).fetchone()[0])

    def school(self, label: str, retention_days: int | None = None) -> str:
        school_id = self.one(
            "insert into live_schools (name, lat, lng, code, position_retention_days)"
            " values (%s, -1.29, 36.82, %s, %s) returning id",
            (f"IT Golive {label} {self.marker}", f"IT-GL{label}-{self.marker}", retention_days),
        )
        self.schools.append(school_id)
        return school_id

    def user(
        self, role: str, *, pin: bool = False, signed_in_ago_s: int | None = None,
        verification_required: bool = False, verified: bool = False, disabled: bool = False,
    ) -> str:
        n = len(self.users)
        user_id = self.one(
            "insert into app_users (email, password_hash, full_name, pin_hash,"
            " last_pin_sign_in_at, email_verification_required, email_verified_at, disabled_at)"
            " values (%s, 'x', %s, %s,"
            " case when %s::int is null then null else now() - make_interval(secs => %s::int) end,"
            " %s, case when %s then now() end, case when %s then now() end) returning id",
            (
                f"it-golive-{role}-{n}-{self.marker}@saferide.test", f"IT Golive Person {n}",
                f"v2:it-golive-{uuid.uuid4().hex}" if pin else None,
                signed_in_ago_s, signed_in_ago_s, verification_required, verified, disabled,
            ),
        )
        self.users.append(user_id)
        return user_id

    def member(self, user_id: str, school_id: str, role: str, *, state: str = "active",
               removed: bool = False) -> None:
        self.pg.execute(
            "insert into school_memberships (user_id, school_id, role, state, accepted_at,"
            " removed_at) values (%s, %s, %s, %s, now(), case when %s then now() end)",
            (user_id, school_id, role, state, removed),
        )

    def bus(self, school_id: str, name: str, driver_id: str | None = None) -> str:
        return self.one(
            "insert into live_buses (name, school_id, driver_id) values (%s, %s, %s) returning id",
            (f"{name} {self.marker}", school_id, driver_id),
        )

    def route(self, school_id: str, name: str, kind: str, bus_id: str, stops: list) -> str:
        route_id = self.one(
            "insert into live_routes (name, type, bus_id, school_id) values (%s, %s, %s, %s)"
            " returning id",
            (f"{name} {self.marker}", kind, bus_id, school_id),
        )
        for order, student_id in stops:
            self.pg.execute(
                "insert into live_route_stops (route_id, name, stop_order, is_school_gate,"
                " student_id, school_id) values (%s, %s, %s, %s, %s, %s)",
                (route_id, f"IT GL Stop {order}", order, student_id is None, student_id, school_id),
            )
        return route_id

    def student(self, school_id: str, n: int) -> str:
        return self.one(
            "insert into live_students (name, school_id) values (%s, %s) returning id",
            (f"IT Golive Child {n} {self.marker}", school_id),
        )

    def run(self, school_id: str, *, kind: str, age_s: int, bus_id: str, route_id: str | None,
            driver_id: str | None, same_date_as: str | None = None) -> str:
        date_sql = (
            "(select date from live_runs where id = %s)" if same_date_as
            else "((now() - make_interval(secs => %s)) at time zone 'Africa/Nairobi')::date"
        )
        return self.one(
            "insert into live_runs (bus_id, route_id, school_id, driver_id, type, date,"
            " start_time, end_time, status, created_at)"
            f" values (%s, %s, %s, %s, %s, {date_sql}, '06:30', '07:40', 'completed',"
            " now() - make_interval(secs => %s)) returning id",
            (bus_id, route_id, school_id, driver_id, kind, same_date_as or age_s, age_s),
        )

    def run_stop(self, run_id: str, school_id: str, order: int, student_id: str | None,
                 *, arrived: bool) -> None:
        self.pg.execute(
            "insert into run_stops (run_id, stop_order, name, is_school_gate, student_id,"
            " school_id, arrived_at) values (%s, %s, %s, %s, %s, %s,"
            " case when %s then now() end)",
            (run_id, order, f"IT GL Stop {order}", student_id is None, student_id, school_id,
             arrived),
        )

    def participation(self, run_id: str, school_id: str, student_id: str, *,
                      boarded: bool = False, presumed: bool = False,
                      dropped_off: bool = False) -> None:
        self.pg.execute(
            "insert into run_participation (run_id, student_id, student_name, boarded_at,"
            " boarded_presumed, dropped_off_at, school_id)"
            " values (%s, %s, 'IT Golive Child', case when %s then now() end, %s,"
            " case when %s then now() end, %s)",
            (run_id, student_id, boarded, presumed, dropped_off, school_id),
        )

    def absence(self, school_id: str, student_id: str, run_id: str, scope: str) -> None:
        self.pg.execute(
            "insert into live_student_absences (student_id, absence_date, scope, school_id)"
            " values (%s, (select date from live_runs where id = %s), %s, %s)",
            (student_id, run_id, scope, school_id),
        )

    def positions(self, run_id: str, school_id: str, bus_id: str, offsets_s) -> None:
        for offset in offsets_s:
            self.pg.execute(
                "insert into run_positions (school_id, run_id, bus_id, source, lat, lng,"
                " captured_at, received_at)"
                " select %s, r.id, %s, 'ping', -1.29, 36.82,"
                " r.created_at + make_interval(secs => %s),"
                " r.created_at + make_interval(secs => %s)"
                " from live_runs r where r.id = %s",
                (school_id, bus_id, offset, offset, run_id),
            )

    def notification(self, school_id: str, run_id: str, user_id: str,
                     student_id: str | None, kind: str) -> None:
        self.pg.execute(
            "insert into live_notifications (user_id, student_id, run_id, type, title, school_id)"
            " values (%s, %s, %s, %s, 'IT Golive', %s)",
            (user_id, student_id, run_id, kind, school_id),
        )

    def cleanup(self) -> None:
        for school_id in self.schools:
            for table in (
                "live_notifications", "live_admin_audit", "live_runs",
                "live_student_absences", "live_students", "live_routes", "live_buses",
                "school_memberships",
            ):
                self.pg.execute(
                    f"delete from {table} where school_id = %s", (school_id,)  # noqa: S608
                )
            self.pg.execute("delete from live_schools where id = %s", (school_id,))
        if self.users:
            self.pg.execute("delete from app_users where id = any(%s::uuid[])", (self.users,))


@pytest.fixture(scope="module")
def world():
    """School A holds every scored case; school B holds a run, a driver and a
    trail that must never appear in A's reads."""
    marker = uuid.uuid4().hex[:8]
    with psycopg.connect(DSN, autocommit=True) as pg:
        w = _World(pg, marker)
        try:
            a = w.school("A", retention_days=7)
            b = w.school("B")

            # Staff: one each active; an offered and a removed one do not count.
            w.member(w.user("director"), a, "director")
            w.member(w.user("coordinator"), a, "coordinator")
            w.member(w.user("coordinator"), a, "coordinator", state="offered")
            w.member(w.user("director"), a, "director", removed=True)

            # Drivers: signed in an hour ago; PIN but never signed in; no PIN,
            # disabled; a removed one with a PIN that must not count.
            d1 = w.user("driver", pin=True, signed_in_ago_s=3600)
            d2 = w.user("driver", pin=True)
            d3 = w.user("driver", disabled=True)
            d_removed = w.user("driver", pin=True, signed_in_ago_s=60)
            for driver, removed in ((d1, False), (d2, False), (d3, False), (d_removed, True)):
                w.member(driver, a, "driver", removed=removed)

            bus1 = w.bus(a, "IT GL Bus One", d1)
            bus2 = w.bus(a, "IT GL Bus Two", d2)
            s1, s2, s3 = (w.student(a, n) for n in (1, 2, 3))
            am = w.route(a, "IT GL Route AM", "morning", bus1, [(1, s1), (2, s3), (3, None)])
            pm = w.route(a, "IT GL Route PM", "afternoon", bus1, [(1, None), (2, s1)])

            # Parents: verified, unverified (1b sign-up), grandfathered (flag
            # false), and one with a pending link only.
            p1 = w.user("parent", verification_required=True, verified=True)
            p2 = w.user("parent", verification_required=True)
            p3 = w.user("parent")
            p4 = w.user("parent", verification_required=True, verified=True)
            for parent, student, status in (
                (p1, s1, "accepted"), (p1, s2, "accepted"), (p2, s2, "accepted"),
                (p3, s3, "accepted"), (p4, s1, "pending"),
            ):
                pg.execute(
                    "insert into live_parent_students (parent_id, student_id, status, school_id)"
                    " values (%s, %s, %s, %s)",
                    (parent, student, status, a),
                )

            # Run 1, two days ago, morning: every stop arrived (a shared stop
            # carries two rows), every child accounted for by one of the
            # gate's arms — s1 boarded here, s2 confirmed aboard run 5 (a
            # cross-bus rider), s3 absent for the day.
            run1 = w.run(a, kind="morning", age_s=2 * DAY, bus_id=bus1, route_id=am, driver_id=d1)
            for order, student in ((1, s1), (1, s2), (2, s3), (3, None)):
                w.run_stop(run1, a, order, student, arrived=True)
            w.participation(run1, a, s1, boarded=True)
            w.absence(a, s3, run1, "day")
            w.positions(run1, a, bus1, RUN1_TRAIL)
            w.notification(a, run1, p1, s1, "run-started")
            w.notification(a, run1, p1, s1, "student-boarded")
            w.notification(a, run1, p2, s2, "run-started")
            pg.execute(
                "insert into run_exceptions (school_id, run_id, stop_order, kind, reviewed_at)"
                " values (%s, %s, 1, 'stop-bypassed', now()), (%s, %s, 2, 'custody-away', null)",
                (a, run1, a, run1),
            )

            # Run 5: the same morning on the other bus, where s2 rode.
            run5 = w.run(a, kind="morning", age_s=2 * DAY - 300, bus_id=bus2, route_id=None,
                         driver_id=d2, same_date_as=run1)
            w.run_stop(run5, a, 1, s2, arrived=True)
            w.run_stop(run5, a, 2, None, arrived=True)
            w.participation(run5, a, s2, boarded=True)

            # Run 2, yesterday, afternoon, force-closed by the office: the last
            # stop never reached, s2 only presumed aboard (no drop-off), s3's
            # morning-only absence does not cover the afternoon. No trail.
            run2 = w.run(a, kind="afternoon", age_s=DAY, bus_id=bus1, route_id=pm, driver_id=d1)
            for order, student, arrived in (
                (1, None, True), (2, s1, True), (3, s2, False), (3, s3, False),
            ):
                w.run_stop(run2, a, order, student, arrived=arrived)
            w.participation(run2, a, s1, boarded=True, presumed=True, dropped_off=True)
            w.participation(run2, a, s2, boarded=True, presumed=True)
            w.absence(a, s3, run2, "morning")
            pg.execute(
                "insert into live_admin_audit (actor_name, actor_email, action, school_id,"
                " resource_type, resource_id) values ('IT', 'it@saferide.test',"
                " 'run-force-closed', %s, 'run', %s)",
                (a, run2),
            )

            # Run 4, ten days ago: past school A's 7-day trail retention.
            run4 = w.run(a, kind="morning", age_s=10 * DAY, bus_id=bus2, route_id=am, driver_id=d2)
            w.run_stop(run4, a, 1, None, arrived=True)

            # Run 3, thirty days ago: outside the 21-day window.
            run3 = w.run(a, kind="morning", age_s=30 * DAY, bus_id=bus1, route_id=am, driver_id=d1)

            # School B: its own driver, bus, route, run, trail and alert.
            d_b = w.user("driver", pin=True, signed_in_ago_s=120)
            w.member(d_b, b, "driver")
            bus_b = w.bus(b, "IT GL Bus B", d_b)
            route_b = w.route(b, "IT GL Route B", "morning", bus_b, [(1, None)])
            run_b = w.run(b, kind="morning", age_s=DAY, bus_id=bus_b, route_id=route_b,
                          driver_id=d_b)
            w.run_stop(run_b, b, 1, None, arrived=True)
            w.positions(run_b, b, bus_b, (0, 600))
            w.notification(b, run_b, d_b, None, "run-started")

            yield {
                "a": a, "b": b, "marker": marker,
                "runs": {"run1": run1, "run2": run2, "run3": run3, "run4": run4,
                         "run5": run5, "run_b": run_b},
                "drivers": {"d1": d1, "d2": d2, "d3": d3, "removed": d_removed, "b": d_b},
                "buses": {"bus1": bus1, "bus2": bus2, "bus_b": bus_b},
            }
        finally:
            w.cleanup()


def _golive(verify, school_id: str) -> dict[str, list[dict]]:
    result = verify.handler({"checks": "golive", "school_id": school_id})
    assert result["status"] == "ok", result
    assert [e["label"] for e in result["results"]] == [
        "run-scorecard", "school-inventory", "driver-readiness",
    ]
    for entry in result["results"]:
        assert "error" not in entry, entry
    json.dumps(result)
    return {e["label"]: e["rows"] for e in result["results"]}


def _short(value: str) -> str:
    return value[:8]


def _scorecard(verify, world) -> dict[str, dict]:
    rows = _golive(verify, world["a"])["run-scorecard"]
    return {row["run"]: row for row in rows}


def test_only_the_named_schools_runs_in_the_window_appear_newest_first(verify, world):
    rows = _golive(verify, world["a"])["run-scorecard"]
    runs = world["runs"]
    assert [row["run"] for row in rows] == [
        _short(runs["run2"]), _short(runs["run5"]), _short(runs["run1"]), _short(runs["run4"]),
    ]
    other = _golive(verify, world["b"])["run-scorecard"]
    assert [row["run"] for row in other] == [_short(runs["run_b"])]


def test_a_completed_run_with_every_stop_and_child_accounted_scores_in_full(verify, world):
    row = _scorecard(verify, world)[_short(world["runs"]["run1"])]
    assert row["route"] == f"IT GL Route AM {world['marker']}"
    assert row["type"] == "morning"
    assert row["status"] == "completed"
    assert row["end_time"] == "07:40"
    assert row["force_closed"] is False
    # Three stop orders (the first shared by two children), all arrived.
    assert (row["stops_planned"], row["stops_arrived"]) == (3, 3)
    # Boarded here, aboard another bus the same morning, absent for the day.
    assert (row["children_expected"], row["children_with_outcome"]) == (3, 3)
    assert row["notifications"] == 3
    assert row["notifications_by_type"] == {"run-started": 2, "student-boarded": 1}
    assert row["exceptions"] == 2
    assert row["open_exceptions"] == 1
    assert row["trail_may_be_purged"] is False


def test_a_child_without_an_outcome_shows_as_the_shortfall(verify, world):
    row = _scorecard(verify, world)[_short(world["runs"]["run2"])]
    assert row["type"] == "afternoon"
    assert row["force_closed"] is True
    assert (row["stops_planned"], row["stops_arrived"]) == (3, 2)
    # s1 dropped off; s2 only presumed aboard; s3's absence covers the morning.
    assert (row["children_expected"], row["children_with_outcome"]) == (3, 1)
    assert row["notifications"] == 0
    assert row["notifications_by_type"] == {}
    assert (row["exceptions"], row["open_exceptions"]) == (0, 0)


def test_the_largest_gap_is_the_longest_interval_between_trail_rows(verify, world):
    row = _scorecard(verify, world)[_short(world["runs"]["run1"])]
    assert row["positions"] == len(RUN1_TRAIL)
    assert row["largest_gap_s"] == RUN1_LONGEST_GAP


def test_a_run_without_positions_shows_zero_and_no_gap(verify, world):
    card = _scorecard(verify, world)
    for run in ("run2", "run5"):
        row = card[_short(world["runs"][run])]
        assert row["positions"] == 0, run
        assert row["largest_gap_s"] is None, run


def test_a_run_older_than_the_schools_retention_says_its_trail_may_be_purged(verify, world):
    card = _scorecard(verify, world)
    assert card[_short(world["runs"]["run4"])]["trail_may_be_purged"] is True
    assert card[_short(world["runs"]["run2"])]["trail_may_be_purged"] is False


def test_the_inventory_counts_the_schools_set_up(verify, world):
    [row] = _golive(verify, world["a"])["school-inventory"]
    assert row == {
        "buses": 2,
        "routes": 2,
        "route_stops": 5,
        "students": 3,
        "parent_links_accepted": 4,
        "parent_links_pending": 1,
        # p1 (two links), p2 and p3; p4 holds only a pending link.
        "parents_linked": 3,
        # p1 verified and p3 grandfathered; p2 still waits for the click.
        "parents_linked_verified": 2,
        "directors": 1,
        "coordinators": 1,
        "drivers_active": 3,
        "drivers_active_with_pin": 2,
        "position_retention_days": 7,
    }
    [other] = _golive(verify, world["b"])["school-inventory"]
    assert (other["buses"], other["routes"], other["students"], other["drivers_active"]) == (
        1, 1, 0, 1,
    )
    assert other["position_retention_days"] == verify._RETENTION_DEFAULT_DAYS


def test_driver_readiness_lists_each_active_driver_never_signed_in_first(verify, world):
    rows = _golive(verify, world["a"])["driver-readiness"]
    drivers, buses = world["drivers"], world["buses"]
    by_driver = {row["driver"]: row for row in rows}
    assert set(by_driver) == {_short(drivers[d]) for d in ("d1", "d2", "d3")}
    # Never signed in reads null (one meaning: no PIN sign-in), and leads.
    assert [row["last_pin_sign_in_at"] is None for row in rows] == [True, True, False]

    d1 = by_driver[_short(drivers["d1"])]
    assert d1["pin_set"] is True and d1["disabled"] is False
    assert d1["last_pin_sign_in_at"] is not None
    assert (d1["bus"], d1["bus_name"]) == (
        _short(buses["bus1"]), f"IT GL Bus One {world['marker']}",
    )
    d2 = by_driver[_short(drivers["d2"])]
    assert (d2["pin_set"], d2["last_pin_sign_in_at"], d2["bus"]) == (
        True, None, _short(buses["bus2"]),
    )
    d3 = by_driver[_short(drivers["d3"])]
    assert (d3["pin_set"], d3["disabled"], d3["bus"], d3["bus_name"]) == (
        False, True, None, None,
    )

    other = _golive(verify, world["b"])["driver-readiness"]
    assert [row["driver"] for row in other] == [_short(drivers["b"])]


def test_no_person_is_named_and_an_unknown_school_reads_empty(verify, world):
    result = verify.handler({"checks": "golive", "school_id": world["a"]})
    text = json.dumps(result)
    assert "@saferide.test" not in text
    assert "IT Golive Person" not in text and "IT Golive Child" not in text

    rows = _golive(verify, str(uuid.uuid4()))
    assert rows == {"run-scorecard": [], "school-inventory": [], "driver-readiness": []}
