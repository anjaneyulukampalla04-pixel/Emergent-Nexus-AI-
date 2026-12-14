"""
Centralized LLM Provider Manager & Automatic Failover Controller.

Coordinates:
- Workspace-scoped encrypted LLM provider configurations
- Environment variable seeding when workspace DB has no explicit configs
- Capability & context-window compatibility verification
- Concurrency-safe circuit breaker & provider health tracking
- Bounded exponential-backoff + jitter retries (respecting Retry-After)
- Immediate credential/quota failover vs transient retry-then-failover
- Persistent failover event telemetry, Prometheus metrics, and trace recording
"""

from __future__ import annotations

import asyncio
import json
import logging
import random
import threading
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Dict, List, Optional

from sqlalchemy.orm import Session

from app.config import settings
from app.llm.adapters import (
    LLMRequest,
    LLMResponse,
    ProviderCandidate,
    check_candidate_compatibility,
    get_adapter,
)
from app.llm.errors import (
    AllProvidersExhaustedError,
    ClassifiedLLMError,
    FailureCategory,
    classify_llm_error,
    mask_api_key,
    sanitize_secret_strings,
)
from app.models import (
    AgentTraceModel,
    LLMFailoverEventModel,
    LLMProviderConfigModel,
    TaskModel,
    WorkflowModel,
)
from app.observability.metrics import (
    LLM_FAILOVER_EVENTS_TOTAL,
    LLM_PROVIDER_REQUESTS_TOTAL,
)
from app.security.encryption import decrypt_value, encrypt_value

logger = logging.getLogger(__name__)


def provider_order_key(row: LLMProviderConfigModel) -> tuple[int, bool, str]:
    """Order manual workspace providers ahead of env defaults at equal priority."""
    return (
        int(row.priority or 1),
        (row.config_name or "").endswith("(Env)"),
        str(row.created_at or ""),
    )


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_aware_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt


def _model_matches_provider(model: str, provider: str) -> bool:
    """Return True only when *model* belongs to *provider*'s model family."""
    m = (model or "").lower().strip()
    p = (provider or "").lower().strip()
    if p == "gemini":
        return m.startswith(("gemini", "gemma"))
    if p == "anthropic":
        return m.startswith("claude")
    return not m.startswith(("gemini", "gemma", "claude"))


