"""Gemini, from Google. Uses GEMINI_API_KEY.

On Google's free tier, Google may use what is sent to improve its products and people
may read it, so the free tier is for trying Knowa out with sample data only.
"""

from __future__ import annotations

import logging
from typing import Any, Optional

from google import genai
from google.genai import errors, types

from app.assistant.client import BUSY, DECLINED, FAILED, OFF, AssistantUnavailable, Call, Tool, Turn
from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "gemini-3.8-flash"


def _send(contents: Any, **config: Any):
    settings = get_settings()
    try:
        client = genai.Client(
            api_key=settings.gemini_api_key,
            vertexai=False,
            http_options=types.HttpOptions(timeout=60_000),
        )
        response = client.models.generate_content(
            model=settings.assistant_model or DEFAULT_MODEL,
            contents=contents,
            config=types.GenerateContentConfig(**config),
        )
    except errors.APIError as e:
        if e.code in (401, 403) or "API key" in (e.message or ""):
            raise AssistantUnavailable(OFF)
        if e.code == 429:
            raise AssistantUnavailable(BUSY)
        logger.warning("Assistant request failed: %s %s", e.code, e.status)
        raise AssistantUnavailable(FAILED)
    except Exception as e:  # the library lets several kinds of network error through
        logger.warning("Assistant request failed: %s", type(e).__name__)
        raise AssistantUnavailable(FAILED)
    if not response.candidates:
        raise AssistantUnavailable(DECLINED)
    reply = response.candidates[0]
    if reply.finish_reason in (
        types.FinishReason.SAFETY,
        types.FinishReason.PROHIBITED_CONTENT,
        types.FinishReason.BLOCKLIST,
        types.FinishReason.SPII,
        types.FinishReason.RECITATION,
    ):
        raise AssistantUnavailable(DECLINED)
    if reply.finish_reason != types.FinishReason.STOP or not reply.content:
        logger.warning("Assistant stopped early: %s", reply.finish_reason)
        raise AssistantUnavailable(FAILED)
    return reply.content


def _config(system: str, effort: str, max_tokens: int) -> dict[str, Any]:
    return {
        "system_instruction": system,
        "max_output_tokens": max_tokens,
        "thinking_config": types.ThinkingConfig(thinking_level=types.ThinkingLevel(effort.upper())),
    }


def _text(content) -> str:
    return "".join(p.text for p in content.parts or [] if p.text and not p.thought).strip()


def write(
    system: str, prompt: str, *, effort: str, max_tokens: int, schema: Optional[dict[str, Any]]
) -> str:
    config = _config(system, effort, max_tokens)
    if schema:
        config |= {"response_mime_type": "application/json", "response_json_schema": schema}
    return _text(_send(prompt, **config))


class Chat:
    def __init__(self, system: str, tools: list[Tool], *, effort: str, max_tokens: int):
        self.config = _config(system, effort, max_tokens) | {
            "tools": [
                types.Tool(
                    function_declarations=[
                        types.FunctionDeclaration(
                            name=t.name, description=t.description, parameters_json_schema=t.schema
                        )
                        for t in tools
                    ]
                )
            ],
            "automatic_function_calling": types.AutomaticFunctionCallingConfig(disable=True),
        }
        self.contents: list[types.Content] = []

    def _next(self, content: types.Content) -> Turn:
        self.contents.append(content)
        reply = _send(self.contents, **self.config)
        self.contents.append(reply)  # kept whole: it carries signatures that have to go back
        calls = [
            Call(p.function_call.id, p.function_call.name or "", dict(p.function_call.args or {}))
            for p in reply.parts or []
            if p.function_call
        ]
        return Turn(_text(reply), calls)

    def ask(self, text: str) -> Turn:
        return self._next(types.Content(role="user", parts=[types.Part(text=text)]))

    def answer(self, results: list[tuple[Call, dict[str, Any], bool]]) -> Turn:
        return self._next(
            types.Content(
                role="tool",
                parts=[
                    types.Part(
                        function_response=types.FunctionResponse(
                            id=call.id, name=call.name, response={"error" if failed else "result": result}
                        )
                    )
                    for call, result, failed in results
                ],
            )
        )
