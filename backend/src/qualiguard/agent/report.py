"""Turns the model's answer into something safe to show.

The model may write explanations. Code decides which citations are real, adds
the source text itself, flags gaps, and states what was and was not changed.
"""

import json
import re
import uuid
from dataclasses import dataclass, field
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError

from qualiguard.contracts import ActivityEntry, RecordDetails, RecordSummary
from qualiguard.domain.intent import Intent

ReasonStatus = Literal["documented", "missing", "contradictory", "not_applicable"]

# "I moved the dates" or "the due dates have been updated": only a human can do that.
_CLAIMS_APPLIED = re.compile(
    r"\b(?:i|we)(?:'ve| have)?\s+(?:now\s+|successfully\s+)?"
    r"(?:moved|updated|changed|closed|reassigned|applied|extended|set|cancelled)\b"
    r"|\b(?:has|have|was|were)\s+(?:now\s+|all\s+)?(?:been\s+)?(?:successfully\s+)?"
    r"(?:moved|updated|changed|closed|reassigned|applied)\b",
    re.I,
)

# Models repeat entry IDs in their prose. The linked sources already show them properly.
_ENTRY_ID = (r"(?:\b(?:activity|entry|note)(?:[ _]id)?:?\s+)?"
             r"\b[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\b")
_BRACKETED_IDS = re.compile(
    rf"\s*[(\[]\s*{_ENTRY_ID}(?:\s*(?:,|;|and)\s*{_ENTRY_ID})*\s*[)\]]", re.I
)
_BARE_ID = re.compile(_ENTRY_ID, re.I)


class ModelFinding(BaseModel):
    model_config = ConfigDict(extra="ignore")
    record_number: str = Field(max_length=20)
    reason_status: ReasonStatus
    explanation: str = Field(max_length=2000)
    evidence_ids: list[str] = Field(default=[], max_length=30)


class ModelAnswer(BaseModel):
    model_config = ConfigDict(extra="ignore")
    summary: str = Field(max_length=3000)
    findings: list[ModelFinding] = Field(default=[], max_length=50)
    clarification_question: str | None = Field(default=None, max_length=500)


@dataclass
class Observations:
    """Everything this run actually read or did. Citations are checked against it."""

    summaries: dict[str, RecordSummary] = field(default_factory=dict)
    records: dict[str, RecordDetails] = field(default_factory=dict)
    entries: dict[uuid.UUID, ActivityEntry] = field(default_factory=dict)
    history_read: set[str] = field(default_factory=set)
    open_pages: dict[str, int] = field(default_factory=dict)
    failed_reads: int = 0
    proposed: dict[str, str] = field(default_factory=dict)
    uncertain: list[str] = field(default_factory=list)
    refused: dict[str, str] = field(default_factory=dict)

    def evidence_for(self, record_number: str, ids: list[str]) -> list[ActivityEntry]:
        found = []
        for raw in dict.fromkeys(ids):
            try:
                entry = self.entries.get(uuid.UUID(raw))
            except ValueError:
                entry = None
            if entry is not None and entry.record_number == record_number:
                found.append(entry)
        return found


def parse_answer(text: str) -> ModelAnswer | None:
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        return None
    try:
        return ModelAnswer.model_validate(json.loads(text[start:end + 1]))
    except (ValueError, ValidationError):
        return None


def _readable(text: str) -> str:
    return _BARE_ID.sub("a history entry", _BRACKETED_IDS.sub("", text))


def build_report(answer: ModelAnswer | None, seen: Observations, intent: Intent) -> dict[str, Any]:
    notices: list[str] = []
    findings = []
    for finding in answer.findings if answer else []:
        if finding.record_number not in seen.records:
            notices.append(f"An explanation for {finding.record_number[:20]} was removed because "
                           "that record was not read.")
            continue
        findings.append(_check_finding(finding, seen))

    summary = "The investigation ended without a usable answer."
    if answer:
        summary = _readable(answer.summary)
    if intent.kind == "change" and _CLAIMS_APPLIED.search(summary):
        summary = "The matching records were reviewed."
        notices.append("The model's summary was replaced because it described a change as done.")

    if seen.open_pages:
        notices.append("Incomplete search: more results exist than were read.")
    if seen.failed_reads:
        notices.append(f"Incomplete search: {seen.failed_reads} read "
                       f"step{'' if seen.failed_reads == 1 else 's'} failed. "
                       "Ask again in a minute for the full answer.")
    notices += [f"No proposal for {number}: {reason}" for number, reason in seen.refused.items()
                if number not in seen.proposed]
    if intent.kind == "change":
        handled = seen.proposed.keys() | seen.refused.keys() | set(seen.uncertain)
        skipped = [n for n, r in sorted((seen.summaries | seen.records).items())
                   if n not in handled and _selected(intent, r)]
        if skipped:
            notices.append("Matching records without a proposal: " + ", ".join(skipped) + ".")
    if seen.uncertain:
        notices.append("It is unknown whether a proposal was saved for "
                       + ", ".join(seen.uncertain) + ". Check the approval inbox.")
    return {
        "summary": summary,
        "outcome": _outcome(intent, seen),
        "findings": findings,
        "notices": notices,
        "question": answer.clarification_question if answer else None,
    }


def _selected(intent: Intent, record: RecordSummary) -> bool:
    return intent.selector.matches(
        record_number=record.record_number,
        record_type=record.record_type,
        is_overdue=record.is_overdue,
        priority=record.priority,
    )


def _outcome(intent: Intent, seen: Observations) -> str:
    """Written by code, so it is true whatever the model said.

    It is stored, so it describes only what the agent did. How many proposals
    still wait for a decision changes later, and the UI counts that live.
    """
    if intent.kind != "change":
        return "Read-only request. No changes were proposed."
    count = len(seen.proposed)
    if not count:
        return "No changes were proposed. No record has been changed."
    return f"The agent saved {count} proposal{'' if count == 1 else 's'} and changed no records."


def _check_finding(finding: ModelFinding, seen: Observations) -> dict[str, Any]:
    record = seen.records[finding.record_number]
    evidence = seen.evidence_for(finding.record_number, finding.evidence_ids)
    flags = []
    removed = len(set(finding.evidence_ids)) - len(evidence)
    if removed:
        flags.append(f"{removed} citation{'' if removed == 1 else 's'} removed: not found in this "
                     "record's history.")
    if finding.record_number not in seen.history_read:
        flags.append("The history of this record was not read.")
    if finding.reason_status == "documented" and not evidence:
        flags.append("No source supports this explanation.")
    if finding.reason_status == "contradictory" and len(evidence) < 2:
        flags.append("A conflict was reported without two sources.")
    return {
        "record_number": record.record_number,
        "title": record.title,
        "due_date": record.due_date.isoformat(),
        "reason_status": finding.reason_status,
        "explanation": _readable(finding.explanation),
        "flags": flags,
        "evidence": [entry.model_dump(mode="json") for entry in evidence],
    }
