"""
OrchestratorAgent — decomposes a user goal into a structured multi-agent workflow plan.

Uses an LLM call to intelligently parse the request into 2-3 subtasks,
each assigned to the most appropriate specialized agent. Falls back to a
rule-based decomposition if the LLM call fails or returns malformed JSON.
"""

import json
import logging
import re
from typing import List, Optional, Tuple

from openai import AsyncOpenAI
from sqlalchemy.orm import Session

from app.agents.agent_configs import VALID_ROLES
from app.agents.custom_agents import (
    MAX_CUSTOM_AGENTS_PER_WORKFLOW,
    MAX_PLAN_STEPS_WITH_CUSTOM,
    ValidatedCustomAgentSpec,
    validate_custom_agent_proposal,
)
from app.llm.adapters import LLMRequest
from app.llm.manager import llm_manager

logger = logging.getLogger(__name__)

# ---------------------------------------------------------------------------
# Schema for a single plan step
# ---------------------------------------------------------------------------
class PlanStep:
    """Represents one step in an orchestrated workflow plan."""

    def __init__(
        self,
        step: int,
        agent_role: str,
        task: str,
        uses_previous_output: bool = False,
        agent_type: str = "existing",
        custom_agent: Optional[ValidatedCustomAgentSpec] = None,
    ) -> None:
        self.step = step
        self.agent_role = agent_role
        self.task = task
        self.uses_previous_output = uses_previous_output
        self.agent_type = agent_type
        self.custom_agent = custom_agent

    def to_dict(self) -> dict:
        return {
            "step": self.step,
            "agent_role": self.agent_role,
            "task": self.task,
            "uses_previous_output": self.uses_previous_output,
            "agent_type": self.agent_type,
        }


# ---------------------------------------------------------------------------
# Orchestrator prompt
# ---------------------------------------------------------------------------
_ORCHESTRATOR_SYSTEM_PROMPT = """You are the Orchestrator Agent for Aether Intelligence, an autonomous multi-agent AI platform.

Your job is to analyze a user request and decompose it into sequential subtasks for specialized agents.

Available existing agents:
- researcher: Researches topics, gathers facts, compares options, provides sourced analysis
- designer: Creates design concepts, creative briefs, branding, visual/UX descriptions
- developer: Writes production code, technical implementations, algorithms, architecture
- analyst: Analyzes data/concepts, generates insights, strategic recommendations
- reviewer: Reviews and validates previous agents' outputs, quality assessment
- frontend_dev / backend_dev / database_dev / tester: Domain software engineering team (UI, FastAPI, DB schemas, pytest suites)
- market_researcher / finance_analyst / strategy_planner / pitch_designer: Business intelligence & startup launch specialists
- security_auditor / hr_analyst / monitor / evaluator: Security risk review, HR comparison, workflow monitoring & quality scoring

Rules:
1. Prefer existing roles whenever suitable. Usually return 2-3 steps (up to 5 steps for complex multi-domain requests).
2. Steps should build on each other — later steps can reference earlier outputs with "uses_previous_output": true.
3. Tasks must be specific and actionable.
4. If ALL parts fit existing roles, respond with ONLY a valid JSON array:
[
  {"step": 1, "agent_role": "researcher", "task": "...", "uses_previous_output": false},
  {"step": 2, "agent_role": "analyst", "task": "...", "uses_previous_output": true}
]
5. ONLY when the request requires a concrete specialty NOT covered by any existing role, propose up to 2 workflow-scoped custom agents alongside existing roles using this JSON object format:
{
  "steps": [
    {"step": 1, "agent_type": "existing", "agent_role": "frontend_dev", "task": "...", "uses_previous_output": false},
    {"step": 2, "agent_type": "custom", "agent_role": "custom_specialty_slug", "task": "...", "uses_previous_output": true}
  ],
  "proposed_custom_agents": [
    {
      "role_key": "custom_specialty_slug",
      "display_name": "Human Readable Specialist Name",
      "purpose": "Short explanation of why an existing role is insufficient and what this specialist handles",
      "system_instructions": "Role persona and safe domain instructions",
      "allowed_tools": ["calculator"],
      "rag_enabled": false,
      "step_order": 2,
      "task_description": "Task assigned to this custom specialist"
    }
  ]
}
Security rule for proposed custom agents:
- allowed_tools may ONLY be [] or ["calculator"]. Never request shell, python, sql, or web access."""


