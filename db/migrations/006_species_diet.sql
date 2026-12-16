-- Migration 006: a short diet text for each species (FR-04).
-- Run once, as the database owner, from the project folder (the loader reads db/species_info.csv by a relative path), after 005:
--   psql -U postgres -d wildlife -f db/migrations/006_species_diet.sql
-- Then run db/roles.sql again (safe to repeat) and db/check_roles.sql, and restart the app.
-- The app reads the new column, so run this before the new code starts.

BEGIN;

ALTER TABLE species ADD COLUMN diet text;

COMMIT;

-- Load the CSV, which now has a diet column.
\ir ../load_species_info.sql
