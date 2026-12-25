"""A deterministic stand-in for local use and tests. It is not AI, and the UI says so.

It follows a fixed plan and finds reasons with simple keyword matching.
"""

import asyncio
import json
import re
from typing import Any

from qualiguard.agent.model import Conversation, ModelReply, ToolCall, ToolOutcome

BATCH = 10
_DELAY_WORDS = re.compile(
    r"\b(?:delay\w*|late|waiting|slipped|missed|cannot|rescheduled|more time|sent again)\b", re.I
)


class FakeModel:
    def __init__(self, delay_seconds: float = 0) -> None:
        self._delay = delay_seconds

    async def generate(self, conversation: Conversation) -> ModelReply:
        await asyncio.sleep(self._delay)
        outcomes = [o for turn in conversation.turns if isinstance(turn, list) for o in turn]
        done = {outcome.call.name for outcome in outcomes}
        selector, intent = conversation.intent.selector, conversation.intent
        turn = len(conversation.turns)

        if not outcomes:
            if selector.record_numbers:
                return _calls(turn, *_reads(list(selector.record_numbers)))
            if selector.is_empty:
                return _answer("The test model needs a record number or a type of record, such as "
                               "overdue corrective actions.", [])
            arguments: dict[str, Any] = {"overdue_only": selector.overdue_only, "limit": 50}
            if len(selector.record_types) == 1:
                arguments["record_type"] = selector.record_types[0]
            if selector.priority:
                arguments["priority"] = selector.priority
            return _calls(turn, ("search_records", arguments))

        if "get_record" not in done:
            numbers = [r["record_number"] for o in outcomes if o.ok for r in o.content["records"]]
            if not numbers:
                return _answer("No matching records were found.", [])
            return _calls(turn, *_reads(numbers))

        records = [r for o in _ok(outcomes, "get_record") for r in o.content["records"]]
        entries = [e for o in _ok(outcomes, "search_activity") for e in o.content["entries"]]
        findings = [_finding(record, entries) for record in records]
        if intent.kind == "change" and "propose_update" not in done and records:
            return _calls(turn, *[
                ("propose_update", {
                    "record_number": record["record_number"],
                    "observed_version": record["version"],
                    "changes": {intent.field: intent.value},
                    "reason": finding["explanation"],
                    "evidence_ids": finding["evidence_ids"],
                })
                for record, finding in zip(records, findings, strict=True)
                if record["record_number"] not in selector.excluded_numbers
            ])
        return _answer(f"Reviewed {len(records)} record{'' if len(records) == 1 else 's'}.",
                       findings)


def _ok(outcomes: list[ToolOutcome], name: str) -> list[ToolOutcome]:
    return [o for o in outcomes if o.ok and o.call.name == name]


def _reads(numbers: list[str]) -> list[tuple[str, dict[str, Any]]]:
    batches = [numbers[i:i + BATCH] for i in range(0, len(numbers), BATCH)]
    return [(tool, {"record_numbers": batch})
            for batch in batches for tool in ("get_record", "search_activity")]


def _calls(turn: int, *calls: tuple[str, dict[str, Any]]) -> ModelReply:
    return ModelReply(calls=tuple(
        ToolCall(f"call-{turn}-{index}", name, arguments)
        for index, (name, arguments) in enumerate(calls, start=1)
    ))


def _answer(summary: str, findings: list[dict[str, Any]]) -> ModelReply:
    return ModelReply(text=json.dumps({"summary": summary, "findings": findings}))


def _finding(record: dict[str, Any], entries: list[dict[str, Any]]) -> dict[str, Any]:
    number = record["record_number"]
    notes = [e for e in entries if e["record_number"] == number and e["kind"] == "note"
             and _DELAY_WORDS.search(e["text"])]
    if not notes:
        status, explanation = "missing", "No reason for a delay is recorded."
    elif len({note["author"] for note in notes}) > 1:
        status = "contradictory"
        explanation = "The history gives conflicting reasons: " + " / ".join(
            f"{note['author']}: {note['text']}" for note in notes)
    else:
        status, explanation = "documented", notes[-1]["text"]
    return {
        "record_number": number,
        "reason_status": status,
        "explanation": explanation,
        "evidence_ids": [note["activity_id"] for note in notes],
    }
