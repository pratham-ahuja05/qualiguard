# Architecture (Phase 2, local)

```mermaid
flowchart LR
    B[Browser] -->|"localhost:5173, cookies + CSRF token"| W["web: Vite dev server"]
    W -->|"/api proxy, including SSE"| A["api: FastAPI + agent loop"]
    A -->|"MCP over HTTP, signed run token"| M["mcp: four tools, no public port"]
    A -->|"qg_app: runs, events, decisions"| P[("PostgreSQL 17")]
    M -->|"qg_mcp: reads, creates proposals"| P
    A -.->|"API key, only if configured"| G["Gemini API"]
    J["migrate: one-shot job"] -->|"qg_owner: schema and grants"| P
```

Everything except Gemini runs in Docker Compose on one machine. Only `web` and `api` publish ports,
both on loopback. Locally, `api` also holds the `qg_mcp` credential for test fixtures, and production
refuses to start with it. Phase 3 adds the hosted diagram.

## One investigation

1. `POST /api/runs` parses what the user asked for in trusted code, checks the quotas and saves the
   run. If the request is unclear, it asks a question and does not call the model.
2. A background task signs a token for this run only and connects to MCP.
3. The model chooses tools. Code checks every call, sends it, and saves its start and result.
4. The browser reads the saved events over SSE. If the stream drops, it resumes after the last event
   ID, or polls the same events.
5. Code checks the model's citations before the answer is saved.
6. The user approves or rejects each proposal through the Phase 1 transaction. The agent has no part
   in that step.

## Who can do what in PostgreSQL

| Action | `qg_app` | `qg_mcp` |
|---|---|---|
| Read records and activity | Yes | Yes |
| Read users, sessions or audit events | Yes | No |
| Issue an operation key | Yes | No |
| Write runs, run events and usage counters | Yes | No |
| Create a proposal | **No** | Yes, always `pending` |
| Decide a proposal | Decision columns only | **No** |
| Change a quality record | Workflow columns only | **No** |
| Add an audit event | Yes | `PROPOSAL_CREATED` only |
| Edit or delete an audit event | **No** | **No** |

`qg_owner` owns the schema, is not a superuser, and is held only by the migration job.

## What enforces each guarantee

| Guarantee | Enforced by |
|---|---|
| Record text cannot authorise a change | Intent is parsed only from the user's words |
| A proposal matches the request | `check_proposal`, before the tool is called |
| A read-only run cannot propose | The tool is not offered, `check_proposal` refuses it, and so does the MCP service |
| Tools use the right workspace | The signed run token; the model never supplies a workspace |
| Citations exist on the cited record | `build_report`, against entries read in this run |
| One proposal per operation key | Unique constraint and foreign key to issued keys |
| One running investigation per workspace | Partial unique index |
| A dead worker cannot write to a closed run | `UPDATE ... WHERE status = 'running'` before every event |
| Exact daily quotas | One atomic counter statement inside the start transaction |
| One decision per proposal | Row lock, status check, and a unique index on outcome events |
| No lost update | `UPDATE ... WHERE version = base_version` |
| Record, history, decision and audit change together | One transaction |
| Snapshots and audit cannot be edited by a runtime role | Column and table grants |
| Rows never cross workspaces | Composite foreign keys; reads are scoped by queries |

The model guarantees none of these.

## What is still trusted

- **The API process.** It runs the agent loop and also handles approvals. The model cannot reach the
  approval code, but a compromised API could. PostgreSQL protects against the MCP role making a
  change, not against the API.
- **The signing key.** Anyone holding it could create run tokens. It is shared by `api` and `mcp`.
- **The model's reading of evidence.** Code proves that a source exists, not that the model
  interpreted it correctly. That is why a person decides.
