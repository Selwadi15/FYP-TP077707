-- Migration 005: user accounts with email and password, roles, the audit log and scan corrections.
-- Run once, as the database owner, on the existing wildlife database (after 004):
--   psql -U postgres -d wildlife -f db/migrations/005_accounts.sql
-- Then run db/roles.sql again (it is safe to repeat; it now also makes the role wildlife_admin) and check with
-- db/check_roles.sql. db/schema.sql already holds the end state, for a fresh database.
--
-- Run this together with the app version that uses it. The old app code reads the table stakeholders, which is renamed
-- here, so the old code stops working after this file.
--
-- What changes
--   users           new. Everyone who signs in: hiker, contact or admin. Email is only a login name: nothing is ever sent
--                   to it and it is not verified.
--   stakeholders    every row is copied to users as a contact (verified -> approved, pending -> pending, revoked ->
--                   deactivated). The password is '!' (no password: the admin sets a temporary one) and the contact
--                   must change it at the first login. The old table is kept as stakeholders_old, nothing is dropped.
--   alerts          new user_id (filled from the email), UNIQUE (scan_id, user_id). The old stakeholder_id stays, but
--                   it is empty for new alerts.
--   scans           new user_id, empty for anonymous scans.
--   audit_log       new, only ever added to (no app login can update or delete it).
--   scan_corrections new. A species the user thinks is right, stored against a scan.
--   two functions   the only way to read an exact position: view_my_alert_locations (contacts) and
--                   admin_view_locations (admin). Each writes an audit_log row in the same call.

BEGIN;

CREATE TABLE users (
    id                    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email                 text NOT NULL UNIQUE,
    password_hash         text NOT NULL,          -- werkzeug hash; '!' means no password has been set
    role                  text NOT NULL CHECK (role IN ('hiker', 'contact', 'admin')),
    display_name          text NOT NULL,
    organisation          text NOT NULL DEFAULT '',
    organisation_type     text CHECK (organisation_type IN ('scientist', 'ngo', 'vet', 'ranger')),
    status                text NOT NULL DEFAULT 'pending' CHECK (status IN ('pending', 'approved', 'rejected', 'deactivated')),
    approved_by           integer REFERENCES users (id),
    approved_at           timestamptz,
    created_at            timestamptz NOT NULL DEFAULT now(),
    failed_login_count    integer NOT NULL DEFAULT 0,
    locked_until          timestamptz,
    must_change_password  boolean NOT NULL DEFAULT false,
    region                geography(Polygon, 4326),     -- optional area of interest of a contact; NULL = anywhere
    CONSTRAINT users_email_lower CHECK (email = lower(email)),
    CONSTRAINT users_org_type_only_contacts CHECK ((role = 'contact') = (organisation_type IS NOT NULL))
);
CREATE INDEX users_status_ix ON users (role, status);
CREATE INDEX users_region_gix ON users USING GIST (region);

-- Whoever is not the owner of the table can only create a pending contact or an approved hiker, whatever the
-- INSERT says. An admin can only be made by the owner (tools/seed_admin.py).
CREATE FUNCTION users_insert_guard() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    IF current_user <> (SELECT pg_get_userbyid(relowner) FROM pg_class WHERE oid = 'users'::regclass) THEN
        IF NEW.role = 'contact' THEN
            NEW.status := 'pending';
        ELSIF NEW.role = 'hiker' THEN
            NEW.status := 'approved';
        ELSE
            RAISE EXCEPTION 'this login cannot create that kind of account';
        END IF;
        NEW.approved_by := NULL;
        NEW.approved_at := NULL;
        NEW.failed_login_count := 0;
        NEW.locked_until := NULL;
        NEW.must_change_password := false;
    END IF;
    RETURN NEW;
END $$;
CREATE TRIGGER users_insert_guard BEFORE INSERT ON users FOR EACH ROW EXECUTE FUNCTION users_insert_guard();

-- The old contacts become users.
INSERT INTO users (email, password_hash, role, display_name, organisation, organisation_type, status, approved_at,
                   created_at, must_change_password, region)
SELECT lower(email), '!', 'contact', name, organisation, role,
       CASE status WHEN 'verified' THEN 'approved' WHEN 'pending' THEN 'pending' ELSE 'deactivated' END,
       verified_at, registered_at, true, region
