-- TallyTrail database schema (PostgreSQL 16)
-- Team Prime Logic, #AI4Elections Hackathon, Track 2
-- v1.5, 13 Dec 2026. Matches docs/api-contract.md v1.0. Synthetic data only.

CREATE EXTENSION IF NOT EXISTS pgcrypto;

-- ---------------------------------------------------------------
-- Enums
-- ---------------------------------------------------------------
CREATE TYPE org_type      AS ENUM ('PLATFORM', 'INEC', 'PARTY', 'OBSERVER');
CREATE TYPE org_status    AS ENUM ('PENDING', 'APPROVED', 'SUSPENDED');
CREATE TYPE user_role     AS ENUM ('PLATFORM_ADMIN', 'ORG_ADMIN', 'OFFICER');
-- source_role is what the public report shows; never the org name
CREATE TYPE source_role   AS ENUM ('INEC', 'PARTY', 'OBSERVER', 'IREV_MOCK');
CREATE TYPE invite_status AS ENUM ('PROPOSED', 'APPROVED', 'ACCEPTED', 'EXPIRED', 'REVOKED');
CREATE TYPE upload_status AS ENUM ('QUEUED', 'PROCESSING', 'EXTRACTED', 'FAILED');
CREATE TYPE flag_status   AS ENUM ('OPEN', 'UNDER_REVIEW', 'RESOLVED_BENIGN', 'ESCALATED');
CREATE TYPE flag_severity AS ENUM ('INFO', 'LOW', 'MEDIUM', 'HIGH');
CREATE TYPE job_status    AS ENUM ('PENDING', 'RUNNING', 'DONE', 'FAILED');
CREATE TYPE export_status AS ENUM ('PENDING', 'READY', 'FAILED');

-- ---------------------------------------------------------------
-- Organisations and people
-- ---------------------------------------------------------------
CREATE TABLE organizations (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name          text NOT NULL UNIQUE,
    type          org_type NOT NULL,
    status        org_status NOT NULL DEFAULT 'PENDING',
    party_label   char(1) CHECK (party_label IN ('A','B','C','D','E')),
    approved_by   uuid,                      -- platform admin user id
    approved_at   timestamptz,
    created_at    timestamptz NOT NULL DEFAULT now(),
    CHECK ((type = 'PARTY') = (party_label IS NOT NULL))
);
CREATE UNIQUE INDEX organizations_party_label_unique ON organizations (party_label) WHERE party_label IS NOT NULL;
CREATE UNIQUE INDEX organizations_name_lower_unique ON organizations (lower(name));

CREATE TABLE users (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id         uuid NOT NULL REFERENCES organizations(id),
    role           user_role NOT NULL,
    email          text UNIQUE CHECK (email = lower(email)),  -- stored lowercase; admins; officers may use phone
    phone          text UNIQUE,
    display_name   text NOT NULL,            -- visible to own org admin only
    pseudonym      text NOT NULL UNIQUE CHECK (pseudonym ~ '^(OFF|ADM)-[0-9a-f]{6}$'),  -- only id shown outside the org
    password_hash  text NOT NULL,            -- Argon2id; officers' PIN is hashed the same way
    is_active      boolean NOT NULL DEFAULT true,
    last_login_at  timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (email IS NOT NULL OR phone IS NOT NULL)
);

ALTER TABLE organizations
    ADD CONSTRAINT organizations_approved_by_fk FOREIGN KEY (approved_by) REFERENCES users(id);

CREATE TABLE refresh_tokens (
    id          uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id     uuid NOT NULL REFERENCES users(id),
    token_hash  text NOT NULL UNIQUE,
    expires_at  timestamptz NOT NULL,
    revoked_at  timestamptz,
    created_at  timestamptz NOT NULL DEFAULT now()
);

