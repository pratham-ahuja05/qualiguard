"""Agent runs: leases, ordered events, answers, and short-window rate limits."""

from alembic import op

revision = "0002"
down_revision = "0001"

UPGRADE = [
    "ALTER TABLE agent_runs DROP CONSTRAINT agent_runs_status_check",
    """
    ALTER TABLE agent_runs
        ALTER COLUMN status SET DEFAULT 'running',
        ADD CONSTRAINT agent_runs_status_check CHECK (status IN
            ('running', 'completed', 'needs_clarification', 'failed', 'interrupted')),
        ADD COLUMN request_key uuid NOT NULL,
        ADD COLUMN continues_run_id uuid,
        ADD COLUMN intent jsonb NOT NULL,
        ADD COLUMN model_label text NOT NULL,
        ADD COLUMN next_seq integer NOT NULL DEFAULT 1,
        ADD COLUMN lease_expires_at timestamptz NOT NULL DEFAULT now(),
        ADD COLUMN answer jsonb,
        ADD COLUMN outcome_code text,
        ADD COLUMN outcome_message text,
        ADD CONSTRAINT uq_agent_runs_request UNIQUE (workspace_id, request_key),
        ADD FOREIGN KEY (workspace_id, continues_run_id) REFERENCES agent_runs (workspace_id, id),
        ADD CHECK ((status = 'running') = (finished_at IS NULL))
    """,
    # The database itself allows one active investigation per workspace.
    "CREATE UNIQUE INDEX uq_agent_runs_active ON agent_runs (workspace_id) "
    "WHERE status = 'running'",
    "CREATE INDEX ix_agent_runs_recent ON agent_runs (workspace_id, created_at)",
    "CREATE INDEX ix_proposals_run ON proposals (workspace_id, run_id)",
    """
    CREATE TABLE rate_windows (
        scope text NOT NULL,
        metric text NOT NULL,
        window_start timestamptz NOT NULL,
        used integer NOT NULL CHECK (used >= 0),
        PRIMARY KEY (scope, metric, window_start)
    )
    """,
    "GRANT UPDATE (next_seq, lease_expires_at, answer, outcome_code, outcome_message) "
    "ON agent_runs TO qg_app",
    "GRANT SELECT, INSERT, DELETE ON rate_windows TO qg_app",
    "GRANT UPDATE (used) ON rate_windows TO qg_app",
]

DOWNGRADE = [
    "DROP TABLE rate_windows",
    "DROP INDEX ix_proposals_run, ix_agent_runs_recent, uq_agent_runs_active",
    # needs_clarification does not exist in the older schema.
    "UPDATE agent_runs SET status = 'completed' WHERE status = 'needs_clarification'",
    """
    ALTER TABLE agent_runs
        DROP COLUMN request_key, DROP COLUMN continues_run_id, DROP COLUMN intent,
        DROP COLUMN model_label, DROP COLUMN next_seq, DROP COLUMN lease_expires_at,
        DROP COLUMN answer, DROP COLUMN outcome_code, DROP COLUMN outcome_message,
        DROP CONSTRAINT agent_runs_status_check,
        ALTER COLUMN status SET DEFAULT 'queued',
        ADD CONSTRAINT agent_runs_status_check CHECK (status IN
            ('queued', 'running', 'completed', 'failed', 'interrupted'))
    """,
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    for statement in DOWNGRADE:
        op.execute(statement)
