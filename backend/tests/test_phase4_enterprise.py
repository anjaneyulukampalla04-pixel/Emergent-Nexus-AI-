"""
Phase 4 Enterprise Tests — Auth, RBAC, Multi-Tenancy, Governance, Audit Trails,
Encryption at Rest, Checkpointing/Resume, Model Management, Cost Analytics & Metrics.
"""

import json
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from app.models import (
    AgentJobModel,
    AgentTraceModel,
    AuditLogModel,
    UserModel,
    WorkspaceMemberModel,
    WorkflowCheckpointModel,
    WorkflowModel,
)
from app.orchestration.workflow_runner import WorkflowRunner
from app.security.audit import verify_audit_chain
from app.security.encryption import decrypt_value, encrypt_value
from app.security.guardrails import rate_limiter


def _register_and_login(client, db_session, email: str, role: str = "editor", name: str = "Test User") -> tuple[str, dict]:
    res = client.post(
        "/api/v1/auth/register",
        json={"email": email, "full_name": name, "password": "StrongPassword#123", "role": role},
    )
    assert res.status_code == 201, res.text
    data = res.json()
    if role != "reader":
        # Privileged accounts are provisioned directly in tests; public signup cannot grant roles.
        user = db_session.query(UserModel).filter_by(id=data["user"]["id"]).first()
        user.role = role
        membership = db_session.query(WorkspaceMemberModel).filter_by(
            workspace_id="default", user_id=user.id
        ).first()
        membership.role = role
        db_session.commit()
        data["user"]["role"] = role
    return data["access_token"], data["user"]


class TestAuthAndSSO:
    def test_register_login_and_me(self, client, db_session):
        token, user = _register_and_login(client, db_session, "alice@aether.ai", role="reader", name="Alice Reader")
        assert user["role"] == "reader"

        me_res = client.get("/api/v1/auth/me", headers={"Authorization": f"Bearer {token}"})
        assert me_res.status_code == 200
        assert me_res.json()["email"] == "alice@aether.ai"

        login_res = client.post(
            "/api/v1/auth/login",
            json={"email": "alice@aether.ai", "password": "StrongPassword#123"},
        )
        assert login_res.status_code == 200
        assert "access_token" in login_res.json()

    def test_invalid_login_rejected(self, client, db_session):
        _register_and_login(client, db_session, "bob@aether.ai")
        res = client.post(
            "/api/v1/auth/login",
            json={"email": "bob@aether.ai", "password": "wrongpassword"},
        )
        assert res.status_code == 401

    def test_self_registration_cannot_grant_admin_role(self, client, db_session):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "selfadmin@aether.ai", "full_name": "Self Admin", "password": "StrongPassword#123", "role": "admin"},
        )
        assert response.status_code == 201
        assert response.json()["user"]["role"] == "reader"
        user = db_session.query(UserModel).filter_by(email="selfadmin@aether.ai").one()
        membership = db_session.query(WorkspaceMemberModel).filter_by(user_id=user.id, workspace_id="default").one()
        assert user.role == membership.role == "reader"
        denied = client.post(
            "/api/v1/workspaces",
            json={"name": "Should Not Exist", "slug": "self-admin-denied"},
            headers={"Authorization": f"Bearer {response.json()['access_token']}"},
        )
        assert denied.status_code == 403

    def test_self_registration_requires_12_character_password(self, client):
        response = client.post(
            "/api/v1/auth/register",
            json={"email": "shortpass@aether.ai", "full_name": "Short Password", "password": "123456"},
        )
        assert response.status_code == 422

    def test_sso_providers_metadata(self, client):
        res = client.get("/api/v1/auth/sso/providers")
        assert res.status_code == 200
        types = {p["type"] for p in res.json()["providers"]}
        assert types == {"google", "saml"}


