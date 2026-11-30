from datetime import UTC, datetime
from typing import Annotated, Literal
from uuid import UUID, uuid5

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, ConfigDict, StringConstraints
from sqlalchemy import select

from app.dependencies import Database
from app.models.research import Conversation, Evidence, Message, Source
from app.services.auth_service import ActiveSession
from app.services.followup import Candidate, PassageCitation, find_passages
from app.services.research_jobs import get_owned

router = APIRouter(prefix="/research", tags=["conversations"])


class FollowupRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=3, max_length=1000)
    ]
    request_id: UUID


class MessageView(BaseModel):
    id: UUID
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    citations: list[PassageCitation]


class FollowupTurn(BaseModel):
    question: MessageView
    answer: MessageView


def view(row: Message) -> MessageView:
    return MessageView(
        id=row.id,
        role=row.role,
        content=row.content,
        created_at=row.created_at,
        citations=row.details.get("citations", []),
    )


def conversation_for(db: Database, research_id: UUID, owner: UUID) -> Conversation | None:
    return db.scalar(
        select(Conversation).where(
            Conversation.research_id == research_id,
            Conversation.user_id == owner,
        )
    )


@router.get("/{research_id}/conversation")
def conversation_history(
    research_id: UUID, db: Database, session: ActiveSession
) -> list[MessageView]:
    get_owned(db, research_id, session.user_id)
    conversation = conversation_for(db, research_id, session.user_id)
    if conversation is None:
        return []
    rows = db.scalars(
        select(Message)
        .where(Message.conversation_id == conversation.id)
        .order_by(Message.created_at.desc(), Message.role, Message.id.desc())
        .limit(100)
    ).all()
    return [view(row) for row in reversed(rows)]


@router.post("/{research_id}/followup")
def follow_up(
    research_id: UUID,
    payload: FollowupRequest,
    db: Database,
    session: ActiveSession,
) -> FollowupTurn:
    job = get_owned(db, research_id, session.user_id, lock=True)
    if job.status not in {"completed", "needs_human_review"}:
        raise HTTPException(409, "research_report_required")
    conversation = conversation_for(db, job.id, session.user_id)
    if conversation is None:
        conversation = Conversation(research_id=job.id, user_id=session.user_id)
        db.add(conversation)
        db.flush()

    question_id = uuid5(conversation.id, str(payload.request_id))
    answer_id = uuid5(conversation.id, f"answer:{payload.request_id}")
    if existing := db.get(Message, question_id):
        if existing.content != payload.question:
            raise HTTPException(409, "idempotency_key_conflict")
        answer = db.get(Message, answer_id)
        if answer is None:
            raise HTTPException(409, "followup_unavailable")
        return FollowupTurn(question=view(existing), answer=view(answer))

    previous = db.scalar(
        select(Message.content)
        .where(
            Message.conversation_id == conversation.id,
            Message.role == "user",
            Message.details["attempt"].as_integer() == job.attempt,
        )
        .order_by(Message.created_at.desc(), Message.id.desc())
        .limit(1)
    )
    rows = db.execute(
        select(Evidence, Source.title)
        .join(Source, Source.id == Evidence.source_id)
        .where(
            Evidence.research_id == job.id,
            Evidence.attempt == job.attempt,
            Source.research_id == job.id,
            Source.attempt == job.attempt,
            Source.retrieval_status == "retrieved",
        )
        .order_by(Evidence.evidence_key, Evidence.id)
        .limit(2000)
    )
    passages = find_passages(
        payload.question,
        [
            Candidate(
                PassageCitation(
                    source_id=row.source_id,
                    evidence_id=row.id,
                    source_title=title,
                    passage=row.supporting_passage,
                ),
                row.claim_text,
            )
            for row, title in rows
        ],
        previous or "",
    )
    timestamp = datetime.now(UTC)
    question = Message(
        id=question_id,
        conversation_id=conversation.id,
        role="user",
        content=payload.question,
        created_at=timestamp,
        details={"attempt": job.attempt},
    )
    answer = Message(
        id=answer_id,
        conversation_id=conversation.id,
        role="assistant",
        content="Relevant passages from this research:"
        if passages
        else "I couldn't find saved evidence that answers this question.",
        created_at=timestamp,
        details={
            "attempt": job.attempt,
            "citations": [item.model_dump(mode="json") for item in passages],
        },
    )
    db.add_all([question, answer])
    db.commit()
    return FollowupTurn(question=view(question), answer=view(answer))