-- One registered signing key per phone; revoking stops further uploads
CREATE TABLE devices (
    id               uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    user_id          uuid NOT NULL REFERENCES users(id),
    public_key_jwk   jsonb NOT NULL,          -- ECDSA P-256 from WebCrypto
    key_fingerprint  text NOT NULL UNIQUE,    -- sha256 of the public key
    registered_at    timestamptz NOT NULL DEFAULT now(),
    revoked_at       timestamptz
);
-- one active device per user
CREATE UNIQUE INDEX devices_one_active ON devices (user_id) WHERE revoked_at IS NULL;

-- ---------------------------------------------------------------
-- Geography and elections (loaded from the hackathon CSVs)
-- ---------------------------------------------------------------
CREATE TABLE polling_units (
    pu_id               text PRIMARY KEY CHECK (pu_id ~ '^SIM-[0-9]{5}$'),
    zone                text NOT NULL,
    state               text NOT NULL,
    lga                 text NOT NULL,
    ward                text NOT NULL,
    settlement          text NOT NULL CHECK (settlement IN ('urban','rural')),
    registered_voters   integer NOT NULL CHECK (registered_voters >= 0),
    network_coverage    text NOT NULL CHECK (network_coverage IN ('none','2G','3G','4G')),
    distance_to_lga_hq_km numeric(6,1)
);
CREATE INDEX polling_units_ward_idx ON polling_units (state, lga, ward);

CREATE TABLE elections (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    name                text NOT NULL,
    polls_open_at       timestamptz NOT NULL,
    polls_close_at      timestamptz NOT NULL,
    roster_freeze_at    timestamptz NOT NULL,     -- default: polls_open_at - 48h
    auto_reveal_after   interval NOT NULL DEFAULT interval '24 hours',  -- after polls_close_at
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (roster_freeze_at < polls_open_at AND polls_open_at < polls_close_at)
);

-- ---------------------------------------------------------------
-- Invites (two-person rule) and assignments
-- ---------------------------------------------------------------
CREATE TABLE invites (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    election_id    uuid REFERENCES elections(id),          -- null for ORG_ADMIN invites
    org_id         uuid NOT NULL REFERENCES organizations(id),
    role           user_role NOT NULL DEFAULT 'OFFICER' CHECK (role IN ('ORG_ADMIN','OFFICER')),
    invitee_name   text NOT NULL,
    invitee_email  text CHECK (invitee_email = lower(invitee_email)),
    invitee_phone  text,
    pu_id          text REFERENCES polling_units(pu_id),   -- null for ORG_ADMIN invites
    code_hash      text UNIQUE,              -- sha256 of the one-time code; set on approval, never plain text
    status         invite_status NOT NULL DEFAULT 'PROPOSED',
    proposed_by    uuid NOT NULL REFERENCES users(id),
    approved_by    uuid REFERENCES users(id),
    approved_at    timestamptz,
    is_post_freeze boolean NOT NULL DEFAULT false,  -- emergency replacement
    reason         text,                     -- required for post-freeze invites
    expires_at     timestamptz NOT NULL,     -- default: created_at + 48h
    accepted_user  uuid REFERENCES users(id),
    accepted_at    timestamptz,
    created_at     timestamptz NOT NULL DEFAULT now(),
    CHECK (invitee_email IS NOT NULL OR invitee_phone IS NOT NULL),
    CHECK (role = 'ORG_ADMIN' OR (pu_id IS NOT NULL AND election_id IS NOT NULL)),
    CHECK (approved_by IS NULL OR approved_by <> proposed_by),
    CHECK (status IN ('PROPOSED','REVOKED','EXPIRED') OR code_hash IS NOT NULL),
    CHECK (NOT is_post_freeze OR (reason IS NOT NULL AND length(trim(reason)) >= 10))
);

CREATE TABLE assignments (
    id              uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    election_id     uuid NOT NULL REFERENCES elections(id),
    org_id          uuid NOT NULL REFERENCES organizations(id),
    user_id         uuid NOT NULL REFERENCES users(id),
    pu_id           text NOT NULL REFERENCES polling_units(pu_id),
    invite_id       uuid NOT NULL REFERENCES invites(id),
    is_post_freeze  boolean NOT NULL DEFAULT false,
    assigned_at     timestamptz NOT NULL DEFAULT now(),
    revoked_at      timestamptz
);
-- one active uploader per organisation per unit
CREATE UNIQUE INDEX assignments_one_active
    ON assignments (election_id, org_id, pu_id) WHERE revoked_at IS NULL;

