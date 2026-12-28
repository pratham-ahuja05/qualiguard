"""Reliability Lab results. Each experiment runs in its own throwaway workspace."""

from alembic import op

revision = "0003"
down_revision = "0002"

UPGRADE = [
    """
    CREATE TABLE lab_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        lab_workspace_id uuid NOT NULL UNIQUE REFERENCES workspaces (id),
        experiment text NOT NULL CHECK (experiment IN
            ('ten_approvals', 'stale_edit', 'delayed_reply', 'malicious_note')),
        passed boolean NOT NULL,
        result jsonb NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),
        CHECK (lab_workspace_id <> workspace_id)
    )
    """,
    "CREATE INDEX ix_lab_runs_recent ON lab_runs (workspace_id, created_at)",
    # No UPDATE or DELETE: a measured result cannot be edited afterwards.
    "GRANT SELECT ON lab_runs TO qg_app",
    "GRANT INSERT (workspace_id, lab_workspace_id, experiment, passed, result) "
    "ON lab_runs TO qg_app",
]


def upgrade() -> None:
    for statement in UPGRADE:
        op.execute(statement)


def downgrade() -> None:
    op.execute("DROP TABLE lab_runs")
