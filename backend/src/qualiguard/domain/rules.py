"""Quality rules as pure functions: no database, no clock, no HTTP.

The same `assess_change` runs when a proposal is created and again when it is
approved, because time passes between the two.
"""

from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import date
from typing import Any

from qualiguard.errors import RuleViolation

TERMINAL_STATUSES = frozenset({"closed", "cancelled"})
ALLOWED_TRANSITIONS: Mapping[str, frozenset[str]] = {
    "open": frozenset({"in_progress", "cancelled"}),
    "in_progress": frozenset({"pending_verification", "cancelled"}),
    "pending_verification": frozenset({"in_progress", "closed"}),
    "closed": frozenset(),
    "cancelled": frozenset(),
}
MAX_DAYS_AHEAD = 365
REPEATED_EXTENSIONS = 2
MIN_JUSTIFICATION_LENGTH = 10


@dataclass(frozen=True)
class RecordState:
    status: str
    owner: str
    due_date: date
    priority: str


@dataclass(frozen=True)
class RequestedChange:
    """The only fields a proposal can touch. None means "leave unchanged"."""

    due_date: date | None = None
    owner: str | None = None
    status: str | None = None

    def values(self) -> dict[str, str]:
        """Normalised, JSON-safe form used for storage and fingerprints."""
        fields: dict[str, Any] = {
            "due_date": self.due_date.isoformat() if self.due_date else None,
            "owner": self.owner,
            "status": self.status,
        }
        return {name: value for name, value in fields.items() if value is not None}

    @classmethod
    def from_values(cls, values: Mapping[str, str]) -> "RequestedChange":
        due = values.get("due_date")
        return cls(
            due_date=date.fromisoformat(due) if due else None,
            owner=values.get("owner"),
            status=values.get("status"),
        )


@dataclass(frozen=True)
class Assessment:
    warnings: list[str]
    requires_justification: bool


def is_overdue(status: str, due_date: date, business_date: date) -> bool:
    """Open work due strictly before today. Due today is not overdue."""
    return status not in TERMINAL_STATUSES and due_date < business_date


def assess_change(
    record: RecordState,
    change: RequestedChange,
    *,
    business_date: date,
    previous_extensions: int,
    team: Collection[str],
    evidence_kinds: Collection[str],
) -> Assessment:
    """Validate a change and describe its risk, or raise RuleViolation."""
    if not change.values():
        raise RuleViolation("The proposal does not change anything.", code="no_change")
    if record.status in TERMINAL_STATUSES:
        raise RuleViolation(
            f"This record is {record.status} and can no longer be changed.", code="record_terminal"
        )

    warnings: list[str] = []
    requires_justification = False

    if change.due_date is not None:
        _check_due_date(record.due_date, change.due_date, business_date)
        days = (change.due_date - record.due_date).days
        warnings.append(f"Moves the due date {'later' if days > 0 else 'earlier'} by {abs(days)} "
                        f"day{'' if abs(days) == 1 else 's'}.")
        if days > 0 and record.priority == "critical":
            warnings.append("This is a critical-priority record.")
            requires_justification = True
        if days > 0 and previous_extensions >= REPEATED_EXTENSIONS:
            warnings.append(f"The deadline has already been extended {previous_extensions} times.")
            requires_justification = True

    if change.owner is not None:
        if change.owner == record.owner:
            raise RuleViolation("The record already has this owner.", code="no_change")
        if change.owner not in team:
            raise RuleViolation("The new owner is not on this quality team.", code="unknown_owner")

    if change.status is not None:
        _check_transition(record.status, change.status, evidence_kinds)
        if change.status in TERMINAL_STATUSES:
            warnings.append(f"Setting the status to {change.status} is final.")

    return Assessment(warnings, requires_justification)


def _check_due_date(current: date, new: date, business_date: date) -> None:
    if new == current:
        raise RuleViolation("The record already has this due date.", code="no_change")
    if new < business_date:
        raise RuleViolation("The new due date is in the past.", code="due_date_in_past")
    if (new - business_date).days > MAX_DAYS_AHEAD:
        raise RuleViolation("The new due date is over a year away.", code="due_date_too_far")


def _check_transition(current: str, new: str, evidence_kinds: Collection[str]) -> None:
    if new not in ALLOWED_TRANSITIONS[current]:
        raise RuleViolation(
            f"A record cannot move from {current} to {new}.", code="invalid_transition"
        )
    if new == "closed" and "closure_evidence" not in evidence_kinds:
        raise RuleViolation(
            "Closing a record requires linked closure evidence.", code="closure_evidence_required"
        )
