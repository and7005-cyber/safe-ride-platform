"""The verify Lambda's `golive` check set (go-live plan U4).

Registered by ``verify_handler`` as ``_CHECK_SETS["golive"]``; kept in its own
module so the handler stays small. Same contract as every other set: fixed,
SELECT-only SQL, one parameter kind per entry, run on a read-only session.
"""

from __future__ import annotations

from app.dao.verification_sql import verified_sql
from app.verify_common import ACTIVE_DRIVER, RETENTION_DEFAULT_DAYS, SCHOOL

# --- Go-live scorecard (go-live plan U4) ---------------------------------------
# The two-week road test and the 30 December readiness check for one school
# (docs/plans/2026-12-01-001-feat-go-live-msingi-bora-plan.md; origin R10, R11,
# R27). Observations only; the operator scores each run against R10.
#
# Every read is of a table that keeps its rows past the test: runs and their
# stops, participation and exceptions (life of the school), notifications (90
# days), the position trail (the school's retention, 7 days at the least, so
# each run says whether its trail may already be purged), the force-close
# audit row (life of the school) and the account's PIN stamp (018). Sessions
# and PIN failures are never read: the nightly job deletes them within about a
# week (docs/solutions/logic-errors/verify-check-read-a-table-the-retention-
# job-purges.md). The Lambda runs as the master role, which RLS does not
# bind, so each statement filters by the school itself. Ids are cut to eight
# characters, and no person's name or email is selected; route and bus labels
# are not personal data.
#
#   run-scorecard     one row per run started in the last 21 days, newest
#                     first. started_at is the Start Run instant; end_time is
#                     the Nairobi HH:MI End Run (or the office close) stored,
#                     since a run keeps no end instant. A child has an outcome
#                     by the closure gate's own five arms
#                     (participation_dao._unaccounted) on the run's date, so a
#                     run the driver ended always scores in full. The gap is
#                     between consecutive trail rows by server receipt time;
#                     null below two rows.
#   school-inventory  one row; no row means no such school. Parents are
#                     counted by account, verified by the 017 rule (verified
#                     or grandfathered, verification_sql).
#   driver-readiness  one row per active driver, never-signed-in first.
_GOLIVE_WINDOW = "interval '21 days'"
_GAP_EPOCH = (
    "extract(epoch from p.received_at - lag(p.received_at)"
    " over (partition by p.run_id order by p.received_at, p.id))"
)

