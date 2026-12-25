"""Decides what the user asked for, in trusted code and from the user's words only.

Text stored in quality records is never passed to this module, so a note cannot
authorise a change. When a request is unclear the answer is a question, never a
guess. The patterns are deliberately narrow: an unrecognised phrasing is treated
as read-only, which is the safe direction to be wrong in.
"""

import re
from collections.abc import Collection, Sequence
from dataclasses import asdict, dataclass
from datetime import date
from typing import Any, Literal

from qualiguard.domain.rules import MAX_DAYS_AHEAD

MONTHS = {
    name: number
    for number, names in enumerate(
        ["january jan", "february feb", "march mar", "april apr", "may", "june jun", "july jul",
         "august aug", "september sept sep", "october oct", "november nov", "december dec"],
        start=1,
    )
    for name in names.split()
}
_MONTH = "(" + "|".join(sorted(MONTHS, key=len, reverse=True)) + r")\.?"
_DAY = r"(\d{1,2})(?:st|nd|rd|th)?"
_YEAR = r"(?:,?\s+(\d{4}))?"
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_MONTH_FIRST = re.compile(rf"\b{_MONTH}\s+{_DAY}\b{_YEAR}\b", re.I)
_DAY_FIRST = re.compile(rf"\b{_DAY}\s+(?:of\s+)?{_MONTH}{_YEAR}\b", re.I)
_NUMERIC_DATE = re.compile(r"\b\d{1,2}[/.]\d{1,2}(?:[/.]\d{2,4})?\b")

_NUMBER = re.compile(r"\b(CA|NC|SI|AF)[-\s]?(\d{4})\b", re.I)
_EXCEPT = re.compile(r"\b(?:except(?:\s+for)?|excluding|but not|other than|apart from)\b[^.;!?]*",
                     re.I)
_CLAUSE = re.compile(r"[.;!?](?=\s|$)|\n|,?\s+but\s+(?!not\b)", re.I)
_NEGATION = re.compile(r"\b(?:do not|don'?t|never|without|no need to|not to)\b", re.I)
_HYPOTHETICAL = re.compile(
    r"\b(?:should|would|could)\s+(?:we|i|it|they)\b|\bwhat (?:if|happens|would)\b"
    r"|\bhow (?:do|can|would) (?:i|we)\b|\bis it (?:ok|okay|safe)\b|\bcan (?:i|we)\b",
    re.I,
)
# A verb counts only where a command can start, so "due to close" is not a request.
_START = (
    r"(?:^|,|\band\b|\bthen\b|\balso\b|\bplease\b|\b(?:can|could|will|would) you\b"
    r"|\b(?:want|like|need)(?:\s+you)?\s+to\b|\bgo ahead and\b)\s*(?:then|also|please|just|now)?\s*"
)
_DATE_VERB = re.compile(
    _START + r"(move|change|set|push|extend|reschedule|update|postpone|shift|bring)\b", re.I
)
_OWNER_VERB = re.compile(_START + r"(assign|reassign|transfer|change|set|update|give|hand)\b", re.I)
_STATUS_VERB = re.compile(_START + r"(mark|set|change|move|update)\b", re.I)
_CLOSE_VERB = re.compile(_START + r"(close|cancel)\b(?!\s+to\b)", re.I)
_DUE = re.compile(r"\b(?:due|deadlines?)\b", re.I)
_OWNER = re.compile(r"\bowner(?:ship)?s?\b", re.I)
_STATUS_VALUE = re.compile(
    r"\b(?:to|as)\s+(open|in progress|pending verification|closed|cancelled|canceled)\b", re.I
)
_TYPES = {
    "corrective_action": r"\bcorrective actions?\b|\bcapas?\b",
    "nonconformance": r"\bnon-?conformances?\b|\bncrs?\b",
    "supplier_issue": r"\bsupplier issues?\b",
    "audit_finding": r"\baudit findings?\b",
}
FIELD_NAMES = {"due_date": "due date", "owner": "owner", "status": "status"}


