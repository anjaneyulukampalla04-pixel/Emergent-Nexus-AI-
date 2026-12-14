"""
Tests for the TaskAgent class (agents/task_agent.py).

All OpenAI calls are mocked — no real API key is required.
"""

from unittest.mock import AsyncMock, MagicMock, patch

import openai
import pytest

from app.agents.task_agent import TaskAgent, _sanitize_input


# ---------------------------------------------------------------------------
# Input sanitization
# ---------------------------------------------------------------------------
class TestSanitizeInput:
    """Tests for the _sanitize_input helper."""

    def test_strips_html_tags(self):
        """HTML tags should be removed (content between tags is preserved)."""
        assert _sanitize_input("<b>Hello</b> world") == "Hello world"
        # Script tags are stripped but their text content remains (defense in depth)
        result = _sanitize_input("<script>alert(1)</script>world")
        assert "<script>" not in result
        assert "</script>" not in result

    def test_collapses_whitespace(self):
        """Multiple whitespace chars should collapse to a single space."""
        assert _sanitize_input("  foo   bar  ") == "foo bar"

    def test_empty_after_strip(self):
        """Pure-tag input should become empty string."""
        assert _sanitize_input("<div></div>") == ""

    def test_preserves_normal_text(self):
        """Normal text should pass through unchanged."""
        assert _sanitize_input("Summarise the paper") == "Summarise the paper"


# ---------------------------------------------------------------------------
# Helpers to build mock responses
# ---------------------------------------------------------------------------
def _mock_completion(text: str):
    """Return a mock ChatCompletion-like object."""
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    comp = MagicMock()
    comp.choices = [choice]
    return comp


# ---------------------------------------------------------------------------
# TaskAgent.execute
# ---------------------------------------------------------------------------
class TestTaskAgentExecute:
    """Tests for the async execute method."""

    @pytest.mark.asyncio
    async def test_returns_llm_response(self):
        """execute() should return the LLM's text on success."""
        expected = "42 is the answer."
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                return_value=_mock_completion(expected)
            )
            mock_cls.return_value = inst

            agent = TaskAgent(api_key="test-key", model="gpt-test")
            result = await agent.execute("What is the meaning of life?")

        assert result == expected

    @pytest.mark.asyncio
    async def test_handles_api_error(self):
        """execute() should propagate non-transient APIError."""
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.APIError(
                    message="Server error",
                    request=MagicMock(),
                    body=None,
                ),
            )
            mock_cls.return_value = inst

            agent = TaskAgent(api_key="test-key", model="gpt-test")
            with pytest.raises(openai.APIError):
                await agent.execute("fail please")

    @pytest.mark.asyncio
    async def test_retries_on_transient_failure(self):
        """execute() should retry once on RateLimitError then succeed."""
        expected = "Retried successfully."
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=[
                    openai.RateLimitError(
                        message="rate limit",
                        response=MagicMock(status_code=429, headers={}),
                        body=None,
                    ),
                    _mock_completion(expected),
                ]
            )
            mock_cls.return_value = inst

            agent = TaskAgent(api_key="test-key", model="gpt-test")
            result = await agent.execute("try again")

        assert result == expected
        assert inst.chat.completions.create.call_count == 2

    @pytest.mark.asyncio
    async def test_exhausts_retries_on_persistent_transient_error(self):
        """execute() should raise after exhausting retries on transient errors."""
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.RateLimitError(
                    message="rate limit",
                    response=MagicMock(status_code=429, headers={}),
                    body=None,
                ),
            )
            mock_cls.return_value = inst

            agent = TaskAgent(api_key="test-key", model="gpt-test")
            with pytest.raises(openai.RateLimitError):
                await agent.execute("persistent failure")

        # 1 initial + 1 retry = 2
        assert inst.chat.completions.create.call_count == 2

    @pytest.mark.asyncio
    async def test_input_sanitization_in_execute(self):
        """execute() should sanitize HTML from the description before calling the LLM."""
        expected = "clean response"
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                return_value=_mock_completion(expected)
            )
            mock_cls.return_value = inst

            agent = TaskAgent(api_key="test-key", model="gpt-test")
            result = await agent.execute("<script>alert('xss')</script>Do my task")

        assert result == expected
        # Verify the content sent to the LLM was sanitized
        call_kwargs = inst.chat.completions.create.call_args
        messages = call_kwargs.kwargs.get("messages") or call_kwargs[1]["messages"]
        user_msg = [m for m in messages if m["role"] == "user"][0]
        assert "<script>" not in user_msg["content"]
        assert "Do my task" in user_msg["content"]
