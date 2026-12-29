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
-- Widen the original two-operation constraint once, including on existing databases.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='runs'::regclass AND conname='runs_operation') THEN
        ALTER TABLE runs DROP CONSTRAINT IF EXISTS runs_kind_check;
        ALTER TABLE runs ADD CONSTRAINT runs_operation CHECK(kind IN ('run','sweep','comparison','paper'));
    END IF;
END $$;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS context jsonb NOT NULL DEFAULT '{}';
ALTER TABLE runs ADD COLUMN IF NOT EXISTS compare_path text;
ALTER TABLE runs ADD COLUMN IF NOT EXISTS ledger_revision bigint NOT NULL DEFAULT 0;
CREATE TABLE IF NOT EXISTS paper_orders(
    id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    run_id bigint NOT NULL REFERENCES runs(id),
    batch_id bigint NOT NULL REFERENCES runs(id),
    ticket jsonb NOT NULL,
    submitted_at timestamptz NOT NULL DEFAULT now(),
    cancelled_at timestamptz
);
CREATE UNIQUE INDEX IF NOT EXISTS one_active_ticket
    ON paper_orders(run_id,(ticket->>'portfolio_id'),(ticket->>'proposal_id')) WHERE cancelled_at IS NULL;
CREATE INDEX IF NOT EXISTS orders_by_run ON paper_orders(run_id,id DESC);
