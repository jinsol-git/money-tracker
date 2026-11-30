from __future__ import annotations

import hashlib
from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session

from app.assistant.models import AssistantConnection, AssistantEntry
from app.format import valid_month

DEFAULT_THREAD = 1
SCOPES = {
    "flow": ("수입·지출 집계", "기간별 수입·지출과 자료 기준일, 카테고리 화면의 주요 지출 비목"),
    "recurring": ("정기 지출 예상", "다음 7일 반복 지출 예상 건수와 합계"),
    "assets": ("자산 집계", "자산·부채 합계와 평가 기준일"),
    "checks": ("검토와 수신 상태", "미확정·미분류·수신 확인 건수"),
    "labels": ("미확인 거래 분류", "검토 대상의 일시·금액·결제 설명과 내가 남긴 답변"),
}
VIEWS = {
    "home": "홈", "category": "카테고리", "flow": "수입·지출", "assets": "자산",
    "finance": "금융", "transactions": "기록", "review": "검토", "assistant": "비서 기록",
    "recurring": "반복 거래", "settings": "설정",
}
PENDING_REVIEW = AssistantEntry.kind.in_(("suggestion", "question")) & AssistantEntry.resolved_at.is_(None)


def digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def connection(db: Session, *, lock: bool = False) -> AssistantConnection:
    if lock:
        return db.scalars(select(AssistantConnection).where(AssistantConnection.id == 1).with_for_update()).one()
    return db.get_one(AssistantConnection, 1)


def source_context(view: str, month: str) -> dict[str, str]:
    if view not in VIEWS:
        return {}
    period = valid_month(month) if view in {"home", "category", "flow", "assets", "finance", "transactions"} else None
    if period and period.startswith("0000-"):
        period = None
    values = {"key": f"{view}:{period}" if period else view, "page": VIEWS[view]}
    return {**values, "month": period} if period else values


def latest_report(db: Session) -> AssistantEntry | None:
    return db.scalar(select(AssistantEntry).where(AssistantEntry.kind == "report")
                     .order_by(AssistantEntry.created_at.desc(), AssistantEntry.id.desc()).limit(1))


def latest_dashboard_note(db: Session) -> AssistantEntry | None:
    return db.scalar(select(AssistantEntry).where(AssistantEntry.thread_id == DEFAULT_THREAD,
                                                  AssistantEntry.kind.in_(("report", "reply")),
                                                  AssistantEntry.details["reply_to"].astext.is_(None))
                     .order_by(AssistantEntry.created_at.desc(), AssistantEntry.id.desc()).limit(1))


def pending_review_count(db: Session) -> int:
    return db.scalar(select(func.count()).select_from(AssistantEntry).where(PENDING_REVIEW)) or 0


def add_entry(db: Session, now: datetime, *, kind: str, body: str, title: str | None = None,
              thread_id: int = DEFAULT_THREAD, dedupe_key: str | None = None, details: dict | None = None) -> tuple[UUID, bool]:
    note_id = uuid4()
    stmt = insert(AssistantEntry).values(id=note_id, thread_id=thread_id, kind=kind, title=title,
                                        body=body, created_at=now, dedupe_key=dedupe_key, details=details or {})
    saved = db.scalar(stmt.on_conflict_do_nothing(index_elements=[AssistantEntry.dedupe_key]).returning(AssistantEntry.id))
    if saved is not None:
        return saved, True
    return db.scalars(select(AssistantEntry.id).where(AssistantEntry.dedupe_key == dedupe_key)).one(), False
