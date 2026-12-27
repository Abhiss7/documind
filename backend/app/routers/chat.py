import json
import logging
from collections.abc import Iterator

from fastapi import APIRouter, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.config import get_settings
from app.db import SessionLocal, get_db
from app.models import Conversation, Message, User
from app.schemas import AskRequest, ConversationCreate, ConversationOut, MessageOut
from app.security import get_current_user
from app.services import rag
from app.services.llm import ChatTurn, get_llm
from app.services.retrieval import hybrid_search

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/conversations", tags=["chat"])


def _owned_conversation(db: Session, user: User, conversation_id: int) -> Conversation:
    conv = db.get(Conversation, conversation_id)
    if conv is None or conv.owner_id != user.id:
        raise HTTPException(status.HTTP_404_NOT_FOUND, "Conversation not found")
    return conv


def _sse(event: str, data) -> str:
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


@router.post("", response_model=ConversationOut, status_code=status.HTTP_201_CREATED)
def create_conversation(
    body: ConversationCreate,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> Conversation:
    conv = Conversation(owner_id=user.id, title=body.title or "New chat")
    db.add(conv)
    db.commit()
    return conv


@router.get("", response_model=list[ConversationOut])
def list_conversations(
    db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Conversation]:
    return list(
        db.scalars(
            select(Conversation)
            .where(Conversation.owner_id == user.id)
            .order_by(Conversation.id.desc())
        )
    )


@router.get("/{conversation_id}/messages", response_model=list[MessageOut])
def list_messages(
    conversation_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> list[Message]:
    return _owned_conversation(db, user, conversation_id).messages


@router.delete("/{conversation_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_conversation(
    conversation_id: int, db: Session = Depends(get_db), user: User = Depends(get_current_user)
) -> None:
    db.delete(_owned_conversation(db, user, conversation_id))
    db.commit()


@router.post("/{conversation_id}/messages")
def ask(
    conversation_id: int,
    body: AskRequest,
    db: Session = Depends(get_db),
    user: User = Depends(get_current_user),
) -> StreamingResponse:
    """Answer a question with retrieval-augmented generation, streamed as Server-Sent Events.

    Events: `sources` (citations), `token` (answer text), `done` (saved message id), `error`.
    """
    conv = _owned_conversation(db, user, conversation_id)
    llm = get_llm()
    history = [ChatTurn(m.role, m.content) for m in conv.messages]

    # 1. Turn follow-ups like "what about the second one?" into a standalone query
    search_query = body.content
    if history:
        try:
            search_query = (
                llm.complete(rag.REWRITE_SYSTEM_PROMPT, rag.rewrite_turns(history, body.content))
                or body.content
            )
        except Exception:
            log.warning("Query rewrite failed; using the original question", exc_info=True)

    # 2. Hybrid retrieval scoped to this user's documents
    chunks = hybrid_search(
        db, user.id, search_query, get_settings().retrieval_top_k, body.document_ids
    )
    citations = rag.citations_for(chunks)
    system_prompt = rag.answer_system_prompt(chunks)
    turns = history[-rag.HISTORY_TURNS :] + [ChatTurn("user", body.content)]

    if not history and conv.title == "New chat":
        conv.title = body.content[:60]
    db.add(Message(conversation_id=conv.id, role="user", content=body.content))
    db.commit()

    def event_stream() -> Iterator[str]:
        yield _sse("sources", citations)
        parts: list[str] = []
        try:
            for token in llm.stream(system_prompt, turns):
                parts.append(token)
                yield _sse("token", token)
        except Exception:
            log.exception("Generation failed")
            yield _sse("error", "The model failed to generate an answer. Please try again.")

        answer = "".join(parts).strip()
        if not answer:
            return
        # The request-scoped session may already be closed while streaming
        with SessionLocal() as session:
            msg = Message(
                conversation_id=conversation_id,
                role="assistant",
                content=answer,
                citations=citations,
            )
            session.add(msg)
            session.commit()
            yield _sse("done", {"message_id": msg.id})

    return StreamingResponse(
        event_stream(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )
