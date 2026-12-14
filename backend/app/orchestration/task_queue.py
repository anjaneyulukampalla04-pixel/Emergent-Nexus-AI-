"""Workflow dispatch for local development and Redis Stream worker deployments."""

from __future__ import annotations

import json
import logging
import threading
from collections import deque
from datetime import datetime, timezone
from typing import Any, Deque, Dict

from app.config import settings

logger = logging.getLogger(__name__)

WORKFLOW_STREAM = "aether:workflow_stream"
WORKER_GROUP = "aether:workflow_workers"
WORKER_STATS = "aether:worker_stats"


class QueueUnavailableError(RuntimeError):
    """Raised when the configured durable workflow queue cannot accept work."""


def redis_client():
    import redis  # type: ignore

    return redis.from_url(settings.BROKER_URL, socket_timeout=2.0, decode_responses=True)


def ensure_consumer_group(client) -> None:
    try:
        client.xgroup_create(WORKFLOW_STREAM, WORKER_GROUP, id="0", mkstream=True)
    except Exception as exc:
        if "BUSYGROUP" not in str(exc):
            raise


class TaskQueueBroker:
    """Send workflow jobs locally in development or through Redis Streams."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._memory_queue: Deque[Dict[str, Any]] = deque()
        self._dispatched_total = 0
        self._completed_total = 0
        self._failed_total = 0

    @property
    def backend_name(self) -> str:
        return settings.BROKER_BACKEND.strip().lower()

    @property
    def uses_external_worker(self) -> bool:
        return self.backend_name == "redis"

    def enqueue_workflow(
        self,
        workflow_id: str,
        workspace_id: str = "default",
        action: str = "run",
    ) -> Dict[str, Any]:
        """Publish a run/resume command, failing clearly if Redis is unavailable."""
        if action not in {"run", "resume"}:
            raise ValueError("Workflow queue action must be 'run' or 'resume'.")
        payload = {
            "workflow_id": workflow_id,
            "workspace_id": workspace_id,
            "action": action,
            "enqueued_at": datetime.now(timezone.utc).isoformat(),
        }

        if self.uses_external_worker:
            try:
                client = redis_client()
                client.ping()
                client.xadd(WORKFLOW_STREAM, {"payload": json.dumps(payload)})
                client.hincrby(WORKER_STATS, "dispatched_total", 1)
            except Exception as exc:
                logger.exception("Redis workflow queue could not accept workflow %s", workflow_id)
                raise QueueUnavailableError("The workflow queue is unavailable. Please retry shortly.") from exc
        elif self.backend_name == "memory":
            with self._lock:
                self._memory_queue.append(payload)
        else:
            raise QueueUnavailableError(
                f"Unsupported BROKER_BACKEND '{self.backend_name}'. Configure 'memory' or 'redis'."
            )

        with self._lock:
            self._dispatched_total += 1
        return payload

    def mark_worker_finished(self, workflow_id: str, success: bool = True) -> None:
        with self._lock:
            self._memory_queue = deque(
                item for item in self._memory_queue if item.get("workflow_id") != workflow_id
            )
            if success:
                self._completed_total += 1
            else:
                self._failed_total += 1

    def get_stats(self) -> Dict[str, Any]:
        queue_depth = len(self._memory_queue)
        broker_connected = True
        totals = {
            "dispatched_total": self._dispatched_total,
            "completed_total": self._completed_total,
            "failed_total": self._failed_total,
        }

        if self.uses_external_worker:
            try:
                client = redis_client()
                client.ping()
                ensure_consumer_group(client)
                pending = client.xpending(WORKFLOW_STREAM, WORKER_GROUP)
                group_info = next(
                    (g for g in client.xinfo_groups(WORKFLOW_STREAM) if g.get("name") == WORKER_GROUP),
                    {},
                )
                queue_depth = int(pending.get("pending", 0)) + int(group_info.get("lag") or 0)
                totals = {
                    "dispatched_total": int(client.hget(WORKER_STATS, "dispatched_total") or 0),
                    "completed_total": int(client.hget(WORKER_STATS, "completed_total") or 0),
                    "failed_total": int(client.hget(WORKER_STATS, "failed_total") or 0),
                }
            except Exception:
                broker_connected = False

        return {
            "backend": self.backend_name,
            "broker_connected": broker_connected,
            "worker_concurrency": settings.WORKER_CONCURRENCY,
            "queue_depth": queue_depth,
            **totals,
        }


task_broker = TaskQueueBroker()
