"""Hand workflow tasks to Celery, reporting a clear error if the queue is down."""
from __future__ import annotations

import logging

from celery import Task
from fastapi.concurrency import run_in_threadpool

logger = logging.getLogger(__name__)

QUEUE_UNAVAILABLE = "The job queue is unavailable, so the run could not start. Please try again later."


async def enqueue(task: Task, *args: str) -> bool:
    """
    Queue `task`. Returns False if the broker can't be reached.

    Publishing is a blocking network call, so it runs in a thread to keep the
    event loop free.
    """
    try:
        await run_in_threadpool(task.delay, *args)
        return True
    except Exception:
        logger.exception("Could not enqueue %s", task.name)
        return False
