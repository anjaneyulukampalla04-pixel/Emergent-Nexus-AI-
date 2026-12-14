"""Offline compile-only validator for Java source projects."""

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
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

QUEUE = Path(os.environ.get("VALIDATION_QUEUE_DIR", "/queue"))
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 80 * 1024 * 1024
MAX_FILES = 500
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
COMMAND_TIMEOUT_SECONDS = 90
SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _extract_project(archive_path: Path, destination: Path) -> tuple[list[Path], int]:
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Source archive exceeds the 25 MB limit.")
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError(f"Archive exceeds the {MAX_FILES}-file limit.")
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError("Archive exceeds the expanded-size limit.")
        names: set[str] = set()
        for entry in entries:
            name = entry.filename.replace("\\", "/")
            path = PurePosixPath(name)
            mode = (entry.external_attr >> 16) & 0xFFFF
            if (not name or name.startswith("/") or ".." in path.parts
                    or any(":" in part for part in path.parts) or stat.S_ISLNK(mode)):
                raise ValueError("Archive contains an unsafe path or symbolic link.")
            if name in names:
                raise ValueError("Archive contains duplicate paths.")
            names.add(name)
            if any(part.lower() in {".git", "target", "build", ".gradle", "vendor"} for part in path.parts):
                raise ValueError("Archive must not include build output, .git, or vendored files.")
            if path.suffix.lower() == ".class":
                raise ValueError("Archive must contain Java source, not precompiled class files.")
        java_names = [name for name in names if PurePosixPath(name).suffix.lower() == ".java"]
        if not java_names:
            raise ValueError("No Java source files were found.")
        for entry in entries:
            relative = PurePosixPath(entry.filename.replace("\\", "/"))
            target = destination.joinpath(*relative.parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    java_files = sorted(path for path in destination.rglob("*") if path.is_file() and path.suffix.lower() == ".java")
    if not java_files:
        raise ValueError("No Java source files were extracted.")
    return java_files, len(java_files)


def _preexec() -> None:
    os.setsid()
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (75, 75))
    resource.setrlimit(resource.RLIMIT_FSIZE, (128 * 1024 * 1024, 128 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    os.setgid(SANDBOX_GID)
    os.setuid(SANDBOX_UID)


def _compile(java_files: list[Path], output_dir: Path, home: Path) -> dict[str, Any]:
    with tempfile.TemporaryFile() as output:
        env = {
            "PATH": "/opt/java/openjdk/bin:/usr/local/bin:/usr/bin:/bin",
            "JAVA_HOME": "/opt/java/openjdk",
            "HOME": str(home),
            "TMPDIR": str(home),
            "LANG": "C.UTF-8",
            "LC_ALL": "C.UTF-8",
        }
        process: subprocess.Popen[bytes] | None = None
        try:
            process = subprocess.Popen(
                ["javac", "-encoding", "UTF-8", "-d", str(output_dir), *[str(path) for path in java_files]],
                cwd=output_dir,
                env=env, stdin=subprocess.DEVNULL, stdout=output, stderr=subprocess.STDOUT,
                preexec_fn=_preexec,
            )
            exit_code = process.wait(timeout=COMMAND_TIMEOUT_SECONDS)
            output.seek(max(0, output.tell() - 12_000))
            return {"status": "passed" if exit_code == 0 else "failed", "exit_code": exit_code,
                    "output": output.read(12_000).decode("utf-8", errors="replace")}
        except subprocess.TimeoutExpired:
            if process is not None:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    process.kill()
                process.wait()
            output.seek(max(0, output.tell() - 12_000))
            return {"status": "timed_out", "exit_code": None,
                    "output": output.read(12_000).decode("utf-8", errors="replace")}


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
        with tempfile.TemporaryDirectory(prefix="aether-java-check-") as temp_dir:
            temp_root = Path(temp_dir)
            temp_root.chmod(0o755)
            destination = temp_root / "source"
            destination.mkdir(mode=0o777)
            java_files, source_count = _extract_project(task_dir / "source.zip", destination)
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o777 if path.is_dir() else 0o666)
            output_dir = temp_root / "classes"
            output_dir.mkdir(mode=0o777)
            output_dir.chmod(0o777)
            home = temp_root / "home"
            home.mkdir(mode=0o777)
            home.chmod(0o777)
            compile_result = _compile(java_files, output_dir, home)
            _restore_ownership(temp_root)
            return {
                "id": task_id,
                "status": "passed" if compile_result["status"] == "passed" else "failed",
                "project_type": "java",
                "scope": "Offline javac compilation of Java source using the JDK standard library only. Maven/Gradle scripts, third-party downloads, and application execution are not run.",
                "source_files_checked": source_count,
                "java_compile": compile_result,
                "tests": {"status": "not_run", "output": "This starter validator checks compilation only; it does not run JUnit or other project tests."},
            }
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        return {"id": task_id, "status": "unsupported", "project_type": "java", "message": str(exc)}


def run_worker() -> None:
    pending = QUEUE / "pending" / "java"
    running = QUEUE / "running" / "java"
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
                result.update({key: task.get(key) for key in ("project_id", "workspace_id", "source_filename", "created_at")})
                result["completed_at"] = datetime.now(timezone.utc).isoformat()
                if task.get("repair_proposal_id"):
                    result["repair_proposal_id"] = task["repair_proposal_id"]
            except Exception as exc:
                result = {"id": task_dir.name, "status": "failed", "project_type": "java",
                          "message": f"Runner error: {type(exc).__name__}: {exc}"}
            target = results / f"{task_dir.name}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(target)
            shutil.rmtree(active, ignore_errors=True)
        time.sleep(0.25)


if __name__ == "__main__":
    run_worker()