GOLIVE_CHECKS: list[tuple[str, str, str]] = [
    (
        "run-scorecard",
        "with runs as ("
        " select r.id, r.route_id, r.school_id, r.type, r.date, r.created_at,"
        " r.end_time, r.status"
        " from live_runs r"
        f" where r.school_id = %s and r.created_at > now() - {_GOLIVE_WINDOW}),"
        " stops as ("
        " select rs.run_id, count(distinct rs.stop_order) as planned,"
        " count(distinct rs.stop_order) filter (where rs.arrived_at is not null) as arrived"
        " from run_stops rs join runs r on r.id = rs.run_id group by rs.run_id),"
        " roster as ("
        " select distinct rs.run_id, rs.student_id"
        " from run_stops rs join runs r on r.id = rs.run_id"
        " where rs.student_id is not null),"
        " children as ("
        " select ro.run_id, count(*) as expected, count(*) filter (where"
        "  (case when r.type = 'afternoon'"
        "   then (p.dropped_off_at is not null or p.handover_at is not null)"
        "   else p.boarded_at is not null end)"
        "  or exists (select 1 from live_student_absences a"
        "   where a.student_id = ro.student_id and a.school_id = r.school_id"
        "   and a.absence_date = r.date and a.scope in ('day', r.type))"
        "  or exists (select 1 from run_participation op"
        "   join live_runs o on o.id = op.run_id"
        "   where op.student_id = ro.student_id and op.run_id <> ro.run_id"
        "   and o.school_id = r.school_id and o.date = r.date and o.type = r.type"
        "   and ((op.boarded_at is not null and not op.boarded_presumed)"
        "    or op.dropped_off_at is not null or op.handover_at is not null))"
        " ) as with_outcome"
        " from roster ro join runs r on r.id = ro.run_id"
        " left join run_participation p"
        "  on p.run_id = ro.run_id and p.student_id = ro.student_id"
        " group by ro.run_id),"
        " notes as ("
        " select t.run_id, sum(t.n)::int as total, jsonb_object_agg(t.type, t.n) as by_type"
        " from (select n.run_id, n.type, count(*) as n from live_notifications n"
        "  join runs r on r.id = n.run_id group by n.run_id, n.type) t"
        " group by t.run_id),"
        " trail as ("
        " select g.run_id, count(*) as positions,"
        " round(max(g.gap)::numeric, 1) as largest_gap_s"
        f" from (select p.run_id, {_GAP_EPOCH} as gap"
        "  from run_positions p join runs r on r.id = p.run_id) g"
        " group by g.run_id),"
        " exc as ("
        " select e.run_id, count(*) as total,"
        " count(*) filter (where e.reviewed_at is null) as unreviewed"
        " from run_exceptions e join runs r on r.id = e.run_id group by e.run_id)"
        " select left(r.id::text, 8) as run, rt.name as route, r.type, r.date,"
        " r.created_at as started_at, r.end_time, r.status,"
        " exists (select 1 from live_admin_audit aa where aa.school_id = r.school_id"
        "  and aa.action = 'run-force-closed' and aa.resource_id = r.id::text) as force_closed,"
        " coalesce(st.planned, 0) as stops_planned,"
        " coalesce(st.arrived, 0) as stops_arrived,"
        " coalesce(ch.expected, 0) as children_expected,"
        " coalesce(ch.with_outcome, 0) as children_with_outcome,"
        " coalesce(nt.total, 0) as notifications,"
        " coalesce(nt.by_type, '{}'::jsonb) as notifications_by_type,"
        " coalesce(tr.positions, 0) as positions, tr.largest_gap_s,"
        # The purge's own cutoff shape (seconds), as trail-rows-past-retention.
        " r.created_at < now() - make_interval(secs => "
        f"coalesce(s.position_retention_days, {RETENTION_DEFAULT_DAYS}) * 86400)"
        " as trail_may_be_purged,"
        " coalesce(ex.total, 0) as exceptions,"
        " coalesce(ex.unreviewed, 0) as open_exceptions"
        " from runs r"
        " join live_schools s on s.id = r.school_id"
        " left join live_routes rt on rt.id = r.route_id and rt.school_id = r.school_id"
        " left join stops st on st.run_id = r.id"
        " left join children ch on ch.run_id = r.id"
        " left join notes nt on nt.run_id = r.id"
        " left join trail tr on tr.run_id = r.id"
        " left join exc ex on ex.run_id = r.id"
        " order by r.created_at desc, r.id",
        SCHOOL,
    ),
    (
        "school-inventory",
        "select"
        " (select count(*) from live_buses b where b.school_id = s.id) as buses,"
        " (select count(*) from live_routes rt where rt.school_id = s.id) as routes,"
        " (select count(*) from live_route_stops rs where rs.school_id = s.id) as route_stops,"
        " (select count(*) from live_students st where st.school_id = s.id) as students,"
        # A link's own school_id is nullable (013); its student's is not.
        " (select count(*) from live_parent_students ps"
        "  join live_students st on st.id = ps.student_id"
        "  where st.school_id = s.id and ps.status = 'accepted') as parent_links_accepted,"
        " (select count(*) from live_parent_students ps"
        "  join live_students st on st.id = ps.student_id"
        "  where st.school_id = s.id and ps.status = 'pending') as parent_links_pending,"
        " (select count(distinct ps.parent_id) from live_parent_students ps"
        "  join live_students st on st.id = ps.student_id"
        "  where st.school_id = s.id and ps.status = 'accepted') as parents_linked,"
        " (select count(distinct ps.parent_id) from live_parent_students ps"
        "  join live_students st on st.id = ps.student_id"
        "  join app_users u on u.id = ps.parent_id"
        "  where st.school_id = s.id and ps.status = 'accepted'"
        f"  and {verified_sql('u')}) as parents_linked_verified,"
        " (select count(*) from school_memberships m where m.school_id = s.id"
        "  and m.role = 'director' and m.state = 'active' and m.removed_at is null)"
        " as directors,"
        " (select count(*) from school_memberships m where m.school_id = s.id"
        "  and m.role = 'coordinator' and m.state = 'active' and m.removed_at is null)"
        " as coordinators,"
        " (select count(*) from school_memberships m"
        f"  where m.school_id = s.id and {ACTIVE_DRIVER}) as drivers_active,"
        " (select count(*) from school_memberships m"
        "  join app_users u on u.id = m.user_id"
        f"  where m.school_id = s.id and {ACTIVE_DRIVER} and u.pin_hash is not null)"
        " as drivers_active_with_pin,"
        f" coalesce(s.position_retention_days, {RETENTION_DEFAULT_DAYS})"
        " as position_retention_days"
        " from live_schools s where s.id = %s",
        SCHOOL,
    ),
    (
        # The account's stamp (018), never auth_sessions. null = no PIN
        # sign-in since 018 bar its backfill. disabled: the PIN sign-in skips
        # a disabled account whatever its PIN.
        "driver-readiness",
        "select left(u.id::text, 8) as driver, u.pin_hash is not null as pin_set,"
        " u.disabled_at is not null as disabled, u.last_pin_sign_in_at,"
        " left(b.id::text, 8) as bus, b.name as bus_name"
        " from school_memberships m"
        " join app_users u on u.id = m.user_id"
        " left join live_buses b on b.driver_id = u.id and b.school_id = m.school_id"
        f" where m.school_id = %s and {ACTIVE_DRIVER}"
        " order by u.last_pin_sign_in_at nulls first, u.id",
        SCHOOL,
    ),
]
