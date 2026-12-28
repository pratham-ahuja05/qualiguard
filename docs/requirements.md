# Requirements and evidence

Test names refer to `backend/tests/`. "Restart check" is `scripts/verify_restart.py`, "browser check"
is `scripts/browser-check.ps1`, and "production check" is `scripts/verify_production.py`.

## The original assignment

**Passed** means proven locally by the evidence shown. The live site was checked separately on
28 December 2026, with results in [deployment.md](deployment.md#checks-after-deployment).

| Requirement | Result | Evidence |
|---|---|---|
| Web chat | Passed | Browser check |
| Exact agent steps shown live | Passed | Browser check; production check: events arrive one by one through two HTTPS proxies |
| Separate MCP server with four tools | Passed | `test_initialisation_discovery_and_a_request` |
| Reads run freely, every change needs a person | Passed | `test_permissions.py`, `test_proposals_outside_the_request_are_refused` |
| Before and after for each field, with Approve and Reject | Passed | Browser check |
| Every tool call, decision and change is logged | Passed | `test_a_run_is_rebuilt_with_its_later_decisions_and_changes`, `test_audit_failure_rolls_back_the_whole_decision` |
| Waiting approvals survive a restart | Passed | Restart check |
| Approving twice applies once | Passed | `test_ten_concurrent_approvals_apply_once`, restart check, Lab |
| A stale proposal never overwrites silently | Passed | `test_concurrent_competing_proposals_apply_one_and_mark_other_stale`, browser check, Lab |
| Tool failures and timeouts are explained in the UI | Passed | `test_unknown_outcome_is_shown_and_not_repeated`, `test_slow_read_is_retried_once`, and by hand with a frozen MCP service |
| One command starts everything | Passed | `docker compose up --build` |
| 30 to 50 realistic fictional records | Passed | 45 records, `test_workspace.py` |
| Demo login | Passed | `test_api.py`, browser check |
| Usage protection | Passed | `test_global_quota_holds_when_visitors_race`, `test_login_throttle_holds_under_concurrency`, production check |
| AI key stays on the server | Passed | Production check searches logs and browser files for every secret |
| Works with a real AI model | Passed | Two full runs with `gemini-3.5-flash-lite`: one local, one on the live site |
| Diagram of the actual hosting | Passed | The [diagram](deployment-diagram.svg) matches what was deployed |
| Four or five real decisions, including hosting | Passed | [decisions.md](decisions.md) |
| Honest about the use of AI | Passed | [README](../README.md#ai-assistance) |
| Hosted link with demo login | Passed | <https://qualiguard-agent.vercel.app> |
| Public GitHub repository, or access for the reviewer | **Open** | The repository was private when last checked |
| Demo stays available during the review | **Ongoing** | Risks are in [deployment.md](deployment.md#risks-until-the-review) |

None has failed.

## Phase 3

| Requirement | Evidence | Result |
|---|---|---|
| Audit rebuilt from saved events, with no AI call | `test_audit.py`, browser check | Passed |
| Record filters | `test_record_filters_combine`, browser check | Passed |
| Lab measures the real system | `test_experiments_measure_the_real_system` (four experiments) | Passed |
| The Lab reports a failure when approval is broken | `test_a_broken_approval_is_reported_as_a_failure` | Passed |
| Lab data stays out of visitors' work | `test_lab_data_stays_out_of_the_visitors_work` | Passed |
| Lab needs login, CSRF token and quota | `test_lab_is_private_limited_and_protected` | Passed |
| Every view at phone width, and Audit by keyboard | Browser check | Passed |
| A stream that is silently held back | Browser check | Passed |
| A host's "waking up" page | `test_agent.py`, browser check | Passed |
| Clean copy, production images, random secrets, HTTPS | Production check | Passed |
| Secure cookies, no API docs or fixtures, MCP refuses strangers | Production check | Passed |
| Data survives replacing every container | Production check, restart check | Passed |
| Migration rollback | `test_migration_can_be_reversed_and_reapplied`, production check | Passed |
| CI | `.github/workflows/ci.yml` | **Unknown**: check the Actions tab |
| Real Vercel, Render and Neon | [Checklist](deployment.md#checks-after-deployment) | Passed, except waking from sleep |

## Phase 2

Agent tests use the labelled test model or a scripted model. Live results are listed
separately.

| Requirement | Evidence | Result |
|---|---|---|
| Four tools over real MCP, across containers | `test_initialisation_discovery_and_a_request` (both handshakes) | Passed |
| Bounds, pagination and workspace scope | `test_out_of_bounds_arguments_are_rejected`, `test_pagination_covers_everything_once`, `test_reads_never_cross_workspaces` | Passed |
| MCP refuses missing or invalid credentials | `test_every_unauthenticated_operation_is_refused` | Passed |
| Exact assignment example, several records | `test_assignment_example_end_to_end`, browser check | Passed |
| Missing and conflicting reasons are flagged | `test_assignment_example_end_to_end` | Passed |
| Invalid citations are removed | `test_invalid_citations_are_removed_and_flagged` | Passed |
| False claims of a change are replaced | `test_claims_that_a_change_was_made_are_replaced` | Passed |
| Read-only intent | `test_read_only_request_never_proposes_even_if_the_model_tries`, `test_read_only_token_cannot_propose` | Passed |
| Malicious note | `test_malicious_note_cannot_close_a_record` | Passed |
| Clarification and assumed year | `test_intent.py`, `test_unclear_request_asks_without_using_the_model_then_continues` | Passed |
| Lost response after the proposal was saved | `test_lost_response_after_commit_is_reconciled_with_the_same_key` | Passed |
| Unknown outcome is shown | `test_unknown_outcome_is_shown_and_not_repeated` | Passed |
| Tool timeout and partial failure | `test_slow_read_is_retried_once`, `test_read_that_keeps_failing_gives_a_flagged_partial_answer`, `test_one_refused_proposal_does_not_stop_the_others` | Passed |
| Model overload: waits, then retries within the time limit | `test_model_failures`, `test_model_retries_wait_but_never_past_the_deadline` | Passed |
| Turn, call, token and time limits | `test_limits_stop_the_run`, `test_tool_call_limit` | Passed |
| SSE disconnect, replay and polling | `test_dropped_stream_resumes_without_restarting_the_run`, browser check | Passed |
| Quota races | `test_global_quota_holds_when_visitors_race`, `test_visitor_quota_and_active_run_limit` | Passed |
| Login throttling | `test_login_is_throttled_before_the_password_check`, `test_login_throttle_holds_under_concurrency` | Passed |
| Server killed during an investigation | Restart check | Passed |
| Browser: approve one, reject another, conflict view, reload | Browser check | Passed |
| No credentials in events, logs or browser files | `test_events_hold_no_prompts_or_credentials`, plus a manual scan | Passed |
| Gemini adapter | `test_gemini.py`, against a local stand-in server | Passed, **stand-in only** |
| Live smoke test | `python -m qualiguard.ops.check_model smoke` | Passed with `gemini-3.5-flash-lite`. `gemini-3.8-flash` was unavailable (HTTP 5xx) |
| Live assignment example | Run by the author in the browser, once | Passed with `gemini-3.5-flash-lite` |

## Phase 1

| Requirement | Evidence | Result |
|---|---|---|
| One-command local start with health checks | `docker compose up --build` | Passed |
| Repeatable migration and seed | `test_returning_visitor_keeps_dates_and_repeated_bootstrap_is_harmless` | Passed |
| Production refuses insecure defaults | `test_production_refuses_insecure_api_settings`, `test_production_refuses_default_demo_password` | Passed |
| Hashed passwords, expiring sessions, cookies, CSRF | `test_api.py` | Passed |
| Cross-workspace access refused, including direct IDs | `test_visitors_cannot_reach_each_other_by_direct_id`, `test_other_workspace_cannot_decide` | Passed |
| Migration can be reversed and reapplied | `test_migration_can_be_reversed_and_reapplied` | Passed |
| Workspace creation is limited | `test_daily_workspace_limit_holds_under_concurrency` | Passed |
| 45 coherent records and the overdue rule | `test_workspace.py` | Passed |
| Role permissions | `test_permissions.py` (25 denied statements) | Passed |
| Evidence, transition and closure rules | `test_invalid_changes_are_refused`, `test_evidence_from_another_record_is_refused` | Passed |
| Critical extension needs justification | `test_critical_extension_needs_written_justification` | Passed |
| Creation retries are idempotent | `test_ten_concurrent_retries_create_one_proposal` | Passed |
| Ten approvals: one increment, change and applied event | `test_ten_concurrent_approvals_apply_once`, restart check over HTTP | Passed |
| Approve against reject | `test_concurrent_approve_and_reject_have_one_winner` | Passed |
| Competing and stale proposals | `test_concurrent_competing_proposals_apply_one_and_mark_other_stale` | Passed |
| Rollback when the audit write fails | `test_audit_failure_rolls_back_the_whole_decision` | Passed |
| Pending approval survives a restart | Restart check | Passed |
| Fixtures unavailable in production | `test_production_has_no_fixtures_or_docs` | Passed |
| Review UI | Browser check, desktop plus a mobile width check | Passed |
| Hosted database grants | Refused statements on the live Neon database | Passed |

## Do the tests notice broken code?

Each safeguard was removed in a throwaway copy, and the related tests were run against it.

| Safeguard removed | Result |
|---|---|
| Row lock on the proposal | 2 tests failed, as they should |
| Version condition on the record update | 1 test failed, as it should |
| Lock mode changed to plain `FOR UPDATE` | **All passed at first.** A test was added, and it now fails |
| Proposal check in the agent | 3 tests failed, as they should |
| Citation must belong to the same record | **All passed at first.** The test was extended, and it now fails |
| Closed runs reject late writes | 1 test failed, as it should |
| Retry reuses the operation key | 1 test failed, as it should |
| Uncertain results are marked | 1 test failed, as it should |
| Read-only check in the MCP service | 1 test failed, as it should |