-- ---------------------------------------------------------------
-- Uploads, typed totals and extraction
-- ---------------------------------------------------------------
CREATE TABLE uploads (
    id                  uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    election_id         uuid NOT NULL REFERENCES elections(id),
    assignment_id       uuid REFERENCES assignments(id),   -- null only for IREV_MOCK ingests
    pu_id               text NOT NULL REFERENCES polling_units(pu_id),  -- the assigned unit
    org_id              uuid NOT NULL REFERENCES organizations(id),
    source              source_role NOT NULL,
    uploader_id         uuid REFERENCES users(id),
    device_id           uuid REFERENCES devices(id),
    client_capture_id   uuid NOT NULL,             -- from the phone; idempotency key
    image_path          text NOT NULL,             -- storage key; bytes stored exactly as signed
    image_content_type  text NOT NULL CHECK (image_content_type IN ('image/jpeg','image/png')),
    image_sha256        char(64) NOT NULL,         -- hash of the bytes the device signed
    image_phash         char(16) NOT NULL,         -- perceptual hash for reuse detection
    capture_record      jsonb,                     -- the signed capture record as received
    device_signature    text,                      -- base64url ECDSA r||s over sha256(canonical capture)
    device_time         timestamptz,               -- untrusted, kept for comparison only
    server_received_at  timestamptz NOT NULL DEFAULT now(),  -- trusted time
    -- totals typed by the uploader before any OCR result is shown
    typed_pu_code       text,
    typed_accredited    integer CHECK (typed_accredited >= 0),
    typed_total_valid   integer CHECK (typed_total_valid >= 0),
    typed_rejected      integer CHECK (typed_rejected >= 0),
    typed_total_cast    integer CHECK (typed_total_cast >= 0),
    is_late             boolean NOT NULL DEFAULT false,  -- arrived after the unit closed
    status              upload_status NOT NULL DEFAULT 'QUEUED',
    ledger_seq          bigint,                    -- the UPLOAD ledger entry
    receipt             jsonb,                     -- receipt object as signed
    receipt_signature   text,                      -- server Ed25519, base64url
    created_at          timestamptz NOT NULL DEFAULT now(),
    CHECK (source = 'IREV_MOCK' OR (assignment_id IS NOT NULL AND uploader_id IS NOT NULL
                                    AND device_id IS NOT NULL AND device_signature IS NOT NULL))
);
-- same image twice for the same unit is refused; for another unit it is accepted and flagged IMAGE_REUSED
CREATE UNIQUE INDEX uploads_sha_unique ON uploads (election_id, pu_id, image_sha256);
CREATE UNIQUE INDEX uploads_capture_unique ON uploads (uploader_id, client_capture_id) WHERE uploader_id IS NOT NULL;
CREATE INDEX uploads_unit_idx  ON uploads (election_id, pu_id);
CREATE INDEX uploads_phash_idx ON uploads (image_phash);

-- Raw model output, one row per read (two reads per sheet)
CREATE TABLE extractions (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    upload_id      uuid NOT NULL REFERENCES uploads(id),
    read_no        smallint NOT NULL CHECK (read_no IN (1, 2)),
    model_name     text NOT NULL,
    prompt_version text NOT NULL,
    output         jsonb NOT NULL,          -- validated against a fixed JSON schema
    schema_valid   boolean NOT NULL,
    created_at     timestamptz NOT NULL DEFAULT now(),
    UNIQUE (upload_id, read_no)
);

