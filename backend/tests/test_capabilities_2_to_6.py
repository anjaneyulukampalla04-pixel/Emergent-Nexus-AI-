"""
Tests for Capabilities #2 through #6:
  #2 Data Analysis & Business Intelligence (PRD #4)
  #3 Business Process Automation (PRD #5)
  #4 Security & Risk Management (PRD #6)
  #5 Recruitment & HR Intelligence (PRD #7)
  #6 AI Quality Evaluation (PRD #11)
"""

import io


class TestDataAnalysisAndBI:
    def test_dataset_upload_rejects_unsupported_format_and_oversized_file(self, client, monkeypatch):
        import app.routers.analytics as analytics_router

        unsupported = client.post(
            "/api/v1/analytics/upload",
            files={"file": ("notes.txt", io.BytesIO(b"not a dataset"), "text/plain")},
        )
        assert unsupported.status_code == 415

        monkeypatch.setattr(analytics_router, "MAX_ANALYTICS_UPLOAD_BYTES", 8)
        oversized = client.post(
            "/api/v1/analytics/upload",
            files={"file": ("large.csv", io.BytesIO(b"a,b\n123,456"), "text/csv")},
        )
        assert oversized.status_code == 413

    def test_upload_csv_cleaning_forecast_anomaly_and_xlsx_deliverable(self, client):
        # Dataset with duplicate row, missing value, upward trend, and clear outlier
        csv_content = (
            "Month,Revenue,Units\n"
            "Jan,1000,10\n"
            "Feb,1200,12\n"
            "Mar,1400,14\n"
            "Apr,,16\n"
            "Apr,,16\n"
            "May,1800,18\n"
            "Jun,9500,95\n"
        )
        res = client.post(
            "/api/v1/analytics/upload",
            files={"file": ("monthly_sales.csv", io.BytesIO(csv_content.encode("utf-8")), "text/csv")},
        )
        assert res.status_code == 201, res.text
        data = res.json()
        report = data["report"]
        assert report["cleaned_shape"]["rows"] == 6  # 1 duplicate dropped
        assert report["missing_values_before"] >= 1
        assert report["forecast"]["target_column"] in ("Revenue", "Units")
        assert len(report["forecast"]["next_3_periods"]) == 3
        assert len(report["anomalies"]) >= 1
        assert len(report["recommendations"]) >= 1

        # Verify Excel (.xlsx) deliverable was packaged and downloadable
        proj_res = client.get(f"/api/v1/projects/{data['project_id']}")
        assert proj_res.status_code == 200
        filenames = {d["filename"] for d in proj_res.json()["deliverables"]}
        assert {"bi_analysis.xlsx", "bi_report.pdf", "bi_report.md", "bi_summary.json"} <= filenames

        dl_xlsx = client.get(f"/api/v1/projects/{data['project_id']}/deliverables/bi_analysis.xlsx")
        assert dl_xlsx.status_code == 200
        assert "spreadsheetml" in dl_xlsx.headers["content-type"]

        # List analyses
        listed = client.get("/api/v1/analytics/analyses")
        assert listed.status_code == 200
        assert len(listed.json()) >= 1


class TestBusinessProcessAutomation:
    def test_enquiry_classification_human_approval_and_execution(self, client):
        # Create rule requiring human approval
        rule_res = client.post(
            "/api/v1/automation/rules",
            json={
                "name": "Billing Escalation Rule",
                "trigger_category": "billing",
                "action_type": "crm_update",
                "requires_approval": True,
            },
        )
        assert rule_res.status_code == 201

        # Trigger with urgent billing enquiry
        trig = client.post(
            "/api/v1/automation/classify-and-trigger",
            json={"enquiry_text": "Urgent: we received a duplicate charge on our enterprise invoice!"},
        )
        assert trig.status_code == 201
        t_data = trig.json()
        assert t_data["classification"] == "billing"
        assert t_data["priority"] == "high"
        assert t_data["status"] == "awaiting_approval"

        # Approve consequential action
        app_res = client.post(f"/api/v1/automation/runs/{t_data['id']}/approve")
        assert app_res.status_code == 200
        assert app_res.json()["status"] == "integration_not_configured"
        assert app_res.json()["action_result"]["crm_record_updated"] is False
        assert "no CRM data changed" in app_res.json()["action_result"]["message"]

    def test_webhook_policy_rejects_plain_http_and_loopback(self):
        from app.routers.automation import _is_safe_external_url

        assert _is_safe_external_url("http://example.com/hook") is False
        assert _is_safe_external_url("https://localhost/hook") is False

    def test_webhook_policy_rejects_private_dns_resolution(self, monkeypatch):
        import socket
        from app.routers.automation import _is_safe_external_url

        monkeypatch.setattr(
            socket,
            "getaddrinfo",
            lambda *_args, **_kwargs: [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("10.0.0.5", 443))],
        )
        assert _is_safe_external_url("https://hook.example.com/path") is False


