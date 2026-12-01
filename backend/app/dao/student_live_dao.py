from typing import Any

from app.core.db import get_connection
from app.core.errors import ConflictError, NotFoundError
from app.core.scope import SchoolScope
from app.dao.audit_dao import record_audit
from app.dao.fleet_dao import regenerate_route_stops
from app.dao.status_sql import display_status_case
from app.dao.verification_sql import verified_sql

STUDENT_COLUMNS = (
    "name", "grade", "parent_name", "parent_phone", "parent_phone2", "parent_email",
    "parent2_name", "parent2_email",
    "home_address", "home_lat", "home_lng", "pickup_time", "status", "bus_id", "school_id",
)

MAX_PARENT_LINKS = 2  # a student never has more than two linked parent accounts (R11)


class _ConnParentLinks:
    """Data access needed by the parent-link sync rules, over a live connection.

    ``sync_parent_links`` / ``link_account_to_matching_students`` take any
    object with this interface, so the linking rules unit-test against an
    in-memory fake (tests/services/test_parent_links.py) without a database.
    """

    def __init__(self, conn) -> None:
        self._conn = conn

    def parent_account_id(self, email: str) -> Any | None:
        # An ELIGIBLE parent account only (U8): provider identities and
        # disabled accounts must never be auto-linked as parents, whatever
        # email a student's slot carries — and (hardening U8) neither is an
        # account still waiting for its verification click: the office
        # typing a slot email must not hand a child to whoever signed up with
        # it first. Verifying runs the sign-up matching, which links it then.
        row = self._conn.execute(
            "select u.id from app_users u join app_user_roles r on r.user_id = u.id "
            "where lower(u.email) = lower(%s) and r.role = 'parent' "
            "and u.disabled_at is null "
            f"and {verified_sql('u')} "
            "and not exists (select 1 from provider_accounts p "
            "                where p.user_id = u.id and p.removed_at is null)",
            (email,),
        ).fetchone()
        return row["id"] if row else None

    def student_links(self, student_id) -> list[dict]:
        rows = self._conn.execute(
            "select ps.id, ps.parent_id, lower(u.email) as email "
            "from live_parent_students ps join app_users u on u.id = ps.parent_id "
            "where ps.student_id = %s",
            (student_id,),
        ).fetchall()
        return [dict(r) for r in rows]

    def signup_matches(self, email: str) -> list[dict]:
        """Every student carrying ``email`` in a parent slot, ACROSS schools,
        via migration 013's SECURITY DEFINER ``parent_signup_matches`` — the
        one sanctioned platform-wide scan (it must keep working under RLS,
        where a plain table read would silently see nothing). The probe makes
        a missing function a loud failure, never an empty match list.
        """
        probe = self._conn.execute(
            "select to_regprocedure('parent_signup_matches(text)') as fn"
        ).fetchone()
        if probe["fn"] is None:
            raise RuntimeError(
                "parent_signup_matches(text) is missing (migration 013): "
                "signup matching must not silently degrade to zero matches"
            )
        rows = self._conn.execute(
            "select * from parent_signup_matches(%s)", (email,)
        ).fetchall()
        return [dict(r) for r in rows]

    def has_accepted_at_school(self, parent_id, school_id) -> bool:
        # The R31 acceptance rule's key: only an ACCEPTED link at THIS school
        # lets a new link skip the pending handshake.
        row = self._conn.execute(
            "select 1 from live_parent_students "
            "where parent_id = %s and school_id = %s and status = 'accepted' limit 1",
            (parent_id, school_id),
        ).fetchone()
        return bool(row)

    def add_link(self, parent_id, student_id, school_id, status: str) -> None:
        # Every link row is stamped with the child's school (R31); a pending
        # link records when it was offered so the parent's card can say so.
        self._conn.execute(
            "insert into live_parent_students "
            "    (parent_id, student_id, school_id, status, offered_at) "
            "values (%s, %s, %s, %s, case when %s = 'pending' then now() end) "
            "on conflict (parent_id, student_id) do nothing",
            (parent_id, student_id, school_id, status, status),
        )

    def remove_link(self, link_id) -> None:
        self._conn.execute("delete from live_parent_students where id = %s", (link_id,))


