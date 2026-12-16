-- Four login roles that enforce NFR-03 in the database itself.
--   wildlife_app      the public app (DATABASE_URL). It can write a scan including its exact position, but it cannot
--                     read the exact position back, nor emails and password hashes of users.
--   wildlife_contact  the account routes (DATABASE_URL_CONTACT): sign up, sign in, a user's own alerts and scans. It has
--                     no SELECT on exact positions: it gets them from view_my_alert_locations(), which only returns
--                     the points of the alerts of an approved contact and writes an audit_log row each time. It also reads
--                     the view reviewer_scans for the reviewer page (confirmed scans, masked position only).
--   wildlife_admin    the admin pages (DATABASE_URL_SITE_ADMIN). It approves contacts and resets passwords, reads scans
--                     except the exact position and photo path, and gets exact positions of alerts only from
--                     admin_view_locations(), which logs each call. It changes a role only through admin_set_role() and admin_set_admin(). It
--                     cannot delete anything.
--   wildlife_demo     the presenter page /demo/live (DATABASE_URL_DEMO). It can only SELECT, so it shows exact
--                     locations but cannot change anything and cannot see emails or password hashes.
-- Superusers and the table owner bypass privileges, so the app must connect as these roles, not as postgres.
--
-- Safe to run again. Each role is created only if it is missing; otherwise its password and attributes are reset.
-- Everything the four roles may already hold (table, column, sequence, schema and database privileges, and default
-- privileges for future tables) is revoked first, then only the narrow privileges below are granted.
--
-- Run as the database owner, after db/migrations/007_reviewer.sql (passwords stay out of the file):
--   psql -U postgres -d wildlife -v app_password=... -v contact_password=... -v demo_password=... -v admin_password=... -f db/roles.sql
-- Then check with db/check_roles.sql.

-- 1. create the roles if missing, otherwise reset password and attributes
SELECT format('CREATE ROLE wildlife_app LOGIN PASSWORD %L', :'app_password')
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'wildlife_app') \gexec
SELECT format('CREATE ROLE wildlife_contact LOGIN PASSWORD %L', :'contact_password')
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'wildlife_contact') \gexec
SELECT format('CREATE ROLE wildlife_demo LOGIN PASSWORD %L', :'demo_password')
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'wildlife_demo') \gexec
SELECT format('CREATE ROLE wildlife_admin LOGIN PASSWORD %L', :'admin_password')
    WHERE NOT EXISTS (SELECT FROM pg_roles WHERE rolname = 'wildlife_admin') \gexec
SELECT format('ALTER ROLE wildlife_app WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
              :'app_password') \gexec
SELECT format('ALTER ROLE wildlife_contact WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
              :'contact_password') \gexec
SELECT format('ALTER ROLE wildlife_demo WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
              :'demo_password') \gexec
SELECT format('ALTER ROLE wildlife_admin WITH LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD %L',
              :'admin_password') \gexec
-- Whatever this login does, its transactions are read only unless something sets them otherwise.
ALTER ROLE wildlife_demo SET default_transaction_read_only = on;

-- 2. take away everything they may have been given before
-- Revoking on a table also revokes the column privileges on it. Views count as tables here.
REVOKE ALL ON ALL TABLES IN SCHEMA public FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
REVOKE ALL ON ALL SEQUENCES IN SCHEMA public FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
REVOKE ALL ON SCHEMA public FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
SELECT format('REVOKE ALL ON DATABASE %I FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo', current_database()) \gexec
-- Future tables made by this user must not be handed to the four roles automatically.
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON TABLES FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
ALTER DEFAULT PRIVILEGES IN SCHEMA public REVOKE ALL ON SEQUENCES FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
-- The two location functions are only for the logins named below (the migration already took them away from PUBLIC).
REVOKE ALL ON FUNCTION view_my_alert_locations(integer) FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
REVOKE ALL ON FUNCTION admin_view_locations(integer, bigint[]) FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
REVOKE ALL ON FUNCTION admin_set_role(integer, integer, text, text) FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;
REVOKE ALL ON FUNCTION admin_set_admin(integer, integer, boolean) FROM wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;

-- 3. grant only what each role needs
SELECT format('GRANT CONNECT ON DATABASE %I TO wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo', current_database()) \gexec
GRANT USAGE ON SCHEMA public TO wildlife_app, wildlife_contact, wildlife_admin, wildlife_demo;

-- public app
-- Species text is public. The columns are listed, so a column added later is not exposed by accident.
GRANT SELECT (id, scientific_name, common_name, iucn_status, description, habitat, diet, look_alike, look_alike_note)
    ON species TO wildlife_app;
GRANT INSERT ON model_versions TO wildlife_app;
-- Writing a scan may include exact_geom, but SELECT on it is NOT granted (column privileges).
GRANT INSERT (species_id, top_confidence, status, model_version, gps_approved, exact_geom, masked_geom, photo_path,
              duplicate_of, user_id)
    ON scans TO wildlife_app;