class TestSecurityAndRiskManagement:
    def test_static_code_scanner_and_dependency_risks(self, client):
        insecure_code = (
            'API_KEY = "hardcoded-secret-123456"\n'
            'def run_calc(x):\n'
            '    return eval(x)\n'
            'def run_cmd(c):\n'
            '    import subprocess\n'
            '    subprocess.run(c, shell=True)\n'
        )
        res = client.post(
            "/api/v1/security/scan-code",
            json={
                "target_name": "unsafe_demo.py",
                "code": insecure_code,
                "dependencies_text": "fastapi\npyyaml==5.3\nrequests>=2.32.0",
                "authorized_confirmed": True,
            },
        )
        assert res.status_code == 201, res.text
        report = res.json()["report"]
        assert report["overall_severity"] == "CRITICAL"
        assert report["risk_score"] >= 50
        rule_ids = {f["rule_id"] for f in report["findings"]}
        assert {"SEC-001", "SEC-002", "SEC-003"} <= rule_ids
        assert len(report["dependencies"]) == 3

        # Unauthorized scan must be refused
        denied = client.post(
            "/api/v1/security/scan-code",
            json={"target_name": "x.py", "code": "print(1)", "authorized_confirmed": False},
        )
        assert denied.status_code == 403


class TestRecruitmentAndHRIntelligence:
    def test_resume_upload_rejects_unsupported_format_and_oversized_file(self, client, monkeypatch):
        import app.routers.hr as hr_router

        form_data = {
            "job_title": "Engineer",
            "candidate_name": "Test Candidate",
            "required_skills": "Python",
        }
        unsupported = client.post(
            "/api/v1/hr/evaluate-candidate",
            data=form_data,
            files={"file": ("resume.exe", io.BytesIO(b"text"), "application/octet-stream")},
        )
        assert unsupported.status_code == 415

        monkeypatch.setattr(hr_router, "MAX_RESUME_UPLOAD_BYTES", 4)
        oversized = client.post(
            "/api/v1/hr/evaluate-candidate",
            data=form_data,
            files={"file": ("resume.txt", io.BytesIO(b"12345"), "text/plain")},
        )
        assert oversized.status_code == 413

    def test_resume_evaluation_and_mandatory_human_review(self, client):
        resume_txt = (
            "Jane Doe\n"
            "Senior Software Engineer with 6 years of experience.\n"
            "Skills: Python, FastAPI, React, TypeScript, PostgreSQL, Docker, Pytest.\n"
        )
        res = client.post(
            "/api/v1/hr/evaluate-candidate",
            data={
                "job_title": "Fullstack AI Engineer",
                "candidate_name": "Jane Doe",
                "required_skills": "Python, FastAPI, React, Kubernetes",
                "nice_to_have_skills": "Docker, Pytest",
                "resume_text": resume_txt,
            },
        )
        assert res.status_code == 201, res.text
        data = res.json()
        assert data["review_status"] == "pending_human_review"
        report = data["report"]
        assert report["human_review_required"] is True
        assert "not make autonomous hiring" in report["governance_disclaimer"].lower()
        assert "Python" in report["matched_required_skills"]
        assert "Kubernetes" in report["missing_required_skills"]
        assert len(report["interview_questions"]) >= 3

        # Record human shortlist decision
        dec = client.post(
            f"/api/v1/hr/evaluations/{data['id']}/human-decision",
            json={"decision": "shortlisted_by_human", "reviewer_notes": "Strong Python/FastAPI fit."},
        )
        assert dec.status_code == 200
        assert dec.json()["review_status"] == "shortlisted_by_human"


class TestAIQualityEvaluation:
    def test_5d_quality_evaluation_with_disclaimer(self, client, db_session):
        from app.models import AgentJobModel, WorkflowModel

        wf = WorkflowModel(
            id="wf-qual-1",
            workspace_id="default",
            description="Research Python FastAPI performance benchmarks and summarize results",
            status="completed",
        )
        j1 = AgentJobModel(
            workflow_id="wf-qual-1",
            agent_role="researcher",
            display_name="Research Agent",
            step_order=1,
            status="completed",
            input_text="Research Python FastAPI benchmarks",
            output_text=(
                "# FastAPI Performance Benchmarks\n"
                "- Python FastAPI delivers high throughput via ASGI.\n"
                "- Summary results confirm sub-millisecond routing overhead.\n"
                "[Calculated: 1000 * 2 = 2000]"
            ),
            tool_calls_log='[{"tool": "calculator", "input": "1000 * 2", "output": "2000"}]',
        )
        db_session.add_all([wf, j1])
        db_session.commit()

        res = client.post("/api/v1/traces/evaluations/wf-qual-1")
        assert res.status_code == 200, res.text
        ev = res.json()
        assert 0.0 <= ev["overall_score"] <= 10.0
        assert ev["accuracy_score"] >= 8.0
        assert ev["task_success_score"] == 10.0
        assert "not presented as objective guarantees" in ev["disclaimer"].lower()
        assert ev["details"]["is_certified_guarantee"] is False

        listed = client.get("/api/v1/traces/evaluations?workflow_id=wf-qual-1")
        assert listed.status_code == 200
        assert len(listed.json()) == 1
