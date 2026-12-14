"""Queue project archives for the isolated language-specific validation workers."""

from __future__ import annotations

import json
import os
import shutil
import uuid
import zipfile
from datetime import datetime, timezone
from pathlib import Path, PurePosixPath
from typing import Optional

MAX_ARCHIVE_BYTES = 25 * 1024 * 1024
SUPPORTED_VALIDATORS = {"python", "vite", "node", "go", "java", "dotnet"}
DEFAULT_QUEUE_DIR = Path(os.environ.get("VALIDATION_QUEUE_DIR", "/app/validation_queue"))


class ValidationQueueError(Exception):
    def __init__(self, status_code: int, detail: str):
        super().__init__(detail)
        self.status_code = status_code
        self.detail = detail


def queue_project_validation(
    project_id: str,
    workspace_id: str,
    project_type: str,
    source: Path,
    *,
    queue_dir: Optional[Path] = None,
    repair_proposal_id: Optional[str] = None,
) -> dict:
    if os.environ.get("VALIDATION_RUNNER_ENABLED", "false").lower() != "true":
        raise ValidationQueueError(503, "The isolated validation runner is not enabled.")
    if project_type not in SUPPORTED_VALIDATORS:
        raise ValidationQueueError(422, "Unsupported project validation type.")
    if not source.is_file():
        raise ValidationQueueError(404, "This project has no source archive to validate.")
    if source.stat().st_size > MAX_ARCHIVE_BYTES:
        raise ValidationQueueError(413, "Source archive exceeds the 25 MB validation limit.")

    queue_root = queue_dir or DEFAULT_QUEUE_DIR
    pending = queue_root / "pending" / project_type
    pending.mkdir(parents=True, exist_ok=True)
    queued = sum(
        1 for category in SUPPORTED_VALIDATORS
        for item in (queue_root / "pending" / category).glob("*")
        if item.is_dir() and not item.name.startswith(".")
    )
    if queued >= 20:
        raise ValidationQueueError(429, "The validation queue is full. Try again later.")

    validation_id = str(uuid.uuid4())
    staging = pending / f".{validation_id}.tmp"
    destination = pending / validation_id
    try:
        staging.mkdir(mode=0o700)
        shutil.copyfile(source, staging / "source.zip")
        metadata = {
            "id": validation_id,
            "project_type": project_type,
            "project_id": project_id,
            "workspace_id": workspace_id,
            "source_filename": source.name,
            "repair_proposal_id": repair_proposal_id,
            "created_at": datetime.now(timezone.utc).isoformat(),
        }
        (staging / "task.json").write_text(json.dumps(metadata), encoding="utf-8")
        os.replace(staging, destination)
    except OSError as exc:
        shutil.rmtree(staging, ignore_errors=True)
        raise ValidationQueueError(500, "Could not queue source validation.") from exc
    return {"validation_id": validation_id, "status": "queued", "project_type": project_type}


def detect_project_validators(source: Path) -> list[str]:
    """Choose checks based on archive contents; never reads or executes project code."""
    try:
        with zipfile.ZipFile(source) as archive:
            names = [PurePosixPath(item.filename.replace("\\", "/")) for item in archive.infolist() if not item.is_dir()]
    except (OSError, zipfile.BadZipFile):
        return []
    paths = {path.as_posix() for path in names}
    selected: list[str] = []
    if any(path.suffix.lower() == ".py" for path in names):
        selected.append("python")

    package_roots = {path.parent for path in names if path.name == "package.json"}
    js_paths = [path for path in names if path.suffix.lower() in {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}]
    if any((root / "index.html").as_posix() in paths for root in package_roots) and js_paths:
        selected.append("vite")

    js_test_suffixes = (".test.js", ".test.mjs", ".test.cjs", ".spec.js", ".spec.mjs", ".spec.cjs")
    has_node_tests = any(
        path.name.lower().endswith(js_test_suffixes)
        or any(part.lower() in {"test", "tests", "__tests__"} for part in path.parts[:-1])
        for path in names if path.suffix.lower() in {".js", ".mjs", ".cjs"}
    )
    vite_roots = {root for root in package_roots if (root / "index.html").as_posix() in paths}
    node_roots = package_roots - vite_roots
    if node_roots and any(path.suffix.lower() in {".js", ".mjs", ".cjs"} for path in names) and has_node_tests:
        selected.append("node")
    if any(path.name == "go.mod" for path in names) and any(path.suffix.lower() == ".go" for path in names):
        selected.append("go")
    if any(path.suffix.lower() == ".java" for path in names):
        selected.append("java")
    if any(path.suffix.lower() == ".cs" for path in names):
        selected.append("dotnet")
    return selected


def queue_generated_project_validations(
    project_id: str,
    workspace_id: str,
    source: Path,
    *,
    queue_dir: Optional[Path] = None,
) -> list[dict]:
    """Queue only the validators appropriate for a newly packaged source ZIP."""
    results = []
    for project_type in detect_project_validators(source):
        try:
            results.append(queue_project_validation(
                project_id, workspace_id, project_type, source, queue_dir=queue_dir
            ))
        except ValidationQueueError as exc:
            results.append({"project_type": project_type, "status": "not_queued", "message": exc.detail})
    return results