class TestMultiTenancyAndRBAC:
    def test_new_workspace_invitation_can_be_accepted_once(self, client, db_session):
        admin_token, _ = _register_and_login(client, db_session, "invite-admin@corp.com", role="admin")
        workspace = client.post(
            "/api/v1/workspaces",
            json={"name": "Invited Team", "slug": "invited-team"},
            headers={"Authorization": f"Bearer {admin_token}"},
        ).json()

        invite = client.post(
            f"/api/v1/workspaces/{workspace['id']}/invite",
            json={"email": "new.member@corp.com", "role": "editor"},
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert invite.status_code == 201, invite.text
        invite_data = invite.json()
        assert invite_data["status"] == "invitation_pending"
        assert "token=" in invite_data["invitation_url"]

        raw_token = invite_data["invitation_url"].split("token=", 1)[1]
        accepted = client.post(
            "/api/v1/auth/accept-invite",
            json={"token": raw_token, "full_name": "New Member", "password": "LongEnoughPassword#123"},
        )
        assert accepted.status_code == 200, accepted.text
        assert accepted.json()["user"]["email"] == "new.member@corp.com"

        members = client.get(
            f"/api/v1/workspaces/{workspace['id']}/members",
            headers={"Authorization": f"Bearer {admin_token}"},
        )
        assert any(m["user_email"] == "new.member@corp.com" and m["role"] == "editor" for m in members.json())

        reused = client.post(
            "/api/v1/auth/accept-invite",
            json={"token": raw_token, "full_name": "Again", "password": "LongEnoughPassword#123"},
        )
        assert reused.status_code == 400

    def test_workspace_isolation_and_rbac_roles(self, client, db_session):
        admin_tok, _ = _register_and_login(client, db_session, "admin@corp.com", role="admin")
        reader_tok, _ = _register_and_login(client, db_session, "reader@corp.com", role="reader")
        editor_tok, _ = _register_and_login(client, db_session, "outsider@other.com", role="editor")

        # Admin creates org + two isolated workspaces
        org_res = client.post(
            "/api/v1/workspaces/orgs",
            json={"name": "Acme Corp", "slug": "acme-corp", "sso_provider": "oidc"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert org_res.status_code == 201
        org_id = org_res.json()["id"]

        ws_a = client.post(
            "/api/v1/workspaces",
            json={"name": "Alpha Team", "slug": "alpha-team", "organization_id": org_id},
            headers={"Authorization": f"Bearer {admin_tok}"},
        ).json()

        ws_b = client.post(
            "/api/v1/workspaces",
            json={"name": "Beta Team", "slug": "beta-team", "organization_id": org_id},
            headers={"Authorization": f"Bearer {admin_tok}"},
        ).json()

        # Invite reader@corp.com as reader to ws_a
        inv = client.post(
            f"/api/v1/workspaces/{ws_a['id']}/invite",
            json={"email": "reader@corp.com", "role": "reader"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert inv.status_code == 201

        # Reader CANNOT create projects/workflows in ws_a (403 Forbidden)
        create_forbidden = client.post(
            "/api/v1/projects",
            json={"name": "Blocked Project", "scenario": "dev"},
            headers={"Authorization": f"Bearer {reader_tok}", "X-Workspace-ID": ws_a["id"]},
        )
        assert create_forbidden.status_code == 403

        # Admin creates project in ws_a
        proj_a = client.post(
            "/api/v1/projects",
            json={"name": "Alpha Secret App", "scenario": "dev"},
            headers={"Authorization": f"Bearer {admin_tok}", "X-Workspace-ID": ws_a["id"]},
        )
        assert proj_a.status_code == 201
        proj_a_id = proj_a.json()["id"]

        # Reader CAN read projects in ws_a
        list_a = client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {reader_tok}", "X-Workspace-ID": ws_a["id"]},
        )
        assert list_a.status_code == 200
        assert any(p["id"] == proj_a_id for p in list_a.json()["projects"])

        # Tenant isolation: Beta workspace sees ZERO Alpha projects; outsider gets 403 on ws_a
        list_b = client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {admin_tok}", "X-Workspace-ID": ws_b["id"]},
        )
        assert list_b.status_code == 200
        assert all(p["id"] != proj_a_id for p in list_b.json()["projects"])

        outsider_denied = client.get(
            "/api/v1/projects",
            headers={"Authorization": f"Bearer {editor_tok}", "X-Workspace-ID": ws_a["id"]},
        )
        assert outsider_denied.status_code == 403


class TestGovernanceEncryptionAndAudit:
    def test_encryption_at_rest_roundtrip(self, client, db_session):
        admin_tok, _ = _register_and_login(client, db_session, "sec@corp.com", role="admin")
        secret_text = "sk-live-super-secret-value-999"
        cipher = encrypt_value(secret_text)
        assert cipher != secret_text
        assert decrypt_value(cipher) == secret_text

        res = client.post(
            "/api/v1/governance/secrets",
            json={"key_name": "STRIPE_API_KEY", "value": secret_text},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert res.status_code == 201
        assert secret_text not in res.text

        listed = client.get(
            "/api/v1/governance/secrets",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert listed.status_code == 200
        assert listed.json()[0]["key_name"] == "STRIPE_API_KEY"
        assert secret_text not in listed.text

    def test_approved_model_policy_and_versioning(self, client, db_session):
        admin_tok, _ = _register_and_login(client, db_session, "gov@corp.com", role="admin")
        # Restrict approved models to gpt-4o-mini only
        pol = client.put(
            "/api/v1/governance/policy",
            json={"approved_models": ["gpt-4o-mini"], "rate_limit_per_minute": 30},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert pol.status_code == 200

        # Unapproved model must be rejected with 403
        bad = client.put(
            "/api/v1/governance/models/developer",
            json={"provider": "openai", "model_name": "unapproved-rogue-model", "model_version": "v2"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert bad.status_code == 403

        # Approved model succeeds
        ok = client.put(
            "/api/v1/governance/models/developer",
            json={"provider": "openai", "model_name": "gpt-4o-mini", "model_version": "v2", "temperature": 0.4},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert ok.status_code == 200
        assert ok.json()["model_version"] == "v2"

    def test_rate_limiter_enforced(self, client, db_session):
        rate_limiter.reset("default")
        admin_tok, _ = _register_and_login(client, db_session, "ratelimit@corp.com", role="admin")
        client.put(
            "/api/v1/governance/policy",
            json={"rate_limit_per_minute": 2},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        with patch("app.agents.task_agent.AsyncOpenAI") as mock_cls:
            msg = MagicMock()
            msg.content = "OK"
            choice = MagicMock()
            choice.message = msg
            comp = MagicMock()
            comp.choices = [choice]
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=comp)
            mock_cls.return_value = inst

            h = {"Authorization": f"Bearer {admin_tok}"}
            assert client.post("/api/v1/tasks", json={"description": "task 1"}, headers=h).status_code == 201
            assert client.post("/api/v1/tasks", json={"description": "task 2"}, headers=h).status_code == 201
            third = client.post("/api/v1/tasks", json={"description": "task 3"}, headers=h)
            assert third.status_code == 429
        rate_limiter.reset("default")

    def test_audit_hash_chain_detects_tampering(self, client, db_session):
        admin_tok, _ = _register_and_login(client, db_session, "auditor@corp.com", role="admin")
        client.post(
            "/api/v1/workspaces",
            json={"name": "Audit WS", "slug": "audit-ws"},
            headers={"Authorization": f"Bearer {admin_tok}"},
        )

        # Chain must initially verify valid
        verify_res = client.get(
            "/api/v1/governance/audit/verify",
            headers={"Authorization": f"Bearer {admin_tok}"},
        )
        assert verify_res.status_code == 200
        assert verify_res.json()["valid"] is True
        assert verify_res.json()["checked_records"] >= 2

        # Tamper with an audit row directly in DB -> verification must detect break
        row = db_session.query(AuditLogModel).first()
        row.action = "tampered.action"
        db_session.commit()

        tamper_check = verify_audit_chain(db_session)
        assert tamper_check["valid"] is False
        assert tamper_check["broken_at_id"] == row.id


class TestCheckpointingOpsAndMarketplace:
    @pytest.mark.asyncio
    async def test_workflow_resume_from_checkpoint(self, db_session):
        wf = WorkflowModel(id="wf-cp-1", workspace_id="default", description="Build app", status="failed")
        j1 = AgentJobModel(
            workflow_id="wf-cp-1", agent_role="researcher", display_name="Research",
            step_order=1, status="completed", input_text="Research", output_text="Step 1 done",
        )
        j2 = AgentJobModel(
            workflow_id="wf-cp-1", agent_role="developer", display_name="Developer",
            step_order=2, status="failed", input_text="Implement", uses_previous_output=True,
        )
        cp = WorkflowCheckpointModel(
            workflow_id="wf-cp-1",
            last_completed_step=1,
            context_snapshot=json.dumps({"previous_output": "Step 1 done"}),
            state_status="saved",
        )
        db_session.add_all([wf, j1, j2, cp])
        db_session.commit()

        runner = WorkflowRunner(api_key="test", model="gpt-4o-mini")
        with patch("app.agents.specialized_agents.AsyncOpenAI") as mock_cls:
            msg = MagicMock()
            msg.content = "FILE: app.py\nprint('resumed cleanly')"
            choice = MagicMock()
            choice.message = msg
            usage = MagicMock(prompt_tokens=20, completion_tokens=30)
            comp = MagicMock(choices=[choice], usage=usage)
            inst = MagicMock()
            inst.chat.completions.create = AsyncMock(return_value=comp)
            mock_cls.return_value = inst

            await runner._resume_from_checkpoint("wf-cp-1", db_session)

        db_session.refresh(wf)
        db_session.refresh(j2)
        assert wf.status == "completed"
        assert j2.status == "completed"
        assert "resumed cleanly" in (j2.output_text or "")

    def test_ops_endpoints_metrics_cost_notifications_marketplace(self, client, db_session):
        # Seed trace with cost
        db_session.add(AgentTraceModel(
            workspace_id="default",
            agent_role="developer",
            event_type="complete",
            model_used="gpt-4o-mini",
            prompt_tokens=1000,
            completion_tokens=500,
            estimated_cost_usd=0.00045,
            latency_ms=420,
        ))
        db_session.commit()

        cost = client.get("/api/v1/ops/cost-analytics")
        assert cost.status_code == 200
        assert cost.json()["total_tokens"] == 1500
        assert cost.json()["total_estimated_cost_usd"] > 0

        q = client.get("/api/v1/ops/queue")
        assert q.status_code == 200
        assert q.json()["backend"] == "memory"

        mkt = client.get("/api/v1/governance/marketplace")
        assert mkt.status_code == 200
        roles = {t["role"] for t in mkt.json()["templates"]}
        assert "security_auditor" in roles
        assert "hr_analyst" in roles

        metrics = client.get("/metrics")
        assert metrics.status_code == 200
        assert "aether_http_requests_total" in metrics.text

        ready = client.get("/health/ready")
        assert ready.status_code == 200
        assert ready.json()["status"] == "ready"
