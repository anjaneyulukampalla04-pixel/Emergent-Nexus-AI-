"""Offline worker for Vite/React and TypeScript project builds.

The worker uses a pinned, preinstalled toolchain and never runs project npm
scripts or installs project dependencies. Generated Vite configuration and
source are executed only inside the restricted validation container.
"""

from __future__ import annotations

import json
import os
import shutil
import signal
import stat
import subprocess
import tempfile
import time
import traceback
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Any

QUEUE = Path(os.environ.get("VALIDATION_QUEUE_DIR", "/queue"))
TOOLCHAIN = Path("/opt/aether-node-toolchain/node_modules")
MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
MAX_EXPANDED_BYTES = 80 * 1024 * 1024
MAX_FILES = 500
MAX_OUTPUT_BYTES = 2 * 1024 * 1024
BUILD_TIMEOUT_SECONDS = 90
SANDBOX_UID = 65534
SANDBOX_GID = 65534


def _extract_vite_project(archive_path: Path, destination: Path) -> tuple[Path, list[str]]:
    if archive_path.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValueError("Source archive exceeds the 25 MB limit.")
    with zipfile.ZipFile(archive_path) as archive:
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
                not name or name.startswith("/") or ".." in path.parts
                or ":" in path.parts[0] or stat.S_ISLNK(mode)
            ):
                raise ValueError("Archive contains an unsafe path or symbolic link.")
            if any(part.lower() in {"node_modules", "dist"} for part in path.parts):
                raise ValueError("Archive must not include node_modules or a previous dist build.")
        package_entries = [entry for entry in entries if PurePosixPath(entry.filename.replace("\\", "/")).name == "package.json"]
        if len(package_entries) != 1:
            raise ValueError("A single Vite project package.json is required.")
        project_prefix = PurePosixPath(package_entries[0].filename.replace("\\", "/")).parent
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
    manifest_path = root / "package.json"
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ValueError(f"package.json is invalid: {exc}") from exc
    if not isinstance(manifest, dict):
        raise ValueError("package.json must contain a JSON object.")
    if not (root / "index.html").is_file():
        raise ValueError("Vite project is missing its root index.html entrypoint.")
    source_files = [
        str(path.relative_to(root)) for path in root.rglob("*")
        if path.is_file() and path.suffix.lower() in {".ts", ".tsx", ".js", ".jsx"}
    ]
    if not source_files:
        raise ValueError("No JavaScript or TypeScript source files were found.")
    return root, source_files


def _sandbox_preexec() -> None:
    os.setsid()
    import resource

    resource.setrlimit(resource.RLIMIT_CPU, (70, 70))
    # Node/V8 and esbuild reserve large virtual address spaces; Docker cgroups
    # enforce actual memory use without breaking those reservations.
    resource.setrlimit(resource.RLIMIT_FSIZE, (MAX_OUTPUT_BYTES, MAX_OUTPUT_BYTES))
    resource.setrlimit(resource.RLIMIT_NOFILE, (1024, 1024))
    if hasattr(resource, "RLIMIT_NPROC"):
        resource.setrlimit(resource.RLIMIT_NPROC, (64, 64))
    os.setgid(SANDBOX_GID)
    os.setuid(SANDBOX_UID)


def _run_build(command: list[str], root: Path, home: Path) -> dict[str, Any]:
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
                command, cwd=root, env=env, stdin=subprocess.DEVNULL,
                stdout=output, stderr=subprocess.STDOUT, preexec_fn=_sandbox_preexec,
            )
            exit_code = process.wait(timeout=BUILD_TIMEOUT_SECONDS)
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


def _restore_sandbox_ownership(root: Path) -> None:
    """Let the root worker clean files produced by the unprivileged build user."""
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
        with tempfile.TemporaryDirectory(prefix="aether-vite-check-") as temp_dir:
            temp_root = Path(temp_dir)
            temp_root.chmod(0o755)
            destination = temp_root / "source"
            destination.mkdir(mode=0o777)
            root, source_files = _extract_vite_project(task_dir / "source.zip", destination)
            for path in [destination, *destination.rglob("*")]:
                path.chmod(0o777 if path.is_dir() else 0o666)
            home = temp_root / "home"
            home.mkdir(mode=0o777)
            tool_link = root / "node_modules"
            tool_link.symlink_to(TOOLCHAIN, target_is_directory=True)

            has_typescript = any(Path(name).suffix.lower() in {".ts", ".tsx"} for name in source_files)
            typecheck: dict[str, Any]
            if has_typescript and not (root / "tsconfig.json").is_file():
                typecheck = {"status": "incomplete", "exit_code": None, "output": "TypeScript sources exist, but tsconfig.json is missing."}
            elif has_typescript:
                typecheck = _run_build(["node", str(TOOLCHAIN / "typescript" / "bin" / "tsc"), "-b", "--pretty", "false"], root, home)
            else:
                typecheck = {"status": "not_required", "exit_code": None, "output": "No TypeScript files were detected."}

            vite_build = _run_build(["node", str(TOOLCHAIN / "vite" / "bin" / "vite.js"), "build"], root, home)
            if vite_build["status"] != "passed" or typecheck["status"] == "failed":
                final_status = "failed"
            elif typecheck["status"] == "incomplete":
                final_status = "incomplete"
            else:
                final_status = "passed"
            result = {
                "id": task_id,
                "status": final_status,
                "project_type": "vite",
                "scope": "Vite production build and TypeScript check using Aether's fixed offline toolchain; project npm scripts and arbitrary package installation are not run.",
                "source_files_checked": len(source_files),
                "typecheck": typecheck,
                "build": vite_build,
            }
            _restore_sandbox_ownership(temp_root)
            return result
    except (ValueError, zipfile.BadZipFile) as exc:
        return {"id": task_id, "status": "unsupported", "project_type": "vite", "message": str(exc)}
    except OSError as exc:
        return {"id": task_id, "status": "failed", "project_type": "vite", "message": str(exc), "runner_trace": traceback.format_exc()[-4000:]}


def run_worker() -> None:
    pending = QUEUE / "pending" / "vite"
    running = QUEUE / "running" / "vite"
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
                result = {"id": task_dir.name, "status": "failed", "project_type": "vite", "message": f"Runner error: {type(exc).__name__}: {exc}"}
            target = results / f"{task_dir.name}.json"
            temporary = target.with_suffix(".tmp")
            temporary.write_text(json.dumps(result), encoding="utf-8")
            temporary.replace(target)
            shutil.rmtree(active, ignore_errors=True)
        time.sleep(0.25)


if __name__ == "__main__":
    run_worker()
