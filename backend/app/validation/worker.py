"""Offline, resource-limited Python project validation worker.

This process runs in a dedicated Docker container with no network access. It
accepts only Python archives, checks syntax, and runs an existing pytest suite
with a fixed preinstalled dependency set. It never installs project packages.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import sys
import tempfile
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any
from datetime import datetime, timezone

QUEUE = Path(os.environ.get("VALIDATION_QUEUE_DIR", "/queue"))
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 80 * 1024 * 1024
MAX_FILES = 500
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
TEST_TIMEOUT_SECONDS = 45
SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _safe_archive_paths(archive: zipfile.ZipFile) -> list[zipfile.ZipInfo]:
    entries = archive.infolist()
    if len(entries) > MAX_FILES:
        raise ValueError(f"Archive exceeds the {MAX_FILES}-file limit.")
    if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
        raise ValueError("Archive exceeds the expanded-size limit.")
    for entry in entries:
        name = entry.filename.replace("\\", "/")
        path = PurePosixPath(name)
        mode = (entry.external_attr >> 16) & 0xFFFF
        if (
            not name
            or name.startswith("/")
            or ".." in path.parts
            or ":" in path.parts[0]
            or stat.S_ISLNK(mode)
        ):
            raise ValueError("Archive contains an unsafe path or symbolic link.")
    return entries


def _extract_python_project(archive_path: Path, destination: Path) -> tuple[list[Path], bool]:
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Source archive exceeds the 25 MB limit.")
    with zipfile.ZipFile(archive_path) as archive:
        entries = _safe_archive_paths(archive)
        names = [PurePosixPath(item.filename.replace("\\", "/")) for item in entries]
        py_entries = [entry for entry, name in zip(entries, names) if name.suffix == ".py" and not entry.is_dir()]
        if not py_entries:
            raise ValueError("No Python source files were found in this archive.")
        for entry, relative in zip(entries, names):
            target = destination.joinpath(*relative.parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    tests_present = any(path.name.startswith("test_") or path.parent.name == "tests" for path in destination.rglob("test_*.py"))
    return py_entries and list(destination.rglob("*.py")), tests_present


def _syntax_check(root: Path) -> list[dict[str, Any]]:
    # Parse source in the same limited, unprivileged sandbox used for tests.
    checker = """
import ast, json, pathlib, sys
root = pathlib.Path(sys.argv[1])
errors = []
for source in root.rglob('*.py'):
    try:
        ast.parse(source.read_text(encoding='utf-8'), filename=str(source.relative_to(root)))
    except (SyntaxError, UnicodeDecodeError) as exc:
        errors.append({"file": str(source.relative_to(root)), "line": getattr(exc, "lineno", None), "message": str(exc)})
