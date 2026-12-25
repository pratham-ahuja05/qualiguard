"""The core guarantee: competing decisions cannot corrupt a quality record."""

from collections import Counter
from datetime import timedelta
from functools import partial

import pytest
from sqlalchemy import text

from conftest import JUSTIFICATION, NEW_DUE
from contention import held_lock, race
from qualiguard.errors import NotFoundError, UnavailableError
from qualiguard.services.audit import record_event
from qualiguard.services.decisions import _lock_proposal, decide_proposal


def decide(bench, proposal_id, decision="approve", justification=None):
    return decide_proposal(
        bench.app, bench.new_actor(), proposal_id, decision, justification, bench.clock
    )


def test_approval_changes_record_history_and_audit_together(bench):
    before = bench.record("CA-1001")
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)

    assert decide(bench, proposal_id).outcome == "applied"

    after = bench.record("CA-1001")
    assert (after.due_date, after.version) == (NEW_DUE, before.version + 1)
    change = [a for a in bench.activities(after.id) if a.proposal_id == proposal_id]
    assert [(a.kind, a.old_value, a.new_value) for a in change] == [
        ("due_date_change", before.due_date.isoformat(), "2026-04-15")
    ]
    assert [e.event_type for e in bench.audit(proposal_id)] == [
        "PROPOSAL_CREATED", "PROPOSAL_APPLIED", "DECISION_ATTEMPTED"
    ]
    applied = bench.audit(proposal_id, "PROPOSAL_APPLIED")[0]
    assert applied.data["version_before"] == 1
    assert applied.data["version_after"] == 2
    assert applied.data["changes"]["due_date"]["after"] == "2026-04-15"


def test_ten_concurrent_approvals_apply_once(bench, owner_engine):
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)

    calls = [partial(decide, bench, proposal_id)] * 10
    results = race(owner_engine, "proposals", proposal_id, calls)

    assert Counter((r.outcome, r.replayed) for r in results) == {
        ("applied", False): 1,
        ("applied", True): 9,
    }
    record = bench.record("CA-1001")
    changes = [a for a in bench.activities(record.id) if a.proposal_id == proposal_id]
    assert record.version == 2
    assert len(changes) == 1
    assert len(bench.audit(proposal_id, "PROPOSAL_APPLIED")) == 1
    assert len(bench.audit(proposal_id, "DECISION_ATTEMPTED")) == 10


def test_concurrent_approve_and_reject_have_one_winner(bench, owner_engine):
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)

    results = race(
        owner_engine,
        "proposals",
        proposal_id,
        [partial(decide, bench, proposal_id, "approve"),
         partial(decide, bench, proposal_id, "reject")],
    )

    outcomes = {r.outcome for r in results}
    assert "already_decided" in outcomes and len(outcomes) == 2
    status = bench.proposal(proposal_id).status
    assert status in outcomes
    assert bench.record("CA-1001").version == (2 if status == "applied" else 1)


def test_concurrent_competing_proposals_apply_one_and_mark_other_stale(bench, owner_engine):
    first = bench.propose("CA-1002", due_date=NEW_DUE)
    second = bench.propose("CA-1002", owner="Tom Haldane")
    record_id = bench.record("CA-1002").id

    # Both read version 1, then both wait on the record: the conditional UPDATE decides.
    results = race(
        owner_engine,
        "quality_records",
        record_id,
        [partial(decide, bench, first), partial(decide, bench, second)],
    )

    assert sorted(r.outcome for r in results) == ["applied", "stale"]
    assert bench.record("CA-1002").version == 2
    stale_id = first if results[0].outcome == "stale" else second
    stale = bench.proposal(stale_id)
    assert (stale.status, stale.base_version, stale.conflicting_version) == ("stale", 1, 2)
    assert len(bench.audit(stale_id, "PROPOSAL_STALE")) == 1


def test_stale_proposal_never_overwrites_and_stays_stale(bench):
    first = bench.propose("CA-1002", due_date=NEW_DUE)
    second = bench.propose("CA-1002", due_date=NEW_DUE + timedelta(days=30))
    decide(bench, first)

    assert decide(bench, second).outcome == "stale"
    assert bench.record("CA-1002").due_date == NEW_DUE
    # The flag was committed, and later decisions report it instead of retrying.
    assert bench.proposal(second).status == "stale"
    assert decide(bench, second).replayed
    assert decide(bench, second, "reject").outcome == "already_decided"


def test_rejection_leaves_record_unchanged(bench):
    before = bench.record("CA-1001")
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)

    assert decide(bench, proposal_id, "reject", "Not needed").outcome == "rejected"
    assert decide(bench, proposal_id, "reject").replayed
    assert decide(bench, proposal_id, "approve").outcome == "already_decided"

    after = bench.record("CA-1001")
    assert (after.version, after.due_date) == (before.version, before.due_date)
    assert bench.proposal(proposal_id).decision_justification == "Not needed"


