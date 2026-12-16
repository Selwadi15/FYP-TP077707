-- Migration 004: species information for the result card (FR-04) and the look-alike pairs used by the reasons for
-- an unconfirmed result (FR-09).
-- Run once, as the database owner, from the project folder (the loader reads db/species_info.csv by a relative path), after 003:
--   psql -U postgres -d wildlife -f db/migrations/004_species_info.sql
-- Then run db/roles.sql again (safe to repeat) and db/check_roles.sql, and restart the app.
--
-- New nullable columns on species (all public text, no location):
--   description      a short description
--   habitat          where it lives
--   look_alike       the scientific name of its closest look-alike among the 40 species (must exist in species)
--   look_alike_note  how to tell the two apart
-- Empty columns are fine: the result card shows only what exists.
--
-- The text lives in db/species_info.csv. After you edit that file, load it again (any time, safe to repeat) with:
--   psql -U postgres -d wildlife -f db/load_species_info.sql

BEGIN;

ALTER TABLE species ADD COLUMN description text;
ALTER TABLE species ADD COLUMN habitat text;
ALTER TABLE species ADD COLUMN look_alike text REFERENCES species (scientific_name);
ALTER TABLE species ADD COLUMN look_alike_note text;
ALTER TABLE species ADD CONSTRAINT species_look_alike_not_self CHECK (look_alike IS NULL OR look_alike <> scientific_name);

COMMIT;

-- Load the CSV (all text empty at first, so every new column stays NULL).
\ir ../load_species_info.sql
