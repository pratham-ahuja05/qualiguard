"""What the agent needs from a language model, independent of any provider."""

from dataclasses import dataclass, field
from typing import Any, Protocol

from qualiguard.domain.intent import Intent


@dataclass(frozen=True)
class ToolSpec:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass(frozen=True)
class ToolCall:
    id: str
    name: str
    arguments: dict[str, Any]


@dataclass(frozen=True)
class ToolOutcome:
    call: ToolCall
    ok: bool
    content: dict[str, Any]


@dataclass(frozen=True)
class ModelReply:
    text: str = ""
    calls: tuple[ToolCall, ...] = ()
    input_tokens: int = 0
    output_tokens: int = 0
    raw: Any = None  # provider message, replayed unchanged on the next turn


Turn = str | ModelReply | list[ToolOutcome]


@dataclass
class Conversation:
    instructions: str
    request: str
    intent: Intent
    tools: list[ToolSpec]
    turns: list[Turn] = field(default_factory=list)


class ModelError(Exception):
    """A provider failure with a message that is safe to show."""

    def __init__(self, code: str, message: str, *, retryable: bool = False) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.retryable = retryable


class Model(Protocol):
    async def generate(self, conversation: Conversation) -> ModelReply: ...
