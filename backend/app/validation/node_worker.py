"""Sandboxed validator for standalone JavaScript projects using Node's test runner."""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import uuid
import zipfile
from pathlib import Path, PurePosixPath
from typing import Any

QUEUE = Path(os.environ.get("VALIDATION_QUEUE_DIR", "/queue"))
TOOLCHAIN = Path("/opt/aether-node-toolchain/node_modules")
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 80 * 1024 * 1024
MAX_FILES = 500
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
TEST_TIMEOUT_SECONDS = 90
SANDBOX_UID = 65534
SANDBOX_GID = 65534
TEST_NAMES = {"test", "tests", "__tests__"}
TEST_SUFFIXES = (".test.js", ".test.mjs", ".test.cjs", ".spec.js", ".spec.mjs", ".spec.cjs")


def _extract_project(archive_path: Path, destination: Path) -> tuple[Path, list[str], list[str]]:
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Source archive exceeds the 25 MB limit.")
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError(f"Archive exceeds the {MAX_FILES}-file limit.")
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError("Archive exceeds the expanded-size limit.")
        packages: list[PurePosixPath] = []
        names: set[str] = set()
        for entry in entries:
            name = entry.filename.replace("\\", "/")
            path = PurePosixPath(name)
            mode = (entry.external_attr >> 16) & 0xFFFF
            if not name or name.startswith("/") or ".." in path.parts or ":" in path.parts[0] or stat.S_ISLNK(mode):
                raise ValueError("Archive contains an unsafe path or symbolic link.")
            if name in names:
                raise ValueError("Archive contains duplicate paths.")
            names.add(name)
            if any(part.lower() in {"node_modules", "dist"} for part in path.parts):
                raise ValueError("Archive must not include node_modules or a previous dist build.")
            if path.name == "package.json":
                packages.append(path)
        test_suffixes = (".test.js", ".test.mjs", ".test.cjs", ".spec.js", ".spec.mjs", ".spec.cjs")
        project_candidates = []
        for package_path in packages:
            root = package_path.parent
            if any(
                path.suffix.lower() in {".js", ".mjs", ".cjs"}
                and (path.name.lower().endswith(test_suffixes)
                     or any(part.lower() in {"test", "tests", "__tests__"} for part in path.parts[:-1]))
                and path.is_relative_to(destination.joinpath(*root.parts))
                for path in [destination.joinpath(*PurePosixPath(item.filename.replace("\\", "/")).parts)
                             for item in entries if not item.is_dir()]
            ):
                project_candidates.append(root)
        if len(project_candidates) != 1:
            raise ValueError("A single standalone Node project with discoverable JavaScript tests is required.")
        project_prefix = project_candidates[0]
        root = destination.joinpath(*project_prefix.parts) if project_prefix.parts else destination
        for entry in entries:
            relative = PurePosixPath(entry.filename.replace("\\", "/"))
            target = destination.joinpath(*relative.parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    try:
        package = json.loads((root / "package.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"package.json is invalid: {exc}") from exc
    if not isinstance(package, dict):
        raise ValueError("package.json must contain a JSON object.")
    js_files = [
        path for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".js", ".mjs", ".cjs"}
    ]
    if not js_files:
        raise ValueError("No JavaScript source files were found.")
    tests = [
        str(path.relative_to(root)) for path in js_files
        if path.name.lower().endswith(TEST_SUFFIXES)
        or any(part.lower() in TEST_NAMES for part in path.relative_to(root).parts[:-1])
    ]
    return root, [str(path.relative_to(root)) for path in js_files], sorted(tests)


def _preexec() -> None:
    os.setsid()
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (70, 70))
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    os.setgid(SANDBOX_GID)
    os.setuid(SANDBOX_UID)


def _run_tests(root: Path, home: Path, test_files: list[str]) -> dict[str, Any]:
    with tempfile.TemporaryFile() as output:
        env = {
            "PATH": "/usr/local/bin:/usr/bin:/bin",
            "HOME": str(home),
            "TMPDIR": str(home),
            "XDG_CACHE_HOME": str(home),
            "NODE_PATH": str(TOOLCHAIN),
            "NODE_OPTIONS": "--max-old-space-size=512",
            "GOMAXPROCS": "2",
            "CI": "true",
            "NO_PROXY": "*",
        }
        process: subprocess.Popen[bytes] | None = None
        try:
            process = subprocess.Popen(
                ["node", "--test", *test_files], cwd=root, env=env,
                stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                preexec_fn=_preexec,
            )
            exit_code = process.wait(timeout=TEST_TIMEOUT_SECONDS)
            output.seek(max(0, output.tell() - 12_000))
            excerpt = output.read(12_000).decode("utf-8", errors="replace")
            return {"status": "passed" if exit_code == 0 else "failed", "exit_code": exit_code, "output": excerpt}
        except subprocess.TimeoutExpired:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    process.kill()
                process.wait()
            output.seek(max(0, output.tell() - 12_000))
            return {"status": "timed_out", "exit_code": None, "output": output.read(12_000).decode("utf-8", errors="replace")}


def _restore_ownership(root: Path) -> None:
    for path in sorted(root.rglob("*"), key=lambda item: len(item.parts), reverse=True):
        try:
            os.chown(path, 0, 0, follow_symlinks=False)
        except OSError:
            pass
    try:
        os.chown(root, 0, 0, follow_symlinks=False)
    except OSError:
        pass


def validate_task(task_dir: Path, task: dict[str, Any]) -> dict[str, Any]:
    task_id = str(task.get("id", ""))
    try:
        uuid.UUID(task_id)
        with tempfile.TemporaryDirectory(prefix="aether-node-check-") as temp_dir:
            temp_root = Path(temp_dir)
            temp_root.chmod(0o755)
            destination = temp_root / "source"
            destination.mkdir(mode=0o777)
            root, source_files, test_files = _extract_project(task_dir / "source.zip", destination)
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o777 if path.is_dir() else 0o666)
            home = temp_root / "home"
            home.mkdir(mode=0o777)
            (root / "node_modules").symlink_to(TOOLCHAIN, target_is_directory=True)
            if not test_files:
                result = {
                    "id": task_id, "status": "incomplete", "project_type": "node",
                    "scope": "Standalone Node.js tests using Node's built-in test runner; project scripts and package installation are not run.",
                    "source_files_checked": len(source_files),
                    "tests": {"status": "not_run", "output": "No Node test files were found. Name tests *.test.js or *.spec.js, or place them in a test(s) or __tests__ directory."},
                }
            else:
                tests = _run_tests(root, home, test_files)
                result = {
                    "id": task_id,
                    "status": "passed" if tests["status"] == "passed" else "failed",
                    "project_type": "node",
                    "scope": "Standalone Node.js tests using Node's built-in test runner; project scripts and package installation are not run.",
                    "source_files_checked": len(source_files),
                    "tests": tests,
                }
            _restore_ownership(temp_root)
            return result
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        return {"id": task_id, "status": "unsupported", "project_type": "node", "message": str(exc)}


