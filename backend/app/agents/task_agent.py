"""
TaskAgent — AI agent that processes single-agent tasks through the centralized
LLMProviderManager with automatic retry, failover, and input sanitization.
"""

import logging
import re
from typing import Optional

from openai import AsyncOpenAI  # Preserved for provider adapter & mock compatibility
from sqlalchemy.orm import Session

from app.llm.adapters import LLMRequest
from app.llm.manager import llm_manager

logger = logging.getLogger(__name__)

# System prompt that shapes the LLM's behaviour
SYSTEM_PROMPT = (
    "You are Aether Intelligence, an AI assistant. "
    "Complete the following task thoroughly and provide a well-structured response."
)


def _sanitize_input(text: str) -> str:
    """
    Sanitize user input before sending to the LLM.

    Removes HTML tags and collapses whitespace while preserving
    the semantic content of the request.
    """
    text = re.sub(r"<[^>]*>", "", text)
    text = re.sub(r"\s+", " ", text).strip()
    return text


class TaskAgent:
    """
    AI agent that delegates task execution to the centralized LLMProviderManager.
    """

    def __init__(
        self,
        api_key: str,
        model: str,
        db: Optional[Session] = None,
        workspace_id: str = "default",
    ) -> None:
        self.api_key = api_key
        self.model = model
        self.db = db
        self.workspace_id = workspace_id
        logger.info("TaskAgent initialised with model=%s (centralized failover enabled)", model)

    async def execute(
        self,
        description: str,
        task_id: Optional[str] = None,
        db: Optional[Session] = None,
        workspace_id: Optional[str] = None,
    ) -> str:
        """
        Execute a task by routing through the centralized LLMProviderManager.
        """
        sanitized = _sanitize_input(description)
        effective_db = db if db is not None else self.db
        effective_ws = workspace_id or self.workspace_id or "default"
        logger.info("TaskAgent.execute called — description length=%d", len(sanitized))

        request = LLMRequest(
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": sanitized},
            ],
            model=self.model,
            temperature=0.7,
            max_tokens=2048,
            agent_role="task_agent",
            task_id=task_id,
            idempotency_key=f"task-{task_id}" if task_id else None,
        )

        # When called standalone without DB (unit tests mocking AsyncOpenAI),
        # propagate the raw provider exception if the single configured candidate fails.
        response = await llm_manager.execute(
            request,
            db=effective_db,
            workspace_id=effective_ws,
            fallback_api_key=self.api_key,
            fallback_model=self.model,
            openai_client_factory=AsyncOpenAI,
            reraise_on_single_candidate_failure=(effective_db is None),
        )
        logger.info(
            "TaskAgent.execute succeeded via provider=%s model=%s failover=%s",
            response.provider,
            response.model_used,
            response.used_failover,
        )
        return response.content
