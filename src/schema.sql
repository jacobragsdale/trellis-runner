CREATE TABLE IF NOT EXISTS releases(
    version text PRIMARY KEY, image text NOT NULL, catalog text NOT NULL
);
CREATE TABLE IF NOT EXISTS runs(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    owner text NOT NULL, idem text NOT NULL, request text NOT NULL,
    model text NOT NULL, release text NOT NULL REFERENCES releases(version),
    attempt text NOT NULL UNIQUE, base_path text,
    status text NOT NULL CHECK (status IN ('Queued','Running','Cancelling','Cancelled','Completed','Failed','Partial','Rejected')),
    created timestamptz NOT NULL DEFAULT now(), started timestamptz, finished timestamptz,
    observed_end timestamptz,lease_until timestamptz, lease_by text, job_uid text,
    body text NOT NULL DEFAULT '{}', summary text NOT NULL DEFAULT '{}',
    prefix text, files jsonb NOT NULL DEFAULT '{}',
    UNIQUE(owner,idem)
);
ALTER TABLE runs ADD COLUMN IF NOT EXISTS kind text NOT NULL DEFAULT 'run' CHECK (kind IN ('run','sweep'));
ALTER TABLE runs ADD COLUMN IF NOT EXISTS base_id bigint REFERENCES runs(id);
CREATE INDEX IF NOT EXISTS runs_listing ON runs(owner, id DESC);
CREATE INDEX IF NOT EXISTS runs_model ON runs(owner, model, id DESC);
CREATE INDEX IF NOT EXISTS active_runs ON runs(status,lease_until,id)
    WHERE status IN ('Queued','Running','Cancelling');
