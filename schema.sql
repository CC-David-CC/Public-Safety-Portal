-- Public Safety Portal intake migration. Apply after police-dispatch/schema.sql,
-- police-dispatch/agency.sql, and police-records/schema.sql.
CREATE SCHEMA IF NOT EXISTS portal;
SET search_path TO police, portal, pg_catalog;

CREATE TABLE police.intake (
 exercise uuid NOT NULL REFERENCES police.agency(exercise),
 id uuid NOT NULL DEFAULT gen_random_uuid(),
 call integer,
 recipient text,
 display_label text NOT NULL DEFAULT 'Anonymous' CHECK(length(display_label)<=120),
 submitted_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 title text NOT NULL CHECK(length(title) BETWEEN 1 AND 160),
 location text NOT NULL CHECK(length(location)<=240),
 statement text NOT NULL CHECK(length(statement) BETWEEN 1 AND 4000),
 source text NOT NULL CHECK(source ~ '^[a-z][a-z0-9_-]{0,39}$'),
 state text NOT NULL DEFAULT 'received' CHECK(state IN ('received','accepted','duplicate','dismissed')),
 mutation uuid NOT NULL,
 payload_sha256 bytea NOT NULL CHECK(octet_length(payload_sha256)=32),
 PRIMARY KEY(exercise,id), UNIQUE(id), UNIQUE(exercise,mutation),
 FOREIGN KEY(exercise,call) REFERENCES police.call(exercise,id),
 CHECK ((state IN ('accepted','duplicate')) = (call IS NOT NULL))
);
CREATE INDEX intake_review_queue ON police.intake(exercise,submitted_at) WHERE state='received';
CREATE INDEX intake_recipient ON police.intake(exercise,recipient,submitted_at) WHERE recipient IS NOT NULL;

CREATE TABLE police.intake_review (
 exercise uuid NOT NULL, intake uuid NOT NULL, reviewed_by text NOT NULL,
 reviewed_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 resolution text NOT NULL CHECK(length(resolution)<=500),
 disposition text NOT NULL CHECK(disposition IN ('accepted','duplicate','dismissed')),
 call integer, mutation uuid NOT NULL,
 PRIMARY KEY(exercise,intake), UNIQUE(exercise,mutation),
 FOREIGN KEY(exercise,intake) REFERENCES police.intake(exercise,id),
 FOREIGN KEY(exercise,reviewed_by) REFERENCES police.seat(exercise,actor),
 FOREIGN KEY(exercise,call) REFERENCES police.call(exercise,id),
 CHECK ((disposition IN ('accepted','duplicate')) = (call IS NOT NULL))
);

CREATE TABLE portal.destination (
 exercise uuid NOT NULL REFERENCES police.agency(exercise), slug text NOT NULL,
 label text NOT NULL CHECK(length(label) BETWEEN 1 AND 120), enabled boolean NOT NULL DEFAULT false,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(exercise,slug), CHECK(slug ~ '^[a-z][a-z0-9_-]{0,39}$')
);
CREATE TABLE portal.receipt (
 exercise uuid NOT NULL, intake uuid NOT NULL, token_sha256 bytea NOT NULL CHECK(octet_length(token_sha256)=32),
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(exercise,intake),
 FOREIGN KEY(exercise,intake) REFERENCES police.intake(exercise,id)
);
CREATE TABLE portal.followup (
 exercise uuid NOT NULL, intake uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
 mutation uuid NOT NULL, payload_sha256 bytea NOT NULL CHECK(octet_length(payload_sha256)=32),
 body text NOT NULL CHECK(length(body) BETWEEN 1 AND 2000), sent_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(exercise,intake,id), UNIQUE(exercise,intake,mutation),
 FOREIGN KEY(exercise,intake) REFERENCES police.intake(exercise,id)
);
CREATE TABLE portal.attachment (
 exercise uuid NOT NULL, intake uuid NOT NULL, id uuid NOT NULL DEFAULT gen_random_uuid(),
 filename text NOT NULL CHECK(length(filename) BETWEEN 1 AND 128 AND filename !~ '[/\\]'),
 mime text NOT NULL CHECK(mime IN ('image/jpeg','image/png','application/pdf')),
 sha256 bytea NOT NULL CHECK(octet_length(sha256)=32), content bytea NOT NULL CHECK(octet_length(content)<=2097152),
 source_path text, source_sha256 bytea, uploaded_by text, uploaded_at timestamptz NOT NULL DEFAULT clock_timestamp(),
 PRIMARY KEY(exercise,intake,id), UNIQUE(exercise,intake,sha256),
 FOREIGN KEY(exercise,intake) REFERENCES police.intake(exercise,id),
 CHECK ((source_path IS NULL)=(source_sha256 IS NULL)),
 CHECK (source_sha256 IS NULL OR octet_length(source_sha256)=32)
);
CREATE TABLE portal.producer (
 exercise uuid NOT NULL, source text NOT NULL, label text NOT NULL,
 secret_sha256 bytea NOT NULL CHECK(octet_length(secret_sha256)=32), enabled boolean NOT NULL DEFAULT true,
 created_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(exercise,source), UNIQUE(secret_sha256),
 FOREIGN KEY(exercise,source) REFERENCES portal.destination(exercise,slug)
);
CREATE TABLE portal.producer_event (
 exercise uuid NOT NULL, source text NOT NULL, event_key text NOT NULL CHECK(length(event_key) BETWEEN 1 AND 160),
 intake uuid NOT NULL, payload_sha256 bytea NOT NULL CHECK(octet_length(payload_sha256)=32),
 received_at timestamptz NOT NULL DEFAULT clock_timestamp(), PRIMARY KEY(exercise,source,event_key),
 FOREIGN KEY(exercise,source) REFERENCES portal.producer(exercise,source),
 FOREIGN KEY(exercise,intake) REFERENCES police.intake(exercise,id)
);
