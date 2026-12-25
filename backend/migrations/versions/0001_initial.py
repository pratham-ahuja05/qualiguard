"""Initial schema, constraints and runtime grants.

Written as SQL so the guarantees can be reviewed directly. The runtime roles
qg_app and qg_mcp must already exist; ops.bootstrap creates them first.
"""

from alembic import op

revision = "0001"
down_revision = None

TABLES = [
    """
    CREATE TABLE users (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        username text NOT NULL UNIQUE,
        display_name text NOT NULL,
        password_hash text NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE workspaces (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        user_id uuid NOT NULL REFERENCES users (id),
        visitor_token_hash text NOT NULL UNIQUE,
        seed_date date NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now()
    )
    """,
    """
    CREATE TABLE sessions (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        token_hash text NOT NULL UNIQUE,
        user_id uuid NOT NULL REFERENCES users (id),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        created_at timestamptz NOT NULL DEFAULT now(),
        expires_at timestamptz NOT NULL,
        revoked_at timestamptz
    )
    """,
    """
    CREATE TABLE team_members (
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        name text NOT NULL,
        job_title text NOT NULL,
        PRIMARY KEY (workspace_id, name)
    )
    """,
    # UNIQUE (workspace_id, id) lets every child use a composite foreign key,
    # so a row can never point at a record in another workspace.
    """
    CREATE TABLE quality_records (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        record_number text NOT NULL,
        record_type text NOT NULL CHECK (record_type IN
            ('corrective_action', 'nonconformance', 'supplier_issue', 'audit_finding')),
        title text NOT NULL,
        description text NOT NULL,
        status text NOT NULL CHECK (status IN
            ('open', 'in_progress', 'pending_verification', 'closed', 'cancelled')),
        priority text NOT NULL CHECK (priority IN ('low', 'medium', 'high', 'critical')),
        owner text NOT NULL,
        due_date date NOT NULL,
        version integer NOT NULL DEFAULT 1 CHECK (version >= 1),
        opened_at timestamptz NOT NULL,
        closed_at timestamptz,
        updated_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (workspace_id, id),
        UNIQUE (workspace_id, record_number),
        FOREIGN KEY (workspace_id, owner) REFERENCES team_members (workspace_id, name),
        CHECK ((status = 'closed') = (closed_at IS NOT NULL))
    )
    """,
    "CREATE INDEX ix_quality_records_due ON quality_records (workspace_id, status, due_date)",
    """
    CREATE TABLE agent_runs (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        requested_by uuid NOT NULL REFERENCES users (id),
        request_text text NOT NULL,
        status text NOT NULL DEFAULT 'queued' CHECK (status IN
            ('queued', 'running', 'completed', 'failed', 'interrupted')),
        created_at timestamptz NOT NULL DEFAULT now(),
        finished_at timestamptz,
        UNIQUE (workspace_id, id)
    )
    """,
    """
    CREATE TABLE run_events (
        run_id uuid NOT NULL REFERENCES agent_runs (id),
        seq integer NOT NULL CHECK (seq >= 1),
        event_type text NOT NULL,
        data jsonb NOT NULL DEFAULT '{}',
        created_at timestamptz NOT NULL DEFAULT now(),
        PRIMARY KEY (run_id, seq)
    )
    """,
    # A row here is the server saying "this logical action may happen once".
    """
    CREATE TABLE operations (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        action text NOT NULL CHECK (action IN ('propose_update')),
        run_id uuid,
        created_at timestamptz NOT NULL DEFAULT now(),
        UNIQUE (workspace_id, id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id)
    )
    """,
    """
    CREATE TABLE proposals (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        record_id uuid NOT NULL,
        origin text NOT NULL CHECK (origin IN ('fixture', 'agent')),
        operation_id uuid NOT NULL,
        request_fingerprint text NOT NULL,
        base_version integer NOT NULL,
        before_snapshot jsonb NOT NULL,
        changes jsonb NOT NULL CHECK (changes <> '{}'::jsonb),
        reason text NOT NULL,
        warnings jsonb NOT NULL,
        requires_justification boolean NOT NULL,
        created_by uuid NOT NULL REFERENCES users (id),
        run_id uuid,
        tool_call_id text,
        correlation_id uuid NOT NULL,
        created_at timestamptz NOT NULL DEFAULT now(),

        status text NOT NULL DEFAULT 'pending'
            CHECK (status IN ('pending', 'applied', 'rejected', 'stale')),
        decided_by uuid REFERENCES users (id),
        decided_at timestamptz,
        decision_justification text,
        resulting_version integer,
        conflicting_version integer,

        UNIQUE (workspace_id, id),
        UNIQUE (workspace_id, id, record_id),
        CONSTRAINT uq_proposals_operation UNIQUE (workspace_id, operation_id),
        FOREIGN KEY (workspace_id, record_id) REFERENCES quality_records (workspace_id, id),
        FOREIGN KEY (workspace_id, operation_id) REFERENCES operations (workspace_id, id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id),
        CHECK (origin = 'fixture' OR run_id IS NOT NULL),
        CHECK ((status = 'pending') = (decided_at IS NULL)),
        CHECK ((status = 'pending') = (decided_by IS NULL)),
        CHECK ((status = 'applied') = (resulting_version IS NOT NULL)),
        CHECK ((status = 'stale') = (conflicting_version IS NOT NULL))
    )
    """,
    "CREATE INDEX ix_proposals_status ON proposals (workspace_id, status, created_at)",
    """
    CREATE TABLE activities (
        id uuid PRIMARY KEY DEFAULT gen_random_uuid(),
        workspace_id uuid NOT NULL,
        record_id uuid NOT NULL,
        occurred_at timestamptz NOT NULL,
        author text NOT NULL,
        kind text NOT NULL CHECK (kind IN ('created', 'note', 'status_change',
            'due_date_change', 'owner_change', 'closure_evidence')),
        body text NOT NULL,
        old_value text,
        new_value text,
        proposal_id uuid,
        UNIQUE (workspace_id, id, record_id),
        FOREIGN KEY (workspace_id, record_id) REFERENCES quality_records (workspace_id, id),
        FOREIGN KEY (workspace_id, proposal_id) REFERENCES proposals (workspace_id, id)
    )
    """,
    "CREATE INDEX ix_activities_record ON activities (workspace_id, record_id, occurred_at)",
    # Both keys share record_id: evidence must belong to the proposal's own record.
    """
    CREATE TABLE proposal_evidence (
        workspace_id uuid NOT NULL,
        proposal_id uuid NOT NULL,
        record_id uuid NOT NULL,
        activity_id uuid NOT NULL,
        PRIMARY KEY (proposal_id, activity_id),
        FOREIGN KEY (workspace_id, proposal_id, record_id)
            REFERENCES proposals (workspace_id, id, record_id),
        FOREIGN KEY (workspace_id, activity_id, record_id)
            REFERENCES activities (workspace_id, id, record_id)
    )
    """,
    # db_role and occurred_at come from the database. Runtime roles have no
    # INSERT privilege on them, so neither can be forged by a caller.
    """
    CREATE TABLE audit_events (
        id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
        occurred_at timestamptz NOT NULL DEFAULT now(),
        db_role text NOT NULL DEFAULT current_user,
        workspace_id uuid NOT NULL REFERENCES workspaces (id),
        event_type text NOT NULL CHECK (event_type IN ('WORKSPACE_CREATED', 'PROPOSAL_CREATED',
            'DECISION_ATTEMPTED', 'PROPOSAL_APPLIED', 'PROPOSAL_REJECTED', 'PROPOSAL_STALE')),
        actor_type text NOT NULL CHECK (actor_type IN ('user', 'agent')),
        actor_user_id uuid NOT NULL REFERENCES users (id),
        run_id uuid,
        tool_call_id text,
        record_id uuid,
        proposal_id uuid,
        correlation_id uuid NOT NULL,
        data jsonb NOT NULL DEFAULT '{}',
        FOREIGN KEY (workspace_id, record_id) REFERENCES quality_records (workspace_id, id),
        FOREIGN KEY (workspace_id, proposal_id) REFERENCES proposals (workspace_id, id),
        FOREIGN KEY (workspace_id, run_id) REFERENCES agent_runs (workspace_id, id),
        CONSTRAINT ck_audit_mcp_creation_only
            CHECK (db_role <> 'qg_mcp' OR event_type = 'PROPOSAL_CREATED')
    )
    """,
    "CREATE INDEX ix_audit_events_proposal ON audit_events (workspace_id, proposal_id, id)",
    # The database itself refuses a second terminal event for one proposal.
    """
    CREATE UNIQUE INDEX uq_audit_one_outcome ON audit_events (proposal_id)
        WHERE event_type IN ('PROPOSAL_APPLIED', 'PROPOSAL_REJECTED', 'PROPOSAL_STALE')
    """,
    """
    CREATE TABLE usage_counters (
        scope text NOT NULL,
        metric text NOT NULL,
        period date NOT NULL,
        used integer NOT NULL CHECK (used >= 0),
        PRIMARY KEY (scope, metric, period)
    )
    """,
]

