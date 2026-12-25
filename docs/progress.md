# Progress

## Phase 2: complete on 2026-12-26, except the live AI check

Work is uncommitted, for the author to review and commit. Phase 1 was re-verified first: 99 tests
and 6 of 6 restart checks passed before anything was changed.

### Where things are

| Area | Path |
|---|---|
| Run, event, lease and quota tables | `backend/migrations/versions/0002_agent.py` |
| What the user asked for | `backend/src/qualiguard/domain/intent.py` |
| Agent loop and proposal check | `backend/src/qualiguard/agent/loop.py` |
| MCP client, timeouts, retry | `backend/src/qualiguard/agent/toolbox.py` |
| Citation checks and final answer | `backend/src/qualiguard/agent/report.py` |
| Test model and Gemini adapter | `backend/src/qualiguard/agent/fake.py`, `gemini.py` |
| MCP service and its four tools | `backend/src/qualiguard/mcp_service/` |
| Signed run token | `backend/src/qualiguard/run_token.py` |
| Runs, events, leases, limits | `backend/src/qualiguard/services/runs.py`, `limits.py` |
| SSE and polling endpoints | `backend/src/qualiguard/api/routes/runs.py` |
| Chat, timeline, review | `frontend/src/Workspace.tsx`, `RunCard.tsx`, `Timeline.tsx`, `Proposals.tsx` |

### Observed results on the final code

| Command | Result |
|---|---|
| `.\scripts\test.ps1` | 208 passed, lint clean, 41 s. Real PostgreSQL and MCP service, **no real AI** |
| `python scripts\verify_restart.py` | 11 of 11 checks passed, 63 s |
| `.\scripts\browser-check.ps1` | Passed, with the test model |
| `docker build --target build frontend` | Type-check and build passed |
| Scan of API and MCP logs, and of the browser bundle | No credentials found |
| Request to the MCP port from the host | Refused, as intended |

### Problems found and fixed

1. **A test that did not test enough.** Removing the rule "a citation must belong to the record it
   explains" failed no tests. The citation test only used IDs that had not been read at all. It now
   also cites a real entry from the wrong record, and fails when the rule is removed.
2. **A saved answer that became untrue.** The answer stored "7 changes are waiting for your
   decision", and still said so after some were decided. A screenshot showed it. The stored text now
   says only what the agent did, and the UI counts open decisions live.
3. **An error that callers could not have caught.** Raising inside `except*` would have wrapped
   `ToolsUnavailable` in an exception group. This was found while re-reading, before any test ran.
4. **A misleading mutation check.** Removing the MCP read-only check seemed to fail nothing, because
   only the test container's copy had been changed. Against a changed MCP service, the test fails.

### Open items and risks

- **Outstanding:** no Gemini key was configured, so no live model has run. The adapter is tested only
  against a local stand-in server. Real quality, speed and quota use are unknown.
- CI has never run. Nothing is verified on hosted services or over HTTPS.
- Change requests must use plain wording. Other wording is treated as read-only.
- An interrupted run does not resume. The user asks again, and saved proposals remain.
- The local limits (50 and 200 runs a day) suit the test model only.

## Phase 1: complete on 2026-12-26

Work is uncommitted, for the author to review and commit.

### Where things are

| Area | Path |
|---|---|
| Schema, constraints, grants | `backend/migrations/versions/0001_initial.py` |
| Approval transaction | `backend/src/qualiguard/services/decisions.py` |
| Proposal creation and retries | `backend/src/qualiguard/services/proposals.py` |
| Quality rules | `backend/src/qualiguard/domain/rules.py` |
| Login, sessions, workspaces | `backend/src/qualiguard/services/auth.py`, `workspaces.py` |
| HTTP layer | `backend/src/qualiguard/api/` |
| Demo records | `backend/src/qualiguard/seed/catalogue.py` |
| UI | `frontend/src/` |
| Report renderer and browser check | `tools/` |

### Observed results

| Command | Result |
|---|---|
| `.\scripts\test.ps1` | 99 passed, lint clean, about 18 s |
| `python scripts\verify_restart.py` | 6 of 6 checks passed, 33 s |
| `.\scripts\browser-check.ps1` | Passed |
| `docker build --target build frontend` | Type-check and build passed |

One warning remains: Starlette's test client prefers `httpx2` over `httpx`. It affects tests only.

### Problems found and fixed

1. The web container crashed because Vite could not write next to its config. Compose still reported
   success because `web` had no health check. Both were fixed.
2. The new health check then showed that Vite's proxy shorthand replaced the `Host` header, so the API
   refused every browser request. The proxy now preserves it.
3. The proposal lock was plain `FOR UPDATE`, which blocks foreign-key checks. Auditing a decision that
   had timed out could have waited behind the same lock. It is now `FOR NO KEY UPDATE`. A mutation
   check showed the first test did not cover this, so a direct one was added.
4. An unknown visitor cookie would have been adopted as a workspace secret. The server now always
   creates the secret itself.

### Open items and risks

- CI has never run. Nothing is verified on hosted PostgreSQL or over HTTPS.
- No visitor reset is offered. If one is added, it must keep the audit history.

## Resume here

**To finish the live check:** put `MODEL_PROVIDER`, `GEMINI_API_KEY` and `GEMINI_MODEL` in `.env`, set
the limits from the account's real quota, and run `check_model smoke` (see the README). Then ask the
assignment question once in the browser, and record the result here separately from the test results.

**Phase 3**, only on "START PHASE 3":

1. Check current Vercel, Render and Neon free-plan terms before writing any configuration.
2. Test SSE through the Vercel rewrite early. Polling is already the fallback.
3. The MCP address will be public on Render. Set `ALLOWED_HOSTS`, use HTTPS and a new signing key,
   and confirm that calls without a token fail.
4. Add the Audit and Reliability Lab views. The saved run and audit events already hold the data.
5. Set `TRUSTED_PROXY_HOPS` for the host. Forwarded addresses are ignored by default, so without it
   login throttling would see every visitor as one address.
