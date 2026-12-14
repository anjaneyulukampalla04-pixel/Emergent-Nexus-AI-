"""
Provider-Independent LLM Adapter Layer.

Supports:
- OpenAI (`openai`)
- OpenAI-compatible APIs (`openai_compatible`, e.g. Azure/OpenRouter/Groq/Ollama)
- Google Gemini (`gemini` via REST v1beta generateContent)
- Anthropic Claude (`anthropic` via REST v1 messages)
"""

from __future__ import annotations

import time
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any, Callable, Dict, List, Optional

import httpx
from openai import AsyncOpenAI


# Reference pricing per 1M input/output tokens (USD)
_PROVIDER_PRICING_PER_1M: Dict[str, tuple[float, float]] = {
    "gpt-4o-mini": (0.15, 0.60),
    "gpt-4o": (2.50, 10.00),
    "gpt-4.1-mini": (0.40, 1.60),
    "gpt-4.1": (2.00, 8.00),
    "gemini-3-flash-preview": (0.15, 0.60),
    "gemini-3.1-flash-lite-preview": (0.08, 0.30),
    "gemini-flash-latest": (0.15, 0.60),
    "gemini-2.5-flash": (0.15, 0.60),
    "gemini-2.5-pro": (1.25, 5.00),
    "gemini-2.0-flash": (0.10, 0.40),
    "claude-sonnet-5-5": (3.00, 15.00),
    "claude-haiku-5-5": (0.80, 4.00),
    "claude-3-5-sonnet-20241022": (3.00, 15.00),
    "claude-3-5-haiku-20241022": (0.80, 4.00),
    "claude-3-5-sonnet": (3.00, 15.00),
}


def estimate_llm_cost(model: str, prompt_tokens: int, completion_tokens: int) -> float:
    in_rate, out_rate = _PROVIDER_PRICING_PER_1M.get(model, (0.50, 1.50))
    return round((prompt_tokens * in_rate + completion_tokens * out_rate) / 1_000_000, 6)


