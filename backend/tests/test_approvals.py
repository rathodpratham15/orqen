import pytest

from engine.executor import _execute_run
from models import ApprovalRequest, NodeExecution
from sqlalchemy import select


@pytest.fixture
async def paused(db, make_user, make_run):
    """A run owned by `owner`, paused by the real executor at an approval node."""
    owner, headers = await make_user("owner@example.com")
    run = await make_run(
        owner,
        nodes=[
            {"id": "gate", "type": "approval", "config": {"message": "OK?"}},
            {"id": "after", "type": "code", "config": {"code": "result = 'done'"}},
        ],
        edges=[{"source": "gate", "target": "after"}],
    )
    await _execute_run(str(run.id), resume_from=None)
    await db.refresh(run)
    assert run.status == "paused"
    approval = (await db.execute(select(ApprovalRequest))).scalar_one()
    return run, approval, headers


async def test_login_is_required(client, paused):
    _, approval, _ = paused
    url = f"/api/approvals/{approval.id}"
    assert (await client.get("/api/approvals/pending")).status_code == 401
    assert (await client.get(url)).status_code == 401
    resp = await client.post(f"{url}/resolve", json={"decision": "approved"})
    assert resp.status_code == 401


async def test_other_users_cannot_see_or_resolve(client, db, paused, make_user, resumed):
    _, approval, _ = paused
    _, other = await make_user("other@example.com")
    url = f"/api/approvals/{approval.id}"

    assert (await client.get("/api/approvals/pending", headers=other)).json() == []
    assert (await client.get(url, headers=other)).status_code == 404
    for decision in ("approved", "rejected"):
        resp = await client.post(f"{url}/resolve", json={"decision": decision}, headers=other)
        assert resp.status_code == 404

    await db.refresh(approval)
    assert approval.status == "pending"
    assert resumed == []


async def test_owner_approves_and_run_finishes(client, db, paused, resumed):
    run, approval, headers = paused
    pending = (await client.get("/api/approvals/pending", headers=headers)).json()
    assert [a["id"] for a in pending] == [str(approval.id)]

    resp = await client.post(
        f"/api/approvals/{approval.id}/resolve", json={"decision": "approved"}, headers=headers
    )
    assert resp.status_code == 200
    assert resumed == [(str(run.id), "gate")]

    await _execute_run(*resumed[0])
    await db.refresh(run)
    assert run.status == "success"
    after = (await db.execute(
        select(NodeExecution).where(NodeExecution.node_id == "after")
    )).scalar_one()
    assert after.output["result"] == "done"


async def test_owner_rejects_and_run_fails(client, db, paused, resumed):
    run, approval, headers = paused
    resp = await client.post(
        f"/api/approvals/{approval.id}/resolve",
        json={"decision": "rejected", "comment": "not yet"},
        headers=headers,
    )
    assert resp.status_code == 200
    await db.refresh(run)
    assert run.status == "failed"
    assert run.error == "Rejected by owner@example.com: not yet"
    assert resumed == []
