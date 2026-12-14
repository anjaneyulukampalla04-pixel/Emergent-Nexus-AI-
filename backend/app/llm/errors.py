"""
LLM Error Classification, Secret Masking & Safe Error Normalization.

Separates failures into:
1. Retryable transient errors (retry with exponential backoff + jitter, then failover)
2. Credential / billing / quota errors (immediate failover to next eligible key/provider)
3. Non-retryable client / validation errors (stop immediately without pointless failover)
"""

from __future__ import annotations

import asyncio
import re
from dataclasses import dataclass
from enum import Enum
from typing import Optional

import httpx
import openai


class FailureCategory(str, Enum):
    # Transient / Retryable
    RATE_LIMIT = "rate_limit"
    SERVER_ERROR = "server_error"
    TIMEOUT = "timeout"
    NETWORK_ERROR = "network_error"
    SERVICE_UNAVAILABLE = "service_unavailable"

    # Credential / Account / Quota (Failover immediately without retrying same key)
    INVALID_API_KEY = "invalid_api_key"
    AUTH_FAILURE = "auth_failure"
    QUOTA_EXCEEDED = "quota_exceeded"
    INSUFFICIENT_CREDITS = "insufficient_credits"
    BILLING_RESTRICTION = "billing_restriction"

    # Non-retryable / Non-failover (Fix request or report clearly)
    INVALID_REQUEST = "invalid_request"
    UNSUPPORTED_MODEL = "unsupported_model"
    MALFORMED_OUTPUT = "malformed_output"
    CONTEXT_WINDOW_EXCEEDED = "context_window_exceeded"
    INVALID_TOOL_SCHEMA = "invalid_tool_schema"
    VALIDATION_ERROR = "validation_error"
    POLICY_ERROR = "policy_error"
    UNKNOWN_NON_RETRYABLE = "unknown_non_retryable"


_SECRET_PATTERNS = [
    re.compile(r"\bsk-[A-Za-z0-9_\-]{10,}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_\-]{20,}\b"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._\-]{10,}\b", re.IGNORECASE),
    re.compile(r"(api[_-]?key\s*[=:]\s*['\"]?)([A-Za-z0-9_\-]{8,})", re.IGNORECASE),
    re.compile(r"(x-api-key\s*[=:]\s*['\"]?)([A-Za-z0-9_\-]{8,})", re.IGNORECASE),
]


def mask_api_key(api_key: str) -> str:
    """Return a non-reversible masked preview of an API key (e.g. 'sk-...a9f2')."""
    if not api_key:
        return "****"
    cleaned = api_key.strip()
    if len(cleaned) <= 8:
        return "*" * len(cleaned)
    prefix = cleaned[:3] if "-" not in cleaned[:6] else cleaned.split("-", 1)[0] + "-"
    if len(prefix) > 6:
        prefix = cleaned[:3]
    return f"{prefix}...{cleaned[-4:]}"


def sanitize_secret_strings(text: str) -> str:
    """Strip any accidental API keys or Bearer tokens from error messages/logs."""
    if not text:
        return ""
    sanitized = str(text)
    for idx, pattern in enumerate(_SECRET_PATTERNS):
        if idx in (3, 4):
            sanitized = pattern.sub(r"\1[REDACTED]", sanitized)
        else:
            sanitized = pattern.sub("[REDACTED]", sanitized)
    return sanitized


@dataclass
class ClassifiedLLMError:
    category: FailureCategory
    http_status: Optional[int]
    retryable_same_provider: bool
    should_failover: bool
    retry_after_seconds: Optional[float]
    user_friendly_message: str
    sanitized_detail: str
    original_exception: Exception


class AllProvidersExhaustedError(Exception):
    """Raised when all eligible LLM provider configurations fail."""

    def __init__(
        self,
        user_friendly_message: str,
        attempts: Optional[list[dict]] = None,
        last_exception: Optional[Exception] = None,
    ) -> None:
        super().__init__(user_friendly_message)
        self.user_friendly_message = user_friendly_message
        self.attempts = attempts or []
        self.last_exception = last_exception