def _slot_emails(emails) -> list[str]:
    """Normalise the (parent_email, parent2_email) pair: lower-cased, blanks
    dropped, order preserved, duplicates collapsed (the same email in both
    slots is one parent — one link)."""
    slots: list[str] = []
    for email in emails:
        value = str(email or "").strip().lower()
        if value and value not in slots:
            slots.append(value)
    return slots


def sync_parent_links(db, student_id, emails, old_emails=None, *, school_id) -> int:
    """Reconcile ``live_parent_students`` with a student's parent email slots
    (R11, R31).

    ``db`` is a live connection or a ``_ConnParentLinks``-shaped store.
    ``emails`` is the slot-ordered ``(parent_email, parent2_email)`` pair after
    the write; ``old_emails`` the pair before it (``None`` on create);
    ``school_id`` the child's school — every link row is stamped with it.
    Links are created for parent-role accounts whose email matches either slot
    case-insensitively: ``accepted`` when the account already has an ACCEPTED
    child at THIS school (the family is known here), else ``pending`` — the
    parent must confirm a school they have never accepted before it may see
    them (U11/R31). Pruning is per-slot: a link is removed only when its
    account email matched a slot value that was REMOVED in this write — an
    unrelated edit, or an edit to the other slot, must never sever a link,
    and a drifted link (account email renamed after linking, matching no old
    slot) is never pruned. The student never exceeds ``MAX_PARENT_LINKS``
    counting accepted AND pending rows; when accounts compete for the last
    seat, slot order wins. A previously declined email has no row left, so
    re-entering it simply creates a fresh pending link.

    Returns the number of links created.
    """
    store = _ConnParentLinks(db) if hasattr(db, "execute") else db
    slots = _slot_emails(emails)
    links = store.student_links(student_id)

    if old_emails is not None:
        removed_values = set(_slot_emails(old_emails)) - set(slots)
        for link in list(links):
            if link["email"] in removed_values and link["email"] not in slots:
                store.remove_link(link["id"])
                links.remove(link)

    linked_ids = {link["parent_id"] for link in links}
    created = 0
    for email in slots:
        if len(linked_ids) >= MAX_PARENT_LINKS:
            break
        account_id = store.parent_account_id(email)
        if account_id is not None and account_id not in linked_ids:
            status = (
                "accepted"
                if store.has_accepted_at_school(account_id, school_id)
                else "pending"
            )
            store.add_link(account_id, student_id, school_id, status)
            linked_ids.add(account_id)
            created += 1
    return created


def link_account_to_matching_students(store, parent_id, email: str) -> list[dict]:
    """Signup-side of R11/R31: link a fresh parent account to every student
    whose email slots carry its email, honouring the per-student link cap.

    Matches come from ``store.signup_matches`` (the platform-wide
    ``parent_signup_matches`` scan) and are grouped by school: exactly ONE
    school → every link ``accepted`` (the single-school signup keeps its
    immediate auto-link); MORE than one school → every link ``pending`` (a
    self-asserted email must not fan a fresh account across schools without
    the parent confirming each); zero → nothing.

    Returns the created links as ``{student_id, school_id, status}`` dicts so
    the caller can raise its per-school signup incidents.
    """
    matches = store.signup_matches(email)
    if not matches:
        return []
    schools = {match["school_id"] for match in matches}
    status = "accepted" if len(schools) == 1 else "pending"
    created: list[dict] = []
    for match in matches:
        student_id = match["student_id"]
        links = store.student_links(student_id)
        if len(links) < MAX_PARENT_LINKS and parent_id not in {l["parent_id"] for l in links}:
            store.add_link(parent_id, student_id, match["school_id"], status)
            created.append({
                "student_id": student_id,
                "school_id": match["school_id"],
                "status": status,
            })
    return created


def _derive_student_bus(conn, student_id: str) -> None:
    """Students are assigned to routes, and buses to routes (#3); a student's
    bus is whichever bus runs their route — the morning route wins. Keeps the
    denormalised live_students.bus_id (used for parent tracking and filters)
    consistent instead of letting an admin set it by hand."""
    bus = conn.execute(
        """
        select r.bus_id from live_student_routes sr
        join live_routes r on r.id = sr.route_id
        where sr.student_id = %s and r.bus_id is not null
        order by case when r.type = 'morning' then 0 else 1 end, r.created_at asc
        limit 1
        """,
        (student_id,),
    ).fetchone()
    conn.execute(
        "update live_students set bus_id = %s where id = %s",
        (bus["bus_id"] if bus else None, student_id),
    )


