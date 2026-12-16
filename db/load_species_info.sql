-- Load db/species_info.csv into the species table. Safe to repeat: run it again after every edit of the CSV.
-- Run from the project folder, as the database owner (the CSV path is relative to it):
--   psql -U postgres -d wildlife -f db/load_species_info.sql
-- Empty cells become NULL. The CSV must not name a species that is missing from the species table, and a look_alike
-- must be the scientific name of another species in that table; otherwise nothing is changed.

BEGIN;

CREATE TEMP TABLE species_info_in (
    scientific_name text, description text, habitat text, diet text, look_alike text, look_alike_note text
) ON COMMIT DROP;

\copy species_info_in FROM 'db/species_info.csv' CSV HEADER

DO $$
BEGIN
    IF EXISTS (SELECT 1 FROM species_info_in i LEFT JOIN species s ON s.scientific_name = i.scientific_name
               WHERE s.id IS NULL) THEN
        RAISE EXCEPTION 'db/species_info.csv names a species that is not in the species table';
    END IF;
END $$;

UPDATE species s
SET description     = NULLIF(btrim(i.description), ''),
    habitat         = NULLIF(btrim(i.habitat), ''),
    diet            = NULLIF(btrim(i.diet), ''),
    look_alike      = NULLIF(btrim(i.look_alike), ''),
    look_alike_note = NULLIF(btrim(i.look_alike_note), '')
FROM species_info_in i
WHERE s.scientific_name = i.scientific_name;

COMMIT;
