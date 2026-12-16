"""Database side of /demo/live. It uses DATABASE_URL_DEMO (role wildlife_demo): SELECT only, no email, password hash or
audit detail, and read-only transactions. The owner login is never used here."""

from .db import Database, _Connection

DEMO_SCANS_SQL = (
    "SELECT s.id, s.created_at, sp.scientific_name, sp.common_name, s.status, s.top_confidence, s.alerted, "
    "s.duplicate_of, s.gps_approved, ST_Y(s.masked_geom::geometry), ST_X(s.masked_geom::geometry), "
    "ST_Y(s.exact_geom::geometry), ST_X(s.exact_geom::geometry) "
    "FROM scans s LEFT JOIN species sp ON sp.id = s.species_id "
    "ORDER BY s.created_at DESC, s.id DESC LIMIT %s")

# The role cannot read the email of a user, so the page shows the user number and the display name.
DEMO_ALERTS_SQL = (
    "SELECT a.id, a.scan_id, a.created_at, a.user_id, a.acknowledged_at "
    "FROM alerts a ORDER BY a.created_at DESC, a.id DESC LIMIT %s")

# users: no email and no password hash (the role has no grant on those columns).
DEMO_USERS_SQL = (
    "SELECT id, role, display_name, organisation_type, status, created_at "
    "FROM users ORDER BY id DESC LIMIT %s")

# audit_log: not the detail column.
DEMO_AUDIT_SQL = (
    "SELECT id, time, actor_user_id, action, target FROM audit_log ORDER BY time DESC, id DESC LIMIT %s")

DEMO_CORRECTIONS_SQL = (
    "SELECT c.id, c.scan_id, c.created_at, c.user_id, sp.scientific_name "
    "FROM scan_corrections c LEFT JOIN species sp ON sp.id = c.suggested_species_id "
    "ORDER BY c.created_at DESC, c.id DESC LIMIT %s")


def _iso(value):
    return None if value is None else value.isoformat()


def _num(value):
    return None if value is None else float(value)


class DemoDatabase(Database):
    def connect_readonly(self):
        """A connection whose transactions are read only: any write fails in the database."""
        if not self.enabled:
            raise RuntimeError("DATABASE_URL_DEMO is not set")
        import psycopg2
        raw = psycopg2.connect(self.url, connect_timeout=3)
        raw.set_session(readonly=True)
        return _Connection(raw)

    def demo_scans(self, conn, limit=15):
        rows = conn.execute(DEMO_SCANS_SQL, (limit,)).fetchall()
        return [{"id": r[0], "created_at": _iso(r[1]), "species": r[2], "common_name": r[3], "status": r[4],
                 "confidence": _num(r[5]), "alerted": r[6], "duplicate_of": r[7], "gps_approved": r[8],
                 "masked": None if r[9] is None else {"lat": _num(r[9]), "lon": _num(r[10])},
                 "exact": None if r[11] is None else {"lat": _num(r[11]), "lon": _num(r[12])}} for r in rows]

    def demo_alerts(self, conn, limit=15):
        rows = conn.execute(DEMO_ALERTS_SQL, (limit,)).fetchall()
        return [{"id": r[0], "scan_id": r[1], "created_at": _iso(r[2]), "contact_id": r[3],
                 "acknowledged_at": _iso(r[4])} for r in rows]

    def demo_users(self, conn, limit=15):
        rows = conn.execute(DEMO_USERS_SQL, (limit,)).fetchall()
        return [{"id": r[0], "role": r[1], "name": r[2], "organisation_type": r[3], "status": r[4],
                 "created_at": _iso(r[5])} for r in rows]

    def demo_audit(self, conn, limit=15):
        rows = conn.execute(DEMO_AUDIT_SQL, (limit,)).fetchall()
        return [{"id": r[0], "time": _iso(r[1]), "actor": r[2], "action": r[3], "target": r[4]} for r in rows]

    def demo_corrections(self, conn, limit=15):
        rows = conn.execute(DEMO_CORRECTIONS_SQL, (limit,)).fetchall()
        return [{"id": r[0], "scan_id": r[1], "created_at": _iso(r[2]), "user_id": r[3], "suggested": r[4]}
                for r in rows]
