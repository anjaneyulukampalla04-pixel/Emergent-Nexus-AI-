"""
Specialized agents for Aether Intelligence Phase 2.

Each agent has a focused role, its own system prompt (from agent_configs),
optional tool access, and receives context from previous agents in the workflow.
"""

import json
import logging
import re
import time
from dataclasses import dataclass
from typing import Any, Dict, List, Optional

from openai import AsyncOpenAI
from sqlalchemy.orm import Session

from app.agents.agent_configs import AGENT_CONFIGS
from app.agents.custom_agents import CUSTOM_AGENT_ALLOWED_TOOLS, CUSTOM_AGENT_SAFETY_PREFIX
from app.agents.tools.calculator import calculate as calculator_tool
from app.agents.tools.web_search import format_web_search as web_search_tool
from app.knowledge.knowledge_store import query_knowledge
from app.llm.adapters import LLMRequest
from app.llm.manager import llm_manager

logger = logging.getLogger(__name__)

MAX_RETRIES = 1
MAX_CONTEXT_CHARS = 3000   # Trim previous context to avoid token overflow
MAX_IMPLEMENTATION_CONTEXT_CHARS = 12000
IMPLEMENTATION_ROLES = frozenset({"developer", "frontend_dev", "backend_dev", "database_dev", "tester"})
IMPLEMENTATION_MAX_TOKENS = 8192
IMPLEMENTATION_TIMEOUT_SECONDS = 120.0


# Reference token pricing (USD per 1M tokens) for cost estimation
_MODEL_PRICING_PER_1M = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "claude-3-5-sonnet": (3.00, 15.00),
    "gemini-2.5-flash": (0.15, 0.60),
}


def estimate_token_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    """Estimate USD API cost from token counts using reference rates."""
    in_rate, out_rate = _MODEL_PRICING_PER_1M.get(model, (0.50, 1.50))
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000, 6)


@dataclass
class AgentExecutionResult:
    """Result of an agent execution, unpackable as (output_text, tool_calls_json)."""
    output_text: str
    tool_calls_json: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    model_used: str = ""
    estimated_cost_usd: float = 0.0

    def __iter__(self):
        yield self.output_text
        yield self.tool_calls_json


# ---------------------------------------------------------------------------
# Tool execution
# ---------------------------------------------------------------------------
class ToolCallLog:
    """Records all tool invocations made during an agent's execution."""

    def __init__(self) -> None:
        self._calls: List[dict] = []

    def record(self, tool: str, input_val: str, output: str) -> None:
        self._calls.append({"tool": tool, "input": input_val, "output": output})

    def to_json(self) -> str:
        return json.dumps(self._calls, ensure_ascii=False)

    def is_empty(self) -> bool:
        return len(self._calls) == 0


def _execute_tool(tool_name: str, expression: str, log: ToolCallLog) -> str:
    """
    Dispatch a tool call and record it in the log.

    Supported tools: calculator, web_search.
    """
    if tool_name == "calculator":
        result = calculator_tool(expression)
        log.record("calculator", expression, result)
        logger.info("Tool call: calculator(%r) → %r", expression, result)
        return result
    if tool_name == "web_search":
        result = web_search_tool(expression)
        log.record("web_search", expression, result)
        logger.info("Tool call: web_search(%r) → %d chars", expression, len(result))
        return result
    return f"Error: Unknown tool '{tool_name}'"


def _inject_tool_results(text: str, available_tools: List[str], log: ToolCallLog) -> str:
    """
    Scan LLM output for inline tool-call markers and replace them with real results.

    Supported markers:
      - [[calculator: <expression>]]
      - [[web_search: <query>]]
    """
    out = text
    if "calculator" in available_tools:
        calc_pat = re.compile(r"\[\[calculator:\s*(.+?)\]\]", re.IGNORECASE)
        out = calc_pat.sub(
            lambda m: f"[Calculated: {m.group(1).strip()} = {_execute_tool('calculator', m.group(1).strip(), log)}]",
            out,
        )

    if "web_search" in available_tools:
        ws_pat = re.compile(r"\[\[web_search:\s*(.+?)\]\]", re.IGNORECASE)
        out = ws_pat.sub(
            lambda m: f"\n[Web Sources for '{m.group(1).strip()}':\n{_execute_tool('web_search', m.group(1).strip(), log)}]\n",
            out,
        )

    return out


def _sanitize_for_prompt(text: str, max_chars: int = MAX_CONTEXT_CHARS) -> str:
    """
    Sanitize text before injecting it as context into the next agent's prompt.

    Strips HTML tags, trims length, and removes potential prompt-injection markers.
    """
    # Strip HTML tags
    text = re.sub(r"<[^>]*>", "", text)
    # Remove common injection patterns
    text = re.sub(r"(?i)(ignore (previous|all) instructions?|system prompt|you are now)", "", text)
    # Preserve newlines and indentation: engineering handoffs may contain source
    # code, schema definitions, or API examples that become invalid when flattened.
    text = text.replace("\r\n", "\n").replace("\r", "\n").strip()
    # Trim to max context chars
    if len(text) > max_chars:
        text = text[:max_chars] + " … [truncated]"
    return text


