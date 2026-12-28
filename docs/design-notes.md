# Design notes

Smaller choices behind the five main [decisions](decisions.md).

## 1. Expected outcomes are returned, not raised

- **Context:** Marking a proposal stale must be saved, and the caller must still get an error.
- **Choice:** `decide_proposal` returns a result and commits. The route converts it to HTTP 409
  afterwards.
- **Rejected:** Raising inside the transaction, which would roll back the stale flag. A second
  transaction for the flag, which could be lost in between.
- **Downside:** The route must handle every outcome explicitly.
- **Evidence:** `test_stale_proposal_never_overwrites_and_stays_stale`

## 2. Server-side sessions, not JWTs

- **Context:** Logout must work immediately, and work must survive restarts.
- **Choice:** Random tokens in HttpOnly, SameSite=Strict cookies, with only hashes in PostgreSQL. The
  CSRF token is derived from the session token.
- **Rejected:** JWTs, which cannot be revoked without a server-side list anyway. Browser storage,
  which any injected script can read.
- **Downside:** One database read per request.
- **Revisit when:** Session lookups become a measured bottleneck.
- **Evidence:** `test_logout_revokes_the_session_but_keeps_the_workspace`

## 3. Synchronous SQLAlchemy

- **Context:** The critical code is short transactions that must be easy to reason about.
- **Choice:** Synchronous sessions; FastAPI runs these handlers in a thread pool.
- **Rejected:** Async SQLAlchemy, which adds failure modes without a measured need. Raw SQL
  everywhere, which loses typed mappings.
- **Downside:** Concurrency is bounded by the thread pool and a 5-connection database pool.
- **Phase 2 update:** The agent loop and the event streams are async, because they mostly wait. Their
  database work still uses these short synchronous transactions, in threads.
- **Revisit when:** Many open streams make polling a measured cost.

## 4. Workspace isolation without row-level security

- **Context:** Visitors must never see each other's data.
- **Choice:** Every query filters by the session's workspace, and composite foreign keys stop rows
  from crossing workspaces.
- **Rejected for now:** Row-level security. The API sets the workspace itself, so a compromised API
  could still choose any. It would help against a forgotten filter.
- **Downside:** A new query that forgets the filter would leak data. Tests must cover each endpoint.
- **Phase 2 update:** The MCP service reuses the same query functions, and its workspace comes from
  a signed token. That added no second set of filters, so the choice stands.
- **Revisit when:** Workspaces belong to real customers.
- **Evidence:** `test_visitors_cannot_reach_each_other_by_direct_id`,
  `test_foreign_keys_block_cross_workspace_rows`, `test_reads_never_cross_workspaces`

## 5. Events live in PostgreSQL, and SSE only reads them

- **Context:** The browser may disconnect, and hosted proxies may drop streams.
- **Choice:** Each step is saved with the next number in its run before anyone can see it. SSE checks
  the table every 0.3 s and resumes after the last ID. Polling reads the same rows.
- **Rejected:** In-memory streaming, which loses steps on a disconnect. WebSockets, which add
  two-way traffic that is not needed. `LISTEN/NOTIFY`, which holds a connection per viewer.
- **Downside:** Up to 0.3 s of delay, and a small query per open stream each time.
- **Revisit when:** Hundreds of people watch at once.
- **Evidence:** `test_dropped_stream_resumes_without_restarting_the_run`, and the browser check with
  streaming blocked

## 6. A signed token per run for MCP

- **Context:** On the planned host, the MCP address will be public.
- **Choice:** A short-lived signed token holds the workspace, user, run and whether proposing is
  allowed. The operation key travels in request metadata, which the model cannot see.
- **Rejected:** One shared static key, which would leave the workspace as an unproven argument.
  Forwarding the user's cookie, which would give MCP far more power than it needs.
- **Downside:** Both services share a signing key, and changing it breaks runs in progress.
- **Revisit when:** A third service needs access. Use asymmetric keys then.
- **Evidence:** `test_every_unauthenticated_operation_is_refused`,
  `test_read_only_token_cannot_propose`, `test_operation_key_must_belong_to_this_run`

## 7. A lease detects dead runs

- **Context:** If the server dies, a run would say "running" forever and block its workspace.
- **Choice:** The worker renews a 20-second lease every 5 seconds. An expired run is marked
  interrupted, and its old worker can no longer write.
- **Rejected:** Closing every running row at startup, which would break a second instance or an
  overlapping deployment. Restarting automatically, which would spend model quota without asking.
- **Downside:** The user waits up to 20 seconds to learn that a run died.
- **Evidence:** `test_abandoned_run_is_interrupted_and_its_worker_is_shut_out`, restart check

## 8. A labelled test model, and no silent fallback

- **Context:** Tests must be repeatable and free, but must not pass for AI results.
- **Choice:** `MODEL_PROVIDER` is explicit. The test model is labelled in the UI on every run, and
  production refuses it.
- **Rejected:** Falling back to it when Gemini fails, because the user would see rule-based output
  presented as AI.
- **Downside:** The tests prove how the application handles model output. They say nothing about how
  good a real model's output is.
- **Evidence:** `test_model_failures`, `test_production_refuses_insecure_api_settings`