def run_worker() -> None:
    pending = QUEUE / "pending" / "node"
    running = QUEUE / "running" / "node"
    results = QUEUE / "results"
    pending.mkdir(parents=True, exist_ok=True)
    running.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    for folder in (QUEUE, QUEUE / "pending", QUEUE / "running", pending, running, results):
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
            active = running / task_dir.name
            try:
                task_dir.rename(active)
            except (FileNotFoundError, FileExistsError):
                continue
            try:
                task = json.loads((active / "task.json").read_text(encoding="utf-8"))
                result = validate_task(active, task)
                result["project_id"] = task.get("project_id")
                result["workspace_id"] = task.get("workspace_id")
                result["source_filename"] = task.get("source_filename")
                result["created_at"] = task.get("created_at")
                result["completed_at"] = datetime.now(timezone.utc).isoformat()
                if task.get("repair_proposal_id"):
                    result["repair_proposal_id"] = task["repair_proposal_id"]
            except Exception as exc:
                result = {"id": task_dir.name, "status": "failed", "project_type": "node", "message": f"Runner error: {type(exc).__name__}: {exc}"}
            target = results / f"{task_dir.name}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(target)
            shutil.rmtree(active, ignore_errors=True)
        time.sleep(0.25)


if __name__ == "__main__":
    run_worker()