AUDIT_INSERT = (
    "workspace_id, event_type, actor_type, actor_user_id, run_id, tool_call_id, "
    "record_id, proposal_id, correlation_id, data"
)

GRANTS = [
    "REVOKE ALL ON SCHEMA public FROM PUBLIC",
    "GRANT USAGE ON SCHEMA public TO qg_app, qg_mcp",
    # --- qg_app: signs users in, seeds workspaces, decides proposals ---
    "GRANT SELECT ON ALL TABLES IN SCHEMA public TO qg_app",
    "REVOKE ALL ON alembic_version FROM qg_app",
    "GRANT INSERT ON workspaces, sessions, team_members, quality_records, activities, "
    "agent_runs, run_events, operations, usage_counters TO qg_app",
    "GRANT UPDATE (revoked_at) ON sessions TO qg_app",
    "GRANT UPDATE (used) ON usage_counters TO qg_app",
    "GRANT UPDATE (status, finished_at) ON agent_runs TO qg_app",
    "GRANT UPDATE (status, owner, due_date, version, closed_at, updated_at) "
    "ON quality_records TO qg_app",
    # Decision columns only: snapshots stay immutable, and qg_app cannot INSERT.
    "GRANT UPDATE (status, decided_by, decided_at, decision_justification, "
    "resulting_version, conflicting_version) ON proposals TO qg_app",
    f"GRANT INSERT ({AUDIT_INSERT}) ON audit_events TO qg_app",
    # --- qg_mcp: reads domain data, creates pending proposals, nothing else ---
    "GRANT SELECT ON team_members, quality_records, activities, operations, "
    "proposals, proposal_evidence TO qg_mcp",
    # status and decision columns are absent, so a new proposal is always pending.
    "GRANT INSERT (workspace_id, record_id, origin, operation_id, request_fingerprint, "
    "base_version, before_snapshot, changes, reason, warnings, requires_justification, "
    "created_by, run_id, tool_call_id, correlation_id) ON proposals TO qg_mcp",
    "GRANT INSERT ON proposal_evidence TO qg_mcp",
    f"GRANT INSERT ({AUDIT_INSERT}) ON audit_events TO qg_mcp",
]


def upgrade() -> None:
    for statement in TABLES + GRANTS:
        op.execute(statement)


def downgrade() -> None:
    op.execute(
        "DROP TABLE usage_counters, audit_events, proposal_evidence, activities, proposals, "
        "operations, run_events, agent_runs, quality_records, team_members, sessions, "
        "workspaces, users"
    )
    op.execute("REVOKE USAGE ON SCHEMA public FROM qg_app, qg_mcp")
