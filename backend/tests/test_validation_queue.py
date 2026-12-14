import json
import zipfile

from app.validation.queue import (
    detect_project_validators,
    queue_generated_project_validations,
)


def _archive(path, files):
    with zipfile.ZipFile(path, "w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, content in files.items():
            archive.writestr(name, content)
    return path


def test_auto_detection_queues_python_vite_node_go_java_and_dotnet_for_matching_project_files(tmp_path, monkeypatch):
    monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "true")
    source = _archive(tmp_path / "source_code.zip", {
        "api/main.py": "def main(): pass\n",
        "shop/package.json": '{"name":"shop","type":"module"}',
        "shop/index.html": '<script type="module" src="/src/main.jsx"></script>',
        "shop/src/main.jsx": "export default function App(){return null}",
        "node/package.json": '{"name":"node-app","type":"module"}',
        "node/src/math.js": "export const add=(a,b)=>a+b;",
        "node/test/math.test.js": "import test from 'node:test';\ntest('true',()=>{});",
        "service/go.mod": "module example.com/service\n\ngo 1.23\n",
        "service/main.go": "package main\nfunc main() {}\n",
        "java/src/Hello.java": "class Hello { public static void main(String[] args) {} }\n",
        "dotnet/src/Hello.cs": "public class Hello { public static int Add(int a, int b) => a + b; }\n",
    })

    assert detect_project_validators(source) == ["python", "vite", "node", "go", "java", "dotnet"]
    runs = queue_generated_project_validations("project-1", "workspace-1", source, queue_dir=tmp_path / "queue")

    assert [run["project_type"] for run in runs] == ["python", "vite", "node", "go", "java", "dotnet"]
    assert all(run["status"] == "queued" for run in runs)
    for run in runs:
        task = tmp_path / "queue" / "pending" / run["project_type"] / run["validation_id"] / "task.json"
        metadata = json.loads(task.read_text(encoding="utf-8"))
        assert metadata["project_id"] == "project-1"
        assert metadata["workspace_id"] == "workspace-1"
        assert metadata["source_filename"] == "source_code.zip"


def test_auto_detection_skips_unmatched_project_types(tmp_path):
    source = _archive(tmp_path / "static.zip", {
        "README.md": "A project",
        "assets/logo.svg": "<svg />",
    })
    assert detect_project_validators(source) == []


def test_auto_queue_reports_disabled_runner_without_breaking_packaging(tmp_path, monkeypatch):
    monkeypatch.setenv("VALIDATION_RUNNER_ENABLED", "false")
    source = _archive(tmp_path / "source_code.zip", {"app/main.py": "pass\n"})
    runs = queue_generated_project_validations("project-1", "workspace-1", source, queue_dir=tmp_path / "queue")
    assert runs == [{"project_type": "python", "status": "not_queued", "message": "The isolated validation runner is not enabled."}]
