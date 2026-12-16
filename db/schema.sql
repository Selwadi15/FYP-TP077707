-- Wildlife Recognition FYP: PostgreSQL schema with PostGIS.
-- Apply once to an empty database:  psql "$DATABASE_URL" -f db/schema.sql
-- Then load the species list from psql:
--   \copy species (scientific_name, common_name, iucn_status) FROM 'db/seed_species.csv' CSV HEADER
-- (an empty iucn_status in the CSV becomes NULL)

CREATE EXTENSION IF NOT EXISTS postgis;

-- The model names the species only. Endangered status comes from this table.
CREATE TABLE species (
    id               integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scientific_name  text NOT NULL UNIQUE,
    common_name      text NOT NULL,
    iucn_status      text CHECK (iucn_status IN ('EX', 'EW', 'CR', 'EN', 'VU', 'NT', 'LC', 'DD', 'NE')),
    -- Public text for the result card (FR-04), loaded from db/species_info.csv. All nullable: empty is fine.
    description      text,
    habitat          text,
    diet             text,
    look_alike       text REFERENCES species (scientific_name),   -- closest look-alike among the 40 species (FR-09)
    look_alike_note  text,                                        -- how to tell the two apart
    CONSTRAINT species_look_alike_not_self CHECK (look_alike IS NULL OR look_alike <> scientific_name)
);

-- One row per exported model bundle that has been used.
CREATE TABLE model_versions (
    version      text PRIMARY KEY,           -- the bundle folder name
    arch         text NOT NULL,
    source_run   text NOT NULL,
    splits_file  text NOT NULL,
    temperature  double precision NOT NULL,
    threshold    double precision NOT NULL,
    trained_at   timestamptz,                -- the "created" field of calibration.json
    first_used   timestamptz NOT NULL DEFAULT now()
);

