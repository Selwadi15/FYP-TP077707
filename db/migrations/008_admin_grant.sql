-- Migration 008: a function that makes an approved account an admin, or removes the admin role from another admin.
-- Run once, as the database owner, on the existing wildlife database (after 007):
--   1. Back up first (PowerShell):
--        New-Item -ItemType Directory -Force D:\FYP_backups
--        & "C:\Program Files\PostgreSQL\19\bin\pg_dump.exe" -U postgres -d wildlife -Fc -f "D:\FYP_backups\wildlife_before_008.dump"
--   2. psql -U postgres -d wildlife -v ON_ERROR_STOP=1 -f db/migrations/008_admin_grant.sql
--   3. Run db/roles.sql again (safe to repeat) and check with db/check_roles.sql.
-- db/schema.sql already holds the end state, for a fresh database. db/migrations/008_admin_grant_down.sql reverses this file.
--
-- What changes
--   admin_set_admin()   new function, only for wildlife_admin. Nothing else changes: admin_set_role() is not touched and
--                       wildlife_admin still has no UPDATE right on users.role. The function writes the audit row
--                       (grant_admin or revoke_admin) in the same call.

BEGIN;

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

REVOKE ALL ON FUNCTION admin_set_admin(integer, integer, boolean) FROM PUBLIC;

COMMIT;