def ensure_env_providers_seeded(db: Session, workspace_id: str = "default") -> List[LLMProviderConfigModel]:
    """
    Sync encrypted provider configurations from backend `.env` when *workspace_id*
    has no manually overridden non-Env rows (so editing `.env` automatically
    adds/updates keys and clears stale cooldowns on key change).
    Never seeds placeholder or unset values.
    """
    from app.config import Settings

    existing = (
        db.query(LLMProviderConfigModel)
        .filter(LLMProviderConfigModel.workspace_id == workspace_id)
        .order_by(LLMProviderConfigModel.priority.asc())
        .all()
    )
    has_manual_rows = any(not (r.config_name or "").endswith("(Env)") for r in existing)
    if has_manual_rows:
        return existing

    # Reload .env cleanly while keeping explicit settings attrs if present
    live = Settings()
    openai_key = settings.OPENAI_API_KEY if settings.OPENAI_API_KEY not in ("", "not-set") else live.OPENAI_API_KEY
    openai_sec = settings.OPENAI_SECONDARY_API_KEY or live.OPENAI_SECONDARY_API_KEY
    gemini_key = settings.GEMINI_API_KEY or live.GEMINI_API_KEY
    anthropic_key = settings.ANTHROPIC_API_KEY or live.ANTHROPIC_API_KEY
    custom_key = settings.CUSTOM_LLM_API_KEY or live.CUSTOM_LLM_API_KEY
    custom_url = settings.CUSTOM_LLM_BASE_URL or live.CUSTOM_LLM_BASE_URL
    custom_model = settings.CUSTOM_LLM_MODEL or live.CUSTOM_LLM_MODEL

    placeholders = {"", "not-set", "your-openai-api-key-here", "your-backup-openai-api-key-here"}
    desired_specs: List[tuple[str, str, str, str, Optional[str], int]] = []
    priority = 1

    def _collect(name: str, provider: str, model: str, key: Optional[str], base_url: Optional[str] = None) -> None:
        nonlocal priority
        cleaned = (key or "").strip()
        if not cleaned or cleaned in placeholders:
            return
        desired_specs.append((name, provider, model, cleaned, base_url, priority))
        priority += 1

    _collect("Primary OpenAI (Env)", "openai", live.OPENAI_MODEL or settings.OPENAI_MODEL, openai_key, live.LLM_BASE_URL or settings.LLM_BASE_URL)
    _collect("Secondary OpenAI (Env)", "openai", live.OPENAI_SECONDARY_MODEL or settings.OPENAI_SECONDARY_MODEL, openai_sec, live.LLM_BASE_URL or settings.LLM_BASE_URL)
    _collect("Google Gemini (Env)", "gemini", live.GEMINI_MODEL or settings.GEMINI_MODEL, gemini_key)
    _collect("Anthropic Claude (Env)", "anthropic", live.ANTHROPIC_MODEL or settings.ANTHROPIC_MODEL, anthropic_key)
    if custom_key and (custom_model or "gpt-4o-mini"):
        _collect(
            "Custom OpenAI-Compatible (Env)",
            "openai_compatible",
            custom_model or "gpt-4o-mini",
            custom_key,
            custom_url,
        )

    existing_by_name = {r.config_name: r for r in existing}
    desired_names = {d[0] for d in desired_specs}
    changed = False

    # Disable/remove (Env) entries whose keys were cleared from .env
    for old_row in list(existing):
        if old_row.config_name not in desired_names:
            db.delete(old_row)
            changed = True

    result_rows: List[LLMProviderConfigModel] = []
    for name, provider, model, raw_key, base_url, prio in desired_specs:
        fp = mask_api_key(raw_key)
        row = existing_by_name.get(name)
        if row is None:
            row = LLMProviderConfigModel(
                workspace_id=workspace_id,
                config_name=name,
                provider=provider,
                model_name=model,
                base_url=base_url,
                encrypted_api_key=encrypt_value(raw_key),
                key_fingerprint=fp,
                priority=prio,
                is_enabled=True,
                supports_tools=True,
                supports_structured_output=True,
                max_context_tokens=128000,
                health_status="unknown",
            )
            db.add(row)
            changed = True
        else:
            try:
                old_raw = decrypt_value(row.encrypted_api_key)
            except Exception:
                old_raw = ""
            if old_raw != raw_key or row.model_name != model or row.base_url != base_url or row.priority != prio or not row.is_enabled:
                row.provider = provider
                row.model_name = model
                row.base_url = base_url
                row.encrypted_api_key = encrypt_value(raw_key)
                row.key_fingerprint = fp
                row.priority = prio
                row.is_enabled = True
                if old_raw != raw_key:
                    row.consecutive_failures = 0
                    row.cooldown_until = None
                    row.health_status = "unknown"
                changed = True
        result_rows.append(row)

    if changed:
        db.commit()
        for row in result_rows:
            db.refresh(row)
        logger.info("Synced %d env-configured LLM provider(s) for workspace=%s", len(result_rows), workspace_id)
    return result_rows


