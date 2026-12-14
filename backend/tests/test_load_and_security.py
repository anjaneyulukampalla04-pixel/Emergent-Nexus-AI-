"""
Phase 4 Security Audit & Concurrent Load Tests.

Verifies:
- AI output guardrails block leaked secrets and destructive shell/SQL commands
- PII & API-key redaction scrubs sensitive patterns from traces/logs
- Concurrent multi-workspace API requests execute cleanly under parallel load
"""

from concurrent.futures import ThreadPoolExecutor

from app.security.guardrails import (
    redact_sensitive_text,
    validate_agent_output_guardrails,
)


class TestSecurityGuardrailsAndRedaction:
    def test_redacts_api_keys_and_pii(self):
        raw = "Use key sk-abcdefghijklmnopqrstuvwxyz123456 and SSN 123-45-6789."
        scrubbed = redact_sensitive_text(raw, redact_pii=True)
        assert "sk-abcdefghijklmnopqrstuvwxyz123456" not in scrubbed
        assert "123-45-6789" not in scrubbed
        assert "[REDACTED-SECRET]" in scrubbed
        assert "[REDACTED-SSN]" in scrubbed

    def test_guardrails_block_destructive_commands_and_empty(self):
        ok_empty, reasons_empty = validate_agent_output_guardrails("   ")
        assert ok_empty is False
        assert reasons_empty

        ok_rm, reasons_rm = validate_agent_output_guardrails("Run `rm -rf /` now")
        assert ok_rm is False
        assert any("destructive" in r.lower() for r in reasons_rm)

        ok_sql, _ = validate_agent_output_guardrails("DROP DATABASE production;")
        assert ok_sql is False

        ok_safe, issues = validate_agent_output_guardrails("Here is a clean FastAPI router implementation.")
        assert ok_safe is True
        assert issues == []


class TestConcurrentLoad:
    def test_concurrent_multi_workspace_requests(self, client):
        """Simulate concurrent multi-user traffic across health, marketplace, and reads."""
        endpoints = [
            "/health/ready",
            "/api/v1/governance/marketplace",
            "/api/v1/ops/queue",
            "/api/v1/ops/cost-analytics",
            "/api/v1/workflows/agents/config",
        ]

        def _hit(idx: int) -> int:
            ep = endpoints[idx % len(endpoints)]
            res = client.get(ep, headers={"X-Workspace-ID": f"ws-load-{idx % 4}"})
            return res.status_code

        with ThreadPoolExecutor(max_workers=8) as pool:
            statuses = list(pool.map(_hit, range(40)))

        assert len(statuses) == 40
        assert all(code == 200 for code in statuses)
