from fastapi import APIRouter, Depends, HTTPException
from typing import Optional
from sqlalchemy import select
from datetime import datetime, timezone
import uuid

from ..database import get_db
from ..auth import get_auth
from ..models import ChatMessage

router = APIRouter(prefix="/api/v1/chat", tags=["chat"])


@router.post("/pr", response_model=dict)
async def chat_about_pr(
    request: dict,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Send a chat message about a PR/MR and get an AI response."""
    from ..ai_review import generate_ai_review, get_claude_client_safe

    pr_id = request.get("pr_id")
    repo_id = request.get("repo_id")
    message = request.get("message")

    if not all([pr_id, repo_id, message]):
        raise HTTPException(status_code=400, detail="Missing: pr_id, repo_id, message")

    # Store user message
    user_msg = ChatMessage(
        message_id=f"msg-{uuid.uuid4()}",
        pr_id=pr_id,
        repo_id=repo_id,
        role="user",
        content=message,
    )
    db.add(user_msg)
    await db.commit()

    # Get chat history for context
    history = (
        await db.execute(
            select(ChatMessage)
            .filter(ChatMessage.pr_id == pr_id, ChatMessage.repo_id == repo_id)
            .order_by(ChatMessage.created_at.asc())
        )
    ).scalars().all()

    # Build context from chat history
    context = "\n".join([f"{h.role}: {h.content}" for h in history[-10:]])

    # Generate AI response using Claude
    client = get_claude_client_safe()
    if client is None:
        ai_response = "AI chat not configured - CLAUDE_API_KEY not set."
    else:
        try:
            ai_response = await client.generate_chat_response(
                message=message,
                pr_id=pr_id,
                repo_id=repo_id,
                context=context,
            )
        except Exception as e:
            ai_response = f"Error generating response: {str(e)}"

    # Store AI response
    ai_msg = ChatMessage(
        message_id=f"msg-{uuid.uuid4()}",
        pr_id=pr_id,
        repo_id=repo_id,
        role="assistant",
        content=ai_response,
    )
    db.add(ai_msg)
    await db.commit()

    return {
        "user_message": user_msg.content,
        "ai_response": ai_response,
        "pr_id": pr_id,
        "repo_id": repo_id,
    }


@router.get("/pr/{pr_id}/history", response_model=list)
async def get_chat_history(
    pr_id: str,
    repo_id: Optional[str] = None,
    db = Depends(get_db),
    auth = Depends(get_auth),
):
    """Get chat history for a PR/MR."""
    query = select(ChatMessage).filter(ChatMessage.pr_id == pr_id)
    if repo_id:
        query = query.filter(ChatMessage.repo_id == repo_id)
    messages = (await db.execute(query.order_by(ChatMessage.created_at.asc()))).scalars().all()
    return [
        {
            "message_id": m.message_id,
            "pr_id": m.pr_id,
            "repo_id": m.repo_id,
            "role": m.role,
            "content": m.content,
            "created_at": m.created_at.isoformat() if m.created_at else None,
        }
        for m in messages
    ]