@dataclass(frozen=True)
class Selector:
    """Which records the user named. A proposal outside it is refused."""

    record_numbers: tuple[str, ...] = ()
    excluded_numbers: tuple[str, ...] = ()
    record_types: tuple[str, ...] = ()
    overdue_only: bool = False
    priority: str | None = None

    @property
    def is_empty(self) -> bool:
        return not (self.record_numbers or self.record_types or self.overdue_only or self.priority)

    def matches(
        self, *, record_number: str, record_type: str, is_overdue: bool, priority: str
    ) -> bool:
        if record_number in self.excluded_numbers:
            return False
        if self.record_numbers:
            return record_number in self.record_numbers
        return (
            not self.is_empty
            and (not self.record_types or record_type in self.record_types)
            and (not self.overdue_only or is_overdue)
            and (self.priority is None or priority == self.priority)
        )


@dataclass(frozen=True)
class Intent:
    kind: Literal["read", "change", "clarify"]
    selector: Selector = Selector()
    field: str | None = None
    value: str | None = None
    note: str | None = None  # an assumption the reviewer must see
    question: str | None = None

    def to_json(self) -> dict[str, Any]:
        return asdict(self)


def parse_intent(
    text: str, *, today: date, team: Collection[str], clarifications: Sequence[str] = ()
) -> Intent:
    """Classify a request. `clarifications` are the user's own later answers."""
    whole = " ".join([text.strip().rstrip(".!?"), *clarifications]) if clarifications else text
    excluded = _numbers(" ".join(_EXCEPT.findall(whole)))
    remaining = _EXCEPT.sub(" ", whole)

    active: list[str] = []
    negated_change = False
    for clause in filter(None, (part.strip() for part in _CLAUSE.split(remaining))):
        negation = _NEGATION.search(clause)
        if negation:
            # Only what follows "don't" is negated; an earlier command still counts.
            before, after = clause[: negation.start()].strip(" ,"), clause[negation.end():]
            before = re.sub(r"\band$", "", before).strip(" ,")
            named = _numbers(after)
            excluded += named
            negated_change = negated_change or not named
            clause = before
        if clause:
            active.append(clause)

    body = ". ".join(active)
    selector = _selector(body, excluded)
    commands = [clause for clause in active if not _HYPOTHETICAL.search(clause)]
    found = [change for clause in commands for change in _changes(clause)]
    if not found:
        return Intent("read", selector)
    if negated_change:
        return _ask(selector, "You asked for a change and also said not to change something. "
                              "Which records should change, and which should stay as they are?")
    fields = {field for field, _ in found}
    if len(fields) > 1:
        return _ask(selector, "Please ask for one kind of change at a time: due date, owner or "
                              "status.")

    field, segment = found[0]
    named = _numbers(segment)
    if named and len(found) == 1:
        # "Explain CA-1001 and move CA-1002": only the command's own records may change.
        selector = Selector(record_numbers=named, excluded_numbers=selector.excluded_numbers)
    if selector.is_empty:
        return _ask(selector, "Which records should change? Give record numbers, such as CA-1001, "
                              "or a group, such as overdue corrective actions.")
    if field == "due_date":
        return _due_date_intent(selector, [s for _, s in found], clarifications, today)
    if field == "owner":
        return _owner_intent(selector, segment + " " + " ".join(clarifications), team)
    return _status_intent(selector, [s for _, s in found])


def _ask(selector: Selector, question: str) -> Intent:
    return Intent("clarify", selector, question=question)


def _numbers(text: str) -> tuple[str, ...]:
    return tuple(dict.fromkeys(f"{a.upper()}-{b}" for a, b in _NUMBER.findall(text)))


def _selector(text: str, excluded: tuple[str, ...]) -> Selector:
    priority = re.search(
        r"\b(critical|high|medium|low)(?:[- ]priority)\b|\b(critical)\b", text, re.I
    )
    return Selector(
        record_numbers=tuple(n for n in _numbers(text) if n not in excluded),
        excluded_numbers=tuple(dict.fromkeys(excluded)),
        record_types=tuple(name for name, p in _TYPES.items() if re.search(p, text, re.I)),
        overdue_only=bool(re.search(r"\boverdue\b|\bpast due\b", text, re.I)),
        priority=(priority.group(1) or priority.group(2)).lower() if priority else None,
    )


