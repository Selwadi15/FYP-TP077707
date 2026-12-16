-- Reverses migration 007. Run once, as the database owner, only if 007 was applied:
--   psql -U postgres -d wildlife -v ON_ERROR_STOP=1 -f db/migrations/007_reviewer_down.sql
-- Then run the db/roles.sql and db/check_roles.sql of the version before 007 (the new roles.sql grants the view and the
-- function that this file drops).
--
-- Every reviewer becomes a hiker (a visitor) with no organisation type, because the old role check has no reviewer. A
-- hiker has no alerts and no exact positions, so nobody gains access by this. One audit row is written for each of them.
-- The audit rows that 007 wrote stay, the audit log is only ever added to. Nothing else is deleted.

BEGIN;

INSERT INTO audit_log (actor_user_id, action, target, detail)
SELECT NULL, 'change_role', 'user ' || id, 'reviewer -> hiker (migration 007 reversed)' FROM users WHERE role = 'reviewer';
UPDATE users SET role = 'hiker', organisation_type = NULL WHERE role = 'reviewer';

ALTER TABLE users DROP CONSTRAINT users_org_type_by_role;
ALTER TABLE users DROP CONSTRAINT users_role_check;
ALTER TABLE users ADD CONSTRAINT users_role_check CHECK (role IN ('hiker', 'contact', 'admin'));
ALTER TABLE users ADD CONSTRAINT users_org_type_only_contacts CHECK ((role = 'contact') = (organisation_type IS NOT NULL));

DROP FUNCTION admin_set_role(integer, integer, text, text);
DROP VIEW reviewer_scans;

COMMIT;
