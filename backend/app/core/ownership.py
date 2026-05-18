"""
用户与工作流 thread 的归属关系工具。
"""

from __future__ import annotations

from fastapi import HTTPException, status
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.models import User, WorkflowThread, utcnow


async def create_workflow_thread(
    db: AsyncSession,
    *,
    thread_id: str,
    user_id: int,
) -> WorkflowThread:
    row = WorkflowThread(thread_id=thread_id, user_id=user_id)
    db.add(row)
    await db.commit()
    await db.refresh(row)
    return row


async def ensure_workflow_owner(
    db: AsyncSession,
    *,
    thread_id: str,
    user: User,
) -> WorkflowThread:
    result = await db.execute(
        select(WorkflowThread).where(WorkflowThread.thread_id == thread_id)
    )
    row = result.scalar_one_or_none()
    if row is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"thread_id={thread_id} 不存在或不属于当前用户",
        )
    if row.user_id != user.id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="无权访问该工作流",
        )
    return row


async def touch_workflow_thread(
    db: AsyncSession,
    *,
    thread_id: str,
    user: User,
) -> None:
    row = await ensure_workflow_owner(db, thread_id=thread_id, user=user)
    row.updated_at = utcnow()
    await db.commit()


async def claim_legacy_threads_for_user(db: AsyncSession, *, user_id: int) -> int:
    """
    第一个注册用户接管已有 LangGraph checkpoint 中尚未绑定用户的 thread。
    """
    result = await db.execute(
        text(
            """
            INSERT INTO workflow_threads (thread_id, user_id, created_at, updated_at)
            SELECT DISTINCT c.thread_id, CAST(:user_id AS INTEGER), now(), now()
            FROM checkpoints c
            LEFT JOIN workflow_threads wt ON wt.thread_id = c.thread_id
            WHERE c.checkpoint_ns = ''
              AND wt.thread_id IS NULL
            """
        ),
        {"user_id": user_id},
    )
    return int(result.rowcount or 0)


async def claim_legacy_threads_for_first_user(db: AsyncSession) -> int:
    result = await db.execute(select(User).order_by(User.created_at.asc(), User.id.asc()).limit(1))
    first_user = result.scalar_one_or_none()
    if first_user is None:
        return 0
    return await claim_legacy_threads_for_user(db, user_id=first_user.id)
