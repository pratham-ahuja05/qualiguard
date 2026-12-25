"""What counts as permission to change something. No database or model involved."""

from datetime import date

import pytest

from qualiguard.domain.intent import parse_intent
from qualiguard.seed.catalogue import TEAM

TODAY = date(2026, 12, 26)
EXAMPLE = ("Find overdue corrective actions, tell me why they're late, and move the due dates to "
           "January 15.")


def parse(text, today=TODAY, **kwargs):
    return parse_intent(text, today=today, team=TEAM, **kwargs)


def test_assignment_example():
    intent = parse(EXAMPLE)
    assert (intent.kind, intent.field, intent.value) == ("change", "due_date", "2027-01-15")
    assert intent.selector.record_types == ("corrective_action",)
    assert intent.selector.overdue_only
    assert "15 January 2027 was assumed" in intent.note


@pytest.mark.parametrize(
    ("today", "expected"),
    [(date(2026, 1, 15), "2026-01-15"), (date(2026, 1, 16), "2027-01-15")],
)
def test_missing_year_uses_the_next_occurrence(today, expected):
    assert parse(EXAMPLE, today).value == expected


@pytest.mark.parametrize(
    "text",
    [
        "Find overdue corrective actions and tell me why they're late.",
        "Why is CA-1005 late?",
        "Show me the status change history of CA-1001",
        "Which records are due to close by January 15?",
        "Who moved the due date of CA-1005 to December 22?",
        "Should we move the due date of CA-1001 to January 15?",
        "What if we moved CA-1001 to January 15?",
        "Do not move the due date of CA-1001 to January 15.",
        "Find overdue corrective actions without changing anything.",
        "Explain CA-1001, but don't change it",
        "Was the owner changed to Tom Haldane?",
        "Is it ok to close CA-1009?",
        "List records updated on January 15",
    ],
)
def test_read_only_requests(text):
    assert parse(text).kind == "read"


@pytest.mark.parametrize(
    ("text", "field", "value", "numbers"),
    [
        ("Move CA-1001 to 2027-02-01", "due_date", "2027-02-01", ("CA-1001",)),
        ("please extend the deadline for ca 1001 to 3rd of February 2027", "due_date",
         "2027-02-03", ("CA-1001",)),
        ("Can you push CA-1001 and CA-1002 to Feb 3, 2027?", "due_date", "2027-02-03",
         ("CA-1001", "CA-1002")),
        ("Reassign CA-1002 to Tom", "owner", "Tom Haldane", ("CA-1002",)),
        ("Change the owner of CA-1002 to Grace Kim", "owner", "Grace Kim", ("CA-1002",)),
        ("Close CA-1009", "status", "closed", ("CA-1009",)),
        ("I want to close CA-1009", "status", "closed", ("CA-1009",)),
        ("Mark CA-1006 as in progress", "status", "in_progress", ("CA-1006",)),
        ("Explain CA-1001 and move CA-1002 to January 15 2027", "due_date", "2027-01-15",
         ("CA-1002",)),
        ("Look at CA-1001 and move its due date to January 15 2027", "due_date", "2027-01-15",
         ("CA-1001",)),
    ],
)
def test_explicit_changes(text, field, value, numbers):
    intent = parse(text)
    assert (intent.kind, intent.field, intent.value) == ("change", field, value)
    assert intent.selector.record_numbers == numbers


@pytest.mark.parametrize(
    ("text", "question"),
    [
        ("Move the due date to January 15", "Which records"),
        ("Extend CA-1001", "exact due date"),
        ("Move the due date of CA-1001 to next Friday", "exact due date"),
        ("Move the due date of CA-1001 to 01/02/2027", "exact due date"),
        ("Move the due date of CA-1001 to January 15 or January 20", "more than one date"),
        ("Move the due date of CA-1001 to February 30", "does not exist"),
        ("Move the due date of CA-1001 to January 15 2020", "in the past"),
        ("Move the due date of CA-1001 to January 15 2030", "over a year away"),
        ("Reassign CA-1001 to Bob", "new owner"),
        ("Move CA-1001 to January 15 and reassign CA-1002 to Tom", "one kind of change"),
        ("Close CA-1009 but don't change anything", "which should stay"),
    ],
)
def test_unclear_requests_ask_a_question(text, question):
    intent = parse(text)
    assert intent.kind == "clarify" and question in intent.question


def test_exclusions_are_respected():
    for text in ("Move all overdue corrective actions except CA-1005 to January 15",
                 "Move all overdue corrective actions to January 15, but don't touch CA-1005"):
        selector = parse(text).selector
        assert selector.excluded_numbers == ("CA-1005",) and not selector.record_numbers
        facts = {"record_type": "corrective_action", "is_overdue": True, "priority": "high"}
        assert not selector.matches(record_number="CA-1005", **facts)
        assert selector.matches(record_number="CA-1001", **facts)


def test_answers_complete_an_unclear_request():
    assert parse("Extend CA-1001", clarifications=["January 15"]).value == "2027-01-15"
    records = parse("Move the due date to January 15", clarifications=["CA-1001 and CA-1002"])
    assert records.selector.record_numbers == ("CA-1001", "CA-1002")
    either = parse("Move CA-1001 to January 15 or January 20", clarifications=["January 20"])
    assert either.value == "2027-01-20"
    owner = parse("Reassign CA-1001 to Bob", clarifications=["Tom Haldane"])
    assert (owner.kind, owner.value) == ("change", "Tom Haldane")
