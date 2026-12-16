-- Migration 003: duplicate sighting filter (FR-08).
-- Run once, as the database owner, on the wildlife database (after 002), then run db/roles.sql again (it is safe to
-- repeat) and check with db/check_roles.sql:
--   psql -U postgres -d wildlife -f db/migrations/003_duplicates.sql
--
-- What changes (scans only)
--   alerted       true for a scan that created alert rows. Only such a scan can make a later scan a duplicate.
--   duplicate_of  the earlier scan that already alerted the contacts about the same sighting. The duplicate scan
--                 is still stored; it just creates no alert rows.
-- The comparison uses masked_geom, so the public role never needs to read exact_geom.

BEGIN;

ALTER TABLE scans ADD COLUMN alerted boolean NOT NULL DEFAULT false;
ALTER TABLE scans ADD COLUMN duplicate_of bigint REFERENCES scans (id);
ALTER TABLE scans ADD CONSTRAINT scans_duplicate_sent_no_alerts CHECK (duplicate_of IS NULL OR NOT alerted);

-- Scans that already have alert rows count as alert-generating.
UPDATE scans SET alerted = true WHERE id IN (SELECT scan_id FROM alerts);

-- The duplicate check reads recent alert-generating scans of one species.
CREATE INDEX scans_alerted_ix ON scans (species_id, created_at) WHERE alerted;

COMMIT;
