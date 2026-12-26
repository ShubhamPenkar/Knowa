"""The one door to an AI service. Claude and Gemini behave the same from here on."""

from __future__ import annotations

import importlib.util
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Literal, Optional, Protocol

from app.config import get_settings

logger = logging.getLogger(__name__)

OFF = "AI help isn't set up yet. Whoever runs Knowa can turn it on by adding a key for Claude or Gemini."
FAILED = "AI help couldn't answer just now. Please try again in a minute."
BUSY = "AI help is busy, or today's free use has run out. Please try again later."
DECLINED = "AI help can't write this one. Please write it yourself."

Effort = Literal["low", "medium", "high"]


class AssistantUnavailable(Exception):
    """Raised with a sentence the owner can read. ``spent``: the service already did some work."""

    spent = False


@dataclass
class Tool:
    name: str
    description: str
    schema: dict[str, Any]


@dataclass
class Call:
    id: Optional[str]
    name: str
    args: dict[str, Any]


@dataclass
class Turn:
    text: str
    calls: list[Call] = field(default_factory=list)


class Chat(Protocol):
    """A conversation in which the AI may ask for tools."""

    def ask(self, text: str) -> Turn: ...

    def answer(self, results: list[tuple[Call, dict[str, Any], bool]]) -> Turn:
        """Give back what each call returned. The last item says whether it was an error."""
        ...


def _service():
    """The chosen service's module. Chosen by a setting, never by which key happens to exist."""
    if get_settings().assistant_provider == "gemini":
        from app.assistant import gemini

        return gemini
    from app.assistant import claude

    return claude


def available() -> bool:
    settings = get_settings()
    if not settings.assistant_enabled:
        return False
    if settings.assistant_provider == "gemini":
        return bool(settings.gemini_api_key) and importlib.util.find_spec("google.genai") is not None
    return importlib.util.find_spec("anthropic") is not None


def write(
    system: str,
    prompt: str,
    *,
    effort: Effort = "low",
    max_tokens: int = 4000,
    schema: Optional[dict[str, Any]] = None,
) -> Any:
    """Send one request and return the text (or, with a schema, the parsed JSON).

    Raises AssistantUnavailable with a sentence the owner can read.
    """
    if not available():
        raise AssistantUnavailable(OFF)
    text = _service().write(system, prompt, effort=effort, max_tokens=max_tokens, schema=schema)
    if not text:
        raise AssistantUnavailable(FAILED)
    if schema is None:
        return text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Assistant returned text that isn't JSON")
        raise AssistantUnavailable(FAILED)


def open_chat(system: str, tools: list[Tool], *, effort: Effort = "medium", max_tokens: int = 8000) -> Chat:
    if not available():
        raise AssistantUnavailable(OFF)
    return _service().Chat(system, tools, effort=effort, max_tokens=max_tokens)
