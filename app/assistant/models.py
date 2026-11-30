"""비서 기록과 연결 권한. 장부 데이터와 별도 테이블에 보관한다."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import BigInteger, Boolean, CheckConstraint, DateTime, ForeignKey, Index, Integer, Text, Uuid, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.ledger.models import Base


class AssistantConnection(Base):
    __tablename__ = "assistant_connection"
    __table_args__ = (CheckConstraint("id = 1", name="ck_assistant_connection_single"),)

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=False)
    token_hash: Mapped[str | None] = mapped_column(Text)
    owner_sub: Mapped[str | None] = mapped_column(Text)
    scopes: Mapped[list[str]] = mapped_column(JSONB, server_default=text("'[]'::jsonb"))
    share_page: Mapped[bool] = mapped_column(Boolean, server_default=text("false"))
    connected_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))


class AssistantThread(Base):
    __tablename__ = "assistant_thread"

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True)
    title: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=text("now()"))


class AssistantEntry(Base):
    __tablename__ = "assistant_entry"
    __table_args__ = (
        CheckConstraint("kind IN ('report','owner_note','reply','question','suggestion')", name="ck_assistant_entry_kind"),
        CheckConstraint("char_length(body) BETWEEN 1 AND 3000", name="ck_assistant_entry_body"),
        Index("ix_assistant_entry_thread_created", "thread_id", "created_at", "id"),
        Index("ix_assistant_entry_kind_created", "kind", "created_at"),
    )

    id: Mapped[UUID] = mapped_column(Uuid, primary_key=True)
    thread_id: Mapped[int] = mapped_column(ForeignKey("assistant_thread.id", ondelete="CASCADE"))
    kind: Mapped[str] = mapped_column(Text)
    title: Mapped[str | None] = mapped_column(Text)
    body: Mapped[str] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True))
    dedupe_key: Mapped[str | None] = mapped_column(Text, unique=True)
    details: Mapped[dict[str, Any]] = mapped_column(JSONB, server_default=text("'{}'::jsonb"))
    shared_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
