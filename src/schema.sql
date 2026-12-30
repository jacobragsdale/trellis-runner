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
-- Widen the operations once, including on existing databases.
DO $$ BEGIN
    IF NOT EXISTS (SELECT FROM pg_constraint WHERE conrelid='runs'::regclass AND conname='runs_operations') THEN
        ALTER TABLE runs DROP CONSTRAINT IF EXISTS runs_kind_check;
        ALTER TABLE runs DROP CONSTRAINT IF EXISTS runs_operation;
        ALTER TABLE runs ADD CONSTRAINT runs_operations
            CHECK(kind IN ('run','sweep','comparison','paper','release_check','release_trial'));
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

-- A release check is a run of kind release_check, whose owner started it, and the one person asked to review it.
CREATE TABLE IF NOT EXISTS release_checks(
    run_id bigint PRIMARY KEY REFERENCES runs(id),
    reviewer text NOT NULL,
    live text NOT NULL REFERENCES releases(version),
    candidate text NOT NULL REFERENCES releases(version)
);
CREATE INDEX IF NOT EXISTS checks_by_reviewer ON release_checks(reviewer,run_id DESC);
CREATE TABLE IF NOT EXISTS release_reviews(
    check_id bigint NOT NULL REFERENCES release_checks(run_id),
    run_id bigint NOT NULL REFERENCES runs(id),
    portfolio_id text NOT NULL,
    decision text NOT NULL CHECK (decision IN ('expected','problem')),
    note text NOT NULL, by text NOT NULL, at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(check_id,run_id,portfolio_id)
);
CREATE TABLE IF NOT EXISTS release_answers(
    check_id bigint NOT NULL REFERENCES release_checks(run_id),
    rule_id text NOT NULL,
    decision text NOT NULL CHECK (decision IN ('pass','fail')),
    note text NOT NULL, by text NOT NULL, at timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY(check_id,rule_id)
);
-- The record is the exact text that was signed, with its digest.
CREATE TABLE IF NOT EXISTS release_signoffs(
    check_id bigint PRIMARY KEY REFERENCES release_checks(run_id),
    signed_by text NOT NULL, signed_at timestamptz NOT NULL,
    record text NOT NULL, sha256 text NOT NULL
);
CREATE OR REPLACE FUNCTION keep_signed_release() RETURNS trigger LANGUAGE plpgsql AS $$ BEGIN
    IF TG_TABLE_NAME = 'release_signoffs' THEN
        RAISE EXCEPTION 'a signed release record cannot change';
    END IF;
    IF TG_OP <> 'INSERT' AND EXISTS (SELECT FROM release_signoffs WHERE check_id=(to_jsonb(OLD)->>TG_ARGV[0])::bigint)
        OR TG_OP <> 'DELETE' AND EXISTS (SELECT FROM release_signoffs WHERE check_id=(to_jsonb(NEW)->>TG_ARGV[0])::bigint) THEN
        RAISE EXCEPTION 'a signed release check cannot change';
    END IF;
    RETURN CASE WHEN TG_OP = 'DELETE' THEN OLD ELSE NEW END;
END $$;
CREATE OR REPLACE TRIGGER keep_signoff BEFORE UPDATE OR DELETE ON release_signoffs FOR EACH ROW EXECUTE FUNCTION keep_signed_release();
CREATE OR REPLACE TRIGGER keep_signoffs BEFORE TRUNCATE ON release_signoffs FOR EACH STATEMENT EXECUTE FUNCTION keep_signed_release();
CREATE OR REPLACE TRIGGER keep_reviews BEFORE INSERT OR UPDATE OR DELETE ON release_reviews FOR EACH ROW EXECUTE FUNCTION keep_signed_release('check_id');
CREATE OR REPLACE TRIGGER keep_answers BEFORE INSERT OR UPDATE OR DELETE ON release_answers FOR EACH ROW EXECUTE FUNCTION keep_signed_release('check_id');
CREATE OR REPLACE TRIGGER keep_check BEFORE UPDATE OR DELETE ON release_checks FOR EACH ROW EXECUTE FUNCTION keep_signed_release('run_id');
