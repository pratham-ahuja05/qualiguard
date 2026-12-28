"""Turns the catalogue into rows, with dates relative to the seed date."""

import uuid
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlalchemy import insert
from sqlalchemy.orm import Session

from qualiguard.models import Activity, QualityRecord, TeamMember
from qualiguard.seed.catalogue import RECORDS, TEAM, Extension, Note, SeedRecord


def seed_workspace(
    session: Session,
    workspace_id: uuid.UUID,
    seed_date: date,
    timezone: ZoneInfo,
    catalogue: Sequence[SeedRecord] = RECORDS,
) -> int:
    records: list[dict[str, Any]] = []
    activities: list[dict[str, Any]] = []
    for seed in catalogue:
        record_id = uuid.uuid4()
        history = _history(seed, seed_date, timezone)
        records.append(
            {
                "id": record_id,
                "workspace_id": workspace_id,
                "record_number": seed.number,
                "record_type": seed.record_type,
                "title": seed.title,
                "description": seed.description,
                "status": seed.status,
                "priority": seed.priority,
                "owner": seed.owner,
                "due_date": seed_date + timedelta(days=seed.due),
                "opened_at": history[0]["occurred_at"],
                "closed_at": history[-1]["occurred_at"] if seed.status == "closed" else None,
                "updated_at": history[-1]["occurred_at"],
            }
        )
        activities += [
            {"workspace_id": workspace_id, "record_id": record_id, **item} for item in history
        ]

    connection = session.connection()  # explicit parent-before-child order
    connection.execute(
        insert(TeamMember),
        [{"workspace_id": workspace_id, "name": n, "job_title": t} for n, t in TEAM.items()],
    )
    connection.execute(insert(QualityRecord), records)
    connection.execute(insert(Activity), activities)
    return len(records)


def _history(seed: SeedRecord, seed_date: date, timezone: ZoneInfo) -> list[dict[str, Any]]:
    """Creation, status changes, extensions and notes, in chronological order."""
    items: list[tuple[int, dict[str, Any]]] = [
        (seed.opened, _entry("created", seed.raised_by, f"Record raised: {seed.title}."))
    ]
    for day, old, new in seed.transitions:
        if new == "closed":
            items.append((day, _entry("closure_evidence", seed.owner, seed.closure_evidence)))
        body = f"Status moved from {old} to {new}.".replace("_", " ")
        items.append((day, _entry("status_change", seed.owner, body, old, new)))
    for event in seed.events:
        if isinstance(event, Note):
            items.append((event.day, _entry(event.kind, event.author, event.text)))
        elif isinstance(event, Extension):
            old = (seed_date + timedelta(days=event.from_due)).isoformat()
            new = (seed_date + timedelta(days=event.to_due)).isoformat()
            items.append(
                (event.day, _entry("due_date_change", seed.owner, event.reason, old, new))
            )
    items.sort(key=lambda item: item[0])  # stable: same-day order is preserved
    history = []
    for position, (day, entry) in enumerate(items):
        moment = datetime.combine(seed_date + timedelta(days=day), time(9), timezone)
        history.append({**entry, "occurred_at": moment + timedelta(minutes=17 * position)})
    return history


def _entry(
    kind: str, author: str, body: str, old: str | None = None, new: str | None = None
) -> dict[str, Any]:
    return {"kind": kind, "author": author, "body": body, "old_value": old, "new_value": new}
