-- Read-only check of the privileges set by db/roles.sql (four roles). Run as the database owner:
--   psql -U postgres -d wildlife -f db/check_roles.sql
-- Every line labelled "expect" must show the value given. The two SET ROLE queries at the end must fail with
-- "permission denied for table scans" (psql prints the error and goes on).

\echo 'PUBLIC APP ROLE (wildlife_app)'
SELECT 'read exact_geom'              AS what, has_column_privilege('wildlife_app', 'scans', 'exact_geom', 'SELECT') AS allowed, 'expect f' AS expected
UNION ALL SELECT 'insert exact_geom',        has_column_privilege('wildlife_app', 'scans', 'exact_geom', 'INSERT'), 'expect t'
UNION ALL SELECT 'read masked_geom',         has_column_privilege('wildlife_app', 'scans', 'masked_geom', 'SELECT'), 'expect t'
UNION ALL SELECT 'table-level SELECT scans', has_table_privilege('wildlife_app', 'scans', 'SELECT'), 'expect f'
UNION ALL SELECT 'read user email',          has_column_privilege('wildlife_app', 'users', 'email', 'SELECT'), 'expect f'
UNION ALL SELECT 'read password_hash',       has_column_privilege('wildlife_app', 'users', 'password_hash', 'SELECT'), 'expect f'
UNION ALL SELECT 'write any user column',    has_table_privilege('wildlife_app', 'users', 'INSERT, UPDATE, DELETE')
                 OR has_any_column_privilege('wildlife_app', 'users', 'INSERT, UPDATE'), 'expect f'
UNION ALL SELECT 'read audit_log',           has_table_privilege('wildlife_app', 'audit_log', 'SELECT')
                 OR has_any_column_privilege('wildlife_app', 'audit_log', 'SELECT, INSERT'), 'expect f'
UNION ALL SELECT 'add a correction',         has_column_privilege('wildlife_app', 'scan_corrections', 'suggested_species_id', 'INSERT'), 'expect t'
UNION ALL SELECT 'run a location function',  has_function_privilege('wildlife_app', 'view_my_alert_locations(integer)', 'EXECUTE')
                 OR has_function_privilege('wildlife_app', 'admin_view_locations(integer, bigint[])', 'EXECUTE'), 'expect f'
UNION ALL SELECT 'read alerts',              has_table_privilege('wildlife_app', 'alerts', 'SELECT'), 'expect f'
UNION ALL SELECT 'duplicate check columns', has_column_privilege('wildlife_app', 'scans', 'species_id', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'scans', 'created_at', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'scans', 'alerted', 'SELECT'), 'expect t'
UNION ALL SELECT 'update alerted',           has_column_privilege('wildlife_app', 'scans', 'alerted', 'UPDATE'), 'expect t'
UNION ALL SELECT 'insert duplicate_of',      has_column_privilege('wildlife_app', 'scans', 'duplicate_of', 'INSERT'), 'expect t'
UNION ALL SELECT 'rewrite a position',       has_column_privilege('wildlife_app', 'scans', 'exact_geom', 'UPDATE')
                 OR has_column_privilege('wildlife_app', 'scans', 'masked_geom', 'UPDATE'), 'expect f'
UNION ALL SELECT 'update status or species', has_column_privilege('wildlife_app', 'scans', 'status', 'UPDATE')
                 OR has_column_privilege('wildlife_app', 'scans', 'species_id', 'UPDATE'), 'expect f'
UNION ALL SELECT 'read duplicate_of',        has_column_privilege('wildlife_app', 'scans', 'duplicate_of', 'SELECT'), 'expect f'
UNION ALL SELECT 'read species text',        has_column_privilege('wildlife_app', 'species', 'description', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'species', 'habitat', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'species', 'diet', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'species', 'look_alike', 'SELECT')
                 AND has_column_privilege('wildlife_app', 'species', 'look_alike_note', 'SELECT'), 'expect t'
UNION ALL SELECT 'change species',           has_table_privilege('wildlife_app', 'species', 'UPDATE')
                 OR has_table_privilege('wildlife_app', 'species', 'INSERT'), 'expect f'
