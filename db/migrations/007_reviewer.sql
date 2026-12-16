-- Migration 007: the reviewer role, a read-only view of confirmed scans for reviewers, and a function that changes a role.
-- Run once, as the database owner, on the existing wildlife database (after 006):
--   1. Back up first (PowerShell):
--        New-Item -ItemType Directory -Force D:\FYP_backups
--        & "C:\Program Files\PostgreSQL\19\bin\pg_dump.exe" -U postgres -d wildlife -Fc -f "D:\FYP_backups\wildlife_before_007.dump"
--   2. Check the name of the role constraint (it must be users_role_check, this file drops it by that name):
--        SELECT conname, pg_get_constraintdef(oid) FROM pg_constraint WHERE conrelid = 'users'::regclass AND contype = 'c';
--   3. psql -U postgres -d wildlife -v ON_ERROR_STOP=1 -f db/migrations/007_reviewer.sql
--   4. Run db/roles.sql again (safe to repeat) and check with db/check_roles.sql.
-- db/schema.sql already holds the end state, for a fresh database. db/migrations/007_reviewer_down.sql reverses this file.
--
-- What changes
--   users.role              new value 'reviewer': a signed in person (NGO, scientist, ranger) who may read the reviewer page.
--   organisation_type       a contact must have one, a reviewer may keep one, a hiker or admin has none.
--   reviewer_scans          new view. Confirmed scans only, with the masked position. No email, password hash, token,
--                           exact position, photo path or user id. Only wildlife_contact may read it (see db/roles.sql).
--   admin_set_role()        new function, only for wildlife_admin. It moves an account between hiker, contact and
--                           reviewer, never to or from admin and never your own, and writes the audit row. wildlife_admin
--                           still has no UPDATE right on users.role.

BEGIN;

ALTER TABLE users DROP CONSTRAINT users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('hiker', 'contact', 'reviewer', 'admin'));
ALTER TABLE users DROP CONSTRAINT users_org_type_only_contacts;
ALTER TABLE users ADD CONSTRAINT users_org_type_by_role CHECK (
    (role = 'contact' AND organisation_type IS NOT NULL)
    OR role = 'reviewer'
    OR (role IN ('hiker', 'admin') AND organisation_type IS NULL));

-- The reviewer page reads this view through the account login. status is always 'confirmed' here.
-- alert_state: alerted = this scan created alert rows, duplicate = the same sighting was alerted before, none = neither.
CREATE VIEW reviewer_scans WITH (security_barrier = true) AS
    SELECT s.id, s.created_at, sp.scientific_name AS species, sp.common_name, s.status,
           s.top_confidence AS confidence, s.masked_geom,
           CASE WHEN s.alerted THEN 'alerted' WHEN s.duplicate_of IS NOT NULL THEN 'duplicate' ELSE 'none' END AS alert_state
    FROM scans s LEFT JOIN species sp ON sp.id = s.species_id
    WHERE s.status = 'confirmed';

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

REVOKE ALL ON FUNCTION admin_set_role(integer, integer, text, text) FROM PUBLIC;

COMMIT;