-- One row per field per upload after reconciliation
-- field: pu_code, registered, accredited, votes_A..votes_E, rejected, total_valid, total_cast
CREATE TABLE upload_fields (
    upload_id     uuid NOT NULL REFERENCES uploads(id),
    field         text NOT NULL,
    read1_value   integer,
    read2_value   integer,
    words_value   integer,                 -- written-out number parsed to an integer
    typed_value   integer,                 -- only for the typed totals
    final_value   integer,                 -- null when unverified
    confidence    text NOT NULL CHECK (confidence IN ('HIGH','LOW')),
    verified      boolean NOT NULL,        -- human anchor agrees (typed value or sum check)
    PRIMARY KEY (upload_id, field)
);

-- ---------------------------------------------------------------
-- Closure and reveal
-- ---------------------------------------------------------------
CREATE TABLE unit_closures (
    election_id    uuid NOT NULL REFERENCES elections(id),
    pu_id          text NOT NULL REFERENCES polling_units(pu_id),
    closed_by      uuid REFERENCES users(id),     -- null when auto-revealed
    closed_at      timestamptz,
    revealed_at    timestamptz,
    auto_revealed  boolean NOT NULL DEFAULT false,
    PRIMARY KEY (election_id, pu_id)
);

CREATE TABLE closure_confirmations (
    election_id  uuid NOT NULL REFERENCES elections(id),
    pu_id        text NOT NULL REFERENCES polling_units(pu_id),
    user_id      uuid NOT NULL REFERENCES users(id),
    verdict      text NOT NULL CHECK (verdict IN ('CONFIRM','DISPUTE')),
    note         text,
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (election_id, pu_id, user_id)
);

-- Derived per-unit result of the last comparison (a cache, rebuilt by the COMPARE_UNIT job; not evidence)
CREATE TABLE unit_summaries (
    election_id     uuid NOT NULL REFERENCES elections(id),
    pu_id           text NOT NULL REFERENCES polling_units(pu_id),
    status          text NOT NULL CHECK (status IN ('CONSISTENT_OBSERVED','CONSISTENT_NOT_OBSERVED','DISCREPANCY','SINGLE_SOURCE')),
    witness_count   smallint NOT NULL CHECK (witness_count BETWEEN 0 AND 3),
    agreeing_roles  text[] NOT NULL,
    flag_count      integer NOT NULL CHECK (flag_count >= 0),
    computed_at     timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (election_id, pu_id)
);

