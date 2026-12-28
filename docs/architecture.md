# Architecture

## Hosted

**Live since 28 December 2026** at <https://qualiguard-agent.vercel.app>. The same layout can be
rehearsed locally over HTTPS with `scripts/verify_production.py`. To redraw [the SVG](deployment-diagram.svg) after an edit, run
`.\scripts\render-diagram.ps1`.

```mermaid
flowchart TB
    B["Reviewer's browser<br/>holds only its session cookies"]
    subgraph vercel["Vercel (public)"]
        W["Website<br/>React files, no secrets"]
    end
    subgraph render["Render, Singapore"]
        A["qualiguard-api<br/>FastAPI, agent loop, approvals<br/>holds: qg_app password, signing key, Gemini key"]
        M["qualiguard-mcp<br/>four tools<br/>holds: qg_mcp password, signing key"]
    end
    subgraph neon["Neon, Singapore"]
        P[("PostgreSQL 18")]
    end
    G["Google Gemini API"]
    O["Developer's machine<br/>migrations only<br/>holds: owner password"]
    B -->|"public HTTPS"| W
    W -->|"/api, HTTPS<br/>public address, login required"| A
    A -->|"MCP, HTTPS<br/>public address, signed run token required"| M
    A -->|"HTTPS, API key"| G
    A -->|"TLS, role qg_app<br/>decides and applies"| P
    M -->|"TLS, role qg_mcp<br/>reads and proposes"| P
    O -.->|"TLS, owner role"| P
```

Free Render services cannot receive private network traffic, so both have a public address. Neon also accepts
connections from the internet, and is protected by TLS and passwords.

## Local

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
refuses to start with it. 

## One investigation

1. `POST /api/runs` parses what the user asked for in trusted code, checks the quotas and saves the
   run. If the request is unclear, it asks a question and does not call the model.
2. A background task signs a token for this run only and connects to MCP.
3. The model chooses tools. Code checks every call, sends it, and saves its start and result.
4. The browser reads the saved events over SSE. If the stream drops, it resumes after the last event
   ID, or polls the same events. A proxy may also hold a stream back without an error, so after
   5 quiet seconds the browser checks for saved steps itself.
5. Code checks the model's citations before the answer is saved.
6. The user approves or rejects each proposal through one short transaction. The agent has no part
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
| Save a Lab result | Yes, but never edit it | **No** |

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

## The Reliability Lab

Each experiment creates its own workspace with one test record, asks the real MCP service for a
proposal, and approves it with the same `decide_proposal` function that visitors use. It then counts
rows in PostgreSQL and saves what it measured. No visitor can open that workspace, and Lab records do
not appear in anyone's Records or Audit view. The Lab calls no AI. It allows one experiment at a
time, 10 a day per visitor and 60 a day in total.

It cannot restart anything. The restart result on that page comes from `scripts/verify_restart.py`
and is labelled as an earlier recording.

## What is still trusted

- **The API process.** It runs the agent loop and also handles approvals. The model cannot reach the
  approval code, but a compromised API could. PostgreSQL protects against the MCP role making a
  change, not against the API.
- **The signing key.** Anyone holding it could create run tokens. It is shared by `api` and `mcp`.
- **The model's reading of evidence.** Code proves that a source exists, not that the model
  interpreted it correctly. That is why a person decides.