def _sync_routes(conn, student_id: str, route_ids: list[str], school_id: str | None = None) -> bool:
    """Reconcile a student's route links and regenerate the affected routes.

    ``school_id`` (U6): when given, every requested route must belong to that
    school — a route of ANOTHER school answers 404, as if it did not exist
    (R3/R36). Routes with no school yet (pre-U7 writers) stay assignable
    inside the compatibility window; only a route positively owned elsewhere
    is refused.

    Returns the aggregate ``stops_recalculated`` signal (U6/R10): False when
    any affected route's regeneration fell back instead of computing geometry;
    True otherwise (including when no route membership changed)."""
    if school_id is not None and route_ids:
        wanted_ids = [str(rid) for rid in route_ids if rid]
        if wanted_ids:
            foreign = conn.execute(
                "select 1 from live_routes where id::text = any(%s) "
                "and school_id is not null and school_id <> %s limit 1",
                (wanted_ids, school_id),
            ).fetchone()
            if foreign:
                raise NotFoundError("Route not found")
    existing = conn.execute(
        "select id, route_id from live_student_routes where student_id = %s", (student_id,)
    ).fetchall()
    # route_id comes back from psycopg as a uuid.UUID, but route_ids arrive as
    # strings from the API. Compare on str so an update never mistakes an
    # existing link for a removed one and deletes it (#5).
    existing_by_route = {str(r["route_id"]): r["id"] for r in existing}
    wanted = {str(rid) for rid in route_ids if rid}

    # Friendly guard (U5, R21/R23): at most one morning + one afternoon route per
    # student. A single payload naming two routes of the same period is rejected
    # up front — the deferrable unique(student_id, route_type) is the race-proof
    # backstop, but a raw violation would surface at commit as a 500.
    if wanted:
        dup = conn.execute(
            "select 1 from live_routes where id::text = any(%s) "
            "group by type having count(*) > 1 limit 1",
            (list(wanted),),
        ).fetchone()
        if dup:
            raise ConflictError(
                "A student can be assigned to at most one morning and one afternoon route."
            )

    affected: set[str] = set()
    added: set[str] = set()
    # Delete-before-insert (U5): the PRIMARY guarantee that a same-period move
    # (drop morning-A, add morning-B in one sync) never transiently holds two
    # links of one period — so the deferrable backstop is never tripped even
    # mid-transaction. route_type is set by the U2 trigger on insert.
    for route_id, row_id in existing_by_route.items():
        if route_id not in wanted:
            conn.execute("delete from live_student_routes where id = %s", (row_id,))
            affected.add(route_id)
    for route_id in wanted - set(existing_by_route):
        conn.execute(
            "insert into live_student_routes (student_id, route_id, school_id) "
            "values (%s, %s, (select school_id from live_routes where id = %s)) "
            "on conflict (student_id, route_id) do nothing",
            (student_id, route_id, route_id),
        )
        added.add(route_id)
        affected.add(route_id)
    # sorted(): route ids are UUID strings, so iteration order is a global
    # total order — every multi-route writer takes the route-row locks in the
    # same sequence and two concurrent edits cannot deadlock across routes.
    for route_id in sorted(added):
        # Handover (R18): assigning a student to a planner-saved route hands
        # ownership back to the students — flip custom_stops off and drop the
        # stored polyline/totals (now stale) so the regeneration below rebuilds
        # the stops from the assigned students.
        conn.execute(
            "update live_routes set custom_stops = false, polyline = null, "
            "total_distance_m = null, total_duration_s = null "
            "where id = %s and custom_stops",
            (route_id,),
        )
    stops_recalculated = True
    for route_id in sorted(affected):
        stops_recalculated = regenerate_route_stops(conn, route_id) and stops_recalculated
    _derive_student_bus(conn, student_id)
    return stops_recalculated


def _regenerate_routes(conn, route_ids: list[str]) -> None:
    """Regenerate each named route EXACTLY ONCE, duplicates collapsed (the U8
    Lambda burst guard, kept through U10's route-name retirement: the only bulk
    path that still touches routes is the duplicate-update overwrite, and a
    per-row regeneration on a large import is O(rows) Google round-trips in one
    invocation). Takes an explicit connection so the batching is testable."""
    for route_id in sorted({str(r) for r in route_ids}):
        regenerate_route_stops(conn, route_id)


