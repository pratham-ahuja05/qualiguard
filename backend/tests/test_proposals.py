"""Creation: canonical before-values, validation and idempotent retries."""

from dataclasses import replace
from datetime import date
from functools import partial

import pytest
from sqlalchemy import text

from conftest import NEW_DUE
from contention import wait_for_blocked
from qualiguard.errors import ConflictError, NotFoundError, RuleViolation
from qualiguard.services.proposals import issue_operation
from test_decisions import decide


def test_before_values_come_from_the_database(bench):
    record = bench.record("CA-1001")
    proposal = bench.proposal(bench.propose("CA-1001", due_date=NEW_DUE))

    assert proposal.changes == {
        "due_date": {"before": record.due_date.isoformat(), "after": "2026-04-15"}
    }
    assert proposal.before_snapshot["owner"] == record.owner
    assert (proposal.status, proposal.base_version) == ("pending", 1)
    [event] = bench.audit(proposal.id)
    assert (event.event_type, event.db_role) == ("PROPOSAL_CREATED", "qg_mcp")


def test_same_key_and_payload_returns_the_original(bench):
    operation, request = bench.operation(), bench.request("CA-1001", due_date=NEW_DUE)
    first = bench.create(request, operation)
    padded = replace(request, reason=f"  {request.reason} ")
    assert bench.create(padded, operation) == first
    assert len(bench.audit(first)) == 1


def test_same_key_with_different_payload_fails(bench):
    operation, request = bench.operation(), bench.request("CA-1001", due_date=NEW_DUE)
    bench.create(request, operation)
    with pytest.raises(ConflictError) as error:
        bench.create(replace(request, reason="Something else"), operation)
    assert error.value.code == "operation_key_reused"


def test_late_retry_succeeds_after_the_record_moved_on(bench):
    operation, request = bench.operation(), bench.request("CA-1001", due_date=NEW_DUE)
    first = bench.create(request, operation)
    decide(bench, first)
    assert bench.create(request, operation) == first


def test_ten_concurrent_retries_create_one_proposal(bench, owner_engine):
    from concurrent.futures import ThreadPoolExecutor

    operation, request = bench.operation(), bench.request("CA-1001", due_date=NEW_DUE)
    # SHARE mode lets everyone read "no proposal yet" but makes every INSERT wait.
    with ThreadPoolExecutor(10) as pool, owner_engine.connect() as gate:
        gate.execute(text("LOCK TABLE proposals IN SHARE MODE"))
        futures = [pool.submit(partial(bench.create, request, operation)) for _ in range(10)]
        try:
            assert len(wait_for_blocked(owner_engine, 10)) == 10
        finally:
            gate.rollback()
        ids = {future.result(timeout=15) for future in futures}

    assert len(ids) == 1
    assert len(bench.audit(ids.pop(), "PROPOSAL_CREATED")) == 1


def test_two_competing_proposals_are_allowed(bench):
    assert bench.propose("CA-1001", due_date=NEW_DUE) != bench.propose("CA-1001", due_date=NEW_DUE)


def test_outdated_observation_is_refused(bench):
    request = bench.request("CA-1001", owner="Marcus Oduya")
    decide(bench, bench.propose("CA-1001", due_date=NEW_DUE))
    with pytest.raises(ConflictError) as error:
        bench.create(request)
    assert error.value.code == "stale_observation"


def test_key_must_be_issued_by_this_workspace(make_workbench):
    alice, bob = make_workbench(), make_workbench()
    foreign_key = issue_operation(bob.app, bob.actor)
    with pytest.raises(NotFoundError) as error:
        alice.create(alice.request("CA-1001", due_date=NEW_DUE), foreign_key)
    assert error.value.code == "unknown_operation"


def test_record_from_another_workspace_is_not_found(make_workbench):
    alice, bob = make_workbench(), make_workbench()
    with pytest.raises(NotFoundError):
        alice.create(bob.request("CA-1001", due_date=NEW_DUE))


@pytest.mark.parametrize(
    ("number", "change", "code"),
    [
        ("CA-1001", {}, "no_change"),
        ("CA-1001", {"owner": "Tom Haldane"}, "no_change"),
        ("CA-1001", {"owner": "Nobody Known"}, "unknown_owner"),
        ("CA-1001", {"due_date": date(2026, 3, 9)}, "due_date_in_past"),
        ("CA-1001", {"due_date": date(2028, 1, 1)}, "due_date_too_far"),
        ("CA-1001", {"status": "closed"}, "invalid_transition"),
        ("CA-1009", {"status": "closed"}, "closure_evidence_required"),
        ("CA-1007", {"due_date": NEW_DUE}, "record_terminal"),
    ],
)
def test_invalid_changes_are_refused(bench, number, change, code):
    with pytest.raises(RuleViolation) as error:
        bench.propose(number, **change)
    assert error.value.code == code


def test_ordinary_note_is_not_closure_evidence(bench):
    notes = [a.id for a in bench.activities(bench.record("CA-1009").id) if a.kind == "note"]
    with pytest.raises(RuleViolation) as error:
        bench.propose("CA-1009", notes, status="closed")
    assert error.value.code == "closure_evidence_required"


def test_evidence_from_another_record_is_refused(bench):
    other = [a.id for a in bench.activities(bench.record("CA-1007").id)
             if a.kind == "closure_evidence"]
    with pytest.raises(RuleViolation) as error:
        bench.propose("CA-1009", other, status="closed")
    assert error.value.code == "invalid_evidence"