# ---------------------------------------------------------------------------
# OrchestratorAgent
# ---------------------------------------------------------------------------
class OrchestratorAgent:
    """
    Decomposes a natural-language user goal into a structured multi-agent plan.

    Args:
        api_key: OpenAI API key.
        model:   Model identifier (e.g. "gpt-4o-mini").
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        db: Optional[Session] = None,
        workspace_id: str = "default",
        workflow_id: Optional[str] = None,
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.db = db
        self.workspace_id = workspace_id
        self.workflow_id = workflow_id
        logger.info("OrchestratorAgent initialised with model=%s (centralized failover enabled)", model)

    async def plan(self, description: str) -> List[PlanStep]:
        """
        Parse the user's description into a list of PlanStep objects.

        Tries LLM-based decomposition first via LLMProviderManager; falls back
        to rule-based if all providers fail or the LLM returns invalid JSON.
        """
        steps, _ = await self.plan_workflow(description)
        return steps

    async def plan_workflow(self, description: str) -> Tuple[List[PlanStep], List[ValidatedCustomAgentSpec]]:
        """
        Plan a workflow returning both ordered PlanSteps and any validated
        workflow-scoped custom agent proposals identified for a missing specialty.
        """
        logger.info("Orchestrator planning for description length=%d", len(description))
        try:
            steps, custom_specs = await self._llm_plan_bundle(description)
            steps, custom_specs = self._ensure_software_implementation(description, steps, custom_specs)
            logger.info(
                "Orchestrator LLM plan produced %d steps (%d custom agent proposals)",
                len(steps),
                len(custom_specs),
            )
            return steps, custom_specs
        except Exception as exc:
            logger.warning("LLM planning failed (%s), using rule-based fallback", exc)
            return self._ensure_software_implementation(
                description,
                self._rule_based_plan(description),
                [],
            )

    @staticmethod
    def _ensure_software_implementation(
        description: str,
        steps: List[PlanStep],
        custom_specs: List[ValidatedCustomAgentSpec],
    ) -> Tuple[List[PlanStep], List[ValidatedCustomAgentSpec]]:
        """Require a code-producing step for direct software-build requests."""
        if re.match(r"^\s*(?:explain|teach|guide me|tell me how|show me how|what is|how to)\b", description, re.IGNORECASE):
            return steps, custom_specs
        nouns = r"(?:app(?:lication)?|website|web\s+app|mobile\s+app|software|saas|e-?commerce|api|backend|service|platform|dashboard)"
        action = r"(?:build(?:ing)?|creat(?:e|ing)|develop(?:ing)?|implement(?:ing)?|mak(?:e|ing)|generat(?:e|ing)|writ(?:e|ing)|code)"
        if not re.search(rf"\b{action}\b", description, re.IGNORECASE) or not re.search(nouns, description, re.IGNORECASE):
            return steps, custom_specs

        implementation_task = (
            f"Build the requested software product: {description}. Use relevant prior research/design context. "
            "Produce an integrated implementation as complete files, not advice or pseudocode. "
            "Start every file with a standalone FILE: relative/path line, then place its full contents "
            "in a fenced code block. Include a README with exact setup/run commands, dependency and "
            "environment example files without secrets, and applicable tests. State any feature that "
            "cannot be completed instead of inventing a working result."
        )

        # A user asking for an application needs coordinated source files and a
        # final QA handoff. Keep schema, API, UI, and tests as separate bounded
        # steps so each specialist can produce reviewable files.
        is_application = bool(re.search(
            r"\b(?:app(?:lication)?|website|web\s+app|mobile\s+app|e-?commerce|shopping|platform|dashboard)\b",
            description,
            re.IGNORECASE,
        ))
        has_custom_steps = any(step.agent_type == "custom" for step in steps)
        if is_application and not has_custom_steps:
            app_steps = [
                PlanStep(
                    step=1,
                    agent_role="database_dev",
                    task=(
                        f"For this application, define the data model and persistence layer: {description}. "
                        "Produce complete schema/model/migration files using standalone FILE: relative/path "
                        "markers and fenced full contents. First provide a concise entity/field contract "
                        "for the next agent, then the files. Keep the scope to a runnable MVP. Coordinate the "
                        "model file paths with BackendDev; do not create a second, disconnected ORM model set. "
                        "For a Python package layout, use the shared app/models.py contract."
                    ),
                    uses_previous_output=False,
                    agent_type="existing",
                ),
                PlanStep(
                    step=2,
                    agent_role="backend_dev",
                    task=(
                        f"Implement the backend for this application: {description}. Follow the preceding "
                        "schema and field names. First provide a concise API contract (routes and request/response "
                        "shapes) for the UI agent. Then produce complete API/service/config files with standalone "
                        "FILE: relative/path markers and fenced full contents. Include input validation, "
                        "requirements.txt, and a safe .env.example with no real secrets; make every import path "
                        "match the files and package layout, include all required imports, and make Docker command "
                        "paths match that layout. Do not claim external payment or login is connected."
                    ),
                    uses_previous_output=True,
                    agent_type="existing",
                ),
                PlanStep(
                    step=3,
                    agent_role="frontend_dev",
                    task=(
                        f"Implement the user-facing application UI: {description}. Follow the preceding API "
                        "contract and use realistic demo data only when clearly identified as local demo data. "
                        "Produce complete frontend source/config/test files with standalone FILE: relative/path "
                        "markers and fenced full contents. For React + Vite + TypeScript, include root index.html, "
                        "src/main.tsx, src/App.tsx, vite.config.ts, tsconfig.json, and package.json. Add all imported "
                        "components and a frontend test where appropriate. If a config references another config "
                        "file, include that file too. Add every locally imported module with matching path and "
                        "filename casing. Finish every file with closed JSX/tags/braces and complete expressions; "
                        "never stop mid-line or omit a file ending to fit the response. Include a README with exact "
                        "setup/run commands for all generated parts. Do not claim the code was built or executed."
                    ),
                    uses_previous_output=True,
                    agent_type="existing",
                ),
                PlanStep(
                    step=4,
                    agent_role="tester",
                    task=(
                        f"Create automated tests and finish the project handoff for this application: {description}. "
                        "Review the earlier database, API, and UI contracts and implementations. Produce test files "
                        "for the actual routes and important user flows. Add any missing dependency/test configuration, "
                        "verify required React/Vite entrypoints (index.html, src/main.tsx, and src/App.tsx), every "
                        "locally imported source module, and all referenced TypeScript/Vite config files; add any "
                        "missing ones. Ensure tests import the actual package modules and use an isolated test "
                        "database override. Check that Docker build contexts and commands match the file layout. "
                        "Include a safe .env.example, README setup/run/test "
                        "commands, and local Dockerfile/Compose files when appropriate. Use standalone FILE: "
                        "relative/path markers and fenced complete file contents. Check for unsafe hard-coded secret "
                        "fallbacks; use required environment settings instead. Prefer existing project conventions; "
                        "do not claim tests were executed or the app was built. "
                        "Do not regenerate the application implementation."
                    ),
                    uses_previous_output=True,
                    agent_type="existing",
                ),
            ]
            return app_steps, []

        developer = next((step for step in steps if step.agent_role == "developer" and step.agent_type == "existing"), None)
        if developer:
            developer.task = implementation_task
        else:
            max_steps = MAX_PLAN_STEPS_WITH_CUSTOM if any(step.agent_type == "custom" for step in steps) else 3
            if len(steps) >= max_steps:
                replaceable = next(
                    (i for i in range(len(steps) - 1, -1, -1)
                     if steps[i].agent_type == "existing" and steps[i].agent_role in {"analyst", "reviewer"}),
                    None,
                )
                if replaceable is not None:
                    steps.pop(replaceable)
            steps.append(PlanStep(
                step=len(steps) + 1,
                agent_role="developer",
                task=implementation_task,
                uses_previous_output=bool(steps),
                agent_type="existing",
            ))

        for index, step in enumerate(steps, start=1):
            step.step = index
        referenced_custom_roles = {step.agent_role for step in steps if step.agent_type == "custom"}
        return steps, [spec for spec in custom_specs if spec.role_key in referenced_custom_roles]

    async def _llm_plan(self, description: str) -> List[PlanStep]:
        """Call the LLM through the centralized LLMProviderManager to produce a structured plan."""
        steps, _ = await self._llm_plan_bundle(description)
        return steps

    async def _llm_plan_bundle(self, description: str) -> Tuple[List[PlanStep], List[ValidatedCustomAgentSpec]]:
        """Call the LLM and parse both steps and validated custom agent proposals."""
        request = LLMRequest(
            messages=[
                {"role": "system", "content": _ORCHESTRATOR_SYSTEM_PROMPT},
                {"role": "user", "content": f"User request: {description}"},
            ],
            model=self.model,
            temperature=0.3,
            max_tokens=1100,
            requires_structured_output=False,
            agent_role="orchestrator",
            workflow_id=self.workflow_id,
            idempotency_key=f"orch-{self.workflow_id}" if self.workflow_id else None,
        )
        response = await llm_manager.execute(
            request,
            db=self.db,
            workspace_id=self.workspace_id,
            fallback_api_key=self.api_key,
            fallback_model=self.model,
            openai_client_factory=AsyncOpenAI,
            reraise_on_single_candidate_failure=(self.db is None),
        )
        raw = response.content or ""
        logger.debug("Orchestrator raw LLM response: %r", raw[:300])
        return self._parse_plan_bundle(raw, workflow_id=self.workflow_id)

    def _parse_plan(self, raw: str) -> List[PlanStep]:
        """Parse plain array or object LLM output into PlanStep objects."""
        steps, _ = self._parse_plan_bundle(raw, workflow_id=self.workflow_id)
        return steps

    def _parse_plan_bundle(
        self,
        raw: str,
        workflow_id: Optional[str] = None,
    ) -> Tuple[List[PlanStep], List[ValidatedCustomAgentSpec]]:
        """
        Parse and strictly validate either:
        - JSON array: `[{"step": 1, "agent_role": "...", "task": "..."}, ...]` (2-3 steps, no custom agents)
        - JSON object: `{"steps": [...], "proposed_custom_agents": [...]}` (2-5 steps, validated custom agents)
        """
        cleaned = re.sub(r"```(?:json)?\s*", "", raw).strip()

        custom_specs: List[ValidatedCustomAgentSpec] = []
        custom_map: dict[str, ValidatedCustomAgentSpec] = {}
        is_object_mode = False

        # Prefer structured object extraction when top-level JSON object is returned
        obj_match = re.search(r"\{.*\}", cleaned, re.DOTALL) if cleaned.lstrip().startswith("{") else None
        if obj_match:
            parsed_obj = json.loads(obj_match.group())
            if not isinstance(parsed_obj, dict) or "steps" not in parsed_obj:
                raise ValueError("Structured planner object must include a 'steps' list.")
            is_object_mode = True
            data = parsed_obj.get("steps")
            raw_customs = parsed_obj.get("proposed_custom_agents") or []
            if not isinstance(raw_customs, list):
                raise ValueError("'proposed_custom_agents' must be a list.")
            if len(raw_customs) > MAX_CUSTOM_AGENTS_PER_WORKFLOW:
                raise ValueError(
                    f"Proposed custom agents ({len(raw_customs)}) exceed limit ({MAX_CUSTOM_AGENTS_PER_WORKFLOW})."
                )
            seen_keys: set[str] = set()
            for raw_spec in raw_customs:
                validated = validate_custom_agent_proposal(
                    raw_spec,
                    existing_role_keys=seen_keys,
                    workflow_id=workflow_id,
                )
                seen_keys.add(validated.role_key)
                custom_specs.append(validated)
                custom_map[validated.role_key] = validated
        else:
            match = re.search(r"\[.*\]", cleaned, re.DOTALL)
            if not match:
                raise ValueError("No JSON array found in LLM response")
            data = json.loads(match.group())

        if not isinstance(data, list) or len(data) < 1:
            raise ValueError("Plan must be a non-empty list")

        steps: List[PlanStep] = []
        for idx, item in enumerate(data):
            if not isinstance(item, dict):
                raise ValueError("Each plan step must be an object.")
            raw_role = str(item.get("agent_role", "")).lower().strip()
            step_type = str(item.get("agent_type", "")).lower().strip()
            task = str(item.get("task", "")).strip()
            if not task:
                raise ValueError("Plan step missing 'task' field")

            matched_custom = custom_map.get(raw_role)
            if step_type == "custom":
                if matched_custom is None:
                    raise ValueError(f"Custom step references unvalidated custom role {raw_role!r}")
                role = matched_custom.role_key
                agent_type = "custom"
            elif raw_role in custom_map:
                role = raw_role
                agent_type = "custom"
            elif raw_role in VALID_ROLES:
                role = raw_role
                agent_type = "existing"
            else:
                logger.warning("Unknown role %r — defaulting to analyst", raw_role)
                role = "analyst"
                agent_type = "existing"

            steps.append(
                PlanStep(
                    step=int(item.get("step", idx + 1)),
                    agent_role=role,
                    task=task,
                    uses_previous_output=bool(item.get("uses_previous_output", False)),
                    agent_type=agent_type,
                    custom_agent=matched_custom if agent_type == "custom" else None,
                )
            )

        max_steps = MAX_PLAN_STEPS_WITH_CUSTOM if is_object_mode else 3
        steps = steps[:max_steps]
        if len(steps) < 2:
            steps.append(
                PlanStep(
                    step=len(steps) + 1,
                    agent_role="reviewer",
                    task="Review and summarise the work done so far, providing a quality assessment.",
                    uses_previous_output=True,
                    agent_type="existing",
                )
            )
        # Re-normalize sequential step numbers after slicing/padding
        for i, s in enumerate(steps, start=1):
            s.step = i
        # Only retain custom specs actively referenced by final bounded steps
        referenced_custom_roles = {s.agent_role for s in steps if s.agent_type == "custom"}
        custom_specs = [c for c in custom_specs if c.role_key in referenced_custom_roles]
        return steps, custom_specs

    def _rule_based_plan(self, description: str) -> List[PlanStep]:
        """
        Fallback rule-based task decomposition using keyword matching.

        Returns a sensible 2-step plan based on keywords in the description.
        """
        desc_lower = description.lower()

        design_keywords    = {"design", "logo", "brand", "visual", "ui", "ux", "color", "palette", "layout"}
        code_keywords      = {"code", "build", "building", "create", "creating", "develop", "developing", "implement", "implementing", "program", "app", "application", "api", "function", "script", "website", "software", "platform", "dashboard", "saas"}
        research_keywords  = {"research", "study", "find", "explain", "what is", "how does", "compare", "analysis"}
        business_keywords  = {"business", "startup", "market", "plan", "strategy", "product", "launch"}

        has_design   = bool(design_keywords   & set(re.findall(r"\w+", desc_lower)))
        has_code     = bool(code_keywords     & set(re.findall(r"\w+", desc_lower)))
        has_research = bool(research_keywords & set(re.findall(r"\w+", desc_lower)))
        has_business = bool(business_keywords & set(re.findall(r"\w+", desc_lower)))
        has_software_build = bool(
            re.search(r"(?:build(?:ing)?|creat(?:e|ing)|develop(?:ing)?|implement(?:ing)?|mak(?:e|ing)|generat(?:e|ing)|writ(?:e|ing)|code)", desc_lower)
            and re.search(r"(?:app(?:lication)?|website|web\s+app|mobile\s+app|software|saas|e-?commerce|api|backend|service|platform|dashboard)", desc_lower)
            and not re.match(r"^\s*(?:explain|teach|guide me|tell me how|show me how|what is|how to)\b", desc_lower)
        )
        has_code = has_code or has_software_build

        if has_design and has_code:
            return [
                PlanStep(1, "designer", f"Create a detailed design concept and creative brief for: {description}", False),
                PlanStep(2, "developer", "Implement the design concept in code based on the creative brief above", True),
            ]
        if has_code:
            return [
                PlanStep(1, "researcher", f"Research best practices, patterns, and requirements for: {description}", False),
                PlanStep(2, "developer", "Write the implementation based on the research findings", True),
            ]
        if has_design:
            return [
                PlanStep(1, "designer", f"Create a comprehensive design concept for: {description}", False),
                PlanStep(2, "analyst", "Analyse the design concept and provide strategic recommendations", True),
            ]
        if has_business:
            return [
                PlanStep(1, "researcher", f"Research the market, competition, and opportunities for: {description}", False),
                PlanStep(2, "analyst", "Analyse the research findings and produce strategic business recommendations", True),
            ]
        # Default: research + analyst
        return [
            PlanStep(1, "researcher", f"Thoroughly research and gather key information about: {description}", False),
            PlanStep(2, "analyst", "Analyse the research findings, identify key insights, and provide conclusions", True),
        ]