def _extract_retry_after(exc: Exception) -> Optional[float]:
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    retry_after = getattr(exc, "retry_after", None)
    if retry_after is None and headers and hasattr(headers, "get"):
        retry_after = headers.get("retry-after") or headers.get("Retry-After")
    if retry_after is not None:
        try:
            val = float(retry_after)
            return max(0.0, min(val, 15.0))
        except (TypeError, ValueError):
            pass
    return None


def _extract_http_status(exc: Exception) -> Optional[int]:
    status_code = getattr(exc, "status_code", None)
    if isinstance(status_code, int):
        return status_code
    response = getattr(exc, "response", None)
    if response is not None:
        sc = getattr(response, "status_code", None)
        if isinstance(sc, int):
            return sc
    return None


def classify_llm_error(exc: Exception) -> ClassifiedLLMError:
    """
    Classify any LLM provider exception into a structured retry/failover decision.
    """
    raw_msg = str(exc)
    lower = raw_msg.lower()
    sanitized = sanitize_secret_strings(raw_msg)[:400]
    http_status = _extract_http_status(exc)
    retry_after = _extract_retry_after(exc)

    # 1. Context length / validation / malformed request (NEVER failover blindly)
    if any(k in lower for k in (
        "context_length_exceeded",
        "maximum context length",
        "prompt is too long",
        "tokens exceed",
        "input is too long",
    )):
        return ClassifiedLLMError(
            category=FailureCategory.CONTEXT_WINDOW_EXCEEDED,
            http_status=http_status or 400,
            retryable_same_provider=False,
            should_failover=False,
            retry_after_seconds=None,
            user_friendly_message="The request exceeds the model's context length. Shorten the prompt or context and try again.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if any(k in lower for k in ("invalid tool", "tool schema", "invalid function", "tools[")):
        return ClassifiedLLMError(
            category=FailureCategory.INVALID_TOOL_SCHEMA,
            http_status=http_status or 400,
            retryable_same_provider=False,
            should_failover=False,
            retry_after_seconds=None,
            user_friendly_message="The configured tool definition is invalid and cannot be executed.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if any(k in lower for k in ("malformed structured", "invalid response_format", "json_schema")):
        return ClassifiedLLMError(
            category=FailureCategory.MALFORMED_OUTPUT,
            http_status=http_status or 400,
            retryable_same_provider=False,
            should_failover=False,
            retry_after_seconds=None,
            user_friendly_message="The requested structured output schema is invalid.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if any(k in lower for k in ("content_policy", "safety policy", "policy violation", "moderation")):
        return ClassifiedLLMError(
            category=FailureCategory.POLICY_ERROR,
            http_status=http_status or 400,
            retryable_same_provider=False,
            should_failover=False,
            retry_after_seconds=None,
            user_friendly_message="The request was blocked by safety or policy restrictions.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    # 2. Billing / Quota / Credits / Invalid Auth -> immediate failover (no retry on same key)
    if any(k in lower for k in (
        "insufficient_quota",
        "exceeded your current quota",
        "quota exceeded",
        "resource_exhausted",
    )):
        return ClassifiedLLMError(
            category=FailureCategory.QUOTA_EXCEEDED,
            http_status=http_status or 429,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="AI provider quota exceeded.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if http_status == 402 or any(k in lower for k in (
        "insufficient credits",
        "credit balance is too low",
        "payment required",
    )):
        return ClassifiedLLMError(
            category=FailureCategory.INSUFFICIENT_CREDITS,
            http_status=http_status or 402,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=None,
            user_friendly_message="Insufficient credits on the primary AI provider account.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if any(k in lower for k in ("billing", "account deactivated", "billing hard limit")):
        return ClassifiedLLMError(
            category=FailureCategory.BILLING_RESTRICTION,
            http_status=http_status or 402,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=None,
            user_friendly_message="Billing restrictions prevent using the primary AI provider.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if (
        isinstance(exc, openai.AuthenticationError)
        or http_status == 401
        or any(k in lower for k in (
            "invalid api key",
            "incorrect api key",
            "api key not valid",
            "revoked",
            "invalid x-api-key",
            "authentication failed",
        ))
    ):
        return ClassifiedLLMError(
            category=FailureCategory.INVALID_API_KEY,
            http_status=http_status or 401,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=None,
            user_friendly_message="Primary AI provider authentication failed.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if isinstance(exc, openai.PermissionDeniedError) or http_status == 403:
        return ClassifiedLLMError(
            category=FailureCategory.AUTH_FAILURE,
            http_status=403,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=None,
            user_friendly_message="Access denied for the primary AI provider credential.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    # 3. Retryable transient errors (retry same provider once w/ backoff, then failover)
    if isinstance(exc, openai.RateLimitError) or http_status == 429 or "rate limit" in lower or "too many requests" in lower:
        return ClassifiedLLMError(
            category=FailureCategory.RATE_LIMIT,
            http_status=http_status or 429,
            retryable_same_provider=True,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="AI provider rate limit temporarily reached.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if (
        isinstance(exc, (openai.APITimeoutError, httpx.TimeoutException, asyncio.TimeoutError, TimeoutError))
        or http_status == 408
        or "timed out" in lower
        or "timeout" in lower
    ):
        return ClassifiedLLMError(
            category=FailureCategory.TIMEOUT,
            http_status=http_status or 408,
            retryable_same_provider=True,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="AI provider request timed out.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if (
        isinstance(exc, (openai.APIConnectionError, httpx.ConnectError, httpx.NetworkError))
        or "connection error" in lower
        or "network" in lower
    ):
        return ClassifiedLLMError(
            category=FailureCategory.NETWORK_ERROR,
            http_status=http_status,
            retryable_same_provider=True,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="Network connection issue reaching AI provider.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if http_status == 503 or "overloaded" in lower or "temporarily unavailable" in lower or "service unavailable" in lower:
        return ClassifiedLLMError(
            category=FailureCategory.SERVICE_UNAVAILABLE,
            http_status=http_status or 503,
            retryable_same_provider=True,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="AI provider service is temporarily overloaded or unavailable.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if isinstance(exc, openai.InternalServerError) or http_status in (500, 502, 504):
        return ClassifiedLLMError(
            category=FailureCategory.SERVER_ERROR,
            http_status=http_status or 500,
            retryable_same_provider=True,
            should_failover=True,
            retry_after_seconds=retry_after,
            user_friendly_message="AI provider encountered a temporary server error.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    # 4. Unsupported model / endpoint on this provider -> fail over to alternate provider/model
    if isinstance(exc, openai.NotFoundError) or http_status == 404 or "model_not_found" in lower or "does not exist" in lower:
        return ClassifiedLLMError(
            category=FailureCategory.UNSUPPORTED_MODEL,
            http_status=http_status or 404,
            retryable_same_provider=False,
            should_failover=True,
            retry_after_seconds=None,
            user_friendly_message="Configured model was unavailable on the provider; attempting fallback.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    if isinstance(exc, (openai.BadRequestError, openai.UnprocessableEntityError, ValueError)) or http_status in (400, 422):
        return ClassifiedLLMError(
            category=FailureCategory.INVALID_REQUEST,
            http_status=http_status or 400,
            retryable_same_provider=False,
            should_failover=False,
            retry_after_seconds=None,
            user_friendly_message="The AI request payload was rejected due to invalid parameters.",
            sanitized_detail=sanitized,
            original_exception=exc,
        )

    # Generic fallback (non-transient unless status/code explicitly indicates otherwise)
    return ClassifiedLLMError(
        category=FailureCategory.UNKNOWN_NON_RETRYABLE,
        http_status=http_status,
        retryable_same_provider=False,
        should_failover=False,
        retry_after_seconds=None,
        user_friendly_message="The AI request could not be completed due to an unexpected error.",
        sanitized_detail=sanitized,
        original_exception=exc,
    )
