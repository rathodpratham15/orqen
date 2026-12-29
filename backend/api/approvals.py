"""
Approval endpoints — human-in-the-loop pause/resume.

Flow:
  1. ApprovalNode fires → run pauses → ApprovalRequest row created
  2. GET /api/approvals/pending  → user sees pending approvals
  3. POST /api/approvals/:id/resolve  → user approves or rejects
  4. On approve → resume_workflow_task.delay(run_id, approval_node_id)
  5. On reject  → run marked failed with rejection reason
"""
import uuid
from datetime import datetime, timezone

from fastapi import APIRouter, HTTPException
from sqlalchemy import select

from api.deps import CurrentUser, DBDep
from models import ApprovalRequest, User, Workflow, WorkflowRun
from schemas import ApprovalRequestResponse, ResolveApprovalRequest
from engine.executor import resume_workflow_task
from services.queue import QUEUE_UNAVAILABLE, enqueue

router = APIRouter()


def _owned_approvals(user: User):
    """Select approvals belonging to workflows owned by `user`."""
    return (
        select(ApprovalRequest)
        .join(WorkflowRun, ApprovalRequest.run_id == WorkflowRun.id)
        .join(Workflow, WorkflowRun.workflow_id == Workflow.id)
        .where(Workflow.user_id == str(user.id))
    )


async def _get_owned_approval(approval_id: uuid.UUID, user: User, db: DBDep) -> ApprovalRequest:
    """Fetch an approval, or 404 if it doesn't exist or belongs to someone else."""
    result = await db.execute(
        _owned_approvals(user).where(ApprovalRequest.id == approval_id)
    )
    approval = result.scalar_one_or_none()
    if not approval:
        raise HTTPException(status_code=404, detail="Approval request not found")
    return approval


@router.get("/pending", response_model=list[ApprovalRequestResponse])
async def list_pending_approvals(current_user: CurrentUser, db: DBDep):
    """Return all pending approval requests for the current user."""
    result = await db.execute(
        _owned_approvals(current_user)
        .where(ApprovalRequest.status == "pending")
        .order_by(ApprovalRequest.created_at.desc())
    )
    return result.scalars().all()


@router.get("/{approval_id}", response_model=ApprovalRequestResponse)
async def get_approval(approval_id: uuid.UUID, current_user: CurrentUser, db: DBDep):
    return await _get_owned_approval(approval_id, current_user, db)


@router.post("/{approval_id}/resolve", response_model=ApprovalRequestResponse)
async def resolve_approval(
    approval_id: uuid.UUID,
    body: ResolveApprovalRequest,
    current_user: CurrentUser,
    db: DBDep,
):
    """
    Approve or reject a paused workflow run.

    - approved → resume_workflow_task.delay(run_id, node_id)
    - rejected → mark run as failed with rejection reason
    """
    approval = await _get_owned_approval(approval_id, current_user, db)
    if approval.status != "pending":
        raise HTTPException(
            status_code=400,
            detail=f"Approval already resolved with status: {approval.status!r}"
        )

    # Check expiry
    if approval.expires_at and datetime.now(timezone.utc) > approval.expires_at:
        approval.status = "expired"
        await db.commit()
        raise HTTPException(status_code=400, detail="Approval request has expired")

    # Update approval record
    approval.status      = body.decision
    approval.resolved_at = datetime.now(timezone.utc)
    approval.resolved_by = str(current_user.id)
    if body.comment:
        approval.context = {**approval.context, "comment": body.comment}

    run = await db.get(WorkflowRun, approval.run_id)
    if not run:
        await db.commit()
        raise HTTPException(status_code=404, detail="Workflow run not found")

    if body.decision == "approved":
        run.status = "queued"
        await db.commit()
        # Re-enqueue from the node after the approval
        if not await enqueue(resume_workflow_task, str(run.id), approval.node_id):
            # Put everything back so the user can approve again later
            approval.status      = "pending"
            approval.resolved_at = None
            approval.resolved_by = None
            run.status           = "paused"
            await db.commit()
            raise HTTPException(status_code=503, detail=QUEUE_UNAVAILABLE)
    else:
        # Rejected — fail the run
        run.status       = "failed"
        run.error        = f"Rejected by {current_user.email}: {body.comment or 'No reason given'}"
        run.finished_at  = datetime.now(timezone.utc)
        await db.commit()

    return approval