class ProviderHTTPError(Exception):
    """Structured HTTP error raised by REST provider adapters (Gemini, Anthropic)."""

    def __init__(
        self,
        message: str,
        status_code: int,
        retry_after: Optional[float] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass
class ProviderCandidate:
    """Resolved runtime candidate for invoking a specific provider + API key."""
    id: str
    config_name: str
    provider: str
    model_name: str
    api_key: str
    priority: int
    base_url: Optional[str] = None
    supports_tools: bool = True
    supports_structured_output: bool = True
    max_context_tokens: int = 128000
    from_db: bool = True


@dataclass
class LLMRequest:
    messages: List[Dict[str, str]]
    model: Optional[str] = None
    temperature: float = 0.7
    max_tokens: int = 2048
    timeout_seconds: float = 45.0
    requires_tools: bool = False
    requires_structured_output: bool = False
    estimated_input_tokens: int = 0
    idempotency_key: Optional[str] = None
    agent_role: Optional[str] = None
    task_id: Optional[str] = None
    workflow_id: Optional[str] = None
    execution_id: Optional[str] = None


@dataclass
class LLMResponse:
    content: str
    model_used: str
    provider: str
    config_id: str
    config_name: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    latency_ms: int = 0
    estimated_cost_usd: float = 0.0
    used_failover: bool = False
    recovery_status: str = "primary_active"
    status_message: str = "Primary provider active."
    failover_events: List[Dict[str, Any]] = field(default_factory=list)


def check_candidate_compatibility(candidate: ProviderCandidate, request: LLMRequest) -> tuple[bool, Optional[str]]:
    """Verify whether a candidate provider meets capability & context window needs."""
    if request.requires_tools and not candidate.supports_tools:
        return False, f"{candidate.config_name} does not support tool execution"
    if request.requires_structured_output and not candidate.supports_structured_output:
        return False, f"{candidate.config_name} does not support structured output"
    est_tokens = request.estimated_input_tokens
    if est_tokens <= 0:
        est_tokens = sum(len(m.get("content", "")) for m in request.messages) // 4
    if est_tokens > candidate.max_context_tokens:
        return False, (
            f"Input (~{est_tokens} tokens) exceeds {candidate.config_name} max context "
            f"({candidate.max_context_tokens} tokens)"
        )
    return True, None


class BaseProviderAdapter(ABC):
    """Abstract provider-independent LLM interface."""

    @abstractmethod
    async def generate(
        self,
        request: LLMRequest,
        candidate: ProviderCandidate,
        openai_client_factory: Optional[Callable[..., Any]] = None,
    ) -> LLMResponse:
        """Invoke the LLM provider using normalized LLMRequest and return LLMResponse."""

    async def test_connectivity(
        self,
        candidate: ProviderCandidate,
        timeout_seconds: float = 15.0,
    ) -> Dict[str, Any]:
        """Execute a minimal non-destructive connectivity probe."""
        probe = LLMRequest(
            messages=[{"role": "user", "content": "Reply with OK."}],
            model=candidate.model_name,
            temperature=0.0,
            max_tokens=16,
            timeout_seconds=timeout_seconds,
        )
        t0 = time.time()
        res = await self.generate(probe, candidate)
        return {
            "ok": True,
            "latency_ms": res.latency_ms or int((time.time() - t0) * 1000),
            "model_used": res.model_used,
            "provider": candidate.provider,
        }


class OpenAICompatibleAdapter(BaseProviderAdapter):
    """Adapter for OpenAI and OpenAI-compatible endpoints."""

    async def generate(
        self,
        request: LLMRequest,
        candidate: ProviderCandidate,
        openai_client_factory: Optional[Callable[..., Any]] = None,
    ) -> LLMResponse:
        factory = openai_client_factory or AsyncOpenAI
        model = request.model or candidate.model_name

        kwargs: Dict[str, Any] = {"api_key": candidate.api_key}
        if candidate.base_url:
            kwargs["base_url"] = candidate.base_url

        client = factory(**kwargs)
        create_kwargs: Dict[str, Any] = {
            "model": model,
            "messages": request.messages,
            "temperature": request.temperature,
            "max_tokens": request.max_tokens,
        }
        # Preserve clean test compatibility while honoring timeout & idempotency in HTTP headers
        extra_headers: Dict[str, str] = {}
        if request.idempotency_key:
            extra_headers["Idempotency-Key"] = request.idempotency_key
        if extra_headers and openai_client_factory is None:
            create_kwargs["extra_headers"] = extra_headers
            create_kwargs["timeout"] = request.timeout_seconds

        t0 = time.time()
        response = await client.chat.completions.create(**create_kwargs)
        latency_ms = int((time.time() - t0) * 1000)

        content = ""
        if getattr(response, "choices", None):
            content = response.choices[0].message.content or ""

        prompt_tokens = 0
        completion_tokens = 0
        usage = getattr(response, "usage", None)
        if usage is not None:
            prompt_tokens = getattr(usage, "prompt_tokens", 0) or 0
            completion_tokens = getattr(usage, "completion_tokens", 0) or 0

        return LLMResponse(
            content=content,
            model_used=model,
            provider=candidate.provider,
            config_id=candidate.id,
            config_name=candidate.config_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_llm_cost(model, prompt_tokens, completion_tokens),
        )


class GeminiAdapter(BaseProviderAdapter):
    """Adapter for Google Gemini REST API (generativelanguage.googleapis.com)."""

    async def generate(
        self,
        request: LLMRequest,
        candidate: ProviderCandidate,
        openai_client_factory: Optional[Callable[..., Any]] = None,
    ) -> LLMResponse:
        model = request.model or candidate.model_name
        base = (candidate.base_url or "https://generativelanguage.googleapis.com/v1beta").rstrip("/")
        url = f"{base}/models/{model}:generateContent"

        system_parts = [m["content"] for m in request.messages if m.get("role") == "system" and m.get("content")]
        contents = []
        for m in request.messages:
            role = m.get("role", "user")
            if role == "system":
                continue
            gemini_role = "model" if role == "assistant" else "user"
            contents.append({"role": gemini_role, "parts": [{"text": m.get("content", "")}]})

        payload: Dict[str, Any] = {
            "contents": contents or [{"role": "user", "parts": [{"text": ""}]}],
            "generationConfig": {
                "temperature": request.temperature,
                "maxOutputTokens": request.max_tokens,
            },
        }
        if system_parts:
            payload["systemInstruction"] = {"parts": [{"text": "\n\n".join(system_parts)}]}

        headers = {
            "Content-Type": "application/json",
            "x-goog-api-key": candidate.api_key,
        }

        t0 = time.time()
        async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
            resp = await client.post(url, json=payload, headers=headers)
        latency_ms = int((time.time() - t0) * 1000)

        if resp.status_code >= 400:
            retry_after = None
            if resp.headers.get("retry-after"):
                try:
                    retry_after = float(resp.headers["retry-after"])
                except ValueError:
                    pass
            raise ProviderHTTPError(
                f"Gemini HTTP {resp.status_code}: {resp.text[:300]}",
                status_code=resp.status_code,
                retry_after=retry_after,
            )

        data = resp.json()
        text_out = ""
        candidates = data.get("candidates") or []
        if candidates:
            parts = candidates[0].get("content", {}).get("parts") or []
            text_out = "".join(p.get("text", "") for p in parts)

        usage_meta = data.get("usageMetadata") or {}
        prompt_tokens = int(usage_meta.get("promptTokenCount") or 0)
        completion_tokens = int(usage_meta.get("candidatesTokenCount") or 0)

        return LLMResponse(
            content=text_out,
            model_used=model,
            provider=candidate.provider,
            config_id=candidate.id,
            config_name=candidate.config_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_llm_cost(model, prompt_tokens, completion_tokens),
        )


class AnthropicAdapter(BaseProviderAdapter):
    """Adapter for Anthropic Claude Messages REST API."""

    async def generate(
        self,
        request: LLMRequest,
        candidate: ProviderCandidate,
        openai_client_factory: Optional[Callable[..., Any]] = None,
    ) -> LLMResponse:
        model = request.model or candidate.model_name
        base = (candidate.base_url or "https://api.anthropic.com/v1").rstrip("/")
        url = f"{base}/messages"

        system_parts = [m["content"] for m in request.messages if m.get("role") == "system" and m.get("content")]
        msgs = [
            {"role": "assistant" if m.get("role") == "assistant" else "user", "content": m.get("content", "")}
            for m in request.messages
            if m.get("role") != "system"
        ]

        payload: Dict[str, Any] = {
            "model": model,
            "max_tokens": request.max_tokens,
            "temperature": request.temperature,
            "messages": msgs or [{"role": "user", "content": ""}],
        }
        if system_parts:
            payload["system"] = "\n\n".join(system_parts)

        headers = {
            "Content-Type": "application/json",
            "x-api-key": candidate.api_key,
            "anthropic-version": "2023-06-01",
        }
        if request.idempotency_key:
            headers["Idempotency-Key"] = request.idempotency_key

        t0 = time.time()
        async with httpx.AsyncClient(timeout=request.timeout_seconds) as client:
            resp = await client.post(url, json=payload, headers=headers)
        latency_ms = int((time.time() - t0) * 1000)

        if resp.status_code >= 400:
            retry_after = None
            if resp.headers.get("retry-after"):
                try:
                    retry_after = float(resp.headers["retry-after"])
                except ValueError:
                    pass
            raise ProviderHTTPError(
                f"Anthropic HTTP {resp.status_code}: {resp.text[:300]}",
                status_code=resp.status_code,
                retry_after=retry_after,
            )

        data = resp.json()
        blocks = data.get("content") or []
        text_out = "".join(b.get("text", "") for b in blocks if b.get("type") == "text")

        usage = data.get("usage") or {}
        prompt_tokens = int(usage.get("input_tokens") or 0)
        completion_tokens = int(usage.get("output_tokens") or 0)

        return LLMResponse(
            content=text_out,
            model_used=model,
            provider=candidate.provider,
            config_id=candidate.id,
            config_name=candidate.config_name,
            prompt_tokens=prompt_tokens,
            completion_tokens=completion_tokens,
            latency_ms=latency_ms,
            estimated_cost_usd=estimate_llm_cost(model, prompt_tokens, completion_tokens),
        )


def get_adapter(provider: str) -> BaseProviderAdapter:
    """Resolve provider adapter by normalized provider identifier."""
    norm = (provider or "openai").lower().strip()
    if norm in ("openai", "openai_compatible", "local-ollama", "anthropic-compat"):
        return OpenAICompatibleAdapter()
    if norm == "gemini":
        return GeminiAdapter()
    if norm == "anthropic":
        return AnthropicAdapter()
    raise ValueError(f"Unsupported LLM provider: {provider!r}")