FROM stakeholders;

-- alerts: who the alert is for is now a user.
ALTER TABLE alerts ADD COLUMN user_id integer REFERENCES users (id);
UPDATE alerts a SET user_id = u.id
    FROM stakeholders s JOIN users u ON u.email = lower(s.email)
    WHERE a.stakeholder_id = s.id;
ALTER TABLE alerts ALTER COLUMN user_id SET NOT NULL;
ALTER TABLE alerts ALTER COLUMN stakeholder_id DROP NOT NULL;
ALTER TABLE alerts DROP CONSTRAINT IF EXISTS alerts_scan_id_stakeholder_id_key;
ALTER TABLE alerts ADD CONSTRAINT alerts_scan_user_key UNIQUE (scan_id, user_id);
CREATE INDEX alerts_user_ix ON alerts (user_id, created_at);

ALTER TABLE stakeholders RENAME TO stakeholders_old;

-- scans: the account that made the scan, if the person was signed in.
ALTER TABLE scans ADD COLUMN user_id integer REFERENCES users (id);
CREATE INDEX scans_user_ix ON scans (user_id, created_at) WHERE user_id IS NOT NULL;

CREATE TABLE audit_log (
    id             bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    time           timestamptz NOT NULL DEFAULT now(),
    actor_user_id  integer REFERENCES users (id),      -- NULL when nobody was signed in (a failed login)
    action         text NOT NULL,
    target         text,
    detail         text
);
CREATE INDEX audit_log_time_ix ON audit_log (time DESC);

CREATE TABLE scan_corrections (
    id                    bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scan_id               bigint NOT NULL REFERENCES scans (id) ON DELETE CASCADE,
    user_id               integer REFERENCES users (id),   -- NULL for an anonymous scan
    suggested_species_id  integer NOT NULL REFERENCES species (id),
    created_at            timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX scan_corrections_scan_ix ON scan_corrections (scan_id);

-- Exact positions. These two functions run with the rights of the owner, so the logins that call them need no
-- SELECT on scans.exact_geom. The database cannot know who is signed in on the website: it trusts the user id the app
-- passes, but it only returns points of alerts, and it writes the audit row every time.
CREATE FUNCTION view_my_alert_locations(p_user integer)
RETURNS TABLE (alert_id bigint, lat double precision, lon double precision)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    RETURN QUERY
    SELECT a.id, ST_Y(s.exact_geom::geometry), ST_X(s.exact_geom::geometry)
    FROM alerts a
    JOIN scans s ON s.id = a.scan_id
    JOIN users u ON u.id = a.user_id
    WHERE a.user_id = p_user AND u.role = 'contact' AND u.status = 'approved'
      AND s.gps_approved AND s.exact_geom IS NOT NULL
    ORDER BY a.created_at DESC, a.id DESC LIMIT 200;
    IF FOUND THEN
        INSERT INTO audit_log (actor_user_id, action, target, detail)
        VALUES (p_user, 'view_exact_locations', 'own alerts', 'contact view');
    END IF;
END $$;

CREATE FUNCTION admin_view_locations(p_actor integer, p_scan_ids bigint[])
RETURNS TABLE (scan_id bigint, lat double precision, lon double precision)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
BEGIN
    IF cardinality(p_scan_ids) > 500 THEN
        RAISE EXCEPTION 'too many scans at once';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM users WHERE id = p_actor AND role = 'admin' AND status = 'approved') THEN
        RAISE EXCEPTION 'not an active admin';
    END IF;
    RETURN QUERY
    SELECT s.id, ST_Y(s.exact_geom::geometry), ST_X(s.exact_geom::geometry)
    FROM scans s
    WHERE s.id = ANY (p_scan_ids) AND s.gps_approved AND s.exact_geom IS NOT NULL
      AND EXISTS (SELECT 1 FROM alerts a WHERE a.scan_id = s.id);
    IF FOUND THEN
        INSERT INTO audit_log (actor_user_id, action, target, detail)
        VALUES (p_actor, 'view_exact_locations', 'scans ' || array_to_string(p_scan_ids, ','), 'admin view');
    END IF;
END $$;

REVOKE ALL ON FUNCTION view_my_alert_locations(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION admin_view_locations(integer, bigint[]) FROM PUBLIC;

COMMIT;
