"""Where the agent reports each step. Every event is saved before anyone can see it."""

from typing import Any, Protocol


class Journal(Protocol):
    async def emit(self, event_type: str, **data: Any) -> None:
        """Append one event, or raise RunLost if this run no longer owns its lease."""

    async def issue_operation(self) -> str:
        """Commit an operation key for one proposal and return it."""

    async def allow_model_call(self) -> bool:
        """Use one unit of the global daily model-call limit."""

    async def record_tokens(self, amount: int) -> None: ...


class RunLost(Exception):
    """The run was marked interrupted elsewhere, so this worker must stop writing."""
