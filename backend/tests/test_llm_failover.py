"""
Comprehensive Automated Tests for Aether Intelligence Multi-Provider LLM
Management & Automatic Failover System (all 18 required test scenarios).

Uses mocked provider responses (no external paid API keys required).
"""

from __future__ import annotations

import asyncio
import logging
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import openai
import pytest

from app.agents.specialized_agents import SpecializedAgent
from app.config import settings
from app.llm.adapters import LLMRequest, ProviderHTTPError
from app.llm.errors import AllProvidersExhaustedError, FailureCategory, mask_api_key
from app.llm.manager import LLMProviderManager, provider_order_key
from app.models import (
    AgentJobModel,
    LLMFailoverEventModel,
    LLMProviderConfigModel,
    TaskModel,
    UserModel,
    WorkspaceMemberModel,
    WorkflowModel,
)
from app.security.encryption import encrypt_value


def _mock_completion(text: str, prompt_tokens: int = 20, completion_tokens: int = 10):
    msg = MagicMock()
    msg.content = text
    choice = MagicMock()
    choice.message = msg
    comp = MagicMock()
    comp.choices = [choice]
    comp.usage = MagicMock(prompt_tokens=prompt_tokens, completion_tokens=completion_tokens)
    return comp


def _seed_providers(client, configs: list[dict]) -> list[dict]:
    created = []
    for cfg in configs:
        res = client.post("/api/llm/providers", json=cfg)
        assert res.status_code == 201, res.text
        created.append(res.json())
    return created


