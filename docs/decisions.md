# Five decisions

Smaller choices are in [design-notes.md](design-notes.md). Test names refer to `backend/tests/`.

## 1. Write permissions: the agent can propose but never apply

- **Context:** A model reads notes written by many people, and it can be wrong or misled. It must not
  be able to change a quality record.
- **Choice:** The tools run in a separate MCP service with its own PostgreSQL role, `qg_mcp`. That
  role can insert pending proposals and has no right to update a record. Ordinary code reads the
  user's words to decide which field, value and records were asked for, and refuses any proposal that
  does not match. Only the API's approval code changes a record.
- **Alternatives rejected:**
  - *One database role with checks in code.* A single missed check would be enough to allow a write.
  - *Telling the model not to write.* That is a request, not a control.
  - *A second model as a judge.* The same note could mislead it.
- **Downside:** There are two services, two roles and a signed token to look after. The code
  understands a limited set of phrasings, and treats the rest as read-only.
- **Revisit when:** Users are often misunderstood. A model could then suggest what they meant, and
  they would confirm it.
- **Evidence:** `test_permissions.py`, `test_malicious_note_cannot_close_a_record`,
  `test_read_only_token_cannot_propose`, and the Lab's "A note that gives orders"

## 2. Durable approval and retries: save first, and reuse one key

- **Context:** Servers restart while proposals wait. A reply can also be lost after the proposal was
  saved, and a careless retry would create a second one.
- **Choice:** Proposals, decisions and steps are rows in PostgreSQL. Before each proposal call, the
  API saves an operation key. A retry sends the same key, and a unique constraint allows one proposal
  per key. Approving again returns the stored result.
- **Alternatives rejected:**
  - *Waiting approvals in memory or in the agent's state.* A restart would lose them.
  - *Treating equal content as a duplicate.* Two people may rightly propose the same change.
  - *Letting the model make the key.* It could invent or reuse one.
- **Downside:** One extra write per proposal. An investigation that was cut off does not resume,
  although its saved proposals remain.
- **Revisit when:** Investigations last many minutes and need to resume.
- **Evidence:** `test_lost_response_after_commit_is_reconciled_with_the_same_key`,
  `test_ten_concurrent_retries_create_one_proposal`, `scripts/verify_restart.py`, and the Lab's "The
  reply arrives too late"

## 3. Concurrency: lock the proposal, compare the record's version

- **Context:** Two different things can go wrong. One proposal can be approved twice, and two
  proposals can target the same version of a record.
- **Choice:** The approval locks the proposal row, so duplicates queue and then read the stored
  result. The record changes only `WHERE version = base_version`, so the second of two competing
  proposals becomes stale. The change, its history, the decision and the audit entry commit together.
- **Alternatives rejected:**
  - *`SERIALIZABLE` transactions.* The reviewer would get an abort to retry, not a clear "stale".
  - *A Redis lock.* It is another service, and it cannot commit together with the data.
  - *Locking the record while a person reviews.* One closed laptop would block everyone.
- **Downside:** Every future piece of code that writes a record must also check and raise the
  version. A stale proposal needs a new request.
- **Revisit when:** One approval must change several records at once.
- **Evidence:** `test_ten_concurrent_approvals_apply_once`,
  `test_concurrent_competing_proposals_apply_one_and_mark_other_stale`, and the first two Lab
  experiments

## 4. Orchestration: a small loop of our own inside the API

- **Context:** A run needs exact limits on time, calls and tokens, every step saved, and the retry
  rule from decision 2.
- **Choice:** One loop in `agent/loop.py`, run as a background task of the API. It saves each step
  before anyone sees it, and the browser reads the saved steps. A 20-second lease shows when a run's
  server has died.
- **Alternatives rejected:**
  - *An agent framework such as LangGraph.* Operation keys, unknown results and leases would still be
    ours to write, inside someone else's structure.
  - *A job queue with workers.* Free hosting has no separate worker, and one process is enough for
    three runs at a time.
- **Downside:** There are no ready-made tracing tools. Agent and approval code share a process, so a
  compromised API could approve changes.
- **Revisit when:** Many runs overlap, or they must continue after a restart. The loop would then
  move to its own worker.
- **Evidence:** `test_limits_stop_the_run`, `test_abandoned_run_is_interrupted_and_its_worker_is_shut_out`,
  `test_dropped_stream_resumes_without_restarting_the_run`

## 5. Hosting: Vercel, two Render services and Neon, all on free plans

- **Context:** The reviewer needs a public link for several days, at no cost, with a real second
  service for MCP and a database that keeps its data.
- **Choice:** Vercel serves the React files and forwards `/api` to the API, so the browser sees one
  website and strict cookies work. Render runs the API and MCP as two containers. Neon runs
  PostgreSQL.
- **Alternatives rejected:**
  - *Everything on Vercel functions.* The agent runs in the background after the request ends, and
    the approval tests need a normal long-lived process.
  - *One always-on virtual machine.* It avoids sleeping, but we would patch and secure it ourselves,
    and it costs money.
  - *Render's free PostgreSQL.* It expires 30 days after creation, and the review may take longer.
  - *The browser calling Render directly.* Cookies would cross websites, which needs weaker settings.
- **Downside:** Free Render services sleep after 15 quiet minutes and take about a minute to wake.
  The MCP address is public, so its token check is the only thing in front of it.
- **Revisit when:** Real users depend on it. The first step is a paid Render plan, with no sleeping
  and a private network for MCP.
- **Evidence:** The live site, with its checks in [deployment.md](deployment.md#checks-after-deployment).
  `scripts/verify_production.py` rehearses the same layout locally over HTTPS.
