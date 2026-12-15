-- Migration 001: Swarms AI agent run persistence table for Neon Postgres.
-- Applied idempotently by engine/api/hooks/swarms_store.py and scripts/migrate_swarms_db.py.

CREATE TABLE IF NOT EXISTS swarms_runs (
    id UUID PRIMARY KEY,
    owner_user_id BIGINT NOT NULL,
    owner_email TEXT NOT NULL DEFAULT '',
    task TEXT NOT NULL,
    agent_name TEXT NOT NULL,
    system_prompt TEXT NOT NULL DEFAULT '',
    model_name TEXT NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('queued', 'running', 'completed', 'failed')),
    result TEXT,
    error_message TEXT,
    created_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),
    started_at TIMESTAMPTZ,
    completed_at TIMESTAMPTZ,
    updated_at TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_swarms_runs_owner_created
    ON swarms_runs (owner_user_id, created_at DESC);

CREATE INDEX IF NOT EXISTS idx_swarms_runs_status_created
    ON swarms_runs (status, created_at DESC);