print(json.dumps(errors))
"""
    os.chmod(root.parent, 0o755)
    with tempfile.TemporaryFile() as output:
        try:
            proc = subprocess.Popen(
                [sys.executable, "-I", "-c", checker, str(root)], cwd=root,
                env={"PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"), "PYTHONDONTWRITEBYTECODE": "1"},
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                preexec_fn=_drop_privileges,
            )
            exit_code = proc.wait(timeout=15)
            output.seek(max(0, output.tell() - 12_000))
            parsed = json.loads(output.read(12_000).decode("utf-8", errors="replace"))
            return parsed if exit_code == 0 and isinstance(parsed, list) else [{"file": "<project>", "message": "Python syntax checker failed."}]
        except (subprocess.TimeoutExpired, json.JSONDecodeError, OSError):
            if "proc" in locals() and proc.poll() is None:
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except ProcessLookupError:
                    proc.kill()
                proc.wait()
            return [{"file": "<project>", "message": "Python syntax check exceeded its resource limit or failed."}]


def _drop_privileges() -> None:
    os.setsid()
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (35, 35))
    resource.setrlimit(resource.RLIMIT_AS, (512 * 1024 * 1024, 512 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (24, 24))
    os.setgid(SANDBOX_GID)
    os.setuid(SANDBOX_UID)


def _run_tests(root: Path) -> dict[str, Any]:
    # Use bounded file-backed output so a noisy test cannot exhaust worker RAM.
    with tempfile.TemporaryFile() as output:
        env = {
            "PATH": os.environ.get("PATH", "/usr/local/bin:/usr/bin:/bin"),
            "HOME": str(root),
            "PYTHONDONTWRITEBYTECODE": "1",
            "PYTEST_DISABLE_PLUGIN_AUTOLOAD": "1",
            "PIP_NO_INDEX": "1",
            "NO_PROXY": "*",
        }
        process: subprocess.Popen[bytes] | None = None
        try:
            process = subprocess.Popen(
                [sys.executable, "-m", "pytest", "-q", "-p", "no:cacheprovider"],
                cwd=root,
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=output,
                stderr=subprocess.STDOUT,
                preexec_fn=_drop_privileges,
            )
            exit_code = process.wait(timeout=TEST_TIMEOUT_SECONDS)
            output.seek(max(0, output.tell() - 12_000))
            excerpt = output.read(12_000).decode("utf-8", errors="replace")
            return {"status": "passed" if exit_code == 0 else "failed", "exit_code": exit_code, "output": excerpt}
        except subprocess.TimeoutExpired:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    process.kill()
                process.wait()
            output.seek(max(0, output.tell() - 12_000))
            return {"status": "timed_out", "exit_code": None, "output": output.read(12_000).decode("utf-8", errors="replace")}


def validate_task(task_dir: Path, task: dict[str, Any]) -> dict[str, Any]:
    task_id = str(task.get("id", ""))
    try:
        uuid.UUID(task_id)
        archive_path = task_dir / "source.zip"
        with tempfile.TemporaryDirectory(prefix="aether-python-check-") as temp_dir:
            Path(temp_dir).chmod(0o755)
            root = Path(temp_dir) / "project"
            root.mkdir(mode=0o777)
            py_files, tests_present = _extract_python_project(archive_path, root)
            for path in [root, *root.rglob("*")]:
                if path.is_dir():
                    path.chmod(0o777)
                else:
                    path.chmod(0o666)
            syntax_errors = _syntax_check(root)
            syntax = {"status": "failed" if syntax_errors else "passed", "files_checked": len(py_files), "errors": syntax_errors}
            if syntax_errors:
                return {"id": task_id, "status": "failed", "project_type": "python", "scope": "Python backend only; JavaScript/TypeScript is not checked.", "syntax": syntax, "tests": {"status": "not_run", "output": "Tests were skipped because Python syntax errors were found."}}
            if not tests_present:
                return {"id": task_id, "status": "incomplete", "project_type": "python", "scope": "Python backend only; JavaScript/TypeScript is not checked.", "syntax": syntax, "tests": {"status": "not_run", "output": "No pytest test files were found; syntax passed, but the app is not marked verified."}}
            tests = _run_tests(root)
            final_status = "passed" if tests["status"] == "passed" else "failed"
            return {"id": task_id, "status": final_status, "project_type": "python", "scope": "Python backend only; JavaScript/TypeScript is not checked.", "syntax": syntax, "tests": tests}
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        return {"id": task_id, "status": "unsupported" if "supports Python projects only" in str(exc) else "failed", "project_type": "unknown", "message": str(exc)}


def run_worker() -> None:
    pending = QUEUE / "pending" / "python"
    running_root = QUEUE / "running" / "python"
    results = QUEUE / "results"
    pending.mkdir(parents=True, exist_ok=True)
    running_root.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    for folder in (QUEUE, QUEUE / "pending", QUEUE / "running", pending, running_root, results):
        folder.chmod(0o700)
    while True:
        cutoff = time.time() - 7 * 24 * 60 * 60
        for old_result in results.glob("*.json"):
            try:
                if old_result.stat().st_mtime < cutoff:
                    old_result.unlink()
            except FileNotFoundError:
                pass
        for task_dir in pending.iterdir():
            if not task_dir.is_dir():
                continue
            running = running_root / task_dir.name
            try:
                task_dir.rename(running)
            except (FileNotFoundError, FileExistsError):
                continue
            try:
                task = json.loads((running / "task.json").read_text(encoding="utf-8"))
                result = validate_task(running, task)
                result["project_id"] = task.get("project_id")
                result["workspace_id"] = task.get("workspace_id")
                result["source_filename"] = task.get("source_filename")
                result["created_at"] = task.get("created_at")
                result["completed_at"] = datetime.now(timezone.utc).isoformat()
                if task.get("repair_proposal_id"):
                    result["repair_proposal_id"] = task["repair_proposal_id"]
            except Exception as exc:  # worker must return a result rather than lose the job
                result = {"id": task_dir.name, "status": "failed", "message": f"Runner error: {type(exc).__name__}: {exc}"}
            target = results / f"{task_dir.name}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(target)
            shutil.rmtree(running, ignore_errors=True)
        time.sleep(0.25)


if __name__ == "__main__":
    run_worker()
