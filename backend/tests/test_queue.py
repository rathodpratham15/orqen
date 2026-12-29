"""What users see when a run is triggered, with the queue up and down."""
import pytest
from kombu.exceptions import OperationalError
from sqlalchemy import select

from engine import executor
from models import ApprovalRequest, WorkflowRun

NODES = [{"id": "gate", "type": "approval", "config": {"message": "OK?"}}]


@pytest.fixture
def queue_down(monkeypatch):
    def _fail(*_args):
        raise OperationalError("cannot connect")

    monkeypatch.setattr(executor.execute_workflow_task, "delay", _fail)
    monkeypatch.setattr(executor.resume_workflow_task, "delay", _fail)


async def _latest_run(db, seeded) -> WorkflowRun:
    return (await db.execute(
        select(WorkflowRun).where(WorkflowRun.id != seeded.id)
    )).scalar_one()


async def test_trigger_queues_the_run(client, make_user, make_run, monkeypatch):
    calls = []
    monkeypatch.setattr(executor.execute_workflow_task, "delay", lambda *a: calls.append(a))
    user, headers = await make_user("a@example.com")
    seeded = await make_run(user, NODES, [])

    resp = await client.post(f"/api/runs/{seeded.workflow_id}/run", json={}, headers=headers)

    assert resp.status_code == 202
    assert resp.json()["status"] == "queued"
    assert calls == [(resp.json()["id"],)]


async def test_trigger_fails_clearly_when_queue_is_down(client, db, make_user, make_run, queue_down):
    user, headers = await make_user("a@example.com")
    seeded = await make_run(user, NODES, [])

    resp = await client.post(f"/api/runs/{seeded.workflow_id}/run", json={}, headers=headers)

    assert resp.status_code == 503
    assert "queue is unavailable" in resp.json()["detail"]
    run = await _latest_run(db, seeded)
    assert run.status == "failed"
    assert run.finished_at is not None


async def test_webhook_fails_clearly_when_queue_is_down(client, db, make_user, make_run, queue_down):
    from models import Workflow

    user, _ = await make_user("a@example.com")
    seeded = await make_run(user, NODES, [])
    workflow = await db.get(Workflow, seeded.workflow_id)
    workflow.trigger_config = {"type": "webhook"}
    await db.commit()

    resp = await client.post(f"/api/webhooks/{workflow.id}", json={})

    assert resp.status_code == 503
    assert (await _latest_run(db, seeded)).status == "failed"


async def test_approval_can_be_retried_when_queue_is_down(client, db, make_user, make_run, queue_down):
    user, headers = await make_user("a@example.com")
    run = await make_run(user, NODES, [])
    await executor._execute_run(str(run.id), resume_from=None)
    approval = (await db.execute(select(ApprovalRequest))).scalar_one()

    resp = await client.post(
        f"/api/approvals/{approval.id}/resolve", json={"decision": "approved"}, headers=headers
    )

    assert resp.status_code == 503
    await db.refresh(approval)
    await db.refresh(run)
    assert (approval.status, approval.resolved_by, run.status) == ("pending", None, "paused")
