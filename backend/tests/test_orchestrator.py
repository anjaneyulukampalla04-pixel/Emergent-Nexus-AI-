"""
Tests for the OrchestratorAgent (agents/orchestrator_agent.py).

All LLM calls are mocked — no real API key required.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.agents.orchestrator_agent import OrchestratorAgent, PlanStep
from app.agents.specialized_agents import _sanitize_for_prompt, build_implementation_handoff


# ---------------------------------------------------------------------------
# Helper: build a mock OpenAI completion with given content
# ---------------------------------------------------------------------------
def _mock_completion(content: str):
    msg = MagicMock()
    msg.content = content
    choice = MagicMock()
    choice.message = msg
    comp = MagicMock()
    comp.choices = [choice]
    return comp


# ---------------------------------------------------------------------------
# Tests for _parse_plan
# ---------------------------------------------------------------------------
class TestParsePlan:
    """Tests for OrchestratorAgent._parse_plan (no LLM needed)."""

    def _agent(self):
        return OrchestratorAgent(api_key="test", model="gpt-test")

    def test_parses_valid_json(self):
        agent = self._agent()
        raw = json.dumps([
            {"step": 1, "agent_role": "researcher", "task": "Research X", "uses_previous_output": False},
            {"step": 2, "agent_role": "analyst",    "task": "Analyse X",  "uses_previous_output": True},
        ])
        steps = agent._parse_plan(raw)
        assert len(steps) == 2
        assert steps[0].agent_role == "researcher"
        assert steps[1].agent_role == "analyst"
        assert steps[1].uses_previous_output is True

    def test_software_build_plan_uses_code_generating_steps(self):
        agent = self._agent()
        initial = agent._parse_plan(json.dumps([
            {"step": 1, "agent_role": "researcher", "task": "Research shopping patterns"},
            {"step": 2, "agent_role": "analyst", "task": "Summarize product requirements"},
        ]))

        steps, custom = agent._ensure_software_implementation(
            "Build an Amazon-like shopping application", initial, []
        )
        assert not custom
        assert steps[2].agent_role == "frontend_dev"
        assert "complete frontend source/config/test files" in steps[2].task
        assert steps[3].agent_role == "tester"
        assert "automated tests" in steps[3].task
        assert "FILE: relative/path" in steps[3].task

    def test_full_stack_app_build_uses_schema_backend_and_ui_steps(self):
        agent = self._agent()
        initial = agent._parse_plan(json.dumps([
            {"step": 1, "agent_role": "researcher", "task": "Research shopping patterns"},
            {"step": 2, "agent_role": "analyst", "task": "Summarize requirements"},
        ]))

        steps, custom = agent._ensure_software_implementation(
            "Build an Amazon-like shopping application", initial, []
        )

        assert not custom
        assert [step.agent_role for step in steps] == [
            "database_dev", "backend_dev", "frontend_dev", "tester"
        ]
        assert [step.uses_previous_output for step in steps] == [False, True, True, True]
        assert all("FILE: relative/path" in step.task for step in steps[:3])
        assert "FILE: relative/path" in steps[3].task

    def test_explanation_request_does_not_get_forced_into_software_build(self):
        agent = self._agent()
        initial = [PlanStep(1, "analyst", "Explain the architecture", False)]
        steps, _ = agent._ensure_software_implementation("Explain how to build an app", initial, [])
        assert len(steps) == 1
        assert steps[0].agent_role == "analyst"

    def test_context_sanitization_preserves_code_indentation_and_newlines(self):
        context = "FILE: app.py\n```python\ndef run():\n    return True\n```"
        assert _sanitize_for_prompt(context) == context

    def test_implementation_handoff_keeps_older_contracts_and_latest_files(self):
        context = build_implementation_handoff([
            ("database_dev", "Data contract: Product(id, name, price)\nFILE: app/models.py\n..."),
            ("backend_dev", "API contract: GET /products returns Product[]\nFILE: app/main.py\n..."),
            ("frontend_dev", "UI contract: ProductGrid calls GET /products\nFILE: src/App.tsx\n..."),
        ])
        assert "Product(id, name, price)" in context
        assert "GET /products returns Product[]" in context
        assert "FILE: src/App.tsx" in context

    def test_gerund_build_request_gets_developer_in_fallback_plan(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Building an Amazon-like shopping application")
        steps, _ = agent._ensure_software_implementation(
            "Building an Amazon-like shopping application", steps, []
        )
        assert any(step.agent_role == "frontend_dev" for step in steps)

    def test_strips_markdown_fences(self):
        agent = self._agent()
        raw = "```json\n[{\"step\":1,\"agent_role\":\"designer\",\"task\":\"Design logo\",\"uses_previous_output\":false}]\n```"
        steps = agent._parse_plan(raw)
        assert steps[0].agent_role == "designer"

    def test_pads_to_minimum_two_steps(self):
        agent = self._agent()
        raw = json.dumps([
            {"step": 1, "agent_role": "researcher", "task": "Research", "uses_previous_output": False},
        ])
        steps = agent._parse_plan(raw)
        assert len(steps) == 2
        assert steps[1].agent_role == "reviewer"

    def test_caps_at_three_steps(self):
        agent = self._agent()
        raw = json.dumps([
            {"step": i, "agent_role": "analyst", "task": f"Task {i}", "uses_previous_output": False}
            for i in range(1, 6)
        ])
        steps = agent._parse_plan(raw)
        assert len(steps) == 3

    def test_unknown_role_defaults_to_analyst(self):
        agent = self._agent()
        raw = json.dumps([
            {"step": 1, "agent_role": "unknown_robot", "task": "Do stuff", "uses_previous_output": False},
            {"step": 2, "agent_role": "analyst", "task": "Analyse", "uses_previous_output": True},
        ])
        steps = agent._parse_plan(raw)
        assert steps[0].agent_role == "analyst"

    def test_raises_on_no_json_array(self):
        agent = self._agent()
        with pytest.raises(ValueError):
            agent._parse_plan("This is not JSON")


# ---------------------------------------------------------------------------
# Tests for rule-based fallback
# ---------------------------------------------------------------------------
class TestRuleBasedPlan:
    def _agent(self):
        return OrchestratorAgent(api_key="test", model="gpt-test")

    def test_design_and_code_keywords(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Design and build a web app")
        roles = [s.agent_role for s in steps]
        assert "designer" in roles
        assert "developer" in roles

    def test_code_only_keyword(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Implement a sorting algorithm")
        roles = [s.agent_role for s in steps]
        assert "developer" in roles

    def test_design_only_keyword(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Create a logo for my brand")
        roles = [s.agent_role for s in steps]
        assert "designer" in roles

    def test_business_keyword(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Plan a business strategy for a startup")
        roles = [s.agent_role for s in steps]
        assert "researcher" in roles

    def test_default_fallback(self):
        agent = self._agent()
        steps = agent._rule_based_plan("Tell me something interesting")
        assert len(steps) == 2
        assert steps[0].agent_role == "researcher"
        assert steps[1].agent_role == "analyst"


# ---------------------------------------------------------------------------
# Tests for OrchestratorAgent.plan (LLM mocked)
# ---------------------------------------------------------------------------
class TestOrchestratorPlan:
    @pytest.mark.asyncio
    async def test_plan_uses_llm_response(self):
        """plan() should return steps from the LLM when it succeeds."""
        llm_response = json.dumps([
            {"step": 1, "agent_role": "researcher", "task": "Research AI", "uses_previous_output": False},
            {"step": 2, "agent_role": "developer",  "task": "Build AI demo", "uses_previous_output": True},
        ])
        with patch("app.agents.orchestrator_agent.AsyncOpenAI") as MockClient:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=_mock_completion(llm_response))
            MockClient.return_value = inst

            agent = OrchestratorAgent(api_key="test", model="gpt-test")
            steps = await agent.plan("Build an AI demo about research")

        assert len(steps) == 2
        assert steps[0].agent_role == "researcher"
        assert steps[1].agent_role == "developer"

    @pytest.mark.asyncio
    async def test_plan_falls_back_on_llm_error(self):
        """plan() should use rule-based fallback when LLM throws."""
        with patch("app.agents.orchestrator_agent.AsyncOpenAI") as MockClient:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(side_effect=Exception("API down"))
            MockClient.return_value = inst

            agent = OrchestratorAgent(api_key="test", model="gpt-test")
            steps = await agent.plan("Explain quantum computing")

        # Fallback gives researcher + analyst for a generic query
        assert len(steps) >= 2
        assert all(isinstance(s, PlanStep) for s in steps)

    @pytest.mark.asyncio
    async def test_plan_falls_back_on_bad_json(self):
        """plan() should use rule-based fallback when LLM returns non-JSON."""
        with patch("app.agents.orchestrator_agent.AsyncOpenAI") as MockClient:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=_mock_completion("Sure! I will help you..."))
            MockClient.return_value = inst

            agent = OrchestratorAgent(api_key="test", model="gpt-test")
            steps = await agent.plan("Build a website")

        assert len(steps) >= 2
