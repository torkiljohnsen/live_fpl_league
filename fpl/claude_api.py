"""Shared Claude API access for Reidar's narrative pipeline.

One place to hold the model choice and the request shape, so the
narrative generator and the memory updater cannot drift apart.
"""

from __future__ import annotations

import json
import os
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

MODEL = "claude-sonnet-5"

Effort = Literal["low", "medium", "high"]

# Covers thinking as well as text. A truncated response is thrown away and
# paid for again on every retry, so leave far more room than a report needs.
MAX_TOKENS = 64000

# No `fallbacks` parameter here: server-side refusal fallback is not
# supported on Sonnet 5 (the API returns 400). A refusal raises below
# instead, so a failed run is loud and the next scheduled run retries.


def _log_call(
    response: Any,
    *,
    purpose: str,
    effort: Effort,
    max_tokens: int,
    seconds: float,
    text: str,
) -> None:
    usage = response.usage
    details = getattr(usage, "output_tokens_details", None)
    line = json.dumps(
        {
            "time": datetime.now(UTC).isoformat(timespec="seconds"),
            "purpose": purpose,
            "model": MODEL,
            "effort": effort,
            "stop_reason": response.stop_reason,
            "max_tokens": max_tokens,
            "input_tokens": usage.input_tokens,
            "output_tokens": usage.output_tokens,
            "thinking_tokens": getattr(details, "thinking_tokens", None),
            "text_chars": len(text),
            "seconds": round(seconds, 1),
        },
        # Logging must never be what costs the league its report.
        default=str,
    )
    print(f"Model call: {line}")
    log_path = os.environ.get("MODEL_CALL_LOG")
    if log_path:
        with Path(log_path).open("a", encoding="utf-8") as f:
            f.write(line + "\n")


def complete(
    client: Any,
    *,
    system: str,
    user: str,
    purpose: str = "unspecified",
    effort: Effort = "high",
    max_tokens: int = MAX_TOKENS,
) -> str:
    """Send a single-turn request to Claude and return the text response.

    Args:
        client: An anthropic client instance.
        system: System prompt.
        user: User message content.
        purpose: What the call is for, e.g. "GW11 report"; goes in the log.
        effort: How much the model thinks; thinking is most of a report's cost.
        max_tokens: Output ceiling for the response.

    Returns:
        The concatenated text blocks of the response.

    Raises:
        RuntimeError: If the request was refused, or the response was cut
            off by max_tokens (a truncated response writes broken memory).
    """
    started = time.monotonic()
    # Streamed because the SDK times out long non-streaming requests.
    with client.messages.stream(
        model=MODEL,
        max_tokens=max_tokens,
        system=system,
        output_config={"effort": effort},
        messages=[{"role": "user", "content": user}],
    ) as stream:
        response = stream.get_final_message()

    # Thinking is on by default, so the text is not necessarily the first
    # block — collect every text block instead of indexing into content.
    text = "".join(
        block.text for block in response.content if block.type == "text"
    )
    _log_call(
        response,
        purpose=purpose,
        effort=effort,
        max_tokens=max_tokens,
        seconds=time.monotonic() - started,
        text=text,
    )

    stop_reason = getattr(response, "stop_reason", None)
    if stop_reason == "refusal":
        details = getattr(response, "stop_details", None)
        category = getattr(details, "category", None)
        raise RuntimeError(
            f"Claude refused the request (category: {category}). "
            "No narrative or memory was written."
        )

    if stop_reason == "max_tokens":
        raise RuntimeError(
            f"Claude response hit the {max_tokens} token limit and was "
            "truncated. Raise MAX_TOKENS in fpl/claude_api.py."
        )

    return text
