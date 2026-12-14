"""
Tests for Projects & Deliverables Center API (routers/projects.py) and Packager.
"""

from unittest.mock import MagicMock
from types import SimpleNamespace
import json
import io
import uuid
import zipfile
from pathlib import Path
import pytest

from app.database import Base
from app.deliverables.generator import generate_code_zip, generate_markdown_report
from app.deliverables.packager import _detect_scenario, _extract_source_files, create_project_deliverables
from app.main import app
from app.models import AgentJobModel, AuditLogModel, DeliverableModel, ProjectModel, WorkflowModel


class TestProjectsAPI:
    def test_create_and_get_project(self, client):
        payload = {
            "name": "Fullstack E-Commerce Platform",
            "description": "Multi-agent e-commerce development project",
            "scenario": "dev",
        }
        res = client.post("/api/v1/projects", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["name"] == "Fullstack E-Commerce Platform"
        assert data["scenario"] == "dev"
        proj_id = data["id"]

        # Get by id
        get_res = client.get(f"/api/v1/projects/{proj_id}")
        assert get_res.status_code == 200
        assert get_res.json()["id"] == proj_id

    def test_list_projects_with_scenario_filter(self, client):
        client.post("/api/v1/projects", json={"name": "Dev Project", "scenario": "dev"})
        client.post("/api/v1/projects", json={"name": "Biz Project", "scenario": "business"})

        res_all = client.get("/api/v1/projects")
        assert res_all.status_code == 200
        assert res_all.json()["total"] >= 2

        res_dev = client.get("/api/v1/projects?scenario=dev")
        assert res_dev.status_code == 200
        assert all(p["scenario"] == "dev" for p in res_dev.json()["projects"])

    def test_get_nonexistent_project_returns_404(self, client):
        res = client.get("/api/v1/projects/non-existent-id-000")
        assert res.status_code == 404


class TestDeliverableDownload:
    def test_download_deliverable(self, client, db_session):
        # Create project and deliverable file
        proj = ProjectModel(name="Test Project", scenario="general")
        db_session.add(proj)
        db_session.commit()
        db_session.refresh(proj)

        # Generate a test file
        generate_markdown_report(proj.id, "Test Title", {"Intro": "Hello Deliverable"}, "report.md")

        deliv = DeliverableModel(
            project_id=proj.id,
            filename="report.md",
            file_type="md",
            mime_type="text/markdown",
            size_bytes=100,
        )
        db_session.add(deliv)
        db_session.commit()

        # Download file
        res = client.get(f"/api/v1/projects/{proj.id}/deliverables/report.md")
        assert res.status_code == 200
        assert b"Test Title" in res.content

    def test_download_nonexistent_file_returns_404(self, client, db_session):
        proj = ProjectModel(name="Test Project 2", scenario="general")
        db_session.add(proj)
        db_session.commit()
        db_session.refresh(proj)

        res = client.get(f"/api/v1/projects/{proj.id}/deliverables/nonexistent.zip")
        assert res.status_code == 404

    def test_path_traversal_blocked(self, client, db_session):
        proj = ProjectModel(name="Test Project 3", scenario="general")
        db_session.add(proj)
        db_session.commit()
        db_session.refresh(proj)

        res = client.get(f"/api/v1/projects/{proj.id}/deliverables/..%2F..%2Fetc%2Fpasswd")
        assert res.status_code in (404, 400)

    def test_upload_version_and_export_project_archive(self, client, db_session):
        proj = ProjectModel(name="Versioned Project", scenario="dev")
        db_session.add(proj)
        db_session.commit()
        generate_markdown_report(proj.id, "Original", {"Body": "First version"}, "report.md")
        db_session.add(DeliverableModel(project_id=proj.id, filename="report.md", file_type="md", mime_type="text/markdown", size_bytes=20))
        db_session.commit()

        uploaded = client.post(
            f"/api/v1/projects/{proj.id}/deliverables/report.md/versions",
            files={"file": ("report.md", b"# Revised report\n", "text/markdown")},
        )
        assert uploaded.status_code == 201, uploaded.text
        assert uploaded.json()["version_number"] == 2
        assert client.get(f"/api/v1/projects/{proj.id}").json()["deliverables"]
        audit = db_session.query(AuditLogModel).filter_by(action="deliverable.version_upload").first()
        assert audit is not None
        assert audit.resource_type == "deliverable"

        export = client.get(f"/api/v1/projects/{proj.id}/export.zip")
        assert export.status_code == 200
        with zipfile.ZipFile(io.BytesIO(export.content)) as archive:
            names = archive.namelist()
            assert f"{proj.id}/report.md" in names
            assert f"{proj.id}/report_v2.md" in names
            manifest = json.loads(archive.read(f"{proj.id}/aether-export-manifest.json"))
            assert {f["version_number"] for f in manifest["files"]} == {1, 2}

    def test_upload_rejects_unsafe_zip(self, client, db_session):
        proj = ProjectModel(name="Zip Project", scenario="dev")
        db_session.add(proj)
        db_session.commit()
        archive_bytes = io.BytesIO()
        with zipfile.ZipFile(archive_bytes, "w") as archive:
            archive.writestr("../../escape.txt", "unsafe")
        generate_code_zip(proj.id, {"README.md": "Original"}, "source_code.zip")
        db_session.add(DeliverableModel(project_id=proj.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        response = client.post(
            f"/api/v1/projects/{proj.id}/deliverables/source_code.zip/versions",
            files={"file": ("source_code.zip", archive_bytes.getvalue(), "application/zip")},
        )
        assert response.status_code == 400
        assert "unsafe path" in response.json()["detail"].lower()


class TestGeneratedPythonValidationAPI:
    def test_queue_python_validation_and_read_result(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Python validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "app/main.py": "def add(a, b):\n    return a + b\n",
            "tests/test_math.py": "def test_add():\n    assert 1 + 1 == 2\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-python")
        assert queued.status_code == 202, queued.text
        validation_id = queued.json()["validation_id"]
        task_path = tmp_path / "queue" / "pending" / "python" / validation_id / "task.json"
        metadata = json.loads(task_path.read_text())
        assert metadata["project_id"] == project.id

        waiting = client.get(f"/api/v1/projects/{project.id}/validation/{validation_id}")
        assert waiting.status_code == 200
        assert waiting.json()["status"] == "queued"

        result_path = tmp_path / "queue" / "results" / f"{validation_id}.json"
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps({
            "id": validation_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "passed", "project_type": "python",
        }))
        completed = client.get(f"/api/v1/projects/{project.id}/validation/{validation_id}")
        assert completed.status_code == 200
        assert completed.json()["status"] == "passed"
        assert completed.json()["validation_id"] == validation_id
        report_file = client.get(f"/api/v1/projects/{project.id}/deliverables/python-validation-report.json")
        assert report_file.status_code == 200
        assert json.loads(report_file.content)["validation_id"] == validation_id
        assert db_session.query(DeliverableModel).filter_by(
            project_id=project.id, filename="python-validation-report.json"
        ).count() == 1
        client.get(f"/api/v1/projects/{project.id}/validation/{validation_id}")
        assert db_session.query(DeliverableModel).filter_by(
            project_id=project.id, filename="python-validation-report.json"
        ).count() == 1

        second_id = str(uuid.uuid4())
        result_path = tmp_path / "queue" / "results" / f"{second_id}.json"
        result_path.write_text(json.dumps({
            "id": second_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "failed", "project_type": "python",
        }))
        second = client.get(f"/api/v1/projects/{project.id}/validation/{second_id}")
        assert second.status_code == 200
        latest_report = client.get(f"/api/v1/projects/{project.id}/deliverables/python-validation-report.json")
        assert json.loads(latest_report.content)["validation_id"] == second_id
        first_report = client.get(f"/api/v1/projects/{project.id}/deliverables/python-validation-report_v1.json")
        assert json.loads(first_report.content)["validation_id"] == validation_id
        second_report = client.get(f"/api/v1/projects/{project.id}/deliverables/python-validation-report_v2.json")
        assert json.loads(second_report.content)["validation_id"] == second_id
        reports = db_session.query(DeliverableModel).filter_by(
            project_id=project.id, version_group="python-validation-report.json"
        ).order_by(DeliverableModel.version_number).all()
        assert [(item.filename, item.version_number) for item in reports] == [
            ("python-validation-report_v1.json", 1),
            ("python-validation-report_v2.json", 2),
        ]

    def test_queue_vite_validation_uses_separate_worker_queue(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Vite validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "package.json": '{"name":"vite-smoke","version":"1.0.0","type":"module"}',
            "index.html": '<div id="root"></div><script type="module" src="/src/main.jsx"></script>',
            "src/main.jsx": "import React from 'react';\nexport default function App() { return <main />; }\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-vite")
        assert queued.status_code == 202, queued.text
        assert queued.json()["project_type"] == "vite"
        validation_id = queued.json()["validation_id"]
        task_path = tmp_path / "queue" / "pending" / "vite" / validation_id / "task.json"
        assert json.loads(task_path.read_text())["project_type"] == "vite"
        listed_queued = client.get(f"/api/v1/projects/{project.id}/validations")
        assert listed_queued.status_code == 200
        assert listed_queued.json()["validations"][0]["status"] == "queued"

        result_path = tmp_path / "queue" / "results" / f"{validation_id}.json"
        result_path.parent.mkdir(parents=True, exist_ok=True)
        result_path.write_text(json.dumps({
            "id": validation_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "passed", "project_type": "vite", "typecheck": {"status": "passed"},
            "build": {"status": "passed"},
        }))
        completed = client.get(f"/api/v1/projects/{project.id}/validation/{validation_id}")
        assert completed.status_code == 200
        report_file = client.get(f"/api/v1/projects/{project.id}/deliverables/vite-validation-report.json")
        assert report_file.status_code == 200
        assert json.loads(report_file.content)["build"]["status"] == "passed"
        listed_completed = client.get(f"/api/v1/projects/{project.id}/validations")
        assert listed_completed.status_code == 200
        assert listed_completed.json()["validations"][0]["validation_id"] == validation_id
        assert listed_completed.json()["validations"][0]["status"] == "passed"

    def test_queue_node_validation_to_separate_worker(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Node validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "package.json": '{"name":"node-smoke","version":"1.0.0","type":"module"}',
            "src/math.js": "export const add = (a, b) => a + b;\n",
            "test/math.test.js": "import test from 'node:test';\nimport assert from 'node:assert/strict';\nimport { add } from '../src/math.js';\ntest('adds values', () => assert.equal(add(2, 3), 5));\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-node")
        assert queued.status_code == 202, queued.text
        assert queued.json()["project_type"] == "node"
        task_path = tmp_path / "queue" / "pending" / "node" / queued.json()["validation_id"] / "task.json"
        assert json.loads(task_path.read_text())["project_type"] == "node"

    def test_queue_go_validation_to_separate_worker(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Go validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "go.mod": "module example.com/hello\n\ngo 1.23\n",
            "main.go": "package main\nfunc main() {}\n",
            "main_test.go": "package main\nimport \"testing\"\nfunc TestSmoke(t *testing.T) {}\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-go")
        assert queued.status_code == 202, queued.text
        assert queued.json()["project_type"] == "go"
        task_path = tmp_path / "queue" / "pending" / "go" / queued.json()["validation_id"] / "task.json"
        assert json.loads(task_path.read_text())["project_type"] == "go"

    def test_queue_java_validation_to_separate_worker(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Java validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "src/Hello.java": "class Hello { public static void main(String[] args) {} }\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-java")
        assert queued.status_code == 202, queued.text
        assert queued.json()["project_type"] == "java"
        task_path = tmp_path / "queue" / "pending" / "java" / queued.json()["validation_id"] / "task.json"
        assert json.loads(task_path.read_text())["project_type"] == "java"

    def test_queue_dotnet_validation_to_separate_worker(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        project = ProjectModel(name="Dotnet validation project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "src/Calculator.cs": "public class Calculator { public static int Add(int a, int b) => a + b; }\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()

        queued = client.post(f"/api/v1/projects/{project.id}/validate-dotnet")
        assert queued.status_code == 202, queued.text
        assert queued.json()["project_type"] == "dotnet"
        task_path = tmp_path / "queue" / "pending" / "dotnet" / queued.json()["validation_id"] / "task.json"
        assert json.loads(task_path.read_text())["project_type"] == "dotnet"

    def test_python_validation_requires_enabled_runner_and_source_archive(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        project = ProjectModel(name="No runner", scenario="dev")
        db_session.add(project)
        db_session.commit()
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", tmp_path / "queue")
        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "false")
        disabled = client.post(f"/api/v1/projects/{project.id}/validate-python")
        assert disabled.status_code == 503

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        missing = client.post(f"/api/v1/projects/{project.id}/validate-python")
        assert missing.status_code == 404

    def test_ai_repair_requires_explicit_approval_before_changed_source_is_queued(self, client, db_session, tmp_path, monkeypatch):
        import app.routers.projects as project_router

        monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
        queue = tmp_path / "queue"
        monkeypatch.setattr(project_router, "VALIDATION_QUEUE_DIR", queue)
        project = ProjectModel(name="Repair approval project", scenario="dev")
        db_session.add(project)
        db_session.commit()
        generate_code_zip(project.id, {
            "app/main.py": "def add(a, b):\n    return a - b\n",
            "tests/test_math.py": "def test_add():\n    assert add(1, 2) == 3\n",
        }, "source_code.zip")
        db_session.add(DeliverableModel(project_id=project.id, filename="source_code.zip", file_type="zip", mime_type="application/zip"))
        db_session.commit()
        validation_id = str(uuid.uuid4())
        results = queue / "results"
        results.mkdir(parents=True)
        (results / f"{validation_id}.json").write_text(json.dumps({
            "id": validation_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "failed", "project_type": "python", "tests": {"status": "failed", "output": "tests/test_math.py: AssertionError"},
        }))

        llm_calls = []

        async def fake_execute(request, **kwargs):
            llm_calls.append(request)
            candidate_fix = "return a + b" in request.messages[-1]["content"]
            replacement = "def add(a, b):\n    return a * b\n" if candidate_fix else "def add(a, b):\n    return a + b\n"
            return SimpleNamespace(content=json.dumps({
                "summary": "Fix the arithmetic function.",
                "changes": [{"path": "app/main.py", "content": replacement}],
            }))

        monkeypatch.setattr(project_router.llm_manager, "execute", fake_execute)
        proposal_response = client.post(f"/api/v1/projects/{project.id}/validation/{validation_id}/repair-proposals")
        assert proposal_response.status_code == 200, proposal_response.text
        proposal = proposal_response.json()
        assert proposal["status"] == "awaiting_approval"
        assert "return a + b" in proposal["changes"][0]["diff"]
        assert "content" not in proposal["changes"][0]
        assert not list((queue / "pending" / "python").glob("*"))
        assert not (Path("deliverables") / project.id / f"source_code_repair_{proposal['proposal_id'][:8]}.zip").exists()

        repeated = client.post(f"/api/v1/projects/{project.id}/validation/{validation_id}/repair-proposals")
        assert repeated.json()["proposal_id"] == proposal["proposal_id"]
        assert len(llm_calls) == 1

        listed = client.get(f"/api/v1/projects/{project.id}/repair-proposals")
        assert listed.status_code == 200
        assert listed.json()["proposals"][0]["proposal_id"] == proposal["proposal_id"]

        approved = client.post(f"/api/v1/projects/{project.id}/repair-proposals/{proposal['proposal_id']}/approve")
        assert approved.status_code == 202, approved.text
        assert approved.json()["status"] == "queued"
        metadata_path = queue / "pending" / "python" / approved.json()["validation_id"] / "task.json"
        metadata = json.loads(metadata_path.read_text())
        assert metadata["repair_proposal_id"] == proposal["proposal_id"]
        candidate = Path("deliverables") / project.id / approved.json()["candidate_filename"]
        with zipfile.ZipFile(candidate) as archive:
            assert "return a + b" in archive.read("app/main.py").decode()
        audit = db_session.query(AuditLogModel).filter_by(action="project.repair.approved").one()
        assert audit.resource_id == proposal["proposal_id"]
        assert db_session.query(AuditLogModel).filter_by(action="project.repair.proposed").count() == 1

        failed_recheck_path = queue / "results" / f"{approved.json()['validation_id']}.json"
        failed_recheck_path.write_text(json.dumps({
            "id": approved.json()["validation_id"], "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "failed", "project_type": "python", "source_filename": approved.json()["candidate_filename"],
            "tests": {"status": "failed", "output": "AssertionError after first repair"},
        }))
        second_proposal_response = client.post(
            f"/api/v1/projects/{project.id}/validation/{approved.json()['validation_id']}/repair-proposals"
        )
        assert second_proposal_response.status_code == 200
        second_proposal = second_proposal_response.json()
        assert "return a * b" in second_proposal["changes"][0]["diff"]

        third_repair = client.post(
            f"/api/v1/projects/{project.id}/repair-proposals/{second_proposal['proposal_id']}/approve"
        )
        assert third_repair.status_code == 202
        assert db_session.query(DeliverableModel).filter_by(
            project_id=project.id, agent_role="repair_agent"
        ).count() == 2

        rejected_validation_id = str(uuid.uuid4())
        (results / f"{rejected_validation_id}.json").write_text(json.dumps({
            "id": rejected_validation_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "failed", "project_type": "python", "tests": {"status": "failed", "output": "AssertionError"},
        }))
        rejected_proposal = client.post(
            f"/api/v1/projects/{project.id}/validation/{rejected_validation_id}/repair-proposals"
        ).json()
        rejected = client.post(
            f"/api/v1/projects/{project.id}/repair-proposals/{rejected_proposal['proposal_id']}/reject"
        )
        assert rejected.status_code == 200
        assert rejected.json()["status"] == "rejected"
        assert len(list((queue / "pending" / "python").glob("*"))) == 2
        rejected_candidate = Path("deliverables") / project.id / f"source_code_repair_{rejected_proposal['proposal_id'][:8]}.zip"
        assert not rejected_candidate.exists()
        assert db_session.query(AuditLogModel).filter_by(action="project.repair.rejected").one().resource_id == rejected_proposal["proposal_id"]

        third_recheck_id = third_repair.json()["validation_id"]
        (results / f"{third_recheck_id}.json").write_text(json.dumps({
            "id": third_recheck_id, "project_id": project.id, "workspace_id": project.workspace_id,
            "status": "failed", "project_type": "python", "source_filename": third_repair.json()["candidate_filename"],
        }))
        already_pending = client.post(
            f"/api/v1/projects/{project.id}/validation/{third_recheck_id}/repair-proposals"
        ).json()
        pending_candidate_path = Path("deliverables") / project.id / f"source_code_repair_{already_pending['proposal_id'][:8]}.zip"
        db_session.add(DeliverableModel(
            project_id=project.id, filename="source_code_repair_captest.zip", file_type="zip", agent_role="repair_agent"
        ))
        db_session.commit()
        queue_count_at_limit = len(list((queue / "pending" / "python").glob("*")))
        approval_over_limit = client.post(
            f"/api/v1/projects/{project.id}/repair-proposals/{already_pending['proposal_id']}/approve"
        )
        assert approval_over_limit.status_code == 409
        assert "limit of 3" in approval_over_limit.json()["detail"]
        assert len(list((queue / "pending" / "python").glob("*"))) == queue_count_at_limit
        assert not pending_candidate_path.exists()
        call_count_at_limit = len(llm_calls)
        capped = client.post(
            f"/api/v1/projects/{project.id}/validation/{third_recheck_id}/repair-proposals"
        )
        assert capped.status_code == 409
        assert "limit of 3" in capped.json()["detail"]
        assert len(llm_calls) == call_count_at_limit


class TestPackager:
    def test_extracts_named_project_files_and_marks_build_status_unverified(self):
        job = SimpleNamespace(
            display_name="Developer",
            agent_role="developer",
            output_text=(
                "FILE: package.json\n```json\n{\"scripts\": {\"build\": \"vite build\"}}\n```\n"
                "FILE: src/main.tsx\n```tsx\nexport default function App() { return <main />; }\n```"
            ),
        )

        files = _extract_source_files([job], "Build a demo app")
        assert files["package.json"] == '{"scripts": {"build": "vite build"}}'
        assert "export default function App" in files["src/main.tsx"]
        manifest = json.loads(files["aether-project.json"])
        assert manifest["source_status"] == "structured_source_files"
        assert manifest["build_validation"] == "not_run"
        assert manifest["review_checks"]["dependency_manifest_files"] == ["package.json"]
        assert manifest["review_checks"]["agent_supplied_readme"] is False
        assert manifest["review_checks"]["checks_are_heuristic"] is True
        assert "No test file or tests directory was detected." in manifest["review_checks"]["findings"]
        assert "Aether packaging review (heuristics only)" in files["README.md"]
        assert "Dependency/project manifests detected: `package.json`" in files["README.md"]
        assert "have not been built or executed" in files["README.md"]

    def test_fenced_source_excludes_trailing_agent_explanation_and_checks_syntax(self):
        job = SimpleNamespace(
            display_name="Backend",
            agent_role="backend_dev",
            output_text=(
                "FILE: app/main.py\n```python\nfrom fastapi import FastAPI\napp = FastAPI()\n```\n\n"
                "### Setup Instructions\nRun the server with uvicorn app.main:app --reload."
            ),
        )

        files = _extract_source_files([job], "Build a demo app")
        assert files["app/main.py"] == "from fastapi import FastAPI\napp = FastAPI()"
        manifest = json.loads(files["aether-project.json"])
        assert manifest["review_checks"]["static_validation"]["status"] == "passed"
        assert manifest["build_validation"] == "not_run"
        assert "Setup Instructions" not in files["app/main.py"]

    def test_manifest_flags_python_syntax_errors_without_running_generated_code(self):
        job = SimpleNamespace(
            display_name="Backend",
            agent_role="backend_dev",
            output_text="FILE: app/main.py\n```python\napp =\n```"
        )

        files = _extract_source_files([job], "Build a demo app")
        checks = json.loads(files["aether-project.json"])["review_checks"]
        assert checks["static_validation"]["status"] == "failed"
        assert checks["static_validation"]["python_syntax_errors"][0]["file"] == "app/main.py"
        assert checks["static_validation"]["python_syntax_errors"][0]["line"] == 1

    def test_manifest_flags_missing_vite_and_typescript_entrypoints(self):
        job = SimpleNamespace(
            display_name="Frontend",
            agent_role="frontend_dev",
            output_text=(
                'FILE: package.json\n```json\n{"dependencies":{"react":"^18","vite":"^6","typescript":"^5"},'
                '"scripts":{"build":"tsc && vite build"}}\n```\n'
                "FILE: src/App.tsx\n```tsx\nexport default function App() { return <main />; }\n```"
            ),
        )

        files = _extract_source_files([job], "Build a React app")
        checks = json.loads(files["aether-project.json"])["review_checks"]
        assert checks["project_structure"]["status"] == "findings"
        assert "root index.html" in " ".join(checks["project_structure"]["findings"])
        assert "bootstrap file" in " ".join(checks["project_structure"]["findings"])
        assert "tsconfig.json" in " ".join(checks["project_structure"]["findings"])

    def test_manifest_flags_missing_local_import_and_typescript_reference(self):
        job = SimpleNamespace(
            display_name="Frontend",
            agent_role="frontend_dev",
            output_text=(
                'FILE: package.json\n```json\n{"dependencies":{"vite":"^5","typescript":"^5"}}\n```\n'
                'FILE: index.html\n```html\n<div id="root"></div>\n```\n'
                'FILE: src/main.tsx\n```tsx\nimport App from "./App";\nimport "./base.css";\n```\n'
                'FILE: src/App.tsx\n```tsx\nimport Missing from "./Missing";\n```\n'
                'FILE: src/store/auth.ts\n```ts\nexport const auth = {};\n```\n'
                'FILE: src/components/Widget.tsx\n```tsx\nimport { auth } from "../store/auth";\n```\n'
                'FILE: src/base.css\n```css\nbody {}\n```\n'
                'FILE: tsconfig.json\n```json\n{"references":[{"path":"./tsconfig.node.json"}]}\n```'
            ),
        )

        files = _extract_source_files([job], "Build a React app")
        findings = json.loads(files["aether-project.json"])["review_checks"]["project_structure"]["findings"]
        assert any("tsconfig.node.json" in finding for finding in findings)
        assert any("src/App.tsx" in finding and "./Missing" in finding for finding in findings)
        assert not any("src/components/Widget.tsx" in finding for finding in findings)
        assert not any("./base.css" in finding for finding in findings)

    def test_manifest_flags_hard_coded_credential_fallback_without_copying_value(self):
        job = SimpleNamespace(
            display_name="Backend",
            agent_role="backend_dev",
            output_text=(
                'FILE: app/auth.py\n```python\nimport os\n'
                'SECRET_KEY = os.getenv("SECRET_KEY", "dev-secret")\n```'
            ),
        )

        files = _extract_source_files([job], "Build a demo app")
        manifest_text = files["aether-project.json"]
        checks = json.loads(manifest_text)["review_checks"]
        assert checks["security_review"]["status"] == "findings"
        assert checks["security_review"]["credential_fallbacks"][0]["variable"] == "SECRET_KEY"
        assert "dev-secret" not in manifest_text

    def test_manifest_reports_engineering_roles_without_extracted_files(self):
        jobs = [
            SimpleNamespace(display_name="Backend", agent_role="backend_dev", output_text="I designed the API."),
            SimpleNamespace(
                display_name="Frontend",
                agent_role="frontend_dev",
                output_text="FILE: src/App.tsx\n```tsx\nexport default function App() { return <main />; }\n```",
            ),
        ]

        files = _extract_source_files(jobs, "Build a demo app")
        checks = json.loads(files["aether-project.json"])["review_checks"]

        assert checks["engineering_role_source_files"]["backend_dev"] == []
        assert checks["engineering_role_source_files"]["frontend_dev"] == ["src/App.tsx"]
        assert any("backend_dev" in finding for finding in checks["findings"])
        assert checks["status"] == "heuristic_review_required"

    def test_extract_skips_path_traversal_and_unstructured_research_code(self):
        unsafe = SimpleNamespace(
            display_name="Developer",
            agent_role="developer",
            output_text="FILE: ../../outside.py\n```python\nprint('unsafe')\n```",
        )
        research = SimpleNamespace(
            display_name="Researcher",
            agent_role="researcher",
            output_text="Example code: ```python\nprint('not a project file')\n```",
        )

        files = _extract_source_files([unsafe, research], "A software project")
        manifest = json.loads(files["aether-project.json"])
        assert manifest["source_status"] == "no_source_files_detected"
        assert not any(path.endswith("outside.py") for path in files)
        assert not any("researcher_snippet" in path for path in files)

    def test_code_zip_rejects_archive_path_traversal(self):
        with pytest.raises(ValueError, match="Unsafe project archive path"):
            generate_code_zip("unsafe-path-test", {"../../outside.txt": "do not extract"})

    def test_detect_scenario(self):
        wf = WorkflowModel(description="Create a todo app with React")
        job = AgentJobModel(agent_role="frontend_dev", display_name="Frontend", step_order=1)
        assert _detect_scenario(wf, [job]) == "dev"

        wf2 = WorkflowModel(description="Launch a coffee startup in Mumbai")
        job2 = AgentJobModel(agent_role="market_researcher", display_name="Market", step_order=1)
        assert _detect_scenario(wf2, [job2]) == "business"

    def test_create_project_deliverables_dev_scenario(self, db_session):
        wf = WorkflowModel(id="wf-test-dev", description="Create a todo app")
        db_session.add(wf)

        job1 = AgentJobModel(
            workflow_id="wf-test-dev",
            agent_role="frontend_dev",
            display_name="Frontend Dev",
            step_order=1,
            output_text="FILE: src/App.tsx\nexport default function App() { return <div>Todo</div>; }",
        )
        job2 = AgentJobModel(
            workflow_id="wf-test-dev",
            agent_role="backend_dev",
            display_name="Backend Dev",
            step_order=2,
            output_text="FILE: app/main.py\nprint('hello world')",
        )
        db_session.add_all([job1, job2])
        db_session.commit()

        project = create_project_deliverables(wf, [job1, job2], db_session)
        assert project.scenario == "dev"
        assert project.status == "review_required"
        filenames = [d.filename for d in project.deliverables]
        assert "source_code.zip" in filenames
        assert "architecture_and_docs.md" in filenames

    def test_create_project_deliverables_business_scenario(self, db_session):
        wf = WorkflowModel(id="wf-test-biz", description="Launch a coffee startup")
        db_session.add(wf)

        job1 = AgentJobModel(
            workflow_id="wf-test-biz",
            agent_role="market_researcher",
            display_name="Market Researcher",
            step_order=1,
            output_text="TAM is $10B. Key competitors: Starbucks, Blue Bottle.",
        )
        job2 = AgentJobModel(
            workflow_id="wf-test-biz",
            agent_role="finance_analyst",
            display_name="Financial Analyst",
            step_order=2,
            output_text="Year 1 revenue: $500K. CAC: $50, LTV: $250.",
        )
        db_session.add_all([job1, job2])
        db_session.commit()

        project = create_project_deliverables(wf, [job1, job2], db_session)
        assert project.scenario == "business"
        filenames = [d.filename for d in project.deliverables]
        assert "BusinessPlan.pdf" in filenames
        assert "FinancialModel.json" in filenames
        financial = json.loads((Path("deliverables") / project.id / "FinancialModel.json").read_text(encoding="utf-8"))
        assert financial["analysis_notes"] == "Year 1 revenue: $500K. CAC: $50, LTV: $250."
        assert financial["numeric_projections"] is None
        assert financial["verification_status"] == "AI-generated; not independently verified"