-- ---------------------------------------------------------------
-- Flags
-- ---------------------------------------------------------------
CREATE TABLE flags (
    id             uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    election_id    uuid NOT NULL REFERENCES elections(id),
    pu_id          text NOT NULL REFERENCES polling_units(pu_id),
    upload_id      uuid REFERENCES uploads(id),      -- null for unit-level flags
    check_code     text NOT NULL,                   -- e.g. OVERVOTE, SUM_IDENTITY, COPY_MISMATCH
    rule_version   text NOT NULL,
    severity       flag_severity NOT NULL,
    status         flag_status NOT NULL DEFAULT 'OPEN',
    details        jsonb NOT NULL,                  -- figures involved, labelled by source role
    explanation    text NOT NULL,                   -- from a template, never free LLM text
    benign_causes  jsonb NOT NULL,                  -- list of strings
    created_at     timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX flags_unit_idx ON flags (election_id, pu_id);

CREATE TABLE flag_events (
    id           bigserial PRIMARY KEY,
    flag_id      uuid NOT NULL REFERENCES flags(id),
    actor_id     uuid NOT NULL REFERENCES users(id),
    from_status  flag_status NOT NULL,
    to_status    flag_status NOT NULL,
    reason       text NOT NULL CHECK (length(trim(reason)) >= 5),
    created_at   timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------
-- Background jobs (Postgres queue: SELECT ... FOR UPDATE SKIP LOCKED)
-- ---------------------------------------------------------------
CREATE TABLE jobs (
    id          bigserial PRIMARY KEY,
    kind        text NOT NULL,          -- EXTRACT, RUN_CHECKS, COMPARE_UNIT, REVEAL_UNIT, MERKLE_BATCH
    payload     jsonb NOT NULL,
    status      job_status NOT NULL DEFAULT 'PENDING',
    attempts    smallint NOT NULL DEFAULT 0,
    run_after   timestamptz NOT NULL DEFAULT now(),
    locked_at   timestamptz,
    last_error  text,
    created_at  timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX jobs_ready_idx ON jobs (status, run_after) WHERE status = 'PENDING';

-- ---------------------------------------------------------------
-- Evidence ledger (append-only hash chain)
-- entry_hash = sha256 hex of canonical JSON
--   {"actor","created_at","event_type","payload_sha256","prev_hash","seq"}   (see tasks/BE-03.md)
-- server_sig = Ed25519 over the ASCII bytes of entry_hash, base64url
-- seq may have gaps (rolled-back transactions); order is by seq, the chain is by prev_hash
-- ---------------------------------------------------------------
CREATE TABLE ledger_entries (
    seq             bigserial PRIMARY KEY,
    event_type      text NOT NULL,       -- one of docs/api-contract.md §14 (app.ledger.events.EventType)
    actor           text NOT NULL,       -- pseudonym or 'system'; never a name
    payload         jsonb NOT NULL,      -- canonical JSON (sorted keys, no whitespace)
    payload_sha256  char(64) NOT NULL,
    prev_hash       char(64) NOT NULL,   -- 64 zeros for the first entry
    entry_hash      char(64) NOT NULL UNIQUE,
    key_id          text NOT NULL,       -- which server key signed it
    server_sig      text NOT NULL,       -- server Ed25519 signature over entry_hash (hex string bytes)
    created_at      timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX ledger_entries_pu_idx ON ledger_entries ((payload->>'pu_id'));

CREATE TABLE merkle_roots (
    id            bigserial PRIMARY KEY,
    from_seq      bigint NOT NULL REFERENCES ledger_entries(seq),
    to_seq        bigint NOT NULL REFERENCES ledger_entries(seq),
    root          char(64) NOT NULL,
    key_id        text NOT NULL,
    server_sig    text NOT NULL,
    published_at  timestamptz NOT NULL DEFAULT now(),
    CHECK (from_seq <= to_seq)
);

-- Public anchors (one row per root committed to the public GitHub repo); kept apart so merkle_roots stays append-only
CREATE TABLE merkle_anchors (
    merkle_root_id  bigint PRIMARY KEY REFERENCES merkle_roots(id),
    anchor_url      text NOT NULL,
    anchored_at     timestamptz NOT NULL DEFAULT now()
);

-- ---------------------------------------------------------------
-- Evidence exports
-- ---------------------------------------------------------------
CREATE TABLE exports (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    org_id        uuid NOT NULL REFERENCES organizations(id),
    requested_by  uuid NOT NULL REFERENCES users(id),
    pu_ids        text[],                       -- null = all units the org uploaded for
    status        export_status NOT NULL DEFAULT 'PENDING',
    file_path     text,
    sha256        char(64),
    size_bytes    bigint,
    created_at    timestamptz NOT NULL DEFAULT now(),
    ready_at      timestamptz
);

-- ---------------------------------------------------------------
-- Rate limiting (fixed windows, shared by all API instances)
-- ---------------------------------------------------------------
CREATE TABLE rate_limit_counters (
    bucket        text NOT NULL,                -- e.g. 'login:id:amina@example.com', 'upload:user:<uuid>'
    window_start  timestamptz NOT NULL,
    count         integer NOT NULL DEFAULT 0,
    PRIMARY KEY (bucket, window_start)
);

-- The ledger can never be edited or deleted, even by the application
CREATE FUNCTION forbid_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION '% is append-only', TG_TABLE_NAME;
END $$;

CREATE TRIGGER ledger_no_update BEFORE UPDATE OR DELETE ON ledger_entries
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER merkle_no_update BEFORE UPDATE OR DELETE ON merkle_roots
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER merkle_anchors_no_update BEFORE UPDATE OR DELETE ON merkle_anchors
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER flag_events_no_update BEFORE UPDATE OR DELETE ON flag_events
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
CREATE TRIGGER flags_no_delete BEFORE DELETE ON flags
    FOR EACH ROW EXECUTE FUNCTION forbid_change();
