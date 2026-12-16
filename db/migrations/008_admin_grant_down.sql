-- Reverses migration 008. Run once, as the database owner, only if 008 was applied:
--   psql -U postgres -d wildlife -v ON_ERROR_STOP=1 -f db/migrations/008_admin_grant_down.sql
-- Then run the db/roles.sql and db/check_roles.sql of the version before 008 (the new roles.sql grants the function that
-- this file drops).
--
-- Only the function is dropped. Accounts that were made admin stay admins and the audit rows stay (the audit log is only
-- ever added to). Nobody is demoted here, because that could remove the only admin.

BEGIN;

DROP FUNCTION admin_set_admin(integer, integer, boolean);

COMMIT;