-- Everyone who signs in: hiker (optional account, no approval), contact (a conservation contact: pending until an admin
-- approves), reviewer (an approved person who may read the confirmed scans on the reviewer page; set by an admin) and
-- admin (made only by tools/seed_admin.py). Email is only a login name: nothing is ever sent to it and it
-- is not verified. Only approved contacts receive alerts and may see exact positions.
CREATE TABLE users (
    id                    integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    email                 text NOT NULL UNIQUE,
    password_hash         text NOT NULL,          -- werkzeug hash; '!' means no password has been set
    role                  text NOT NULL CHECK (role IN ('hiker', 'contact', 'reviewer', 'admin')),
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
    -- a contact must have an organisation type, a reviewer may keep one, a hiker or admin has none
    CONSTRAINT users_org_type_by_role CHECK (
        (role = 'contact' AND organisation_type IS NOT NULL)
        OR role = 'reviewer'
        OR (role IN ('hiker', 'admin') AND organisation_type IS NULL))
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

-- One row per classified photo. species_id is the model's top-1 species, also when the result is unconfirmed
-- (the alert rule looks at status, not at species_id alone).
CREATE TABLE scans (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    created_at      timestamptz NOT NULL DEFAULT now(),
    species_id      integer REFERENCES species (id),
    top_confidence  real NOT NULL CHECK (top_confidence BETWEEN 0 AND 1),   -- calibrated
    status          text NOT NULL CHECK (status IN ('confirmed', 'unconfirmed')),
    model_version   text NOT NULL REFERENCES model_versions (version),
    gps_approved    boolean NOT NULL DEFAULT false,
    -- exact_geom is never returned by any endpoint. Only code that must route an alert may read it.
    exact_geom      geography(Point, 4326),
    -- masked_geom is snapped to a grid of MASK_DEGREES. This is the only position used for alerts and public views.
    masked_geom     geography(Point, 4326),
    photo_path      text,                    -- NULL unless SAVE_UPLOADS=true; the saved copy has no EXIF
    -- FR-08: alerted = this scan created alert rows (only such a scan can make a later scan a duplicate).
    -- duplicate_of = the earlier scan that already alerted the contacts about the same sighting; this scan is stored
    -- but created no alert rows. The comparison uses masked_geom only (app/duplicates.py).
    alerted         boolean NOT NULL DEFAULT false,
    duplicate_of    bigint REFERENCES scans (id),
    user_id         integer REFERENCES users (id),    -- the account that made the scan; NULL for an anonymous scan
    CHECK (gps_approved OR (exact_geom IS NULL AND masked_geom IS NULL)),
    CONSTRAINT scans_duplicate_sent_no_alerts CHECK (duplicate_of IS NULL OR NOT alerted)
);
CREATE INDEX scans_exact_geom_gix  ON scans USING GIST (exact_geom);
CREATE INDEX scans_masked_geom_gix ON scans USING GIST (masked_geom);
CREATE INDEX scans_species_created_ix ON scans (species_id, created_at);
CREATE INDEX scans_alerted_ix ON scans (species_id, created_at) WHERE alerted;
CREATE INDEX scans_user_ix ON scans (user_id, created_at) WHERE user_id IS NOT NULL;

-- Delivery is a stub for now: a row is inserted with delivered = false and nothing is sent.
CREATE TABLE alerts (
    id              bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    scan_id         bigint NOT NULL REFERENCES scans (id) ON DELETE CASCADE,
    user_id         integer NOT NULL REFERENCES users (id),     -- an approved contact
    created_at      timestamptz NOT NULL DEFAULT now(),
    delivered       boolean NOT NULL DEFAULT false,
    acknowledged_at timestamptz,             -- set by the contact in the contact view
    UNIQUE (scan_id, user_id)
);
CREATE INDEX alerts_user_ix ON alerts (user_id, created_at);

-- What a public page may read: no exact position, no photo path. Column privileges in db/roles.sql keep the public
-- role away from scans.exact_geom; this view is the public way to read scans.
CREATE VIEW public_scans WITH (security_barrier = true) AS
    SELECT id, created_at, species_id, status, masked_geom
    FROM scans;

-- What the reviewer page may read (through the account login): confirmed scans only, with the masked position. No email,
-- password hash, token, exact position, photo path or user id. status is always 'confirmed' here.
-- alert_state: alerted = this scan created alert rows, duplicate = the same sighting was alerted before, none = neither.
CREATE VIEW reviewer_scans WITH (security_barrier = true) AS
    SELECT s.id, s.created_at, sp.scientific_name AS species, sp.common_name, s.status,
           s.top_confidence AS confidence, s.masked_geom,
           CASE WHEN s.alerted THEN 'alerted' WHEN s.duplicate_of IS NOT NULL THEN 'duplicate' ELSE 'none' END AS alert_state
    FROM scans s LEFT JOIN species sp ON sp.id = s.species_id
    WHERE s.status = 'confirmed';

-- Who did what. Only ever added to: no app login can update or delete a row.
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

-- Changes the role of one account. It runs with the rights of the owner and trusts the admin id the app passes, like the
-- two location functions, but it checks that this id is an approved admin. Moving an account to contact makes it pending
-- again, so the normal approval (and its earlier alerts) still applies; no role change approves anybody.
CREATE FUNCTION admin_set_role(p_actor integer, p_user integer, p_role text, p_org_type text)
RETURNS TABLE (old_role text, new_role text, new_status text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    t users%ROWTYPE;
    org text;
    st text;
BEGIN
    IF NOT EXISTS (SELECT 1 FROM users WHERE id = p_actor AND role = 'admin' AND status = 'approved') THEN
        RAISE EXCEPTION 'not an active admin';
    END IF;
    IF p_role NOT IN ('hiker', 'contact', 'reviewer') THEN
        RAISE EXCEPTION 'the new role must be hiker, contact or reviewer';
    END IF;
    IF p_actor = p_user THEN
        RAISE EXCEPTION 'an admin cannot change their own role';
    END IF;
    SELECT * INTO t FROM users WHERE id = p_user FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no such account';
    END IF;
    IF t.role = 'admin' THEN
        RAISE EXCEPTION 'an admin account cannot be changed here';
    END IF;
    org := CASE p_role WHEN 'hiker' THEN NULL ELSE COALESCE(p_org_type, t.organisation_type) END;
    IF p_role = 'contact' AND org IS NULL THEN
        RAISE EXCEPTION 'a contact needs an organisation type';
    END IF;
    IF t.role = p_role AND org IS NOT DISTINCT FROM t.organisation_type THEN
        RAISE EXCEPTION 'the account already has that role';
    END IF;
    st := CASE WHEN p_role = 'contact' AND t.role <> 'contact' THEN 'pending' ELSE t.status END;
    UPDATE users SET role = p_role, organisation_type = org, status = st,
           approved_by = CASE WHEN st <> t.status THEN NULL ELSE approved_by END,
           approved_at = CASE WHEN st <> t.status THEN NULL ELSE approved_at END
    WHERE id = p_user;
    INSERT INTO audit_log (actor_user_id, action, target, detail)
    VALUES (p_actor, 'change_role', 'user ' || p_user,
            t.role || ' -> ' || p_role || CASE WHEN st <> t.status THEN ', status ' || t.status || ' -> ' || st ELSE '' END);
    RETURN QUERY SELECT t.role, p_role, st;
END $$;

-- Makes an approved account an admin, or turns another admin back into a visitor (hiker). It runs with the rights of the
-- owner and trusts the admin id the app passes, like admin_set_role, but it checks that this id is an approved admin.
-- Promote: the target must be an approved account that is not an admin. Demote: the target must be another admin, never
-- the caller, and at least one other approved admin must stay. The audit row is written in the same call.
CREATE FUNCTION admin_set_admin(p_actor integer, p_user integer, p_make_admin boolean)
RETURNS TABLE (old_role text, new_role text)
LANGUAGE plpgsql SECURITY DEFINER SET search_path = public, pg_temp AS $$
DECLARE
    t users%ROWTYPE;
    others integer;
BEGIN
    IF p_make_admin IS NULL THEN
        RAISE EXCEPTION 'say whether to make or remove an admin';
    END IF;
    IF NOT EXISTS (SELECT 1 FROM users WHERE id = p_actor AND role = 'admin' AND status = 'approved') THEN
        RAISE EXCEPTION 'not an active admin';
    END IF;
    IF p_actor = p_user THEN
        RAISE EXCEPTION 'an admin cannot change their own role';
    END IF;
    SELECT * INTO t FROM users WHERE id = p_user FOR UPDATE;
    IF NOT FOUND THEN
        RAISE EXCEPTION 'no such account';
    END IF;
    IF p_make_admin THEN
        IF t.role = 'admin' THEN
            RAISE EXCEPTION 'the account is already an admin';
        END IF;
        IF t.status <> 'approved' THEN
            RAISE EXCEPTION 'only an approved account can become an admin';
        END IF;
        UPDATE users SET role = 'admin', organisation_type = NULL WHERE id = p_user;
        INSERT INTO audit_log (actor_user_id, action, target, detail)
        VALUES (p_actor, 'grant_admin', 'user ' || p_user, t.role || ' -> admin');
        RETURN QUERY SELECT t.role, 'admin'::text;
    ELSE
        IF t.role <> 'admin' THEN
            RAISE EXCEPTION 'the account is not an admin';
        END IF;
        -- lock the approved admins, so two admins cannot remove each other at the same moment
        PERFORM 1 FROM users WHERE role = 'admin' AND status = 'approved' FOR UPDATE;
        SELECT count(*) INTO others FROM users WHERE role = 'admin' AND status = 'approved' AND id <> p_user;
        IF others < 1 THEN
            RAISE EXCEPTION 'at least one other approved admin must remain';
        END IF;
        UPDATE users SET role = 'hiker', organisation_type = NULL WHERE id = p_user;
        INSERT INTO audit_log (actor_user_id, action, target, detail)
        VALUES (p_actor, 'revoke_admin', 'user ' || p_user, 'admin -> hiker');
        RETURN QUERY SELECT 'admin'::text, 'hiker'::text;
    END IF;
END $$;

REVOKE ALL ON FUNCTION view_my_alert_locations(integer) FROM PUBLIC;
REVOKE ALL ON FUNCTION admin_view_locations(integer, bigint[]) FROM PUBLIC;
REVOKE ALL ON FUNCTION admin_set_role(integer, integer, text, text) FROM PUBLIC;
REVOKE ALL ON FUNCTION admin_set_admin(integer, integer, boolean) FROM PUBLIC;
