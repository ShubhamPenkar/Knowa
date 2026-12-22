"""The one place Knowa talks to Claude."""

from __future__ import annotations

import logging
import json
from typing import Any, Literal, Optional

from app.config import get_settings

logger = logging.getLogger(__name__)

OFF = "AI help isn't set up yet. Whoever runs Knowa can turn it on by adding an Anthropic API key."
FAILED = "AI help couldn't answer just now. Please try again in a minute."


class AssistantUnavailable(Exception):
    """Raised with a sentence the owner can read."""


def available() -> bool:
    if not get_settings().assistant_enabled:
        return False
    try:
        import anthropic  # noqa: F401
    except ImportError:
        return False
    return True


def write(
    system: str,
    prompt: str,
    *,
    effort: Literal["low", "medium", "high"] = "low",
    max_tokens: int = 4000,
    schema: Optional[dict[str, Any]] = None,
) -> Any:
    """Send one request and return the text (or, with a schema, the parsed JSON).

    Raises AssistantUnavailable with a sentence the owner can read.
    """
    if not available():
        raise AssistantUnavailable(OFF)
    import anthropic

    settings = get_settings()
    try:
        client = anthropic.Anthropic(timeout=60.0)
        response = client.beta.messages.create(
            model=settings.assistant_model,
            max_tokens=max_tokens,
            system=system,
            messages=[{"role": "user", "content": prompt}],
            output_config={"effort": effort}
            | ({"format": {"type": "json_schema", "schema": schema}} if schema else {}),
            # If the model declines, the API retries on a suitable model in the same call
            betas=["server-side-fallback-2026-07-01"],
            fallbacks="default",
        )
    except (anthropic.AuthenticationError, anthropic.PermissionDeniedError, anthropic.CredentialsError):
        raise AssistantUnavailable(OFF)
    except TypeError as e:
        # With no key or sign-in at all, the SDK refuses to build the request
        logger.info("Assistant has no credentials: %s", e)
        raise AssistantUnavailable(OFF)
    except anthropic.RateLimitError:
        raise AssistantUnavailable("AI help is busy right now. Please try again in a minute.")
    except (anthropic.APIStatusError, anthropic.APIConnectionError) as e:
        logger.warning("Assistant request failed: %s", e)
        raise AssistantUnavailable(FAILED)

    if response.stop_reason == "refusal":
        raise AssistantUnavailable("AI help can't write this one. Please write it yourself.")
    text = "".join(b.text for b in response.content if b.type == "text").strip()
    if not text:
        raise AssistantUnavailable(FAILED)
    if schema is None:
        return text
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        logger.warning("Assistant returned text that isn't JSON")
        raise AssistantUnavailable(FAILED)