class TestLLMProviderCRUDAndSecurity:
    def test_env_source_label_is_reserved_for_manual_provider_configs(self, client):
        response = client.post(
            "/api/llm/providers",
            json={
                "config_name": "Spoofed Provider (Env)",
                "provider": "openai",
                "model_name": "gpt-4o-mini",
                "api_key": "sk-test-reserved-label-12345",
                "priority": 1,
            },
        )
        assert response.status_code == 422
        assert "reserved" in response.text.lower()

    def test_masked_keys_never_expose_raw_secret_and_crud_works(self, client, db_session):
        secret_key = "sk-test-super-secret-value-9988"
        res = client.post(
            "/api/llm/providers",
            json={
                "config_name": "Primary OpenAI",
                "provider": "openai",
                "model_name": "gpt-4o-mini",
                "api_key": secret_key,
                "priority": 1,
            },
        )
        assert res.status_code == 201
        body = res.json()
        assert body["masked_key"] == mask_api_key(secret_key)
        assert body["source"] == "workspace"
        assert secret_key not in res.text

        listed = client.get("/api/llm/providers")
        assert listed.status_code == 200
        assert secret_key not in listed.text

        # Verify DB stores encrypted ciphertext rather than plaintext
        row = db_session.query(LLMProviderConfigModel).filter(LLMProviderConfigModel.id == body["id"]).first()
        assert row is not None
        assert row.encrypted_api_key != secret_key
        assert secret_key not in row.encrypted_api_key

        # Update priority & disable
        upd = client.put(f"/api/llm/providers/{body['id']}", json={"priority": 2, "is_enabled": False})
        assert upd.status_code == 200
        assert upd.json()["priority"] == 2
        assert upd.json()["is_enabled"] is False
        spoofed_source = client.put(
            f"/api/llm/providers/{body['id']}",
            json={"config_name": "Manual Provider (Env)"},
        )
        assert spoofed_source.status_code == 422

        # Delete
        dele = client.delete(f"/api/llm/providers/{body['id']}")
        assert dele.status_code == 200

    def test_workspace_provider_precedes_env_default_at_equal_priority(self):
        env_default = SimpleNamespace(config_name="Primary OpenAI (Env)", priority=1, created_at="2026-01-01")
        workspace_override = SimpleNamespace(config_name="Workspace OpenAI", priority=1, created_at="2026-01-02")
        ordered = sorted([env_default, workspace_override], key=provider_order_key)
        assert ordered[0] is workspace_override
        assert ordered[1] is env_default

    def test_provider_manager_uses_workspace_override_before_env_default_on_tie(self, client, db_session):
        manual = _seed_providers(client, [{
            "config_name": "Workspace OpenAI",
            "provider": "openai",
            "model_name": "gpt-4o-mini",
            "api_key": "sk-workspace-primary-12345",
            "priority": 1,
        }])[0]
        env_key = "sk-environment-default-12345"
        env_row = LLMProviderConfigModel(
            workspace_id="default",
            config_name="Primary OpenAI (Env)",
            provider="openai",
            model_name="gpt-4o-mini",
            encrypted_api_key=encrypt_value(env_key),
            key_fingerprint=mask_api_key(env_key),
            priority=1,
            is_enabled=True,
        )
        db_session.add(env_row)
        db_session.commit()

        candidates = LLMProviderManager()._resolve_candidates(
            db_session,
            workspace_id="default",
            fallback_api_key=None,
            fallback_model=None,
            fallback_base_url=None,
            explicit_candidates=None,
        )

        assert candidates[0].id == manual["id"]
        assert candidates[1].id == env_row.id

    def test_unauthorized_users_cannot_modify_provider_configs(self, client, db_session, monkeypatch):
        # Register admin, editor, reader
        admin_res = client.post(
            "/api/v1/auth/register",
            json={"email": "llmadmin@aether.ai", "full_name": "Admin", "password": "Password#123", "role": "admin"},
        )
        reader_res = client.post(
            "/api/v1/auth/register",
            json={"email": "llmreader@aether.ai", "full_name": "Reader", "password": "Password#123", "role": "reader"},
        )
        editor_res = client.post(
            "/api/v1/auth/register",
            json={"email": "llmeditor@aether.ai", "full_name": "Editor", "password": "Password#123", "role": "editor"},
        )
        for response, role in ((admin_res, "admin"), (reader_res, "reader"), (editor_res, "editor")):
            assert response.status_code == 201
            user = db_session.query(UserModel).filter_by(id=response.json()["user"]["id"]).one()
            user.role = role
            membership = db_session.query(WorkspaceMemberModel).filter_by(
                workspace_id="default", user_id=user.id
            ).one()
            membership.role = role
        db_session.commit()
        admin_tok = admin_res.json()["access_token"]
        reader_tok = reader_res.json()["access_token"]
        editor_tok = editor_res.json()["access_token"]

        payload = {
            "config_name": "Restricted Key",
            "provider": "openai",
            "model_name": "gpt-4o-mini",
            "api_key": "sk-restricted-12345678",
            "priority": 1,
        }

        # Enforce REQUIRE_AUTH for unauthenticated check
        monkeypatch.setattr(settings, "REQUIRE_AUTH", True)
        assert client.post("/api/llm/providers", json=payload).status_code == 401
        assert client.post("/api/llm/providers", json=payload, headers={"Authorization": f"Bearer {reader_tok}"}).status_code == 403
        assert client.post("/api/llm/providers", json=payload, headers={"Authorization": f"Bearer {editor_tok}"}).status_code == 403

        ok = client.post("/api/llm/providers", json=payload, headers={"Authorization": f"Bearer {admin_tok}"})
        assert ok.status_code == 201
        pid = ok.json()["id"]
        assert client.delete(f"/api/llm/providers/{pid}", headers={"Authorization": f"Bearer {reader_tok}"}).status_code == 403


