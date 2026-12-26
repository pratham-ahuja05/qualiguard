"""Operator check for a live model. Costs a few requests; run it deliberately.

  python -m qualiguard.ops.check_model list    models this key can use
  python -m qualiguard.ops.check_model smoke   one bounded tool-calling request
"""

import asyncio
import os
import sys

from google import genai
from google.genai import errors

from qualiguard.agent.gemini import GeminiModel
from qualiguard.agent.loop import INSTRUCTIONS
from qualiguard.agent.model import Conversation, ModelError, ToolSpec
from qualiguard.domain.intent import Intent


def list_models(api_key: str) -> None:
    client = genai.Client(api_key=api_key)  # keep a reference: it closes when collected
    for model in client.models.list():
        if "generateContent" in (model.supported_actions or []):
            print((model.name or "").removeprefix("models/"))


async def smoke(api_key: str, name: str) -> None:
    schema = {"type": "object", "properties": {"overdue_only": {"type": "boolean"}}}
    model = GeminiModel(api_key, name, timeout_seconds=45, max_output_tokens=1024)
    reply = await model.generate(
        Conversation(
            INSTRUCTIONS,
            "Find overdue corrective actions.",
            Intent("read"),
            [ToolSpec("search_records", "Find quality records.", schema)],
        )
    )
    print(f"Model {name}: {len(reply.calls)} tool calls, "
          f"{reply.input_tokens + reply.output_tokens} tokens")
    if not reply.calls:
        sys.exit("The model answered without calling the tool.")


if __name__ == "__main__":
    key = os.environ.get("GEMINI_API_KEY")
    if not key:
        sys.exit("GEMINI_API_KEY is not set.")
    try:
        if sys.argv[1:] == ["list"]:
            list_models(key)
        elif sys.argv[1:] == ["smoke"]:
            asyncio.run(smoke(key, os.environ["GEMINI_MODEL"]))
        else:
            sys.exit(__doc__)
    except KeyError:
        sys.exit("GEMINI_MODEL is not set.")
    except (ModelError, errors.APIError) as error:
        sys.exit(f"Failed: {error.message}")