-- id, masked_geom: RETURNING id and the alert region test. species_id, created_at, alerted: the duplicate check (FR-08).
-- species_id, created_at and masked_geom are already public through public_scans. exact_geom is NOT in this list.
GRANT SELECT (id, masked_geom, species_id, created_at, alerted) ON scans TO wildlife_app;
GRANT UPDATE (alerted) ON scans TO wildlife_app;                         -- marks the scan that created alert rows
GRANT SELECT ON public_scans TO wildlife_app;                            -- the view shows only the masked position
-- The alert insert reads who is an approved contact (not their email or password hash).
GRANT SELECT (id, role, status, region) ON users TO wildlife_app;
GRANT INSERT (scan_id, user_id, delivered) ON alerts TO wildlife_app;
-- "This is wrong": a suggested species for a scan. The public role can add one and count them (3 per scan at most).
GRANT INSERT (scan_id, user_id, suggested_species_id) ON scan_corrections TO wildlife_app;
GRANT SELECT (id, scan_id) ON scan_corrections TO wildlife_app;

-- account routes: sign up, sign in, own alerts, own scans. No SELECT on exact_geom: exact points of alerts come from
-- view_my_alert_locations(), which writes the audit row.
GRANT SELECT (id, email, password_hash, role, display_name, organisation, organisation_type, status, approved_at,
              failed_login_count, locked_until, must_change_password)
    ON users TO wildlife_contact;
-- Sign up. The trigger on users sets the status (pending contact, approved hiker) and refuses to make an admin.
GRANT INSERT (email, password_hash, role, display_name, organisation, organisation_type) ON users TO wildlife_contact;
GRANT UPDATE (password_hash, must_change_password, failed_login_count, locked_until) ON users TO wildlife_contact;
GRANT INSERT (actor_user_id, action, target, detail) ON audit_log TO wildlife_contact;
GRANT SELECT (id, scan_id, user_id, created_at, acknowledged_at) ON alerts TO wildlife_contact;
GRANT UPDATE (acknowledged_at) ON alerts TO wildlife_contact;
GRANT SELECT (id, created_at, species_id, top_confidence, status, gps_approved, user_id) ON scans TO wildlife_contact;
GRANT SELECT ON species TO wildlife_contact;
GRANT EXECUTE ON FUNCTION view_my_alert_locations(integer) TO wildlife_contact;
-- The reviewer page: confirmed scans with the masked position only. The view has no email, password hash, token,
-- exact position, photo path or user id, and no other login gets it.
GRANT SELECT ON reviewer_scans TO wildlife_contact;

-- admin pages: approve and deactivate, reset passwords, read scans and alerts, read and add audit rows. Never the
-- password hash (it can only be replaced), never exact_geom or photo_path directly, never a delete.
GRANT SELECT (id, email, role, display_name, organisation, organisation_type, status, approved_by, approved_at,
              created_at, failed_login_count, locked_until, must_change_password, region)
    ON users TO wildlife_admin;
GRANT UPDATE (status, approved_by, approved_at, password_hash, must_change_password, failed_login_count, locked_until)
    ON users TO wildlife_admin;
GRANT SELECT (id, created_at, species_id, top_confidence, status, model_version, gps_approved, masked_geom, alerted,
              duplicate_of, user_id)
    ON scans TO wildlife_admin;
GRANT SELECT ON alerts, species, model_versions, scan_corrections TO wildlife_admin;
GRANT INSERT (scan_id, user_id, delivered) ON alerts TO wildlife_admin;            -- alerts for a newly approved contact
GRANT SELECT ON audit_log TO wildlife_admin;
GRANT INSERT (actor_user_id, action, target, detail) ON audit_log TO wildlife_admin;
GRANT EXECUTE ON FUNCTION admin_view_locations(integer, bigint[]) TO wildlife_admin;
-- Role changes (hiker, contact, reviewer) go through this function, which writes the audit row. There is no UPDATE on role.
GRANT EXECUTE ON FUNCTION admin_set_role(integer, integer, text, text) TO wildlife_admin;
-- Making an admin or removing the admin role goes through this function too (it writes the audit row). Still no UPDATE on role.
GRANT EXECUTE ON FUNCTION admin_set_admin(integer, integer, boolean) TO wildlife_admin;

-- presenter page (/demo/live): reads everything it shows, including exact locations, and changes nothing. From users it
-- gets only columns that carry no secret (no email, no password hash); from audit_log not the detail text. There is no
-- grant on model_versions or public_scans.
GRANT SELECT ON scans, alerts, species, scan_corrections TO wildlife_demo;
GRANT SELECT (id, role, display_name, organisation_type, status, created_at, approved_at) ON users TO wildlife_demo;
GRANT SELECT (id, time, actor_user_id, action, target) ON audit_log TO wildlife_demo;