UNION ALL SELECT 'read the reviewer view or run the role functions', has_table_privilege('wildlife_app', 'reviewer_scans', 'SELECT')
                 OR has_function_privilege('wildlife_app', 'admin_set_role(integer, integer, text, text)', 'EXECUTE')
                 OR has_function_privilege('wildlife_app', 'admin_set_admin(integer, integer, boolean)', 'EXECUTE'), 'expect f';

\echo 'ACCOUNT ROLE (wildlife_contact)'
SELECT 'read exact_geom'              AS what, has_column_privilege('wildlife_contact', 'scans', 'exact_geom', 'SELECT') AS allowed, 'expect f' AS expected
UNION ALL SELECT 'get exact points by function',  has_function_privilege('wildlife_contact', 'view_my_alert_locations(integer)', 'EXECUTE'), 'expect t'
UNION ALL SELECT 'run the admin function',        has_function_privilege('wildlife_contact', 'admin_view_locations(integer, bigint[])', 'EXECUTE'), 'expect f'
UNION ALL SELECT 'insert into scans',        has_table_privilege('wildlife_contact', 'scans', 'INSERT'), 'expect f'
UNION ALL SELECT 'read photo_path',          has_column_privilege('wildlife_contact', 'scans', 'photo_path', 'SELECT'), 'expect f'
UNION ALL SELECT 'read password_hash (sign in)', has_column_privilege('wildlife_contact', 'users', 'password_hash', 'SELECT'), 'expect t'
UNION ALL SELECT 'change role or status',    has_column_privilege('wildlife_contact', 'users', 'role', 'UPDATE')
                 OR has_column_privilege('wildlife_contact', 'users', 'status', 'UPDATE'), 'expect f'
UNION ALL SELECT 'update only login columns', has_column_privilege('wildlife_contact', 'users', 'failed_login_count', 'UPDATE')
                 AND has_column_privilege('wildlife_contact', 'users', 'locked_until', 'UPDATE')
                 AND has_column_privilege('wildlife_contact', 'users', 'password_hash', 'UPDATE'), 'expect t'
UNION ALL SELECT 'update acknowledged_at',   has_column_privilege('wildlife_contact', 'alerts', 'acknowledged_at', 'UPDATE'), 'expect t'
UNION ALL SELECT 'add to audit_log',         has_column_privilege('wildlife_contact', 'audit_log', 'action', 'INSERT'), 'expect t'
UNION ALL SELECT 'read, change or delete audit_log', has_table_privilege('wildlife_contact', 'audit_log', 'SELECT, UPDATE, DELETE, TRUNCATE')
                 OR has_any_column_privilege('wildlife_contact', 'audit_log', 'SELECT, UPDATE'), 'expect f'
UNION ALL SELECT 'read alerted or duplicate_of', has_column_privilege('wildlife_contact', 'scans', 'alerted', 'SELECT')
                 OR has_column_privilege('wildlife_contact', 'scans', 'duplicate_of', 'SELECT'), 'expect f'
UNION ALL SELECT 'read the reviewer view',   has_table_privilege('wildlife_contact', 'reviewer_scans', 'SELECT'), 'expect t'
UNION ALL SELECT 'reviewer view has no secret column', NOT EXISTS (SELECT 1 FROM information_schema.columns
                 WHERE table_schema = 'public' AND table_name = 'reviewer_scans'
                   AND column_name IN ('email', 'password_hash', 'token_hash', 'exact_geom', 'photo_path', 'user_id')), 'expect t'
