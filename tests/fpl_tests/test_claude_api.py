"""Tests for fpl/claude_api.py."""

import json
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest

from fpl import claude_api


def _block(block_type: str, text: str = "") -> MagicMock:
    block = MagicMock()
    block.type = block_type
    block.text = text
    return block


def _mock_client(
    content: list, stop_reason: str = "end_turn", category: str | None = None
) -> MagicMock:
    client = MagicMock()
    response = MagicMock(content=content, stop_reason=stop_reason)
    response.usage = SimpleNamespace(
        input_tokens=33000,
        output_tokens=9000,
        output_tokens_details=SimpleNamespace(thinking_tokens=7000),
    )
    response.stop_details = MagicMock(category=category) if category else None
    client.messages.stream.return_value.__enter__.return_value.get_final_message.return_value = response
    return client


class TestComplete:
    def test_returns_text_block(self):
        client = _mock_client([_block("text", "Reidar skriver.")])

        result = claude_api.complete(client, system="S", user="U")

        assert result == "Reidar skriver."

    def test_skips_thinking_blocks(self):
        """Thinking is on by default, so text is not always the first block."""
        client = _mock_client([_block("thinking"), _block("text", "Rapporten.")])

        result = claude_api.complete(client, system="S", user="U")

        assert result == "Rapporten."

    def test_sends_model_and_token_ceiling(self):
        client = _mock_client([_block("text", "x")])

        claude_api.complete(client, system="S", user="U")

        kwargs = client.messages.stream.call_args.kwargs
        assert kwargs["model"] == claude_api.MODEL
        assert kwargs["max_tokens"] == claude_api.MAX_TOKENS

    def test_effort_reaches_the_request_and_the_log(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        log = tmp_path / "calls.jsonl"
        monkeypatch.setenv("MODEL_CALL_LOG", str(log))
        client = _mock_client([_block("text", "x")])

        claude_api.complete(client, system="S", user="U", effort="medium")

        assert client.messages.stream.call_args.kwargs["output_config"] == {"effort": "medium"}
        assert json.loads(log.read_text(encoding="utf-8"))["effort"] == "medium"

    def test_refusal_raises(self):
        client = _mock_client(
            [_block("text", "")], stop_reason="refusal", category="cyber"
        )

        with pytest.raises(RuntimeError, match="refused"):
            claude_api.complete(client, system="S", user="U")

    def test_truncated_response_raises(self):
        """A truncated response would write half a memory file — fail loudly."""
        client = _mock_client([_block("text", "halv")], stop_reason="max_tokens")

        with pytest.raises(RuntimeError, match="truncated"):
            claude_api.complete(client, system="S", user="U")

    @pytest.mark.parametrize("stop_reason", ["end_turn", "max_tokens", "refusal"])
    def test_every_call_is_logged_also_when_it_fails(
        self, stop_reason: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        log = tmp_path / "calls.jsonl"
        monkeypatch.setenv("MODEL_CALL_LOG", str(log))
        client = _mock_client([_block("text", "abc")], stop_reason=stop_reason)

        try:
            claude_api.complete(client, system="S", user="U", purpose="GW11 report")
        except RuntimeError:
            pass

        entry = json.loads(log.read_text(encoding="utf-8"))
        assert entry["purpose"] == "GW11 report"
        assert entry["stop_reason"] == stop_reason
        assert entry["output_tokens"] == 9000
        assert entry["thinking_tokens"] == 7000
        assert entry["text_chars"] == 3

    def test_log_keeps_earlier_calls(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ):
        log = tmp_path / "calls.jsonl"
        monkeypatch.setenv("MODEL_CALL_LOG", str(log))
        client = _mock_client([_block("text", "x")])

        claude_api.complete(client, system="S", user="U", purpose="one")
        claude_api.complete(client, system="S", user="U", purpose="two")

        lines = log.read_text(encoding="utf-8").splitlines()
        assert [json.loads(line)["purpose"] for line in lines] == ["one", "two"]
