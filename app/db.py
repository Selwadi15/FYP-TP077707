"""PostgreSQL access with psycopg2, as the public role. Nothing connects until a method is called, and without
DATABASE_URL the app runs without saving anything. One short connection per request; every query uses %s parameters.
"""


class _Connection:
    """psycopg2 connections have no execute() and their `with` does not close; this wrapper does both."""

    def __init__(self, raw):
        self._raw = raw

    def execute(self, sql, params=None):
        cur = self._raw.cursor()
        cur.execute(sql, params)
        return cur

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc, tb):
        try:
            if exc_type is None:
                self._raw.commit()
            else:
                self._raw.rollback()
        finally:
            self._raw.close()
        return False


class Database:
    def __init__(self, url):
        self.url = url

    @property
    def enabled(self):
        return bool(self.url)

    def connect(self):
        """Use as `with db.connect() as conn:` (commits on success, rolls back on error, then closes)."""
        if not self.enabled:
            raise RuntimeError("DATABASE_URL is not set")
        import psycopg2
        return _Connection(psycopg2.connect(self.url, connect_timeout=3))

    def state(self):
        """'disabled', 'connected' or 'error'. The error text is not returned to clients."""
        if not self.enabled:
            return "disabled"
        try:
            with self.connect() as conn:
                conn.execute("SELECT 1")
            return "connected"
        except Exception:
            return "error"

    # species

    def list_species(self, conn):
        rows = conn.execute("SELECT scientific_name, common_name, iucn_status FROM species "
                            "ORDER BY scientific_name").fetchall()
        return [{"scientific_name": r[0], "common_name": r[1], "iucn_status": r[2]} for r in rows]

    def species_info(self, conn, names):
        """{scientific_name: {id, common_name, iucn_status, text columns, look-alike columns}} for the names found."""
        rows = conn.execute(
            "SELECT s.id, s.scientific_name, s.common_name, s.iucn_status, s.description, s.habitat, s.diet, "
            "s.look_alike, s.look_alike_note, la.common_name FROM species s "
            "LEFT JOIN species la ON la.scientific_name = s.look_alike "
            "WHERE s.scientific_name = ANY(%s)", (list(names),)).fetchall()
        return {r[1]: {"id": r[0], "common_name": r[2], "iucn_status": r[3], "description": r[4], "habitat": r[5],
                       "diet": r[6], "look_alike": r[7], "look_alike_note": r[8], "look_alike_common_name": r[9]} for r in rows}

    # scans and alerts

    def ensure_model_version(self, conn, version, calibration):
        conn.execute(
            "INSERT INTO model_versions (version, arch, source_run, splits_file, temperature, threshold, trained_at) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (version, calibration["arch"], calibration["source_run"], calibration["splits_file"],
             calibration["temperature"], calibration["threshold"], calibration.get("created")))

    def insert_scan(self, conn, species_id, top_confidence, status, model_version, gps_approved,
                    exact, masked, photo_path, duplicate_of=None, user_id=None):
        """exact and masked are (lat, lon) or None. The exact point is never read back. PostGIS wants (lon, lat)."""
        def point(p):
            return None if p is None else (p[1], p[0])

        e, m = point(exact), point(masked)
        row = conn.execute(
            "INSERT INTO scans (species_id, top_confidence, status, model_version, gps_approved, "
            "exact_geom, masked_geom, photo_path, duplicate_of, user_id) VALUES (%s, %s, %s, %s, %s, "
            "CASE WHEN %s::float8 IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END, "
            "CASE WHEN %s::float8 IS NULL THEN NULL ELSE ST_SetSRID(ST_MakePoint(%s, %s), 4326)::geography END, "
            "%s, %s, %s) RETURNING id",
            (species_id, top_confidence, status, model_version, gps_approved,
             e and e[0], e and e[0], e and e[1], m and m[0], m and m[0], m and m[1], photo_path,
             duplicate_of, user_id)).fetchone()
        return row[0]

    def duplicate_candidates(self, conn, species_id, window_minutes):
        """Earlier alert-sending scans of this species in the window, oldest first, as {id, age_seconds, lat, lon}.
        Only masked_geom is read. The advisory lock makes two simultaneous scans check one after the other."""
        conn.execute("SELECT pg_advisory_xact_lock(1001, %s)", (species_id,))
        rows = conn.execute(
            "SELECT id, EXTRACT(EPOCH FROM now() - created_at), ST_Y(masked_geom::geometry), "
            "ST_X(masked_geom::geometry) FROM scans "
            "WHERE species_id = %s AND alerted "
            "AND created_at >= now() - make_interval(mins => %s) ORDER BY created_at, id",
            (species_id, window_minutes)).fetchall()
        return [{"id": r[0], "age_seconds": float(r[1]),
                 "lat": None if r[2] is None else float(r[2]), "lon": None if r[3] is None else float(r[3])}
                for r in rows]

    def mark_alerted(self, conn, scan_id):
        """Record that this scan created alert rows, so that later scans can be duplicates of it."""
        conn.execute("UPDATE scans SET alerted = true WHERE id = %s", (scan_id,))

    def create_alerts(self, conn, scan_id):
        """Alert stub: one row per approved contact (a contact with a region only if it contains the point). Nothing is
        sent. ON CONFLICT DO NOTHING means the public role needs no read access to alerts."""
        cur = conn.execute(
            "INSERT INTO alerts (scan_id, user_id, delivered) "
            "SELECT s.id, k.id, false FROM scans s CROSS JOIN users k "
            "WHERE s.id = %s AND k.role = 'contact' AND k.status = 'approved' "
            "AND (k.region IS NULL OR (s.masked_geom IS NOT NULL AND ST_Intersects(k.region, s.masked_geom))) "
            "ON CONFLICT DO NOTHING", (scan_id,))
        return cur.rowcount

    def map_squares(self, conn, species=None, days=30, limit=1000):
        """Confirmed scans of the last `days` days counted per masked square, read from public_scans (no exact position)."""
        rows = conn.execute(
            "SELECT ST_Y(p.masked_geom::geometry), ST_X(p.masked_geom::geometry), count(*) "
            "FROM public_scans p JOIN species sp ON sp.id = p.species_id "
            "WHERE p.masked_geom IS NOT NULL AND p.status = 'confirmed' "
            "AND p.created_at >= now() - make_interval(days => %s) "
            "AND (%s::text IS NULL OR sp.scientific_name = %s) "
            "GROUP BY 1, 2 ORDER BY 3 DESC, 1, 2 LIMIT %s", (days, species, species, limit)).fetchall()
        return [{"lat": float(r[0]), "lon": float(r[1]), "count": r[2]} for r in rows]

    def correction_context(self, conn, scan_id):
        """{species_id, age_seconds, corrections} of a scan, or None. The advisory lock serialises corrections."""
        conn.execute("SELECT pg_advisory_xact_lock(1002, %s::int)", (scan_id,))
        row = conn.execute(
            "SELECT s.species_id, EXTRACT(EPOCH FROM now() - s.created_at), "
            "(SELECT count(*) FROM scan_corrections c WHERE c.scan_id = s.id) FROM scans s WHERE s.id = %s",
            (scan_id,)).fetchone()
        return None if row is None else {"species_id": row[0], "age_seconds": float(row[1]), "corrections": row[2]}

    def add_correction(self, conn, scan_id, user_id, species_id):
        conn.execute("INSERT INTO scan_corrections (scan_id, user_id, suggested_species_id) VALUES (%s, %s, %s)",
                     (scan_id, user_id, species_id))

    def exact_location_protected(self):
        """True if the role of this connection cannot read scans.exact_geom (NFR-03). None if it cannot be told."""
        try:
            with self.connect() as conn:
                row = conn.execute("SELECT has_column_privilege(current_user, 'scans', 'exact_geom', 'SELECT')").fetchone()
            return not row[0]
        except Exception:
            return None

    # accounts. These run as the account role (wildlife_contact), except the alert insert above.

    USER_COLUMNS = ("id, email, role, display_name, organisation, organisation_type, status, must_change_password, "
                    "failed_login_count")

    @staticmethod
    def _user(r, with_hash=False, locked=False):
        user = {"id": r[0], "email": r[1], "role": r[2], "display_name": r[3], "organisation": r[4],
                "organisation_type": r[5], "status": r[6], "must_change_password": r[7], "locked": locked}
        if with_hash:
            user["password_hash"] = r[9]
        return user

    def register_user(self, conn, email, password_hash, role, display_name, organisation, organisation_type):
        """Insert an account; the trigger sets the status. True if a row was inserted (an existing email is ignored)."""
        cur = conn.execute(
            "INSERT INTO users (email, password_hash, role, display_name, organisation, organisation_type) "
            "VALUES (%s, %s, %s, %s, %s, %s) ON CONFLICT DO NOTHING",
            (email, password_hash, role, display_name, organisation, organisation_type))
        return cur.rowcount == 1

    def user_by_email(self, conn, email):
        """The account with this email, with its password hash and whether it is locked now, or None."""
        row = conn.execute(
            f"SELECT {self.USER_COLUMNS}, password_hash, (locked_until IS NOT NULL AND locked_until > now()) "
            "FROM users WHERE email = %s", (email,)).fetchone()
        if row is None:
            return None
        user = self._user(row, with_hash=True, locked=row[10])
        return user

    def user_by_id(self, conn, user_id, with_hash=False):
        row = conn.execute(f"SELECT {self.USER_COLUMNS}, password_hash FROM users WHERE id = %s", (user_id,)).fetchone()
        return None if row is None else self._user(row, with_hash=with_hash)

    def record_failed_login(self, conn, user_id, max_failed, lock_minutes):
        """Count a wrong password; at max_failed lock the account. True if this call locked it."""
        row = conn.execute(
            "UPDATE users SET failed_login_count = CASE WHEN failed_login_count + 1 >= %s THEN 0 "
            "ELSE failed_login_count + 1 END, "
            "locked_until = CASE WHEN failed_login_count + 1 >= %s THEN now() + make_interval(mins => %s) "
            "ELSE locked_until END WHERE id = %s RETURNING failed_login_count = 0",
            (max_failed, max_failed, lock_minutes, user_id)).fetchone()
        return bool(row and row[0])

    def record_login_ok(self, conn, user_id):
        conn.execute("UPDATE users SET failed_login_count = 0, locked_until = NULL WHERE id = %s", (user_id,))

    def set_password(self, conn, user_id, password_hash):
        conn.execute("UPDATE users SET password_hash = %s, must_change_password = false, failed_login_count = 0, "
                     "locked_until = NULL WHERE id = %s", (password_hash, user_id))

    def add_audit(self, conn, actor_user_id, action, target=None, detail=None):
        conn.execute("INSERT INTO audit_log (actor_user_id, action, target, detail) VALUES (%s, %s, %s, %s)",
                     (actor_user_id, action, target, detail))

    def contact_alerts(self, conn, user_id):
        """Alerts of one account, newest first, without a position (see alert_locations)."""
        rows = conn.execute(
            "SELECT a.id, a.created_at, a.acknowledged_at, s.top_confidence, s.status, sp.scientific_name, "
            "sp.common_name, sp.iucn_status, s.gps_approved "
            "FROM alerts a JOIN scans s ON s.id = a.scan_id LEFT JOIN species sp ON sp.id = s.species_id "
            "WHERE a.user_id = %s ORDER BY a.created_at DESC, a.id DESC LIMIT 200", (user_id,)).fetchall()
        return [{"id": r[0], "created_at": r[1].isoformat(),
                 "acknowledged_at": r[2].isoformat() if r[2] else None,
                 "confidence": float(r[3]), "status": r[4], "species": r[5], "common_name": r[6],
                 "iucn_status": r[7], "gps_approved": r[8], "location": None} for r in rows]

    def unread_alert_count(self, conn, user_id):
        """How many alerts of this account are not yet marked as seen. No position is read, so nothing is logged."""
        row = conn.execute("SELECT count(*) FROM alerts WHERE user_id = %s AND acknowledged_at IS NULL", (user_id,)).fetchone()
        return int(row[0])

    def alert_locations(self, conn, user_id):
        """{alert_id: (lat, lon)} through the SQL function, which writes the audit row."""
        rows = conn.execute("SELECT alert_id, lat, lon FROM view_my_alert_locations(%s)", (user_id,)).fetchall()
        return {r[0]: (float(r[1]), float(r[2])) for r in rows}

    def found_species(self, conn, user_id):
        """Confirmed species of the account's own scans with a count, most often first."""
        rows = conn.execute(
            "SELECT sp.scientific_name, sp.common_name, count(*) FROM scans s JOIN species sp ON sp.id = s.species_id "
            "WHERE s.user_id = %s AND s.status = 'confirmed' GROUP BY sp.scientific_name, sp.common_name "
            "ORDER BY count(*) DESC, sp.scientific_name", (user_id,)).fetchall()
        return [{"scientific_name": r[0], "common_name": r[1], "count": r[2]} for r in rows]

    def reviewer_scans(self, conn, species=None, day_from=None, day_to=None, alerted_only=False, limit=50, offset=0):
        """Confirmed scans for the reviewer page, newest first, from the view reviewer_scans (masked position only: the
        view has no exact position, email or password). Returns (rows, whether there is a next page)."""
        where, params = [], []
        if species:
            where.append("species = %s")
            params.append(species)
        if day_from:
            where.append("created_at >= %s")
            params.append(day_from)
        if day_to:
            where.append("created_at < %s::date + 1")
            params.append(day_to)
        if alerted_only:
            where.append("alert_state = 'alerted'")
        rows = conn.execute(
            "SELECT id, created_at, species, common_name, status, confidence, ST_Y(masked_geom::geometry), "
            "ST_X(masked_geom::geometry), alert_state FROM reviewer_scans"
            + (" WHERE " + " AND ".join(where) if where else "")
            + " ORDER BY created_at DESC, id DESC LIMIT %s OFFSET %s", params + [limit + 1, offset]).fetchall()
        out = [{"id": r[0], "created_at": r[1].isoformat(), "species": r[2], "common_name": r[3], "status": r[4],
                "confidence": float(r[5]), "masked": None if r[6] is None else {"lat": float(r[6]), "lon": float(r[7])},
                "alert_state": r[8]} for r in rows]
        return out[:limit], len(out) > limit

    def acknowledge_alert(self, conn, user_id, alert_id):
        """Mark an alert of this account as acknowledged. False if it is not this account's alert."""
        cur = conn.execute("UPDATE alerts SET acknowledged_at = COALESCE(acknowledged_at, now()) "
                           "WHERE id = %s AND user_id = %s", (alert_id, user_id))
        return cur.rowcount == 1
