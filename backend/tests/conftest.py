"""
Test setup. Needs a Postgres with pgvector; its tables are dropped and recreated.

The environment is overridden BEFORE any app import so the tests can never use
the real database or API keys from backend/.env.
"""
import os

TEST_DATABASE_URL = os.environ.get(
    "TEST_DATABASE_URL",
    "postgresql+asyncpg://orqen:orqen@localhost:5432/orqen_test",
)
if not TEST_DATABASE_URL.split("?")[0].endswith("_test"):
    raise RuntimeError("TEST_DATABASE_URL must name a database ending in '_test'")

os.environ.update(
    DATABASE_URL=TEST_DATABASE_URL,
    REDIS_URL="redis://localhost:6379/0",
    CELERY_BROKER_URL="redis://localhost:6379/0",
    CELERY_RESULT_BACKEND="redis://localhost:6379/1",
    APP_ENV="test",
    APP_SECRET_KEY="test-secret",
    ENCRYPTION_KEY="",
    ANTHROPIC_API_KEY="",
    OPENAI_API_KEY="",
    GOOGLE_API_KEY="",
    GROQ_API_KEY="",
    RESEND_API_KEY="",
)

import httpx
import pytest
from sqlalchemy import text

from api.deps import create_access_token
from database import Base, get_db, worker_session_factory
from engine import executor
from main import app
from models import User, Workflow, WorkflowRun


@pytest.fixture
async def db():
    """A session on a freshly created schema."""
    factory = worker_session_factory()
    async with factory.kw["bind"].begin() as conn:
        await conn.execute(text("CREATE EXTENSION IF NOT EXISTS vector"))
        await conn.run_sync(Base.metadata.drop_all)
        await conn.run_sync(Base.metadata.create_all)
    async with factory() as session:
        yield session


@pytest.fixture
async def client(db):
    async def _get_db():
        async with worker_session_factory()() as session:
            yield session

    app.dependency_overrides[get_db] = _get_db
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
        yield c
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def events(monkeypatch):
    """Capture SSE events instead of publishing them to Redis."""
    captured: list[dict] = []
    monkeypatch.setattr(executor, "_publish", lambda _run_id, event: captured.append(event))
    return captured


@pytest.fixture(autouse=True)
def resumed(monkeypatch):
    """Capture resume tasks instead of queueing them in Celery."""
    calls: list[tuple] = []
    monkeypatch.setattr(executor.resume_workflow_task, "delay", lambda *a: calls.append(a))
    return calls


@pytest.fixture
def make_user(db):
    async def _make(email: str) -> tuple[User, dict[str, str]]:
        user = User(email=email, name=email, hashed_password="")
        db.add(user)
        await db.commit()
        return user, {"Authorization": f"Bearer {create_access_token(str(user.id))}"}

    return _make


@pytest.fixture
def make_run(db):
    async def _make(user: User, nodes: list[dict], edges: list[dict]) -> WorkflowRun:
        workflow = Workflow(
            name="Test",
            user_id=str(user.id),
            definition={"nodes": nodes, "edges": edges},
            trigger_config={"type": "manual"},
        )
        db.add(workflow)
        await db.flush()
        run = WorkflowRun(workflow_id=workflow.id, status="queued")
        db.add(run)
        await db.commit()
        return run

    return _make