class StudentLiveDao:
    def list_students(self, scope: SchoolScope) -> list[dict[str, Any]]:
        """The scope school's students (U6), each with ``route_ids`` and a
        derived ``display_status`` — the parent-portal derivation
        (app.dao.status_sql) wrapped by the admin-only unassigned rule: a
        student with zero route assignments displays 'unassigned', overriding
        everything (R1–R4). The raw ``status`` stays in the payload
        untouched."""
        with get_connection(scope) as conn:
            rows = conn.execute(
                f"""
                select s.*,
                       case
                           when not exists (
                               select 1 from live_student_routes lsr
                               where lsr.student_id = s.id
                           ) then 'unassigned'
                           else {display_status_case("s")}
                       end as display_status
                from live_students s
                where s.school_id = %s
                order by s.name asc
                """,
                (scope.school_id,),
            ).fetchall()
            result = []
            for row in rows:
                item = dict(row)
                rids = conn.execute(
                    "select route_id from live_student_routes where student_id = %s", (row["id"],)
                ).fetchall()
                item["route_ids"] = [r["route_id"] for r in rids]
                result.append(item)
        return result

    def create_student(self, scope: SchoolScope, data: dict, route_ids: list[str], *, actor: dict) -> dict[str, Any]:
        with get_connection(scope) as conn:
            # school_id comes from the scope, never the payload (U6): a stray
            # client-supplied school id is overridden, not rejected.
            row = conn.execute(
                """
                insert into live_students
                    (name, grade, parent_name, parent_phone, parent_phone2, parent_email,
                     parent2_name, parent2_email,
                     home_address, home_lat, home_lng, pickup_time, status, school_id, provenance)
                values
                    (%(name)s, %(grade)s, %(parent_name)s, %(parent_phone)s, %(parent_phone2)s,
                     %(parent_email)s, %(parent2_name)s, %(parent2_email)s,
                     %(home_address)s, %(home_lat)s, %(home_lng)s, %(pickup_time)s,
                     coalesce(%(status)s,'at-school'), %(school_id)s, %(provenance)s)
                returning *
                """,
                {**data, "school_id": scope.school_id},
            ).fetchone()
            # bus_id is derived from the assigned route(s), not set by hand (#3).
            stops_recalculated = _sync_routes(
                conn, row["id"], route_ids, school_id=scope.school_id
            )
            sync_parent_links(
                conn, row["id"], (data.get("parent_email"), data.get("parent2_email")),
                school_id=scope.school_id,
            )
            record_audit(
                conn, action="student-created", actor=actor, scope=scope,
                resource_type="student", resource_id=row["id"], detail={},
            )
            row = conn.execute(
                "select * from live_students where id = %s and school_id = %s",
                (row["id"], scope.school_id),
            ).fetchone()
        # stops_recalculated: false = the routes fell back to the preserved /
        # pickup-time order instead of recomputing geometry (U6/R10).
        return {**dict(row), "stops_recalculated": stops_recalculated}

    def update_student(self, scope: SchoolScope, student_id: str, data: dict, route_ids: list[str], *, actor: dict) -> dict[str, Any]:
        with get_connection(scope) as conn:
            before = conn.execute(
                "select parent_email, parent2_email from live_students "
                "where id = %s and school_id = %s",
                (student_id, scope.school_id),
            ).fetchone()
            if not before:
                # Another school's student does not exist here (R3).
                raise NotFoundError("Student not found")
            # No status in this UPDATE, ever: the payload's status (defaulted to
            # 'at-school') used to silently reset a live on-bus/dropped-off
            # status on every admin edit (R7). Status is written only by the
            # run lifecycle; the insert default is the single exception.
            # school_id stays the scope's (U6) — a payload cannot move a child
            # between schools.
            row = conn.execute(
                """
                update live_students set
                    name=%(name)s, grade=%(grade)s, parent_name=%(parent_name)s,
                    parent_phone=%(parent_phone)s, parent_phone2=%(parent_phone2)s,
                    parent_email=%(parent_email)s, parent2_name=%(parent2_name)s,
                    parent2_email=%(parent2_email)s, home_address=%(home_address)s,
                    home_lat=%(home_lat)s, home_lng=%(home_lng)s, pickup_time=%(pickup_time)s,
                    school_id=%(school_id)s, provenance=%(provenance)s
                where id=%(id)s and school_id=%(school_id)s returning *
                """,
                {**data, "id": student_id, "school_id": scope.school_id},
            ).fetchone()
            stops_recalculated = True
            if row:
                # bus_id is derived from the assigned route(s) inside _sync_routes (#3).
                stops_recalculated = _sync_routes(
                    conn, student_id, route_ids, school_id=scope.school_id
                )
                sync_parent_links(
                    conn,
                    student_id,
                    (data.get("parent_email"), data.get("parent2_email")),
                    old_emails=(before["parent_email"], before["parent2_email"]) if before else None,
                    school_id=scope.school_id,
                )
                record_audit(
                    conn, action="student-updated", actor=actor, scope=scope,
                    resource_type="student", resource_id=student_id, detail={},
                )
                row = conn.execute(
                    "select * from live_students where id = %s and school_id = %s",
                    (student_id, scope.school_id),
                ).fetchone()
        if not row:
            raise NotFoundError("Student not found")
        return {**dict(row), "stops_recalculated": stops_recalculated}

    def delete_student(self, scope: SchoolScope, student_id: str, *, actor: dict) -> None:
        with get_connection(scope) as conn:
            # Cancelling a student must also cancel their stop on every route
            # they were on (#1, #6) — regenerate after the cascade delete clears
            # their live_student_routes rows. order by route_id: the same
            # global lock order every multi-route writer uses (_sync_routes).
            affected = [
                r["route_id"]
                for r in conn.execute(
                    "select sr.route_id from live_student_routes sr "
                    "join live_students s on s.id = sr.student_id and s.school_id = %s "
                    "where sr.student_id = %s order by sr.route_id",
                    (scope.school_id, student_id),
                ).fetchall()
            ]
            row = conn.execute(
                "delete from live_students where id = %s and school_id = %s returning id",
                (student_id, scope.school_id),
            ).fetchone()
            if not row:
                raise NotFoundError("Student not found")
            record_audit(
                conn, action="student-deleted", actor=actor, scope=scope,
                resource_type="student", resource_id=student_id, detail={},
            )
            for route_id in affected:
                regenerate_route_stops(conn, route_id)

    def insert_bulk_student(self, scope: SchoolScope, data: dict) -> dict[str, Any]:
        """Insert one bulk-upload row; returns ``{id, parent_links}`` (the new
        student id and the count of parent-account links auto-created from its
        email slots). A CSV row's home defaults to provenance 'imported' (U8/U4);
        a row repaired via the PlacePicker carries its own provenance.

        ``school_id`` is stamped from the request scope (U6/U10): a school-less
        student is invisible to the school-scoped fleet-plan draft basis and
        the pin map, so an import that skipped the stamp would enrol children
        the planner can never see.

        ``ridership_pattern`` is deliberately NOT in the column list: the 011
        column default ('both_ways') covers new intakes (R20)."""
        data = {
            **data,
            "provenance": data.get("provenance") or "imported",
            "school_id": scope.school_id,
        }
        with get_connection(scope) as conn:
            row = conn.execute(
                """
                insert into live_students
                    (name, grade, parent_name, parent_phone, parent_phone2, parent_email,
                     parent2_name, parent2_email,
                     home_address, home_lat, home_lng, pickup_time, status, school_id,
                     provenance)
                values
                    (%(name)s, %(grade)s, %(parent_name)s, %(parent_phone)s, %(parent_phone2)s,
                     %(parent_email)s, %(parent2_name)s, %(parent2_email)s,
                     %(home_address)s, %(home_lat)s, %(home_lng)s, %(pickup_time)s, 'at-school',
                     %(school_id)s, %(provenance)s)
                returning id
                """,
                data,
            ).fetchone()
            assignments = sync_parent_links(
                conn, row["id"], (data.get("parent_email"), data.get("parent2_email")),
                school_id=scope.school_id,
            )
        return {"id": row["id"], "parent_links": assignments}

    def find_bulk_duplicates(
        self, scope: SchoolScope, names: list[str | None]
    ) -> dict[str, dict[str, Any]]:
        """Existing students matching any bulk row on (name, school_id) — the
        U10 duplicate key: same child, same school. Batched: ONE query for the
        whole upload instead of one per row. Case-insensitive, whitespace-
        trimmed; blank names are ignored. Returns a dict keyed by the
        normalized (lower/strip) name, each value the same {id, name,
        home_address} shape the per-row lookup returned, so callers consult it
        per row without changing the duplicate_of contract. One arbitrary match
        per name (the old limit-1 behavior)."""
        wanted = sorted({str(n).strip().lower() for n in names if n and str(n).strip()})
        if not wanted:
            return {}
        with get_connection(scope) as conn:
            rows = conn.execute(
                "select id, name, home_address from live_students "
                "where school_id = %s and lower(trim(name)) = any(%s)",
                (scope.school_id, wanted),
            ).fetchall()
        duplicates: dict[str, dict[str, Any]] = {}
        for row in rows:
            duplicates.setdefault(str(row["name"]).strip().lower(), dict(row))
        return duplicates

    def update_bulk_student(self, scope: SchoolScope, student_id: str, data: dict) -> dict[str, Any]:
        """The bulk duplicate-update path (U10): overwrite the existing
        student's parent contacts and home address with the re-triaged row.
        Routes, status, school and ridership pattern are untouched — routes
        come from the fleet plan, and an import must never reset live state.

        PlacePicker provenance contract: an existing 'picked' home pin is the
        operator's deliberate placement and is never downgraded by an imported
        row — the address text updates, the coordinates and provenance stay —
        unless the row itself carries a fresh 'picked' pin (the operator
        re-placed it in this upload's repair step).

        A row without both coordinates (the check could not locate it and
        nobody placed a pin) keeps the existing pin and its provenance too —
        an unlocated row never wipes a placed child off the map (go-live U1;
        the single edit's U12 stability rule does the same).

        ``grade`` and ``pickup_time`` update only when the row provides them
        (a blank CSV cell must not blank a curated value).

        Returns ``{id, parent_links, route_ids, pinned}`` — the caller
        regenerates the returned routes once per route across the whole upload
        (burst guard), since the overwritten home moves this student's stop;
        ``pinned`` says whether the student has a home pin after the update."""
        with get_connection(scope) as conn:
            before = conn.execute(
                "select parent_email, parent2_email, provenance, home_lat, home_lng "
                "from live_students where id = %s and school_id = %s",
                (student_id, scope.school_id),
            ).fetchone()
            if not before:
                # The duplicate id always comes from this school's own lookup;
                # a mismatch means the row moved or vanished mid-upload.
                raise NotFoundError("Student not found")
            values = {
                "id": student_id,
                "parent_name": data.get("parent_name"),
                "parent_phone": data.get("parent_phone"),
                "parent_phone2": data.get("parent_phone2"),
                "parent_email": data.get("parent_email"),
                "parent2_name": data.get("parent2_name"),
                "parent2_email": data.get("parent2_email"),
                "home_address": data.get("home_address"),
                "home_lat": data.get("home_lat"),
                "home_lng": data.get("home_lng"),
                "provenance": data.get("provenance") or "imported",
            }
            if (
                (values["home_lat"] is None or values["home_lng"] is None)
                and before["home_lat"] is not None and before["home_lng"] is not None
            ):
                values["home_lat"] = before["home_lat"]
                values["home_lng"] = before["home_lng"]
                values["provenance"] = before["provenance"]
            if before["provenance"] == "picked" and values["provenance"] != "picked":
                values["home_lat"] = before["home_lat"]
                values["home_lng"] = before["home_lng"]
                values["provenance"] = "picked"
            conn.execute(
                """
                update live_students set
                    parent_name=%(parent_name)s, parent_phone=%(parent_phone)s,
                    parent_phone2=%(parent_phone2)s, parent_email=%(parent_email)s,
                    parent2_name=%(parent2_name)s, parent2_email=%(parent2_email)s,
                    home_address=%(home_address)s, home_lat=%(home_lat)s,
                    home_lng=%(home_lng)s, provenance=%(provenance)s
                where id=%(id)s and school_id=%(school_id)s
                """,
                {**values, "school_id": scope.school_id},
            )
            if data.get("grade"):
                conn.execute(
                    "update live_students set grade = %s where id = %s and school_id = %s",
                    (data["grade"], student_id, scope.school_id),
                )
            if data.get("pickup_time"):
                conn.execute(
                    "update live_students set pickup_time = %s where id = %s and school_id = %s",
                    (data["pickup_time"], student_id, scope.school_id),
                )
            assignments = sync_parent_links(
                conn, student_id,
                (data.get("parent_email"), data.get("parent2_email")),
                old_emails=(before["parent_email"], before["parent2_email"]),
                school_id=scope.school_id,
            )
            route_ids = [
                str(r["route_id"])
                for r in conn.execute(
                    "select route_id from live_student_routes where student_id = %s "
                    "order by route_id",
                    (student_id,),
                ).fetchall()
            ]
        return {
            "id": student_id, "parent_links": assignments, "route_ids": route_ids,
            "pinned": values["home_lat"] is not None and values["home_lng"] is not None,
        }

    def regenerate_routes(self, scope: SchoolScope, route_ids: list[str]) -> None:
        """Regenerate the given routes once each (see ``_regenerate_routes``) —
        the post-loop pass of a bulk upload whose duplicate updates moved home
        pins on live routes."""
        if not route_ids:
            return
        with get_connection(scope) as conn:
            _regenerate_routes(conn, route_ids)

    def record_import(self, scope: SchoolScope, actor: dict, detail: dict) -> None:
        """The bulk upload's single 'students-imported' audit row (U6/U9).
        The upload itself is deliberately multi-transaction (per-row error
        capture), so the summary row rides its own transaction after the
        loop; ``detail`` is counts only — never names or emails."""
        with get_connection(scope) as conn:
            record_audit(
                conn, action="students-imported", actor=actor, scope=scope,
                resource_type="school", resource_id=scope.school_id, detail=detail,
            )

    # --- pin map + pin stability (U6: the two router-level connection uses
    # fold into the DAO so the scope seam covers them) ------------------------

    def student_pin_snapshot(self, scope: SchoolScope, student_id: str) -> dict[str, Any] | None:
        """The student's current pin (coordinates + provenance) for the U12
        stability rule — scoped: a foreign student yields None and the update
        that follows answers 404."""
        with get_connection(scope) as conn:
            row = conn.execute(
                "select home_lat, home_lng, provenance from live_students "
                "where id = %s and school_id = %s",
                (student_id, scope.school_id),
            ).fetchone()
        return dict(row) if row else None

    def pin_map(self, scope: SchoolScope, *, actor: dict) -> dict[str, Any]:
        """Every student pin for the ACTIVE school in ONE audited read (R19).

        One screen showing every child's home is a higher-value target than any
        single record, so access itself is the audited event: the read and its
        'pin-map-viewed' live_admin_audit row share a transaction — the
        response and the row commit or vanish together, and a served pin map
        without its audit row is impossible.

        Students split by triage state: 'placed' (real coordinates — a map
        marker) vs 'unresolved' (no usable coordinates — listed by name beside
        the map so the operator can open each one and place the pin). This is
        the aggregate's ONLY source; the frontend must not assemble it from
        the regular students list, which would bypass the audit.
        """
        with get_connection(scope) as conn:
            rows = conn.execute(
                "select id, name, home_address, home_lat, home_lng, provenance "
                "from live_students where school_id = %s order by name asc",
                (scope.school_id,),
            ).fetchall()
            placed: list[dict] = []
            unresolved: list[dict] = []
            for row in rows:
                has_pin = row["home_lat"] is not None and row["home_lng"] is not None
                pin = {
                    "id": str(row["id"]),
                    "name": row["name"],
                    "address": row["home_address"],
                    # Coerced to float: the columns are numeric and a raw
                    # Decimal serializes as a JSON string, which no map marker
                    # can place.
                    "lat": float(row["home_lat"]) if has_pin else None,
                    "lng": float(row["home_lng"]) if has_pin else None,
                    "provenance": row["provenance"],
                    "state": "placed" if has_pin else "unresolved",
                }
                (placed if has_pin else unresolved).append(pin)
            record_audit(
                conn,
                action="pin-map-viewed",
                actor=actor,
                scope=scope,
                resource_type="school",
                resource_id=scope.school_id,
                detail={"pin_count": len(placed), "unresolved_count": len(unresolved)},
            )
        return {"school_id": scope.school_id, "placed": placed, "unresolved": unresolved}