UNION ALL SELECT 'reviewer view only shows confirmed scans', (SELECT pg_get_viewdef('reviewer_scans'::regclass) LIKE '%confirmed%'), 'expect t'
UNION ALL SELECT 'write the reviewer view',  has_table_privilege('wildlife_contact', 'reviewer_scans', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'run the role functions',   has_function_privilege('wildlife_contact', 'admin_set_role(integer, integer, text, text)', 'EXECUTE')
                 OR has_function_privilege('wildlife_contact', 'admin_set_admin(integer, integer, boolean)', 'EXECUTE'), 'expect f';

\echo 'ADMIN ROLE (wildlife_admin)'
SELECT 'read password_hash'           AS what, has_column_privilege('wildlife_admin', 'users', 'password_hash', 'SELECT') AS allowed, 'expect f' AS expected
UNION ALL SELECT 'replace a password',       has_column_privilege('wildlife_admin', 'users', 'password_hash', 'UPDATE'), 'expect t'
UNION ALL SELECT 'approve or deactivate',    has_column_privilege('wildlife_admin', 'users', 'status', 'UPDATE')
                 AND has_column_privilege('wildlife_admin', 'users', 'approved_by', 'UPDATE'), 'expect t'
UNION ALL SELECT 'change role, email or name', has_column_privilege('wildlife_admin', 'users', 'role', 'UPDATE')
                 OR has_column_privilege('wildlife_admin', 'users', 'email', 'UPDATE')
                 OR has_column_privilege('wildlife_admin', 'users', 'display_name', 'UPDATE'), 'expect f'
UNION ALL SELECT 'create or delete a user',  has_table_privilege('wildlife_admin', 'users', 'INSERT, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'read exact_geom',          has_column_privilege('wildlife_admin', 'scans', 'exact_geom', 'SELECT'), 'expect f'
UNION ALL SELECT 'read photo_path',          has_column_privilege('wildlife_admin', 'scans', 'photo_path', 'SELECT'), 'expect f'
UNION ALL SELECT 'get exact points by function', has_function_privilege('wildlife_admin', 'admin_view_locations(integer, bigint[])', 'EXECUTE'), 'expect t'
UNION ALL SELECT 'run the contact function', has_function_privilege('wildlife_admin', 'view_my_alert_locations(integer)', 'EXECUTE'), 'expect f'
UNION ALL SELECT 'write scans or species',   has_table_privilege('wildlife_admin', 'scans', 'INSERT, UPDATE, DELETE, TRUNCATE')
                 OR has_table_privilege('wildlife_admin', 'species', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'read and add to audit_log', has_table_privilege('wildlife_admin', 'audit_log', 'SELECT')
                 AND has_column_privilege('wildlife_admin', 'audit_log', 'action', 'INSERT'), 'expect t'
UNION ALL SELECT 'change or delete audit_log', has_table_privilege('wildlife_admin', 'audit_log', 'UPDATE, DELETE, TRUNCATE')
                 OR has_any_column_privilege('wildlife_admin', 'audit_log', 'UPDATE'), 'expect f'
UNION ALL SELECT 'delete anything',          (SELECT bool_or(has_table_privilege('wildlife_admin', c.oid, 'DELETE, TRUNCATE'))
                 FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
                 WHERE n.nspname = 'public' AND c.relkind IN ('r', 'v')), 'expect f'
UNION ALL SELECT 'change a role by function', has_function_privilege('wildlife_admin', 'admin_set_role(integer, integer, text, text)', 'EXECUTE'), 'expect t'
UNION ALL SELECT 'make or remove an admin by function', has_function_privilege('wildlife_admin', 'admin_set_admin(integer, integer, boolean)', 'EXECUTE'), 'expect t'
UNION ALL SELECT 'read the reviewer view',   has_table_privilege('wildlife_admin', 'reviewer_scans', 'SELECT'), 'expect f';

\echo 'DEMO ROLE (wildlife_demo)'
SELECT 'read exact_geom'              AS what, has_column_privilege('wildlife_demo', 'scans', 'exact_geom', 'SELECT') AS allowed, 'expect t' AS expected
UNION ALL SELECT 'read every column of scans',    (SELECT bool_and(has_column_privilege('wildlife_demo', 'scans', attname, 'SELECT'))
                 FROM pg_attribute WHERE attrelid = 'scans'::regclass AND attnum > 0 AND NOT attisdropped), 'expect t'
UNION ALL SELECT 'read every column of alerts',   (SELECT bool_and(has_column_privilege('wildlife_demo', 'alerts', attname, 'SELECT'))
                 FROM pg_attribute WHERE attrelid = 'alerts'::regclass AND attnum > 0 AND NOT attisdropped), 'expect t'
UNION ALL SELECT 'read every column of species',  (SELECT bool_and(has_column_privilege('wildlife_demo', 'species', attname, 'SELECT'))
                 FROM pg_attribute WHERE attrelid = 'species'::regclass AND attnum > 0 AND NOT attisdropped), 'expect t'
UNION ALL SELECT 'insert, update or delete scans',   has_table_privilege('wildlife_demo', 'scans', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'insert, update or delete alerts',  has_table_privilege('wildlife_demo', 'alerts', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'insert, update or delete species', has_table_privilege('wildlife_demo', 'species', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'write users, audit_log or corrections', has_table_privilege('wildlife_demo', 'users', 'INSERT, UPDATE, DELETE, TRUNCATE')
                 OR has_table_privilege('wildlife_demo', 'audit_log', 'INSERT, UPDATE, DELETE, TRUNCATE')
                 OR has_table_privilege('wildlife_demo', 'scan_corrections', 'INSERT, UPDATE, DELETE, TRUNCATE'), 'expect f'
UNION ALL SELECT 'read email or password_hash',      has_column_privilege('wildlife_demo', 'users', 'email', 'SELECT')
                 OR has_column_privilege('wildlife_demo', 'users', 'password_hash', 'SELECT'), 'expect f'
UNION ALL SELECT 'read the audit detail text',       has_column_privilege('wildlife_demo', 'audit_log', 'detail', 'SELECT'), 'expect f'
UNION ALL SELECT 'run a location or role function',  has_function_privilege('wildlife_demo', 'view_my_alert_locations(integer)', 'EXECUTE')
                 OR has_function_privilege('wildlife_demo', 'admin_view_locations(integer, bigint[])', 'EXECUTE')
                 OR has_function_privilege('wildlife_demo', 'admin_set_role(integer, integer, text, text)', 'EXECUTE')
                 OR has_function_privilege('wildlife_demo', 'admin_set_admin(integer, integer, boolean)', 'EXECUTE'), 'expect f'
UNION ALL SELECT 'read model_versions or public_scans', has_table_privilege('wildlife_demo', 'model_versions', 'SELECT')
                 OR has_table_privilege('wildlife_demo', 'public_scans', 'SELECT'), 'expect f'
UNION ALL SELECT 'create objects in the schema',     has_schema_privilege('wildlife_demo', 'public', 'CREATE'), 'expect f'
UNION ALL SELECT 'transactions read only by default', EXISTS (SELECT 1 FROM pg_db_role_setting s JOIN pg_roles r ON r.oid = s.setrole
                 WHERE r.rolname = 'wildlife_demo' AND 'default_transaction_read_only=on' = ANY (s.setconfig)), 'expect t';

\echo 'LEFTOVERS FROM EARLIER GRANTS (each of the three queries must return no rows)'
SELECT rolname, 'has a privileged attribute' AS problem FROM pg_roles
    WHERE rolname IN ('wildlife_app', 'wildlife_contact', 'wildlife_admin', 'wildlife_demo')
      AND (rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls);
SELECT m.rolname AS member, r.rolname AS member_of FROM pg_auth_members a
    JOIN pg_roles r ON r.oid = a.roleid JOIN pg_roles m ON m.oid = a.member
    WHERE m.rolname IN ('wildlife_app', 'wildlife_contact', 'wildlife_admin', 'wildlife_demo');
SELECT tablename, tableowner FROM pg_tables
    WHERE schemaname = 'public' AND tableowner IN ('wildlife_app', 'wildlife_contact', 'wildlife_admin', 'wildlife_demo');

\echo 'These must fail with permission denied (two as wildlife_app, one as wildlife_contact, one as wildlife_admin):'
SET ROLE wildlife_app;
SELECT exact_geom FROM scans LIMIT 1;
SELECT * FROM scans LIMIT 1;
RESET ROLE;
SET ROLE wildlife_contact;
SELECT exact_geom FROM scans LIMIT 1;
RESET ROLE;
SET ROLE wildlife_admin;
SELECT password_hash FROM users LIMIT 1;
RESET ROLE;

\echo 'The demo role reads scans, but the next two must fail with permission denied:'
SET ROLE wildlife_demo;
SELECT count(*) AS demo_can_read_scans FROM scans;
DELETE FROM scans WHERE false;
SELECT email FROM users LIMIT 1;
RESET ROLE;