class TestFailoverControllerAndErrorClassification:
    def setup_method(self):
        from app.llm.manager import llm_manager
        llm_manager.reset_circuit_state()
        llm_manager.backoff_base_seconds = 0.0

    def test_1_primary_provider_succeeds(self, client, db_session):
        created = _seed_providers(client, [{
            "config_name": "Primary OpenAI",
            "provider": "openai",
            "model_name": "gpt-4o-mini",
            "api_key": "sk-primary-111111",
            "priority": 1,
        }])
        provider_row = db_session.query(LLMProviderConfigModel).filter(
            LLMProviderConfigModel.id == created[0]["id"]
        ).first()
        provider_row.last_error_category = "network_error"
        db_session.commit()

        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=_mock_completion("Primary OK"))
            mock_cls.return_value = inst

            res = client.post("/api/v1/tasks", json={"description": "Summarize Q1 growth"})
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "completed"
            assert data["result"] == "Primary OK"
            assert data["active_provider"] == "openai"
            assert data["failover_status"] == "primary_active"
        db_session.refresh(provider_row)
        assert provider_row.last_error_category is None

    def test_2_and_6_rate_limit_retries_then_same_provider_secondary_key_succeeds(self, client, db_session):
        _seed_providers(client, [
            {"config_name": "OpenAI Key 1", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-key1-aaaaaaaa", "priority": 1},
            {"config_name": "OpenAI Key 2", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-key2-bbbbbbbb", "priority": 2},
        ])

        def _client_factory(**kwargs):
            inst = MagicMock()
            if kwargs["api_key"] == "sk-key1-aaaaaaaa":
                inst.chat.completions.create = AsyncMock(
                    side_effect=openai.RateLimitError(
                        message="Rate limit hit",
                        response=MagicMock(status_code=429, headers={"retry-after": "0"}),
                        body=None,
                    )
                )
            else:
                inst.chat.completions.create = AsyncMock(return_value=_mock_completion("Recovered via Key 2"))
            return inst

        with patch("app.agents.task_agent.AsyncOpenAI", side_effect=_client_factory) as spy:
            res = client.post("/api/v1/tasks", json={"description": "Generate summary"})
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "completed"
            assert data["result"] == "Recovered via Key 2"
            assert data["failover_status"] == "recovered"
            assert "Backup AI provider connected" in data["failover_message"]
            # Key 1 tried 2 times (initial + 1 retry), then Key 2 called once
            key1_calls = [c for c in spy.call_args_list if c.kwargs.get("api_key") == "sk-key1-aaaaaaaa"]
            key2_calls = [c for c in spy.call_args_list if c.kwargs.get("api_key") == "sk-key2-bbbbbbbb"]
            assert len(key1_calls) == 2
            assert len(key2_calls) == 1

    def test_3_and_7_server_error_fails_over_to_secondary_gemini_provider(self, client, db_session):
        _seed_providers(client, [
            {"config_name": "Primary OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-primary-err", "priority": 1},
            {"config_name": "Secondary Gemini", "provider": "gemini", "model_name": "gemini-2.5-flash", "api_key": "AIzaSyGeminiBackupKey123456", "priority": 2},
        ])

        def _openai_fail(**kwargs):
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.InternalServerError(
                    message="503 Service Unavailable",
                    response=MagicMock(status_code=503, headers={}),
                    body=None,
                )
            )
            return inst

        mock_http_resp = MagicMock()
        mock_http_resp.status_code = 200
        mock_http_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Gemini fallback response"}]}}],
            "usageMetadata": {"promptTokenCount": 15, "candidatesTokenCount": 12},
        }

        with patch("app.agents.task_agent.AsyncOpenAI", side_effect=_openai_fail), \
             patch("app.llm.adapters.httpx.AsyncClient.post", new=AsyncMock(return_value=mock_http_resp)):
            res = client.post("/api/v1/tasks", json={"description": "Analyze market trends"})
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "completed"
            assert data["result"] == "Gemini fallback response"
            assert data["active_provider"] == "gemini"
            assert data["active_model"] == "gemini-2.5-flash"
            assert data["failover_status"] == "recovered"

        # Check failover analytics & history endpoints (Requirement 18)
        hist = client.get("/api/llm/failover/history").json()
        assert len(hist) >= 1
        assert hist[0]["original_provider"] == "openai"
        assert hist[0]["fallback_provider"] == "gemini"
        assert hist[0]["recovery_outcome"] == "recovered"

        usage = client.get("/api/llm/usage").json()
        assert usage["total_failovers"] >= 1
        assert usage["recovered_events"] >= 1

    def test_4_and_5_invalid_key_and_quota_exhausted_failover_without_wasted_retries(self, client, caplog):
        caplog.set_level(logging.DEBUG)
        bad_key = "sk-revoked-secret-token-99999"
        quota_key = "sk-quota-empty-token-88888"
        good_anthropic_key = "sk-ant-valid-key-77777"

        _seed_providers(client, [
            {"config_name": "Invalid OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": bad_key, "priority": 1},
            {"config_name": "Quota OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": quota_key, "priority": 2},
            {"config_name": "Backup Claude", "provider": "anthropic", "model_name": "claude-3-5-sonnet-20241022", "api_key": good_anthropic_key, "priority": 3},
        ])

        call_counts = {bad_key: 0, quota_key: 0}

        def _openai_router(**kwargs):
            inst = MagicMock()
            k = kwargs["api_key"]
            call_counts[k] = call_counts.get(k, 0) + 1
            if k == bad_key:
                err = openai.AuthenticationError(
                    message=f"Invalid API key provided: {bad_key}",
                    response=MagicMock(status_code=401, headers={}),
                    body=None,
                )
            else:
                err = openai.RateLimitError(
                    message="You exceeded your current quota (insufficient_quota).",
                    response=MagicMock(status_code=429, headers={}),
                    body=None,
                )
            inst.chat.completions.create = AsyncMock(side_effect=err)
            return inst

        mock_claude_resp = MagicMock()
        mock_claude_resp.status_code = 200
        mock_claude_resp.json.return_value = {
            "content": [{"type": "text", "text": "Anthropic tertiary recovery OK"}],
            "usage": {"input_tokens": 18, "output_tokens": 9},
        }

        with patch("app.agents.task_agent.AsyncOpenAI", side_effect=_openai_router), \
             patch("app.llm.adapters.httpx.AsyncClient.post", new=AsyncMock(return_value=mock_claude_resp)):
            res = client.post("/api/v1/tasks", json={"description": "Test multi-provider failover"})
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "completed"
            assert data["result"] == "Anthropic tertiary recovery OK"
            assert data["active_provider"] == "anthropic"

        # Immediate failover on 401 & insufficient_quota: zero wasted retries on same key!
        assert call_counts[bad_key] == 1
        assert call_counts[quota_key] == 1

        # Requirement 15: Raw API keys must NEVER appear in logs or HTTP responses
        assert bad_key not in caplog.text
        assert quota_key not in caplog.text
        assert good_anthropic_key not in caplog.text
        assert bad_key not in res.text

    def test_8_and_9_all_providers_unavailable_returns_friendly_error(self, client):
        _seed_providers(client, [
            {"config_name": "Dead OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-dead-1", "priority": 1},
            {"config_name": "Dead Gemini", "provider": "gemini", "model_name": "gemini-2.5-flash", "api_key": "AIzaSyDeadKey22222222222222", "priority": 2},
        ])

        def _openai_err(**kwargs):
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.APIConnectionError(request=MagicMock())
            )
            return inst

        gemini_503 = MagicMock(status_code=503, text="Upstream overloaded", headers={})

        with patch("app.agents.task_agent.AsyncOpenAI", side_effect=_openai_err), \
             patch("app.llm.adapters.httpx.AsyncClient.post", new=AsyncMock(return_value=gemini_503)):
            res = client.post("/api/v1/tasks", json={"description": "Should fail safely"})
            assert res.status_code == 201
            data = res.json()
            assert data["status"] == "failed"
            assert data["failover_status"] == "all_unavailable"
            assert "temporarily unavailable" in data["error"].lower()
            assert "sk-dead-1" not in data["error"]
            assert "AIzaSyDeadKey" not in data["error"]

    def test_10_non_retryable_context_error_does_not_failover(self, client):
        _seed_providers(client, [
            {"config_name": "Primary OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-p1", "priority": 1},
            {"config_name": "Backup OpenAI", "provider": "openai", "model_name": "gpt-4o", "api_key": "sk-p2", "priority": 2},
        ])

        called_keys = []

        def _ctx_err(**kwargs):
            called_keys.append(kwargs["api_key"])
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.BadRequestError(
                    message="This model's maximum context length is exceeded (context_length_exceeded).",
                    response=MagicMock(status_code=400, headers={}),
                    body=None,
                )
            )
            return inst

        with patch("app.agents.task_agent.AsyncOpenAI", side_effect=_ctx_err):
            res = client.post("/api/v1/tasks", json={"description": "Huge prompt"})
            assert res.status_code == 201
            assert res.json()["status"] == "failed"

        # Backup provider MUST NOT be called on non-retryable client error
        assert called_keys == ["sk-p1"]

    def test_11_and_12_retry_limits_and_circuit_breaker_cooldown(self, client, db_session):
        created = _seed_providers(client, [
            {"config_name": "Flaky Primary", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-flaky-1", "priority": 1},
            {"config_name": "Healthy Secondary", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-healthy-2", "priority": 2},
        ])

        mgr = LLMProviderManager(
            max_retries_per_provider=1,
            circuit_breaker_threshold=1,  # open circuit after first failed candidate cycle
            cooldown_seconds=120,
            backoff_base_seconds=0.0,
        )

        called_keys = []

        def _factory(**kwargs):
            called_keys.append(kwargs["api_key"])
            inst = MagicMock()
            if kwargs["api_key"] == "sk-flaky-1":
                inst.chat.completions.create = AsyncMock(
                    side_effect=openai.RateLimitError(
                        message="rate limit", response=MagicMock(status_code=429, headers={}), body=None
                    )
                )
            else:
                inst.chat.completions.create = AsyncMock(return_value=_mock_completion("OK"))
            return inst

        req = LLMRequest(messages=[{"role": "user", "content": "Hello"}])
        # Request 1: calls flaky twice (1 + 1 retry), fails over to healthy-2, opens circuit on primary
        r1 = asyncio.run(mgr.execute(req, db=db_session, workspace_id="default", openai_client_factory=_factory))
        assert r1.content == "OK"
        assert called_keys.count("sk-flaky-1") == 2

        called_keys.clear()
        # Request 2: flaky is in cooldown -> skipped completely, goes straight to healthy-2!
        r2 = asyncio.run(mgr.execute(req, db=db_session, workspace_id="default", openai_client_factory=_factory))
        assert r2.content == "OK"
        assert called_keys == ["sk-healthy-2"]

        health = client.get("/api/llm/providers/health").json()
        primary_row = next(p for p in health["providers"] if p["id"] == created[0]["id"])
        assert primary_row["health_status"] == "cooldown"

    def test_13_and_14_workflow_context_preserved_and_tool_not_duplicated(self, client, db_session):
        _seed_providers(client, [
            {"config_name": "Primary Down", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-wf-1", "priority": 1},
            {"config_name": "Secondary Up", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-wf-2", "priority": 2},
        ])

        wf = WorkflowModel(id="wf-failover-1", workspace_id="default", description="Compute ROI", status="running")
        job = AgentJobModel(
            id="job-failover-1",
            workflow_id="wf-failover-1",
            agent_role="analyst",
            display_name="Analyst Agent",
            step_order=1,
            status="running",
            uses_previous_output=True,
            input_text="Calculate 12 * 5 margin",
        )
        db_session.add_all([wf, job])
        db_session.commit()

        captured_messages = []

        def _wf_factory(**kwargs):
            inst = MagicMock()
            if kwargs["api_key"] == "sk-wf-1":
                inst.chat.completions.create = AsyncMock(
                    side_effect=openai.AuthenticationError(
                        message="revoked key", response=MagicMock(status_code=401, headers={}), body=None
                    )
                )
            else:
                async def _ok_create(**ck):
                    captured_messages.append(ck["messages"])
                    return _mock_completion("ROI result is [[calculator: 12 * 5]]")
                inst.chat.completions.create = _ok_create
            return inst

        agent = SpecializedAgent(role="analyst", api_key="sk-wf-1", model="gpt-4o-mini", db=db_session, workspace_id="default")
        with patch("app.agents.specialized_agents.AsyncOpenAI", side_effect=_wf_factory), \
             patch("app.agents.specialized_agents.calculator_tool", return_value="60") as calc_spy:
            res = asyncio.run(
                agent.execute(
                    task="Calculate 12 * 5 margin",
                    previous_output="Prior revenue was $100k",
                    project_memory="Always express margins in USD.",
                    workflow_id="wf-failover-1",
                    execution_id="job-failover-1",
                    db=db_session,
                )
            )

        assert "60" in res.output_text
        # Tool was executed ONLY ONCE after the fallback LLM succeeded (never duplicated)
        assert calc_spy.call_count == 1
        # Full workflow context, memory & previous output were preserved across failover
        combined_user = captured_messages[0][1]["content"]
        assert "Always express margins in USD." in combined_user
        assert "Prior revenue was $100k" in combined_user
        assert "Calculate 12 * 5 margin" in combined_user

        ev = db_session.query(LLMFailoverEventModel).filter(LLMFailoverEventModel.workflow_id == "wf-failover-1").first()
        assert ev is not None
        assert ev.execution_id == "job-failover-1"
        assert ev.recovery_outcome == "recovered"

    def test_17_concurrent_tasks_select_providers_safely(self, client, db_session):
        _seed_providers(client, [
            {"config_name": "Primary OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-conc-1", "priority": 1},
            {"config_name": "Backup OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-conc-2", "priority": 2},
        ])
        mgr = LLMProviderManager(backoff_base_seconds=0.0)

        def _conc_factory(**kwargs):
            inst = MagicMock()
            if kwargs["api_key"] == "sk-conc-1":
                inst.chat.completions.create = AsyncMock(
                    side_effect=openai.InternalServerError(
                        message="502 Bad Gateway", response=MagicMock(status_code=502, headers={}), body=None
                    )
                )
            else:
                inst.chat.completions.create = AsyncMock(return_value=_mock_completion("Concurrent OK"))
            return inst

        async def _run_batch():
            reqs = [LLMRequest(messages=[{"role": "user", "content": f"Task {i}"}]) for i in range(6)]
            return await asyncio.gather(*[
                mgr.execute(r, db=db_session, workspace_id="default", openai_client_factory=_conc_factory)
                for r in reqs
            ])

        results = asyncio.run(_run_batch())
        assert len(results) == 6
        assert all(r.content == "Concurrent OK" and r.used_failover for r in results)

    def test_18_connectivity_endpoint_handles_success_and_masked_failure(self, client, db_session):
        created = _seed_providers(client, [
            {"config_name": "Test Conn OpenAI", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-conn-test-1234", "priority": 1},
        ])
        pid = created[0]["id"]
        provider_row = db_session.query(LLMProviderConfigModel).filter(LLMProviderConfigModel.id == pid).first()
        provider_row.last_error_category = "auth_failure"
        db_session.commit()

        with patch("app.llm.adapters.AsyncOpenAI") as mock_cls:
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=_mock_completion("OK"))
            mock_cls.return_value = inst

            res = client.post(f"/api/llm/providers/{pid}/test")
            assert res.status_code == 200
            assert res.json()["ok"] is True
            assert res.json()["health_status"] == "healthy"
        db_session.refresh(provider_row)
        assert provider_row.last_error_category is None

    def test_19_env_providers_sync_and_post_restart_approve_dispatches_resume(self, client, db_session, monkeypatch):
        from app.llm.manager import ensure_env_providers_seeded

        monkeypatch.setattr(settings, "OPENAI_API_KEY", "sk-env-primary-1111")
        monkeypatch.setattr(settings, "OPENAI_SECONDARY_API_KEY", "sk-env-backup-2222")
        monkeypatch.setattr(settings, "GEMINI_API_KEY", "AIzaSyEnvGemini333333333333")
        monkeypatch.setattr(settings, "ANTHROPIC_API_KEY", "sk-ant-env-claude-4444")
        monkeypatch.setattr(settings, "CUSTOM_LLM_API_KEY", "sk-custom-5555")
        monkeypatch.setattr(settings, "CUSTOM_LLM_BASE_URL", "https://api.groq.com/openai/v1")
        monkeypatch.setattr(settings, "CUSTOM_LLM_MODEL", "llama-3.3-70b-versatile")

        rows = ensure_env_providers_seeded(db_session, workspace_id="ws-env-sync")
        assert len(rows) == 5
        assert [r.provider for r in rows] == ["openai", "openai", "gemini", "anthropic", "openai_compatible"]
        assert [r.priority for r in rows] == [1, 2, 3, 4, 5]

        # Simulate workflow stuck in awaiting_approval after server restart (no active memory waiter)
        wf = WorkflowModel(id="wf-restart-1", workspace_id="default", description="Resume on approve", status="awaiting_approval")
        job = AgentJobModel(
            id="job-restart-1",
            workflow_id="wf-restart-1",
            agent_role="researcher",
            display_name="Research Agent",
            step_order=1,
            status="pending",
            input_text="Research topic",
        )
        db_session.add_all([wf, job])
        db_session.commit()

        with patch("app.orchestration.workflow_runner.WorkflowRunner.resume", new=AsyncMock()) as resume_spy:
            app_res = client.post("/api/v1/workflows/wf-restart-1/approve")
            assert app_res.status_code == 200
            assert app_res.json()["status"] == "approved"
            assert resume_spy.call_count == 1

    def test_20_cooldown_skip_to_gemini_uses_gemini_model_not_gpt_default(self, client, db_session):
        created = _seed_providers(client, [
            {"config_name": "OpenAI Cooldown", "provider": "openai", "model_name": "gpt-4o-mini", "api_key": "sk-cd-1", "priority": 1},
            {"config_name": "Gemini Active", "provider": "gemini", "model_name": "gemini-3-flash-preview", "api_key": "AIzaSyGeminiCoolSkip12345", "priority": 2},
        ])
        mgr = LLMProviderManager(circuit_breaker_threshold=1, cooldown_seconds=120, backoff_base_seconds=0.0)

        # Put OpenAI in cooldown
        def _fail_openai(**kwargs):
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(
                side_effect=openai.RateLimitError(
                    message="no credits", response=MagicMock(status_code=429, headers={}), body=None
                )
            )
            return inst

        called_urls = []
        mock_http_resp = MagicMock()
        mock_http_resp.status_code = 200
        mock_http_resp.json.return_value = {
            "candidates": [{"content": {"parts": [{"text": "Gemini model matched!"}]}}],
            "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 5},
        }

        async def _capture_post(url, **kwargs):
            called_urls.append(url)
            return mock_http_resp

        with patch("app.llm.adapters.httpx.AsyncClient.post", side_effect=_capture_post):
            # Request 1 trips OpenAI circuit and fails over to Gemini
            r1 = asyncio.run(
                mgr.execute(
                    LLMRequest(messages=[{"role": "user", "content": "hi"}], model="gpt-4o-mini"),
                    db=db_session,
                    workspace_id="default",
                    openai_client_factory=_fail_openai,
                )
            )
            assert r1.model_used == "gemini-3-flash-preview"

            # Request 2 skips OpenAI (candidates[0] is now Gemini!) — MUST still use gemini-3-flash-preview, NOT gpt-4o-mini!
            r2 = asyncio.run(
                mgr.execute(
                    LLMRequest(messages=[{"role": "user", "content": "hi again"}], model="gpt-4o-mini"),
                    db=db_session,
                    workspace_id="default",
                    openai_client_factory=_fail_openai,
                )
            )
            assert r2.model_used == "gemini-3-flash-preview"
            assert all("gemini-3-flash-preview" in u for u in called_urls)
            assert not any("gpt-4o-mini" in u for u in called_urls)
            assert created[0]["id"] != created[1]["id"]
