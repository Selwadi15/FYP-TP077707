-- Migration 002: registered conservation contacts and access to exact locations (FR-05, NFR-03, NFR-05).
-- Run once, as the database owner, on the existing wildlife database:
--   psql -U postgres -d wildlife -f db/migrations/002_contacts.sql
-- Then run db/roles.sql. db/schema.sql already holds the end state, for a fresh database.
--
-- What changes
--   stakeholders: "type" is renamed "role"; new columns organisation, status (pending, verified, revoked),
--                 registered_at, verified_at, token_hash (SHA-256 of the access token, never the token itself).
--                 The boolean "verified" is replaced by status, so there is one source of truth.
--                 Email is also unique ignoring case. "region" stays as it is.
--   alerts:       new column acknowledged_at.
--   public_scans: recreated as a security barrier view. It still shows only the masked position.

BEGIN;

ALTER TABLE stakeholders RENAME COLUMN type TO role;
ALTER TABLE stakeholders ADD COLUMN organisation text NOT NULL DEFAULT '';
ALTER TABLE stakeholders ADD COLUMN status text NOT NULL DEFAULT 'pending'
    CHECK (status IN ('pending', 'verified', 'revoked'));
ALTER TABLE stakeholders ADD COLUMN registered_at timestamptz NOT NULL DEFAULT now();
ALTER TABLE stakeholders ADD COLUMN verified_at timestamptz;
ALTER TABLE stakeholders ADD COLUMN token_hash text UNIQUE;

-- Rows that were verified before this migration keep that status. They have no token yet.
UPDATE stakeholders SET status = 'verified', verified_at = now() WHERE verified;
ALTER TABLE stakeholders DROP COLUMN verified;

CREATE UNIQUE INDEX stakeholders_email_lower_ix ON stakeholders (lower(email));

ALTER TABLE alerts ADD COLUMN acknowledged_at timestamptz;

CREATE OR REPLACE VIEW public_scans WITH (security_barrier = true) AS
    SELECT id, created_at, species_id, status, masked_geom
    FROM scans;

COMMIT;
