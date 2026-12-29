"""Runs through the real executor and database."""
import pytest
from sqlalchemy import select

from engine.executor import _execute_run
from models import NodeExecution


def _code(node_id: str, code: str) -> dict:
    return {"id": node_id, "type": "code", "config": {"code": code}}


async def _executed(db, run) -> list[str]:
    result = await db.execute(
        select(NodeExecution.node_id)
        .where(NodeExecution.run_id == run.id)
        .order_by(NodeExecution.started_at)
    )
    return list(result.scalars().all())


@pytest.mark.parametrize("value, expected", [("yes", "on_true"), ("no", "on_false")])
async def test_condition_runs_only_the_matching_branch(db, make_user, make_run, value, expected):
    user, _ = await make_user("a@example.com")
    run = await make_run(
        user,
        nodes=[
            _code("start", f"result = {value!r}"),
            {"id": "check", "type": "condition",
             "config": {"left": "{{ start.result }}", "operator": "==", "right": "yes"}},
            _code("on_true", "result = 1"),
            _code("on_false", "result = 1"),
        ],
        edges=[
            {"source": "start", "target": "check"},
            {"source": "check", "target": "on_true", "condition": "true"},
            {"source": "check", "target": "on_false", "condition": "false"},
        ],
    )

    await _execute_run(str(run.id), resume_from=None)

    await db.refresh(run)
    assert run.status == "success"
    assert await _executed(db, run) == ["start", "check", expected]