def _changes(clause: str) -> list[tuple[str, str]]:
    """(field, text from the verb onwards) for the command in this clause, if any."""
    close = _CLOSE_VERB.search(clause)
    if close:
        return [("status", clause[close.start(1):])]
    changes = []
    status = _STATUS_VERB.search(clause)
    if status and _STATUS_VALUE.search(clause, status.start(1)):
        changes.append(("status", clause[status.start(1):]))
    owner = _OWNER_VERB.search(clause)
    if owner and (
        _OWNER.search(clause, owner.start(1))
        or owner.group(1).lower() in ("assign", "reassign", "transfer", "hand")
    ):
        changes.append(("owner", clause[owner.start(1):]))
    due = _DATE_VERB.search(clause)
    if due:
        segment = clause[due.start(1):]
        verb = due.group(1).lower()
        dated = bool(_dates(segment)) or bool(_NUMERIC_DATE.search(segment))
        if _DUE.search(segment) or dated or verb in ("extend", "postpone", "reschedule"):
            changes.append(("due_date", segment))
    return changes


def _dates(text: str) -> list[tuple[int | None, int, int]]:
    """(year or None, month, day) for every date written out unambiguously."""
    found = [(int(y), int(m), int(d)) for y, m, d in _ISO_DATE.findall(text)]
    found += [(int(y) if y else None, MONTHS[m.lower()], int(d))
              for m, d, y in _MONTH_FIRST.findall(text)]
    found += [(int(y) if y else None, MONTHS[m.lower()], int(d))
              for d, m, y in _DAY_FIRST.findall(text)]
    return list(dict.fromkeys(found))


def _due_date_intent(
    selector: Selector, segments: Sequence[str], clarifications: Sequence[str], today: date
) -> Intent:
    dates = _dates(" ".join(segments))
    for answer in clarifications:  # the latest explicit answer wins
        dates = _dates(answer) or dates
    if not dates:
        return _ask(selector, "What exact due date do you want? Please write it like "
                              "15 January 2027.")
    if len(dates) > 1:
        return _ask(selector, "I found more than one date. Which single due date should I use?")
    year, month, day = dates[0]
    try:
        value = date(year or today.year, month, day)
        if year is None and value < today:
            value = date(today.year + 1, month, day)
    except ValueError:
        return _ask(selector, "That date does not exist in the calendar. Which date do you want?")
    if value < today:
        return _ask(selector, f"{_long(value)} is in the past. Which date do you want?")
    if (value - today).days > MAX_DAYS_AHEAD:
        return _ask(selector, f"{_long(value)} is over a year away. Which date do you want?")
    note = None
    if year is None:
        note = (f"No year was given, so {_long(value)} was assumed because it is the next "
                "occurrence.")
    return Intent("change", selector, "due_date", value.isoformat(), note)


def _owner_intent(selector: Selector, segment: str, team: Collection[str]) -> Intent:
    after = segment.lower().rsplit(" to ", 1)[-1]
    matches = {
        name for name in team
        if name.lower() in after or re.search(rf"\b{re.escape(name.split()[0].lower())}\b", after)
    }
    if len(matches) != 1:
        return _ask(selector, "Who should be the new owner? Choose one of: "
                              + ", ".join(sorted(team)) + ".")
    return Intent("change", selector, "owner", matches.pop())


def _status_intent(selector: Selector, segments: Sequence[str]) -> Intent:
    values = set()
    for segment in segments:
        verb = segment.split()[0].lower()
        stated = _STATUS_VALUE.search(segment)
        if verb in ("close", "cancel"):
            values.add("closed" if verb == "close" else "cancelled")
        elif stated:
            values.add(stated.group(1).lower().replace("canceled", "cancelled").replace(" ", "_"))
    if len(values) != 1:
        return _ask(selector, "Which single status do you want?")
    return Intent("change", selector, "status", values.pop())


def _long(value: date) -> str:
    return f"{value.day} {value:%B %Y}"
