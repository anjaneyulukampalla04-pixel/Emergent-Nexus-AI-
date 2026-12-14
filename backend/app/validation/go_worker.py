"""Offline, resource-limited validator for standalone Go modules."""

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
WORK_DIR = Path(os.environ.get("VALIDATION_WORK_DIR", "/work"))
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 80 * 1024 * 1024
MAX_FILES = 500
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
COMMAND_TIMEOUT_SECONDS = 90
SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _extract_project(archive_path: Path, destination: Path) -> tuple[Path, int]:
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Source archive exceeds the 25 MB limit.")
    with zipfile.ZipFile(archive_path) as archive:
        entries = archive.infolist()
        if len(entries) > MAX_FILES:
            raise ValueError(f"Archive exceeds the {MAX_FILES}-file limit.")
        if sum(entry.file_size for entry in entries) > MAX_EXPANDED_BYTES:
            raise ValueError("Archive exceeds the expanded-size limit.")
        names: set[str] = set()
        module_roots: set[PurePosixPath] = set()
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
            if any(part.lower() in {"vendor", "node_modules", ".git"} for part in path.parts):
                raise ValueError("Archive must not include vendor, node_modules, or .git directories.")
            if path.name == "go.mod":
                module_roots.add(path.parent)
        if len(module_roots) != 1:
            raise ValueError("A single Go module containing go.mod is required.")
        root_rel = next(iter(module_roots))
        root = destination.joinpath(*root_rel.parts) if root_rel.parts else destination
        go_files = sum(1 for name in names if PurePosixPath(name).suffix.lower() == ".go")
        if go_files == 0:
            raise ValueError("No Go source files were found.")
        for entry in entries:
            relative = PurePosixPath(entry.filename.replace("\\", "/"))
            target = destination.joinpath(*relative.parts)
            if entry.is_dir():
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with archive.open(entry) as source, target.open("wb") as output:
                shutil.copyfileobj(source, output, length=1024 * 1024)
    if not (root / "go.mod").is_file():
        raise ValueError("Go module file was not extracted.")
    return root, go_files


def _preexec() -> None:
    os.setsid()
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (75, 75))
    # Go's own standard-library/compiler archives exceed a few MB; Docker's
    # tmpfs and the excerpt below bound disk and surfaced output separately.
    resource.setrlimit(resource.RLIMIT_FSIZE, (256 * 1024 * 1024, 256 * 1024 * 1024))
    resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    os.setgid(SANDBOX_GID)
    os.setuid(SANDBOX_UID)


def _run_go(root: Path, home: Path, command: list[str]) -> dict[str, Any]:
    with tempfile.TemporaryFile() as output:
        env = {
            "PATH": "/usr/local/go/bin:/usr/local/bin:/usr/bin:/bin",
            "HOME": str(home),
            "TMPDIR": str(home),
            "GOCACHE": str(home / "cache"),
            "GOMODCACHE": str(home / "modcache"),
            "GOPROXY": "off",
            "GOSUMDB": "off",
            "GOTOOLCHAIN": "local",
            "GOVCS": "*:off",
            "CGO_ENABLED": "0",
            "GOMAXPROCS": "2",
            "GOFLAGS": "-mod=readonly",
            "NO_PROXY": "*",
        }
        process: subprocess.Popen[bytes] | None = None
        try:
            process = subprocess.Popen(
                ["go", *command], cwd=root, env=env, stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, preexec_fn=_preexec,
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
        with tempfile.TemporaryDirectory(prefix="aether-go-check-", dir=WORK_DIR) as temp_dir:
            temp_root = Path(temp_dir)
            temp_root.chmod(0o755)
            destination = temp_root / "source"
            destination.mkdir(mode=0o777)
            root, source_files = _extract_project(task_dir / "source.zip", destination)
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o777 if path.is_dir() else 0o666)
            home = temp_root / "home"
            cache = home / "cache"
            modcache = home / "modcache"
            cache.mkdir(parents=True, mode=0o777)
            modcache.mkdir(mode=0o777)
            cache.chmod(0o777)
            modcache.chmod(0o777)
            home.chmod(0o777)
            tests = _run_go(root, home, ["test", "-mod=readonly", "./..."])
            build = _run_go(root, home, ["build", "-mod=readonly", "./..."])
            passed = tests["status"] == "passed" and build["status"] == "passed"
            _restore_ownership(temp_root)
            return {
                "id": task_id, "status": "passed" if passed else "failed", "project_type": "go",
                "scope": "Offline Go module checks using go test ./... and go build ./...; external modules are not downloaded.",
                "source_files_checked": source_files, "go_test": tests, "go_build": build,
            }
    except (ValueError, zipfile.BadZipFile, OSError) as exc:
        return {"id": task_id, "status": "unsupported", "project_type": "go", "message": str(exc)}


def run_worker() -> None:
    pending = QUEUE / "pending" / "go"
    running = QUEUE / "running" / "go"
    results = QUEUE / "results"
    pending.mkdir(parents=True, exist_ok=True)
    running.mkdir(parents=True, exist_ok=True)
    results.mkdir(parents=True, exist_ok=True)
    WORK_DIR.mkdir(parents=True, exist_ok=True)
    WORK_DIR.chmod(0o1777)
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
                result = {"id": task_dir.name, "status": "failed", "project_type": "go",
                          "message": f"Runner error: {type(exc).__name__}: {exc}"}
            target = results / f"{task_dir.name}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(target)
            shutil.rmtree(active, ignore_errors=True)
        time.sleep(0.25)


if __name__ == "__main__":
    run_worker()
