"""Google Gemini adapter. The API key stays in this process."""

import httpx2
from google import genai
from google.genai import errors, types

from qualiguard.agent.model import Conversation, ModelError, ModelReply, ToolCall


class GeminiModel:
    def __init__(
        self,
        api_key: str,
        model: str,
        *,
        timeout_seconds: float,
        max_output_tokens: int,
        base_url: str | None = None,
    ) -> None:
        self._model = model
        self._max_output_tokens = max_output_tokens
        self._client = genai.Client(
            api_key=api_key,
            http_options=types.HttpOptions(
                base_url=base_url,
                timeout=int(timeout_seconds * 1000),
                # The agent loop owns retries, so every request is counted.
                retry_options=types.HttpRetryOptions(attempts=1),
            ),
        )

    async def generate(self, conversation: Conversation) -> ModelReply:
        config = types.GenerateContentConfig(
            system_instruction=conversation.instructions,
            max_output_tokens=self._max_output_tokens,
            tools=[types.Tool(function_declarations=[
                types.FunctionDeclaration(
                    name=tool.name,
                    description=tool.description,
                    parameters_json_schema=tool.schema,
                )
                for tool in conversation.tools
            ])],
            automatic_function_calling=types.AutomaticFunctionCallingConfig(disable=True),
        )
        try:
            response = await self._client.aio.models.generate_content(
                model=self._model, contents=_contents(conversation), config=config
            )
        except errors.APIError as error:
            raise _translate(error) from error
        except httpx2.HTTPError as error:
            raise ModelError(
                "model_unavailable", "The AI model could not be reached.", retryable=True
            ) from error
        return _reply(response)


def _contents(conversation: Conversation) -> list[types.Content]:
    contents = [types.Content(role="user", parts=[types.Part(text=conversation.request)])]
    for turn in conversation.turns:
        if isinstance(turn, ModelReply):
            contents.append(turn.raw)  # keeps the provider's thought signatures intact
        elif isinstance(turn, str):
            contents.append(types.Content(role="user", parts=[types.Part(text=turn)]))
        else:
            contents.append(types.Content(role="user", parts=[
                types.Part(function_response=types.FunctionResponse(
                    id=outcome.call.id if not outcome.call.id.startswith("local-") else None,
                    name=outcome.call.name,
                    response={"result" if outcome.ok else "error": outcome.content},
                ))
                for outcome in turn
            ]))
    return contents


def _reply(response: types.GenerateContentResponse) -> ModelReply:
    candidate = response.candidates[0] if response.candidates else None
    if candidate is None or candidate.content is None or not candidate.content.parts:
        reason = candidate.finish_reason.name if candidate and candidate.finish_reason else "NONE"
        if reason == "MALFORMED_FUNCTION_CALL":
            return ModelReply(raw=types.Content(role="model", parts=[types.Part(text="")]))
        raise ModelError("model_no_answer", f"The AI model returned no answer ({reason}).")
    calls, text = [], []
    for index, part in enumerate(candidate.content.parts):
        if part.function_call and part.function_call.name:
            calls.append(ToolCall(
                id=part.function_call.id or f"local-{index}",
                name=part.function_call.name,
                arguments=dict(part.function_call.args or {}),
            ))
        elif part.text and not part.thought:  # private reasoning is never kept
            text.append(part.text)
    usage = response.usage_metadata
    return ModelReply(
        text="".join(text),
        calls=tuple(calls),
        input_tokens=(usage.prompt_token_count or 0) if usage else 0,
        output_tokens=((usage.candidates_token_count or 0) + (usage.thoughts_token_count or 0))
        if usage else 0,
        raw=candidate.content,
    )


def _translate(error: errors.APIError) -> ModelError:
    # Provider messages can contain account details, so they are not passed on.
    if error.code == 429:
        return ModelError("model_quota", "The AI model's usage limit has been reached. "
                                         "Try again later.")
    if error.code >= 500:
        return ModelError("model_unavailable", "The AI model is temporarily unavailable.",
                          retryable=True)
    return ModelError("model_rejected", f"The AI model refused the request (HTTP {error.code}). "
                                        "Check the server's model settings.")