class LLMProviderManager:
    """
    Centralized manager & failover controller for all Aether Intelligence LLM calls.
    """

    def __init__(
        self,
        max_retries_per_provider: Optional[int] = None,
        circuit_breaker_threshold: Optional[int] = None,
        cooldown_seconds: Optional[int] = None,
        backoff_base_seconds: float = 0.25,
    ) -> None:
        self._lock = threading.RLock()
        self._circuit_state: Dict[str, Dict[str, Any]] = {}
        self.max_retries_per_provider = (
            max_retries_per_provider
            if max_retries_per_provider is not None
            else settings.LLM_MAX_RETRIES_PER_PROVIDER
        )
        self.circuit_breaker_threshold = (
            circuit_breaker_threshold
            if circuit_breaker_threshold is not None
            else settings.LLM_CIRCUIT_BREAKER_THRESHOLD
        )
        self.cooldown_seconds = (
            cooldown_seconds
            if cooldown_seconds is not None
            else settings.LLM_CIRCUIT_BREAKER_COOLDOWN_SECONDS
        )
        self.backoff_base_seconds = backoff_base_seconds

    def reset_circuit_state(self, config_id: Optional[str] = None) -> None:
        """Clear in-memory circuit breaker state (for recovery or isolated tests)."""
        with self._lock:
            if config_id is None:
                self._circuit_state.clear()
            else:
                self._circuit_state.pop(config_id, None)

    def _is_in_cooldown(self, config_id: str, db_cooldown_until: Optional[datetime] = None) -> bool:
        now = _utcnow()
        with self._lock:
            mem_state = self._circuit_state.get(config_id)
            mem_until = _as_aware_utc(mem_state.get("cooldown_until")) if mem_state else None
            if mem_until and mem_until > now:
                return True
        db_until = _as_aware_utc(db_cooldown_until)
        return bool(db_until and db_until > now)

    def _record_candidate_success(self, db: Optional[Session], candidate: ProviderCandidate) -> None:
        now = _utcnow()
        with self._lock:
            self._circuit_state[candidate.id] = {
                "consecutive_failures": 0,
                "cooldown_until": None,
            }
        if db and candidate.from_db:
            row = db.query(LLMProviderConfigModel).filter(LLMProviderConfigModel.id == candidate.id).first()
            if row:
                row.consecutive_failures = 0
                row.cooldown_until = None
                row.health_status = "healthy"
                row.last_error_category = None
                row.success_count = (row.success_count or 0) + 1
                row.last_success_at = now
                db.commit()

    def _record_candidate_failure(
        self,
        db: Optional[Session],
        candidate: ProviderCandidate,
        classified: ClassifiedLLMError,
        triggered_failover: bool = False,
    ) -> None:
        now = _utcnow()
        with self._lock:
            state = self._circuit_state.setdefault(
                candidate.id, {"consecutive_failures": 0, "cooldown_until": None}
            )
            state["consecutive_failures"] = int(state.get("consecutive_failures", 0)) + 1
            opened = state["consecutive_failures"] >= self.circuit_breaker_threshold
            cooldown_until = now + timedelta(seconds=self.cooldown_seconds) if opened else None
            if cooldown_until:
                state["cooldown_until"] = cooldown_until

        if db and candidate.from_db:
            row = db.query(LLMProviderConfigModel).filter(LLMProviderConfigModel.id == candidate.id).first()
            if row:
                row.failure_count = (row.failure_count or 0) + 1
                row.consecutive_failures = (row.consecutive_failures or 0) + 1
                row.last_failure_at = now
                row.last_error_category = classified.category.value
                if triggered_failover:
                    row.failover_count = (row.failover_count or 0) + 1
                if row.consecutive_failures >= self.circuit_breaker_threshold:
                    row.health_status = "cooldown"
                    row.cooldown_until = now + timedelta(seconds=self.cooldown_seconds)
                elif classified.category in (
                    FailureCategory.INVALID_API_KEY,
                    FailureCategory.AUTH_FAILURE,
                    FailureCategory.INSUFFICIENT_CREDITS,
                    FailureCategory.BILLING_RESTRICTION,
                ):
                    row.health_status = "unhealthy"
                else:
                    row.health_status = "degraded"
                db.commit()

    def _update_execution_status(
        self,
        db: Optional[Session],
        request: LLMRequest,
        provider: Optional[str],
        model: Optional[str],
        failover_status: str,
        failover_message: str,
    ) -> None:
        if db is None:
            return
        if request.task_id:
            t = db.query(TaskModel).filter(TaskModel.id == request.task_id).first()
            if t:
                if provider:
                    t.active_provider = provider
                if model:
                    t.active_model = model
                t.failover_status = failover_status
                t.failover_message = failover_message
                db.commit()
        if request.workflow_id:
            wf = db.query(WorkflowModel).filter(WorkflowModel.id == request.workflow_id).first()
            if wf:
                if provider:
                    wf.active_provider = provider
                if model:
                    wf.active_model = model
                wf.failover_status = failover_status
                wf.failover_message = failover_message
                db.commit()

    def _record_failover_event(
        self,
        db: Optional[Session],
        workspace_id: str,
        request: LLMRequest,
        orig: ProviderCandidate,
        fallback: Optional[ProviderCandidate],
        classified: ClassifiedLLMError,
        retry_attempt: int,
        outcome: str,
        latency_ms: int = 0,
        prompt_tokens: int = 0,
        completion_tokens: int = 0,
        cost_usd: float = 0.0,
    ) -> Dict[str, Any]:
        LLM_FAILOVER_EVENTS_TOTAL.labels(
            from_provider=orig.provider,
            to_provider=fallback.provider if fallback else "none",
            failure_category=classified.category.value,
            outcome=outcome,
        ).inc()

        event_dict = {
            "original_provider": orig.provider,
            "original_model": orig.model_name,
            "original_config_name": orig.config_name,
            "fallback_provider": fallback.provider if fallback else None,
            "fallback_model": fallback.model_name if fallback else None,
            "fallback_config_name": fallback.config_name if fallback else None,
            "failure_category": classified.category.value,
            "http_status": classified.http_status,
            "retry_attempt": retry_attempt,
            "recovery_outcome": outcome,
            "latency_ms": latency_ms,
        }

        if db is not None:
            db.add(
                LLMFailoverEventModel(
                    workspace_id=workspace_id,
                    task_id=request.task_id,
                    workflow_id=request.workflow_id,
                    execution_id=request.execution_id,
                    agent_role=request.agent_role,
                    original_provider=orig.provider,
                    original_model=orig.model_name,
                    original_config_name=orig.config_name,
                    fallback_provider=fallback.provider if fallback else None,
                    fallback_model=fallback.model_name if fallback else None,
                    fallback_config_name=fallback.config_name if fallback else None,
                    failure_category=classified.category.value,
                    http_status=classified.http_status,
                    retry_attempt=retry_attempt,
                    recovery_outcome=outcome,
                    latency_ms=latency_ms,
                    prompt_tokens=prompt_tokens,
                    completion_tokens=completion_tokens,
                    estimated_cost_usd=cost_usd,
                    error_summary=sanitize_secret_strings(classified.sanitized_detail)[:400],
                )
            )
            if request.workflow_id:
                db.add(
                    AgentTraceModel(
                        workspace_id=workspace_id,
                        workflow_id=request.workflow_id,
                        agent_job_id=request.execution_id,
                        agent_role=request.agent_role or "orchestrator",
                        event_type="failover",
                        model_used=(fallback.model_name if fallback else orig.model_name),
                        latency_ms=latency_ms,
                        prompt_tokens=prompt_tokens,
                        completion_tokens=completion_tokens,
                        estimated_cost_usd=cost_usd,
                        event_data=json.dumps(event_dict),
                    )
                )
            db.commit()
        return event_dict

    def _resolve_candidates(
        self,
        db: Optional[Session],
        workspace_id: str,
        fallback_api_key: Optional[str],
        fallback_model: Optional[str],
        fallback_base_url: Optional[str],
        explicit_candidates: Optional[List[ProviderCandidate]],
    ) -> List[ProviderCandidate]:
        if explicit_candidates is not None:
            return sorted(explicit_candidates, key=lambda c: c.priority)

        candidates: List[ProviderCandidate] = []
        if db is not None:
            ensure_env_providers_seeded(db, workspace_id=workspace_id)
            rows = (
                db.query(LLMProviderConfigModel)
                .filter(
                    LLMProviderConfigModel.workspace_id == workspace_id,
                    LLMProviderConfigModel.is_enabled.is_(True),
                )
                .all()
            )
            rows.sort(key=provider_order_key)
            for row in rows:
                if self._is_in_cooldown(row.id, row.cooldown_until):
                    logger.warning(
                        "Skipping LLM config %s (%s) — circuit breaker cooldown active",
                        row.config_name,
                        row.provider,
                    )
                    continue
                try:
                    raw_key = decrypt_value(row.encrypted_api_key)
                except Exception:
                    logger.error("Could not decrypt key for LLM config id=%s", row.id)
                    continue
                candidates.append(
                    ProviderCandidate(
                        id=row.id,
                        config_name=row.config_name,
                        provider=row.provider,
                        model_name=row.model_name,
                        api_key=raw_key,
                        priority=row.priority,
                        base_url=row.base_url,
                        supports_tools=bool(row.supports_tools),
                        supports_structured_output=bool(row.supports_structured_output),
                        max_context_tokens=int(row.max_context_tokens or 128000),
                        from_db=True,
                    )
                )

        if not candidates and fallback_api_key and fallback_api_key != "not-set":
            candidates.append(
                ProviderCandidate(
                    id="direct-primary",
                    config_name="Configured Primary Provider",
                    provider=settings.LLM_PROVIDER or "openai",
                    model_name=fallback_model or settings.OPENAI_MODEL,
                    api_key=fallback_api_key,
                    priority=1,
                    base_url=fallback_base_url or settings.LLM_BASE_URL,
                    supports_tools=True,
                    supports_structured_output=True,
                    max_context_tokens=128000,
                    from_db=False,
                )
            )
        else:
            # Filter in-memory cooldown for explicit/direct candidates if not DB-backed
            candidates = [c for c in candidates if not self._is_in_cooldown(c.id)]

        return candidates

    async def execute(
        self,
        request: LLMRequest,
        *,
        db: Optional[Session] = None,
        workspace_id: str = "default",
        fallback_api_key: Optional[str] = None,
        fallback_model: Optional[str] = None,
        fallback_base_url: Optional[str] = None,
        explicit_candidates: Optional[List[ProviderCandidate]] = None,
        openai_client_factory: Optional[Callable[..., Any]] = None,
        adapter_override: Optional[Callable[[str], Any]] = None,
        reraise_on_single_candidate_failure: bool = False,
    ) -> LLMResponse:
        """
        Execute an LLM request with bounded retries, error classification,
        circuit breaking, and automatic multi-provider / multi-key failover.
        """
        if not request.idempotency_key:
            request.idempotency_key = f"aether-{uuid.uuid4()}"

        candidates = self._resolve_candidates(
            db=db,
            workspace_id=workspace_id,
            fallback_api_key=fallback_api_key,
            fallback_model=fallback_model,
            fallback_base_url=fallback_base_url,
            explicit_candidates=explicit_candidates,
        )

        # Preserve explicit candidate cooldown check too
        if explicit_candidates is not None:
            candidates = [c for c in candidates if not self._is_in_cooldown(c.id)]

        if not candidates:
            msg = "All configured AI providers are temporarily unavailable or disabled. Please check LLM Provider Management."
            self._update_execution_status(db, request, None, None, "all_unavailable", msg)
            raise AllProvidersExhaustedError(user_friendly_message=msg)

        # Preserve caller requested model only for matching primary/first OpenAI candidate if explicit model set,
        # otherwise each fallback uses its own configured model_name seamlessly.
        primary_candidate = candidates[0]
        attempts_log: List[Dict[str, Any]] = []
        first_failure_classified: Optional[ClassifiedLLMError] = None
        last_exc: Optional[Exception] = None
        failover_events: List[Dict[str, Any]] = []
        used_failover = False

        for cand_idx, cand in enumerate(candidates):
            compatible, compat_reason = check_candidate_compatibility(cand, request)
            if not compatible:
                logger.warning("Skipping incompatible fallback candidate %s: %s", cand.config_name, compat_reason)
                attempts_log.append({"config": cand.config_name, "skipped": compat_reason})
                continue

            if cand_idx > 0:
                used_failover = True
                self._update_execution_status(
                    db,
                    request,
                    cand.provider,
                    cand.model_name,
                    "switching",
                    "Primary AI provider temporarily unavailable. Connecting to backup provider...",
                )

            # Only apply request.model if it actually matches this candidate's provider family;
            # never send e.g. 'gpt-4o-mini' to Gemini or Anthropic when OpenAI is in cooldown.
            effective_model = (
                request.model
                if (cand_idx == 0 and request.model and _model_matches_provider(request.model, cand.provider))
                else cand.model_name
            )
            cand_request = LLMRequest(
                messages=request.messages,
                model=effective_model,
                temperature=request.temperature,
                max_tokens=request.max_tokens,
                timeout_seconds=request.timeout_seconds or settings.LLM_REQUEST_TIMEOUT_SECONDS,
                requires_tools=request.requires_tools,
                requires_structured_output=request.requires_structured_output,
                estimated_input_tokens=request.estimated_input_tokens,
                idempotency_key=request.idempotency_key,
                agent_role=request.agent_role,
                task_id=request.task_id,
                workflow_id=request.workflow_id,
                execution_id=request.execution_id,
            )

            adapter = adapter_override(cand.provider) if adapter_override else get_adapter(cand.provider)
            max_attempts = 1 + max(0, self.max_retries_per_provider)

            for attempt in range(max_attempts):
                try:
                    resp = await adapter.generate(
                        cand_request,
                        cand,
                        openai_client_factory=openai_client_factory,
                    )
                    self._record_candidate_success(db, cand)
                    LLM_PROVIDER_REQUESTS_TOTAL.labels(
                        provider=cand.provider, model=resp.model_used, status="success"
                    ).inc()

                    if used_failover and first_failure_classified is not None:
                        ev = self._record_failover_event(
                            db=db,
                            workspace_id=workspace_id,
                            request=request,
                            orig=primary_candidate,
                            fallback=cand,
                            classified=first_failure_classified,
                            retry_attempt=attempt + 1,
                            outcome="recovered",
                            latency_ms=resp.latency_ms,
                            prompt_tokens=resp.prompt_tokens,
                            completion_tokens=resp.completion_tokens,
                            cost_usd=resp.estimated_cost_usd,
                        )
                        failover_events.append(ev)
                        resp.used_failover = True
                        resp.recovery_status = "fallback_active"
                        resp.status_message = "Backup AI provider connected. Task execution resumed."
                        resp.failover_events = failover_events
                        self._update_execution_status(
                            db, request, cand.provider, resp.model_used, "recovered", resp.status_message
                        )
                    else:
                        if attempt > 0 and first_failure_classified is not None:
                            ev = self._record_failover_event(
                                db=db,
                                workspace_id=workspace_id,
                                request=request,
                                orig=cand,
                                fallback=cand,
                                classified=first_failure_classified,
                                retry_attempt=attempt + 1,
                                outcome="retried_primary_recovered",
                                latency_ms=resp.latency_ms,
                                prompt_tokens=resp.prompt_tokens,
                                completion_tokens=resp.completion_tokens,
                                cost_usd=resp.estimated_cost_usd,
                            )
                            failover_events.append(ev)
                        is_cooldown_fallback = cand.priority > 1 and cand.from_db
                        resp.used_failover = is_cooldown_fallback
                        resp.recovery_status = "fallback_active" if is_cooldown_fallback else "primary_active"
                        resp.status_message = (
                            "Backup AI provider connected (primary in cooldown). Task execution resumed."
                            if is_cooldown_fallback
                            else "Primary provider active."
                        )
                        resp.failover_events = failover_events
                        self._update_execution_status(
                            db,
                            request,
                            cand.provider,
                            resp.model_used,
                            "fallback_active" if is_cooldown_fallback else "primary_active",
                            resp.status_message,
                        )
                    return resp

                except Exception as exc:
                    last_exc = exc
                    classified = classify_llm_error(exc)
                    if first_failure_classified is None:
                        first_failure_classified = classified

                    LLM_PROVIDER_REQUESTS_TOTAL.labels(
                        provider=cand.provider, model=effective_model, status=classified.category.value
                    ).inc()
                    logger.warning(
                        "LLM call failed [config=%s provider=%s attempt=%d/%d category=%s]: %s",
                        cand.config_name,
                        cand.provider,
                        attempt + 1,
                        max_attempts,
                        classified.category.value,
                        classified.sanitized_detail,
                    )
                    attempts_log.append({
                        "config": cand.config_name,
                        "provider": cand.provider,
                        "model": effective_model,
                        "category": classified.category.value,
                        "attempt": attempt + 1,
                    })

                    # Non-retryable client/prompt error -> stop immediately without pointless failover!
                    if not classified.should_failover and not classified.retryable_same_provider:
                        self._record_failover_event(
                            db=db,
                            workspace_id=workspace_id,
                            request=request,
                            orig=cand,
                            fallback=None,
                            classified=classified,
                            retry_attempt=attempt + 1,
                            outcome="non_retryable",
                        )
                        self._update_execution_status(
                            db, request, cand.provider, effective_model, "non_retryable", classified.user_friendly_message
                        )
                        raise classified.original_exception

                    # Retry same provider only if transient AND attempts remain
                    if classified.retryable_same_provider and (attempt + 1) < max_attempts:
                        if self.backoff_base_seconds > 0:
                            delay = classified.retry_after_seconds
                            if delay is None:
                                delay = self.backoff_base_seconds * (2 ** attempt) + random.uniform(0.0, 0.05)
                            await asyncio.sleep(min(delay, 2.0))
                        continue

                    # Either non-retryable credential/quota issue or retries exhausted on this candidate -> break to next provider!
                    has_more = (cand_idx + 1) < len(candidates)
                    self._record_candidate_failure(db, cand, classified, triggered_failover=has_more)
                    break

        # All candidates exhausted
        if reraise_on_single_candidate_failure and len(candidates) == 1 and last_exc is not None:
            raise last_exc

        final_classified = first_failure_classified or (classify_llm_error(last_exc) if last_exc else None)
        if final_classified:
            self._record_failover_event(
                db=db,
                workspace_id=workspace_id,
                request=request,
                orig=primary_candidate,
                fallback=None,
                classified=final_classified,
                retry_attempt=len(attempts_log),
                outcome="exhausted",
            )
        friendly = self._exhausted_providers_message(final_classified)
        self._update_execution_status(db, request, None, None, "all_unavailable", friendly)
        raise AllProvidersExhaustedError(
            user_friendly_message=friendly,
            attempts=attempts_log,
            last_exception=last_exc,
        )

    @staticmethod
    def _exhausted_providers_message(classified: Optional[ClassifiedLLMError]) -> str:
        """Give users a useful next step when every configured `.env` provider has failed."""
        if classified is None:
            return (
                "All configured AI providers in backend/.env are temporarily unavailable or failed. "
                "Update your backup keys in backend/.env and retry."
            )

        messages = {
            FailureCategory.BILLING_RESTRICTION: (
                "All configured AI providers are unavailable due to billing restrictions or exhausted credits. "
                "Add credits or configure a working backup API key in backend/.env and retry."
            ),
            FailureCategory.INSUFFICIENT_CREDITS: (
                "The configured AI provider accounts have insufficient credits. "
                "Add a working backup key (e.g. GEMINI_API_KEY or ANTHROPIC_API_KEY) in backend/.env and retry."
            ),
            FailureCategory.QUOTA_EXCEEDED: (
                "The configured AI provider accounts reached their quota limits. "
                "Add a working backup key in backend/.env and retry."
            ),
            FailureCategory.INVALID_API_KEY: (
                "The configured AI provider rejected its API key. "
                "Verify and update your API keys in backend/.env, then retry."
            ),
            FailureCategory.AUTH_FAILURE: (
                "The configured AI provider denied access. "
                "Verify your API key permissions in backend/.env, then retry."
            ),
            FailureCategory.RATE_LIMIT: (
                "All configured AI providers hit rate limits. Wait briefly or add a backup key in backend/.env and retry."
            ),
        }
        return messages.get(
            classified.category,
            "All configured AI providers in backend/.env are temporarily unavailable or failed. "
            "Verify or add backup API keys in backend/.env and retry.",
        )


llm_manager = LLMProviderManager()
