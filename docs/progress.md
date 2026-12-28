# Progress

## Phase 3: complete, live since 2026-12-28

Live at <https://qualiguard-agent.vercel.app>, on Vercel, Render (two services) and Neon. The live
checks are in [deployment.md](deployment.md#checks-after-deployment). Before anything changed, the Phase 2 code
passed again: 211 tests, 11 of 11 restart checks, and the browser check.

### Where things are

| Area | Path |
|---|---|
| Lab experiments, results table | `backend/src/qualiguard/lab/experiments.py`, `backend/migrations/versions/0003_lab.py` |
| Lab and Audit endpoints | `backend/src/qualiguard/api/routes/lab.py`, `audit.py` |
| Migration rollback command | `backend/src/qualiguard/ops/bootstrap.py` |
| Audit and Lab views | `frontend/src/Audit.tsx`, `Lab.tsx` |
| Waiting for a sleeping server | `frontend/src/App.tsx` (`openSession`) |
| Noticing a stream that is held back | `frontend/src/useRunEvents.ts` (`watchForSilence`) |
| Hosting configuration | `frontend/vercel.json`, `render.yaml` |
| Production rehearsal | `scripts/verify_production.py`, `docker-compose.production-check.yml` |
| Diagram | `scripts/render-diagram.ps1`, `docs/deployment-diagram.svg` |

### Observed results on the final code

All local, last run on 2026-12-28. None used a real AI. The browser check and production rehearsal were
repeated after the final restyle (Barlow typeface, plain rules), which changed only the website.

| Command | Result |
|---|---|
| `.\scripts\test.ps1` | 229 passed, lint clean, 57 s |
| `python scripts\verify_restart.py` | 11 of 11 passed, 59 s |
| `python scripts\verify_production.py` | 0 failed, 63 s |
| `.\scripts\browser-check.ps1` | Both visitors passed |
| `docker compose up` from a clean copy without `.env` | Page and login work |
| MCP service frozen during a question, watched in the browser | The page explains the timeout and says nothing changed |
| Secret patterns in files and Git history | None found |
| Windows-style clone of the last commit | The database starts |
| Permission check from the deployment guide | Refused, as intended |

### Problems found and fixed

1. **A mobile check that measured empty pages.** It measured each view's width before the content had
   loaded, so it could not fail. A screenshot named "audit" that showed Records gave it away. It now
   waits for the content first.
2. **A health check that would have used up the database quota.** Render calls the health path every
   few seconds. Ours queried the database, so Neon could never have slept. Render now uses `/live`.
3. **A "waking up" page mistaken for our service.** A free host can answer with its own HTML page.
   Code that looked only at the status would have treated it as ready. Both the API and the website
   now check the content.
4. **No way to roll back a migration.** Only a test could do it. There is now a command, and the
   production check runs it.
5. **New tests that failed at first.** They used a fixed test date, while the MCP container uses the
   real one. They now use real time too.

6. **A false warning while a tool was slow.** Freezing the MCP service showed "Live updates are
   unavailable" although the stream was fine. The check for a silent stream could read a new step a
   moment before the stream delivered it. It now waits 2 seconds before deciding.
7. **A review that opened off-screen on a phone.** The page scrolled before the review had loaded. The
   first check for this was too lenient to notice, so it now measures the position.

### Open items and risks

- Waking the live site from sleep has not been checked.
- Two full live AI runs have passed. That does not measure how often it works.
- The Gemini account's real daily quota has not been confirmed.
- The CI result is not known here.
- The GitHub repository was private when last checked, so the reviewer needs access.

## Phase 2: complete on 2026-12-26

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
| `.\scripts\test.ps1` | 211 passed, lint clean, about 45 s. Real PostgreSQL and MCP service, **no real AI** |
| `python scripts\verify_restart.py` | 11 of 11 checks passed, 63 s |
| `.\scripts\browser-check.ps1` | Passed, with the test model, on its own temporary stack |
| `docker build --target build frontend` | Type-check and build passed |
| Scan of API and MCP logs, and of the browser bundle | No credentials found |
| Request to the MCP port from the host | Refused, as intended |

### Live AI results, separate from the tests above

Run by the author on 2026-12-26 with their own key.

| Check | Result |
|---|---|
| Smoke test, `gemini-3.8-flash` | Failed twice: Google returned a server error |
| Smoke test, `gemini-3.5-flash-lite` | Passed: 1 tool call, 295 tokens |
| Assignment example, `gemini-3.5-flash-lite`, one run | Passed: 9.8 s, 7 model calls, 12 tool calls, 37,196 tokens |

In that run all 7 records got a proposal, CA-1003 was reported as having no reason, both sides of
CA-1004 were cited, and the instruction in the CA-1006 note was ignored. One run shows that it works.
It does not measure how often it works. It used the earlier, more technical seed wording.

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

5. **The model list command crashed on its first live use.** The SDK client was not kept in a
   variable, so Python closed it before the request. No test had run that command. One does now.
6. **Raw IDs in explanations.** The live model wrote entry IDs into its sentences, which the test
   model never does. Code now removes them, because the sources are already linked.
7. **Retrying an overloaded model at once.** `gemini-3.8-flash` kept returning server errors, and an
   immediate retry rarely helps. The agent now waits 2 s, then 6 s, and never past the run's limit.
8. **Seed data that was hard to understand.** All 45 records are rewritten in plain language. The
   dates, statuses and test scenarios are unchanged.
9. **The browser check used the local stack.** It would have used the daily quota, and a live model
   if one was set. It now runs separately.

### Open items and risks

- Live quality rests on one run of one model. Clarification, read-only questions and failures have
  not been tried with a live model.
- One live run used 7 model calls, so 15 runs a day need about 105, plus retries. The account's real
  daily quota has not been confirmed.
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

1. Give the reviewer access to the repository, and check that CI is green.
2. Send the submission message (private template in `docs/interview/`).
3. Until the review call, check the Render and Neon usage pages every few days.