@pytest.fixture
def broken_applied_audit(owner_engine):
    """Make PostgreSQL itself refuse the applied event. Production code has no hook."""
    with owner_engine.begin() as connection:
        connection.execute(text(
            "CREATE FUNCTION fail_applied() RETURNS trigger LANGUAGE plpgsql AS "
            "$$ BEGIN RAISE EXCEPTION 'forced audit failure'; END $$"
        ))
        connection.execute(text(
            "CREATE TRIGGER fail_applied BEFORE INSERT ON audit_events FOR EACH ROW "
            "WHEN (NEW.event_type = 'PROPOSAL_APPLIED') EXECUTE FUNCTION fail_applied()"
        ))

    def repair():
        with owner_engine.begin() as connection:
            connection.execute(text("DROP FUNCTION IF EXISTS fail_applied() CASCADE"))

    yield repair
    repair()


def test_audit_failure_rolls_back_the_whole_decision(bench, broken_applied_audit):
    before = bench.record("CA-1001")
    history = len(bench.activities(before.id))
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)

    with pytest.raises(UnavailableError) as failure:
        decide(bench, proposal_id)

    assert failure.value.code == "decision_unconfirmed"
    after = bench.record("CA-1001")
    assert (after.version, after.due_date) == (before.version, before.due_date)
    assert len(bench.activities(before.id)) == history
    assert bench.proposal(proposal_id).status == "pending"
    attempts = bench.audit(proposal_id, "DECISION_ATTEMPTED")
    assert [a.data["outcome"] for a in attempts] == ["error"]

    broken_applied_audit()  # repair, then retry the same decision
    assert decide(bench, proposal_id).outcome == "applied"
    assert bench.record("CA-1001").version == 2


def test_stuck_lock_times_out_and_the_attempt_is_still_audited(bench, owner_engine):
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    with owner_engine.connect() as blocker:
        # The lock mode a real in-flight decision holds.
        blocker.execute(
            text("SELECT 1 FROM proposals WHERE id = :id FOR NO KEY UPDATE"), {"id": proposal_id}
        )
        with pytest.raises(UnavailableError) as failure:
            decide(bench, proposal_id)
        assert failure.value.code == "temporarily_unavailable"
        attempts = bench.audit(proposal_id, "DECISION_ATTEMPTED")
        assert [a.data["outcome"] for a in attempts] == ["error"]
    assert bench.proposal(proposal_id).status == "pending"


def test_decision_lock_does_not_block_audit_foreign_keys(bench):
    """Uses the production lock, so weakening or strengthening its mode is noticed."""
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    with bench.app.begin() as deciding, bench.app.begin() as auditing:
        _lock_proposal(deciding, bench.actor.workspace_id, proposal_id)
        auditing.execute(text("SET LOCAL lock_timeout = '500ms'"))
        record_event(auditing, bench.actor, "DECISION_ATTEMPTED", proposal_id=proposal_id)
    assert len(bench.audit(proposal_id, "DECISION_ATTEMPTED")) == 1


def test_pending_proposal_holds_no_lock_while_waiting_for_a_human(bench, owner_engine):
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    with owner_engine.begin() as connection:
        connection.execute(
            text("SELECT 1 FROM proposals WHERE id = :id FOR UPDATE NOWAIT"), {"id": proposal_id}
        )


def test_critical_extension_needs_written_justification(bench):
    proposal_id = bench.propose("CA-1005", due_date=NEW_DUE)
    proposal = bench.proposal(proposal_id)
    assert proposal.requires_justification
    assert any("extended 3 times" in warning for warning in proposal.warnings)

    for justification in (None, "   ", "short"):
        blocked = decide(bench, proposal_id, "approve", justification)
        assert (blocked.outcome, blocked.code) == ("blocked", "justification_required")
    assert bench.record("CA-1005").version == 1
    assert bench.proposal(proposal_id).status == "pending"

    assert decide(bench, proposal_id, "approve", JUSTIFICATION).outcome == "applied"


def test_rules_are_rechecked_when_time_has_passed(bench):
    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    bench.clock.instant += timedelta(days=60)

    result = decide(bench, proposal_id)

    assert (result.outcome, result.code) == ("blocked", "due_date_in_past")
    assert bench.record("CA-1001").version == 1


def test_closing_sets_closed_at(bench):
    record = bench.record("CA-1009")
    evidence = [a.id for a in bench.activities(record.id) if a.kind == "closure_evidence"]
    proposal_id = bench.propose("CA-1009", evidence, status="closed")

    assert decide(bench, proposal_id).outcome == "applied"
    closed = bench.record("CA-1009")
    assert closed.status == "closed" and closed.closed_at == bench.clock.now()


def test_other_workspace_cannot_decide(make_workbench):
    alice, bob = make_workbench(), make_workbench()
    proposal_id = alice.propose("CA-1001", due_date=NEW_DUE)

    with pytest.raises(NotFoundError):
        decide(bob, proposal_id)

    assert alice.proposal(proposal_id).status == "pending"


def test_held_lock_helper_really_blocks(bench, owner_engine):
    """Guards the race tests: the helper must fail when nobody is waiting."""
    from contention import wait_for_blocked

    proposal_id = bench.propose("CA-1001", due_date=NEW_DUE)
    with held_lock(owner_engine, "proposals", proposal_id), pytest.raises(AssertionError):
        wait_for_blocked(owner_engine, 1, timeout=0.2)