def build_implementation_handoff(history: List[tuple[str, str]]) -> str:
    """Give engineering agents prior contracts plus the latest full output.

    A simple last-output-only handoff drops the database contract as soon as the
    backend agent finishes. Keep short, sanitized summaries from earlier agents
    and reserve most of the bounded context for the latest implementation.
    """
    if not history:
        return ""

    earlier = history[:-1]
    latest_role, latest_output = history[-1]
    per_summary = min(1800, MAX_IMPLEMENTATION_CONTEXT_CHARS // max(2, len(history) + 1))
    sections: list[str] = []
    for role, output in earlier:
        # Engineering agents put their human-readable contracts before FILE
        # markers. Prefer those over repeating large source files in context.
        contract = re.split(r"(?m)^FILE:\s*", output or "", maxsplit=1)[0].strip()
        if not contract:
            contract = (output or "")[:per_summary]
        summary = _sanitize_for_prompt(contract, max_chars=per_summary)
        if summary:
            sections.append(f"### Earlier engineering handoff — {role}\n{summary}")

    reserved = sum(len(section) for section in sections) + 100 * len(sections)
    latest_budget = max(2500, MAX_IMPLEMENTATION_CONTEXT_CHARS - reserved)
    latest = _sanitize_for_prompt(latest_output or "", max_chars=latest_budget)
    sections.append(f"### Latest implementation output — {latest_role}\n{latest}")
    return "\n\n---\n\n".join(sections)


# ---------------------------------------------------------------------------
# SpecializedAgent
# ---------------------------------------------------------------------------
class SpecializedAgent:
    """
    A configurable AI agent that runs a single LLM call with optional tool access.

    Args:
        role:    Agent role key (must exist in AGENT_CONFIGS).
        api_key: OpenAI API key.
        model:   Model identifier.
    """

    def __init__(
        self,
        role: str,
        api_key: str,
        model: str,
        base_url: Optional[str] = None,
        temperature: float = 0.7,
        db: Optional[Session] = None,
        workspace_id: str = "default",
        custom_config: Optional[Dict[str, Any]] = None,
    ) -> None:
        if custom_config is not None:
            if role in AGENT_CONFIGS:
                raise ValueError(f"Custom agent role {role!r} collides with built-in role.")
            if custom_config.get("role") != role:
                raise ValueError("Custom agent configuration role mismatch.")
            req_tools = [str(t).strip().lower() for t in (custom_config.get("tools") or [])]
            disallowed = [t for t in req_tools if t not in CUSTOM_AGENT_ALLOWED_TOOLS]
            if disallowed:
                raise ValueError(f"Disallowed tools in custom agent config: {disallowed}")
            cfg_copy = dict(custom_config)
            raw_prompt = str(cfg_copy.get("system_prompt") or "").strip()
            if not raw_prompt.startswith(CUSTOM_AGENT_SAFETY_PREFIX):
                cfg_copy["system_prompt"] = f"{CUSTOM_AGENT_SAFETY_PREFIX}{raw_prompt}"
            cfg_copy["tools"] = req_tools
            self.config = cfg_copy
            self.is_custom = True
        else:
            if role not in AGENT_CONFIGS:
                raise ValueError(f"Unknown agent role: {role!r}")
            self.config = AGENT_CONFIGS[role]
            self.is_custom = False

        self.role = role
        self.api_key = api_key
        self.model = model
        self.base_url = base_url
        self.temperature = temperature
        self.db = db
        self.workspace_id = workspace_id
        logger.info(
            "SpecializedAgent[%s] initialised with model=%s (custom=%s, centralized failover enabled)",
            role,
            model,
            self.is_custom,
        )

    @property
    def display_name(self) -> str:
        return self.config["display_name"]

    @property
    def available_tools(self) -> List[str]:
        return self.config.get("tools", [])

    def _build_tool_instructions(self) -> str:
        """Return tool usage instructions appended to the system prompt."""
        if not self.available_tools:
            return ""
        markers = []
        if "calculator" in self.available_tools:
            markers.append("- calculator: [[calculator: 2**10 + 50]]")
        if "web_search" in self.available_tools:
            markers.append("- web_search: [[web_search: query terms]] (returns cited URLs & snippets)")
        return (
            "\n\nYou have access to the following tools. Embed inline markers anywhere in your response "
            "and they will be automatically resolved:\n"
            + "\n".join(markers)
        )

    async def execute(
        self,
        task: str,
        previous_output: Optional[str] = None,
        project_id: Optional[str] = None,
        workspace_id: Optional[str] = None,
        project_memory: Optional[str] = None,
        workflow_id: Optional[str] = None,
        execution_id: Optional[str] = None,
        db: Optional[Session] = None,
    ) -> AgentExecutionResult:
        """
        Execute the agent's task.

        Args:
            task:            Specific task description for this agent.
            previous_output: Output from the previous agent (may be None for step 1).
            project_id:      Optional project id for RAG knowledge filtering.
            workspace_id:    Tenant workspace id for RAG isolation.
            project_memory:  Persistent workspace/project memory context block.

        Returns:
            AgentExecutionResult (unpackable as (output_text, tool_calls_json)).

        Raises:
            Exception: Propagated after retries are exhausted.
        """
        system_prompt = self.config["system_prompt"] + self._build_tool_instructions()

        # Build user message — inject RAG knowledge, persistent project memory & previous context
        parts: list[str] = []

        if project_memory and project_memory.strip():
            parts.append(f"### Persistent Project Memory\n{project_memory.strip()}\n---")

        # RAG Knowledge retrieval if enabled for this agent
        if self.config.get("rag_enabled"):
            try:
                kb_context = query_knowledge(
                    task,
                    n_results=3,
                    project_id=project_id,
                    workspace_id=workspace_id,
                )
                if kb_context:
                    parts.append(f"{kb_context}\n---")
                    logger.info("SpecializedAgent[%s] injected RAG knowledge (%d chars)", self.role, len(kb_context))
            except Exception as rag_err:
                logger.warning("RAG lookup failed for %s: %s", self.role, rag_err)

        if previous_output and self.config.get("can_use_context"):
            # Engineering steps need enough of the preceding API/schema contract to
            # create compatible files; other roles keep the smaller prompt budget.
            context_limit = (
                MAX_IMPLEMENTATION_CONTEXT_CHARS
                if self.role in IMPLEMENTATION_ROLES
                else MAX_CONTEXT_CHARS
            )
            safe_ctx = _sanitize_for_prompt(previous_output, max_chars=context_limit)
            parts.append(
                f"Previous agent's output (use as context):\n"
                f"---\n{safe_ctx}\n---"
            )

        parts.append(f"Your task: {task}")
        user_message = "\n\n".join(parts)

        logger.info(
            "SpecializedAgent[%s] executing — task length=%d, has_context=%s, rag=%s",
            self.role, len(task), previous_output is not None, self.config.get("rag_enabled", False),
        )

        effective_db = db if db is not None else self.db
        effective_ws = workspace_id or self.workspace_id or "default"
        idem_key = f"wf-{workflow_id}-job-{execution_id}" if (workflow_id and execution_id) else None

        request = LLMRequest(
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_message},
            ],
            model=self.model,
            temperature=self.temperature,
            max_tokens=(IMPLEMENTATION_MAX_TOKENS if self.role in IMPLEMENTATION_ROLES else 2048),
            timeout_seconds=(IMPLEMENTATION_TIMEOUT_SECONDS if self.role in IMPLEMENTATION_ROLES else 45.0),
            requires_tools=bool(self.available_tools),
            agent_role=self.role,
            workflow_id=workflow_id,
            execution_id=execution_id,
            idempotency_key=idem_key,
        )

        llm_resp = await llm_manager.execute(
            request,
            db=effective_db,
            workspace_id=effective_ws,
            fallback_api_key=self.api_key,
            fallback_model=self.model,
            fallback_base_url=self.base_url,
            openai_client_factory=AsyncOpenAI,
            reraise_on_single_candidate_failure=(effective_db is None),
        )
        raw_output = llm_resp.content or ""

        logger.info(
            "SpecializedAgent[%s] LLM call succeeded via provider=%s model=%s failover=%s len=%d tokens=(%d,%d) latency=%dms",
            self.role,
            llm_resp.provider,
            llm_resp.model_used,
            llm_resp.used_failover,
            len(raw_output),
            llm_resp.prompt_tokens,
            llm_resp.completion_tokens,
            llm_resp.latency_ms,
        )

        # Execute inline tool calls strictly AFTER LLM succeeds (idempotent failover safety)
        tool_log = ToolCallLog()
        final_output = _inject_tool_results(raw_output, self.available_tools, tool_log)

        tool_json = tool_log.to_json() if not tool_log.is_empty() else "[]"
        cost_usd = llm_resp.estimated_cost_usd or estimate_token_cost(
            llm_resp.model_used, llm_resp.prompt_tokens, llm_resp.completion_tokens
        )
        return AgentExecutionResult(
            output_text=final_output,
            tool_calls_json=tool_json,
            prompt_tokens=llm_resp.prompt_tokens,
            completion_tokens=llm_resp.completion_tokens,
            latency_ms=llm_resp.latency_ms,
            model_used=llm_resp.model_used,
            estimated_cost_usd=cost_usd,
        )
