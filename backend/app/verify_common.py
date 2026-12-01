"""Pieces the verify Lambda's check sets share (see ``verify_handler``).

``verify_handler`` owns the registry and the handler; a check set kept in its
own module (``verify_golive``) imports its parameter kind and shared SQL
fragments from here, so it never imports the handler and no cycle forms.
"""

from __future__ import annotations

from app.core.config import get_settings

# Parameter kinds (execution decision D14). One per entry: a NO_PARAM entry
# runs its SQL verbatim (no placeholder parsing, so a literal % is safe); a
# SCHOOL or TIMESTAMP entry binds the validated event value once per %s.
NO_PARAM = "none"
SCHOOL = "school"
TIMESTAMP = "timestamp"
PARAM_KINDS = (NO_PARAM, SCHOOL, TIMESTAMP)

# The system retention default the `gps` and `golive` sets report against
# (GPS plan U11): the same Settings field the API and the migrate Lambda's
# purge resolve, so GPS_POSITION_RETENTION_DAYS is threaded to this function's
# env too and the observation never disagrees with the purge. A validated int,
# spliced as a literal into the fixed check SQL.
RETENTION_DEFAULT_DAYS = int(get_settings().gps_position_retention_days)

# An active driver membership; the school_memberships row is aliased m.
ACTIVE_DRIVER = "m.role = 'driver' and m.state = 'active' and m.removed_at is null"
