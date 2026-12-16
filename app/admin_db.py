"""Database access for the admin pages (role wildlife_admin). That role cannot read a password hash or an exact
position (only admin_view_locations gives those, and it logs the call) and cannot delete anything."""

from .db import Database


class AdminDatabase(Database):
    def backfill_candidates(self, conn, user_id, hours):
        """Recent confirmed, alert-generating scans with what app/backfill.py needs to decide for one contact."""
        rows = conn.execute(
            "SELECT s.id, EXTRACT(EPOCH FROM now() - s.created_at) / 3600.0, s.status, sp.iucn_status, s.alerted, "
            "s.duplicate_of, EXISTS (SELECT 1 FROM alerts a WHERE a.scan_id = s.id AND a.user_id = k.id), "
            "(k.region IS NULL OR (s.masked_geom IS NOT NULL AND ST_Intersects(k.region, s.masked_geom))) "
            "FROM scans s JOIN users k ON k.id = %s LEFT JOIN species sp ON sp.id = s.species_id "
            "WHERE s.created_at >= now() - make_interval(hours => %s) AND s.status = 'confirmed' AND s.alerted "
            "ORDER BY s.created_at", (user_id, hours)).fetchall()
        return [{"scan_id": r[0], "age_hours": float(r[1]), "status": r[2], "iucn_status": r[3], "alerted": r[4],
                 "duplicate_of": r[5], "already": r[6], "in_region": r[7]} for r in rows]

    def add_alert(self, conn, scan_id, user_id):
        cur = conn.execute("INSERT INTO alerts (scan_id, user_id, delivered) VALUES (%s, %s, false) "
                           "ON CONFLICT DO NOTHING", (scan_id, user_id))
        return cur.rowcount == 1

    # accounts

    def list_users(self, conn, status=None, role=None, limit=200):
        where, params = [], []
        if status:
            where.append("status = %s")
            params.append(status)
        if role:
            where.append("role = %s")
            params.append(role)
        sql = ("SELECT id, email, role, display_name, organisation, organisation_type, status, created_at, approved_at, "
               "(locked_until IS NOT NULL AND locked_until > now()), must_change_password FROM users"
               + (" WHERE " + " AND ".join(where) if where else "")
               + " ORDER BY (status = 'pending') DESC, created_at DESC, id DESC LIMIT %s")
        rows = conn.execute(sql, params + [limit]).fetchall()
        return [{"id": r[0], "email": r[1], "role": r[2], "name": r[3], "organisation": r[4], "organisation_type": r[5],
                 "status": r[6], "created_at": r[7].isoformat(), "approved_at": r[8].isoformat() if r[8] else None,
                 "locked": r[9], "must_change_password": r[10]} for r in rows]

    def get_user(self, conn, user_id):
        row = conn.execute("SELECT id, email, role, status, organisation_type FROM users WHERE id = %s", (user_id,)).fetchone()
        return None if row is None else {"id": row[0], "email": row[1], "role": row[2], "status": row[3],
                                         "organisation_type": row[4]}

    def set_role(self, conn, admin_id, user_id, role, organisation_type):
        """Change the role through the SQL function admin_set_role, which checks the admin, never touches an admin or the
        admin's own account, and writes the audit row. Returns the old role, the new role and the status afterwards."""
        row = conn.execute("SELECT old_role, new_role, new_status FROM admin_set_role(%s, %s, %s, %s)",
                           (admin_id, user_id, role, organisation_type)).fetchone()
        return {"old_role": row[0], "role": row[1], "status": row[2]}

    def set_admin(self, conn, admin_id, user_id, make_admin):
        """Make an approved account an admin, or turn another admin back into a visitor, through the SQL function
        admin_set_admin. It checks the caller, never the caller's own account, keeps one other approved admin, and writes
        the audit row. Returns the old and the new role."""
        row = conn.execute("SELECT old_role, new_role FROM admin_set_admin(%s, %s, %s)",
                           (admin_id, user_id, make_admin)).fetchone()
        return {"old_role": row[0], "role": row[1]}

    def set_status(self, conn, user_id, new_status, allowed_from, admin_id=None):
        """Change the status of a non-admin if it is one of allowed_from. admin_id stamps an approval. True if changed."""
        stamp = admin_id is not None
        cur = conn.execute(
            "UPDATE users SET status = %s, approved_by = CASE WHEN %s THEN %s ELSE approved_by END, "
            "approved_at = CASE WHEN %s THEN now() ELSE approved_at END "
            "WHERE id = %s AND role <> 'admin' AND status = ANY(%s)",
            (new_status, stamp, admin_id, stamp, user_id, list(allowed_from)))
        return cur.rowcount == 1

    def reset_password(self, conn, user_id, password_hash):
        """A temporary password: the user must change it at the next sign in. Clears a lockout."""
        cur = conn.execute("UPDATE users SET password_hash = %s, must_change_password = true, failed_login_count = 0, "
                           "locked_until = NULL WHERE id = %s", (password_hash, user_id))
        return cur.rowcount == 1

    # scans, alerts, audit log. Positions are the masked ones; exact ones only through admin_locations.

    @staticmethod
    def _filters(parts):
        """parts: list of (sql, value); a value of None leaves the part out."""
        used = [(sql, v) for sql, v in parts if v is not None]
        return (" WHERE " + " AND ".join(s for s, _ in used) if used else ""), [v for _, v in used]

    def list_scans(self, conn, species=None, status=None, day_from=None, day_to=None, limit=50, offset=0):
        where, params = self._filters([
            ("sp.scientific_name = %s", species), ("s.status = %s", status),
            ("s.created_at >= %s", day_from), ("s.created_at < %s::date + 1", day_to)])
        rows = conn.execute(
            "SELECT s.id, s.created_at, sp.scientific_name, sp.common_name, s.status, s.top_confidence, s.gps_approved, "
            "s.alerted, s.duplicate_of, ST_Y(s.masked_geom::geometry), ST_X(s.masked_geom::geometry), "
            "(SELECT count(*) FROM alerts a WHERE a.scan_id = s.id), s.user_id "
            "FROM scans s LEFT JOIN species sp ON sp.id = s.species_id" + where +
            " ORDER BY s.created_at DESC, s.id DESC LIMIT %s OFFSET %s", params + [limit + 1, offset]).fetchall()
        out = [{"id": r[0], "created_at": r[1].isoformat(), "species": r[2], "common_name": r[3], "status": r[4],
                "confidence": float(r[5]), "gps_approved": r[6], "alerted": r[7], "duplicate_of": r[8],
                "masked": None if r[9] is None else {"lat": float(r[9]), "lon": float(r[10])},
                "alerts": r[11], "user_id": r[12]} for r in rows]
        return out[:limit], len(out) > limit

    def list_alerts(self, conn, species=None, seen=None, day_from=None, day_to=None, limit=50, offset=0):
        """seen: True for acknowledged alerts, False for new ones, None for all."""
        state = None if seen is None else ("a.acknowledged_at IS NOT NULL" if seen else "a.acknowledged_at IS NULL")
        where, params = self._filters([
            ("sp.scientific_name = %s", species), ("a.created_at >= %s", day_from),
            ("a.created_at < %s::date + 1", day_to)])
        if state:
            where = (where + " AND " if where else " WHERE ") + state
        rows = conn.execute(
            "SELECT a.id, a.created_at, a.acknowledged_at, a.scan_id, sp.scientific_name, sp.common_name, "
            "s.top_confidence, s.gps_approved, u.display_name, u.organisation "
            "FROM alerts a JOIN scans s ON s.id = a.scan_id JOIN users u ON u.id = a.user_id "
            "LEFT JOIN species sp ON sp.id = s.species_id" + where +
            " ORDER BY a.created_at DESC, a.id DESC LIMIT %s OFFSET %s", params + [limit + 1, offset]).fetchall()
        out = [{"id": r[0], "created_at": r[1].isoformat(), "acknowledged_at": r[2].isoformat() if r[2] else None,
                "scan_id": r[3], "species": r[4], "common_name": r[5], "confidence": float(r[6]),
                "gps_approved": r[7], "contact": r[8], "organisation": r[9]} for r in rows]
        return out[:limit], len(out) > limit

    def list_audit(self, conn, action=None, limit=50, offset=0):
        where, params = self._filters([("l.action = %s", action)])
        rows = conn.execute(
            "SELECT l.id, l.time, u.email, l.action, l.target, l.detail FROM audit_log l "
            "LEFT JOIN users u ON u.id = l.actor_user_id" + where +
            " ORDER BY l.time DESC, l.id DESC LIMIT %s OFFSET %s", params + [limit + 1, offset]).fetchall()
        out = [{"id": r[0], "time": r[1].isoformat(), "actor": r[2], "action": r[3], "target": r[4], "detail": r[5]}
               for r in rows]
        return out[:limit], len(out) > limit

    def audit_actions(self, conn):
        return [r[0] for r in conn.execute("SELECT DISTINCT action FROM audit_log ORDER BY action").fetchall()]

    def exact_locations(self, conn, admin_id, scan_ids):
        """{scan_id: (lat, lon)} through the SQL function, which writes the audit row."""
        rows = conn.execute("SELECT scan_id, lat, lon FROM admin_view_locations(%s, %s::bigint[])",
                            (admin_id, list(scan_ids))).fetchall()
        return {r[0]: (float(r[1]), float(r[2])) for r in rows}

    def alert_scans(self, conn, species=None, days=30, limit=200):
        """Scans of the last `days` days with an alert and a position, newest first. Positions come from exact_locations."""
        rows = conn.execute(
            "SELECT s.id, sp.scientific_name, sp.common_name, s.created_at FROM scans s "
            "LEFT JOIN species sp ON sp.id = s.species_id "
            "WHERE s.gps_approved AND s.created_at >= now() - make_interval(days => %s) "
            "AND (%s::text IS NULL OR sp.scientific_name = %s) "
            "AND EXISTS (SELECT 1 FROM alerts a WHERE a.scan_id = s.id) "
            "ORDER BY s.created_at DESC, s.id DESC LIMIT %s", (days, species, species, limit)).fetchall()
        return [{"id": r[0], "species": r[1], "common_name": r[2], "created_at": r[3].isoformat()} for r in rows]
