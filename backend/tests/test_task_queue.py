import pytest

from app.orchestration import task_queue
from app.orchestration.task_queue import QueueUnavailableError, TaskQueueBroker


def test_memory_queue_tracks_and_removes_local_work(monkeypatch):
    monkeypatch.setattr(task_queue.settings, "BROKER_BACKEND", "memory")
    broker = TaskQueueBroker()

    payload = broker.enqueue_workflow("workflow-1", "workspace-1", action="resume")
    assert payload["action"] == "resume"
    assert broker.get_stats()["queue_depth"] == 1

    broker.mark_worker_finished("workflow-1")
    assert broker.get_stats()["queue_depth"] == 0


def test_redis_queue_publishes_stream_message(monkeypatch):
    monkeypatch.setattr(task_queue.settings, "BROKER_BACKEND", "redis")

    class FakeRedis:
        def __init__(self):
            self.messages = []
            self.dispatched = 0

        def ping(self):
            return True

        def xadd(self, stream, fields):
            self.messages.append((stream, fields))
            return "1-0"

        def hincrby(self, _key, _field, amount):
            self.dispatched += amount
            return self.dispatched

    client = FakeRedis()
    monkeypatch.setattr(task_queue, "redis_client", lambda: client)
    broker = TaskQueueBroker()

    broker.enqueue_workflow("workflow-2", "workspace-2", action="run")
    assert client.messages[0][0] == task_queue.WORKFLOW_STREAM
    assert '"workflow_id": "workflow-2"' in client.messages[0][1]["payload"]
    assert client.dispatched == 1


def test_redis_unavailable_fails_instead_of_silently_falling_back(monkeypatch):
    monkeypatch.setattr(task_queue.settings, "BROKER_BACKEND", "redis")

    class OfflineRedis:
        def ping(self):
            raise ConnectionError("offline")

    broker = TaskQueueBroker()
    monkeypatch.setattr(task_queue, "redis_client", lambda: OfflineRedis())

    with pytest.raises(QueueUnavailableError):
        broker.enqueue_workflow("workflow-3")
    assert broker.get_stats()["queue_depth"] == 0
