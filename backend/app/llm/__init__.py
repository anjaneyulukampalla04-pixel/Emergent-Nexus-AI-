"""
Centralized Multi-Provider LLM Management & Automatic Failover package.
"""

from app.llm.adapters import (
    AnthropicAdapter,
    BaseProviderAdapter,
    GeminiAdapter,
    LLMRequest,
    LLMResponse,
    OpenAICompatibleAdapter,
    ProviderCandidate,
    ProviderHTTPError,
)
from app.llm.errors import (
    AllProvidersExhaustedError,
    ClassifiedLLMError,
    FailureCategory,
    classify_llm_error,
    mask_api_key,
    sanitize_secret_strings,
)
from app.llm.manager import (
    LLMProviderManager,
    ensure_env_providers_seeded,
    llm_manager,
)

__all__ = [
    "AllProvidersExhaustedError",
    "AnthropicAdapter",
    "BaseProviderAdapter",
    "ClassifiedLLMError",
    "FailureCategory",
    "GeminiAdapter",
    "LLMProviderManager",
    "LLMRequest",
    "LLMResponse",
    "OpenAICompatibleAdapter",
    "ProviderCandidate",
    "ProviderHTTPError",
    "classify_llm_error",
    "ensure_env_providers_seeded",
    "llm_manager",
    "mask_api_key",
    "sanitize_secret_strings",
]
