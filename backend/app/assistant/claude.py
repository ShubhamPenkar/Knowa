"""Claude, from Anthropic. Uses ANTHROPIC_API_KEY or an `ant auth login` sign-in."""

from __future__ import annotations

import json
import logging
from typing import Any, Optional

import anthropic

from app.assistant.client import BUSY, DECLINED, FAILED, OFF, AssistantUnavailable, Call, Tool, Turn
from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_MODEL = "claude-opus-5-5"


def _send(**request: Any):
    try:
        client = anthropic.Anthropic(timeout=60.0)
        response = client.beta.messages.create(
            model=get_settings().assistant_model or DEFAULT_MODEL,
            # If the model declines, the API retries on a suitable model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
            **request,
        )
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.CredentialsError):
        raise AssistantUnavailable(OFF)
    except TypeError as e:
        # With no key or sign-in at all, the SDK refuses to build the request
        logger.info("Assistant has no credentials: %s", e)
        raise AssistantUnavailable(OFF)
    except anthropic.RateLimitError:
        raise AssistantUnavailable(BUSY)
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
        logger.warning("Assistant request failed: %s", e)
        raise AssistantUnavailable(FAILED)
    if response.stop_reason == "refusal":
        raise AssistantUnavailable(DECLINED)
    if response.stop_reason == "max_tokens":
        raise AssistantUnavailable(FAILED)  # half an answer, or half a tool call
    return response


def _text(response) -> str:
    return "".join(b.text for b in response.content if b.type == "text").strip()


def write(
    system: str, prompt: str, *, effort: str, max_tokens: int, schema: Optional[dict[str, Any]]
) -> str:
    return _text(
        _send(
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort}
            | ({"format": {"type": "json_schema", "schema": schema}} if schema else {}),
        )
    )


class Chat:
    def __init__(self, system: str, tools: list[Tool], *, effort: str, max_tokens: int):
        self.request = {
            "max_tokens": max_tokens,
            "system": system,
            "output_config": {"effort": effort},
            "tools": [
                {"name": t.name, "description": t.description, "input_schema": t.schema, "strict": True}
                for t in tools
            ],
        }
        self.messages: list[dict[str, Any]] = []

    def _next(self, content: Any) -> Turn:
        self.messages.append({"role": "user", "content": content})
        response = _send(messages=self.messages, **self.request)
        # Kept whole: the thinking in it has to go back unchanged
        self.messages.append({"role": "assistant", "content": response.content})
        calls = [Call(b.id, b.name, dict(b.input or {})) for b in response.content if b.type == "tool_use"]
        return Turn(_text(response), calls)

    def ask(self, text: str) -> Turn:
        return self._next(text)

    def answer(self, results: list[tuple[Call, dict[str, Any], bool]]) -> Turn:
        return self._next(
            [
                {
                    "type": "tool_result",
                    "tool_use_id": call.id,
                    "content": json.dumps(result, ensure_ascii=False),
                    "is_error": failed,
                }
                for call, result, failed in results
            ]
        )
