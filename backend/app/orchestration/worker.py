"""Redis Stream consumer process for durable multi-instance workflow execution."""

from __future__ import annotations

import asyncio
import json
import logging
import os
import socket
import uuid
from typing import Any

from app.config import settings
from app.database import SessionLocal
from app.models import WorkflowModel
from app.orchestration.task_queue import (
    WORKER_GROUP,
    WORKER_STATS,
    WORKFLOW_STREAM,
    ensure_consumer_group,
    redis_client,
)
from app.orchestration.workflow_runner import WorkflowRunner

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger("aether.workflow_worker")


class WorkflowStreamWorker:
    def __init__(self) -> None:
        self.client = redis_client()
        self.consumer = f"{socket.gethostname()}-{os.getpid()}-{uuid.uuid4().hex[:8]}"
        self.runner = WorkflowRunner(api_key=settings.OPENAI_API_KEY, model=settings.OPENAI_MODEL)
        self.slots = asyncio.Semaphore(max(1, settings.WORKER_CONCURRENCY))
        self.tasks: set[asyncio.Task] = set()
        self._claim_cursor = "0-0"

    async def run_forever(self) -> None:
        self.client.ping()
        ensure_consumer_group(self.client)
        logger.info("Worker %s listening on Redis stream %s", self.consumer, WORKFLOW_STREAM)
        while True:
            if len(self.tasks) >= max(1, settings.WORKER_CONCURRENCY):
                await asyncio.sleep(0.1)
                continue
            await self._reclaim_stalled()
            if len(self.tasks) >= max(1, settings.WORKER_CONCURRENCY):
                await asyncio.sleep(0.1)
                continue
            try:
                batches = self.client.xreadgroup(
                    WORKER_GROUP,
                    self.consumer,
                    {WORKFLOW_STREAM: ">"},
                    count=1,
                    block=1000,
                )
            except Exception:
                logger.exception("Redis stream read failed; retrying shortly")
                await asyncio.sleep(2)
                continue
            for _stream, messages in batches:
                for message_id, fields in messages:
                    task = asyncio.create_task(self._handle_message(message_id, fields))
                    self.tasks.add(task)
                    task.add_done_callback(self.tasks.discard)

    async def _reclaim_stalled(self) -> None:
        """Recover messages left pending by a worker that crashed or was stopped."""
        try:
            result = self.client.xautoclaim(
                WORKFLOW_STREAM,
                WORKER_GROUP,
                self.consumer,
                min_idle_time=60_000,
                start_id=self._claim_cursor,
                count=1,
            )
            self._claim_cursor, messages = result[0], result[1]
            for message_id, fields in messages:
                task = asyncio.create_task(self._handle_message(message_id, fields))
                self.tasks.add(task)
                task.add_done_callback(self.tasks.discard)
        except Exception as exc:
            if "NOGROUP" not in str(exc):
                logger.warning("Could not reclaim pending workflow messages: %s", exc)

    async def _handle_message(self, message_id: str, fields: dict[str, Any]) -> None:
        async with self.slots:
            heartbeat = asyncio.create_task(self._heartbeat(message_id))
            try:
                payload = json.loads(fields["payload"])
                workflow_id = str(payload["workflow_id"])
                action = str(payload.get("action", "run"))
                if action not in {"run", "resume"}:
                    raise ValueError(f"Unsupported workflow action: {action}")
                await getattr(self.runner, action)(workflow_id)

                db = SessionLocal()
                try:
                    workflow = db.query(WorkflowModel).filter(WorkflowModel.id == workflow_id).first()
                    failed = workflow is not None and workflow.status == "failed"
                finally:
                    db.close()

                self.client.xack(WORKFLOW_STREAM, WORKER_GROUP, message_id)
                self.client.hincrby(WORKER_STATS, "failed_total" if failed else "completed_total", 1)
                logger.info("Workflow %s %s (queue message %s)", workflow_id, "failed" if failed else "processed", message_id)
            except Exception:
                # Leave the message pending. It will be reclaimed after the idle timeout.
                logger.exception("Workflow queue message %s failed; leaving it pending for retry", message_id)
            finally:
                heartbeat.cancel()
                try:
                    await heartbeat
                except asyncio.CancelledError:
                    pass

    async def _heartbeat(self, message_id: str) -> None:
        """Keep long-running workflows from being reclaimed while actively executing."""
        while True:
            await asyncio.sleep(15)
            try:
                self.client.xclaim(
                    WORKFLOW_STREAM,
                    WORKER_GROUP,
                    self.consumer,
                    min_idle_time=0,
                    message_ids=[message_id],
                    idle=0,
                    justid=True,
                )
            except Exception:
                logger.warning("Could not refresh workflow queue lease for %s", message_id)


async def main() -> None:
    await WorkflowStreamWorker().run_forever()


if __name__ == "__main__":
    asyncio.run(main())
