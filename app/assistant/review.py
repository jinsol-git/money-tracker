"""미확인 거래의 공유 범위와 분류 후보를 관리한다."""

from __future__ import annotations

import json
import re
from datetime import datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assistant.models import AssistantEntry
from app.assistant.store import add_entry, digest
from app.ledger import labels, reports
from app.ledger.changes import CATEGORY_KIND_OF_NATURE, apply_split_changes
from app.ledger.models import Category, Txn, TxnSplit

NATURES = ("expense", "income", "refund", "internal", "asset_move", "debt_move", "ignored")
UNRESOLVED_CATEGORIES = ("uncategorized_expense", "uncategorized_income")
PAGE_SIZE = 12
REFERENCE = re.compile(r"([1-9][0-9]{0,17}):([0-9a-f]{32})\Z")
SENSITIVE_MARKS = re.compile(r"[\w.+-]+@[\w.-]+\.[\w-]+|\+?\d(?:[\s\-()]*\d){7,}|\*{2,}(?:[\s-]*\d){2,}")


class ReviewInputError(ValueError):
    pass


def _masked_description(description: str) -> str:
    return SENSITIVE_MARKS.sub("[가림]", " ".join(description.split()))[:160]


def _ref(line: reports.LineItem) -> str:
    values = (line.txn_id, line.split_id, line.occurred_at.isoformat(), line.description, line.amount,
              line.nature, line.nature_source, line.category_id, line.channel)
    return f"{line.split_id}:{digest(json.dumps(values))[:32]}"


def current_item(db: Session, reference: str) -> reports.LineItem:
    match = REFERENCE.fullmatch(reference)
    if match is None:
        raise ReviewInputError("거래 참조를 확인해 주세요.")
    rows = reports.assistant_review_items(db, 1, split_id=int(match[1]))
    if not rows or _ref(rows[0]) != reference:
        raise ReviewInputError("거래가 바뀌었거나 이미 확인했습니다. 검토 목록을 다시 불러와 주세요.")
    return rows[0]


def _categories(db: Session) -> list[Category]:
    return list(db.scalars(select(Category).where(Category.parent_id.is_(None), Category.key.not_in(UNRESOLVED_CATEGORIES))
                           .order_by(Category.sort_order, Category.key)))


def queue(db: Session, offset: int) -> dict:
    rows = reports.assistant_review_items(db, PAGE_SIZE + 1, offset)
    notes = {note.dedupe_key: note for note in db.scalars(select(AssistantEntry).where(
        AssistantEntry.dedupe_key.in_([f"{kind}:{_ref(line)}" for line in rows[:PAGE_SIZE] for kind in ("question", "suggestion")])
    ))}
    items = []
    for line in rows[:PAGE_SIZE]:
        ref = _ref(line)
        question = notes.get(f"question:{ref}")
        if f"suggestion:{ref}" in notes or (question and (question.resolved_at or not question.details.get("answer"))):
            continue
        items.append({"reference": ref, "when_kst": line.occurred_at.isoformat(timespec="minutes"),
                      "description": _masked_description(line.description), "amount_krw": line.amount,
                      "channel": line.channel, "current_nature": line.nature,
                      **({"owner_answer": question.details["answer"]} if question else {})})
    return {"items": items, "next_offset": offset + PAGE_SIZE if len(rows) > PAGE_SIZE else None,
            "natures": [{"key": key, "label": labels.NATURE_LABELS[key]} for key in NATURES],
            "categories": [{"key": row.key, "kind": row.kind, "label": _masked_description(row.name)} for row in _categories(db)]}


def _target(db: Session, line: reports.LineItem, nature: str, key: str | None) -> tuple[str, Category | None]:
    if nature not in NATURES or (nature == "expense" and line.amount >= 0) or (nature in {"income", "refund"} and line.amount <= 0):
        raise ReviewInputError("거래 방향에 맞는 분류를 골라 주세요.")
    kind = CATEGORY_KIND_OF_NATURE.get(nature)
    category = db.scalar(select(Category).where(Category.key == key, Category.parent_id.is_(None))) if key else None
    if (kind and (category is None or category.kind != kind or key in UNRESOLVED_CATEGORIES)) or (not kind and key):
        raise ReviewInputError("종류에 맞는 카테고리를 골라 주세요.")
    return nature, category


def save_reviews(db: Session, now: datetime, items: list[dict]) -> list[dict]:
    if len({item["reference"] for item in items}) != len(items):
        raise ReviewInputError("같은 거래를 한 번만 제안해 주세요.")
    prepared = []
    for item in items:
        reference, kind = item["reference"], item["kind"]
        key = f"{kind}:{reference}"
        saved = db.scalar(select(AssistantEntry).where(AssistantEntry.dedupe_key == key))
        if saved:
            prepared.append((item, key, saved, None, None))
            continue
        line = current_item(db, reference)
        target = _target(db, line, item.get("nature") or "", item.get("category_key")) if kind == "suggestion" else None
        prepared.append((item, key, None, line, target))

    receipts = []
    for item, key, saved, line, target in prepared:
        if saved is not None:
            receipts.append({"id": str(saved.id), "created": False})
            continue
        details = {"reference": item["reference"], "when": line.occurred_at.isoformat(timespec="minutes"),
                   "description": _masked_description(line.description), "amount": line.amount}
        if target:
            nature, category = target
            details.update(nature=nature, category_key=category.key if category else None,
                           proposed_label=labels.NATURE_LABELS[nature] + (f" · {category.name}" if category else ""))
        note_id, created = add_entry(db, now, kind=item["kind"], body=item["message"], dedupe_key=key, details=details)
        if target and created:
            question = db.scalar(select(AssistantEntry).where(AssistantEntry.dedupe_key == f"question:{item['reference']}").with_for_update())
            if question and question.resolved_at is None:
                question.resolved_at = now
        receipts.append({"id": str(note_id), "created": created})
    return receipts


def confirm_reviews(db: Session, now: datetime, ids: list[UUID]) -> int:
    distinct = set(ids)
    notes = list(db.scalars(select(AssistantEntry).where(AssistantEntry.id.in_(distinct)).order_by(AssistantEntry.id).with_for_update()))
    if len(notes) != len(distinct) or any(note.kind != "suggestion" or note.resolved_at is not None for note in notes):
        raise ReviewInputError("이미 처리했거나 찾을 수 없는 후보가 있습니다. 목록을 다시 확인해 주세요.")
    split_ids = {int(note.details["reference"].partition(":")[0]) for note in notes}
    if len(split_ids) != len(notes):
        raise ReviewInputError("같은 거래의 후보를 한 번에 하나만 골라 주세요.")
    db.execute(select(TxnSplit.id).join(Txn).where(TxnSplit.id.in_(split_ids)).order_by(TxnSplit.id)
               .with_for_update(of=[TxnSplit, Txn])).all()
    changes = {}
    for note in notes:
        line = current_item(db, note.details["reference"])
        nature, category = _target(db, line, note.details["nature"], note.details["category_key"])
        changes[line.split_id] = (nature, category.id if category else None)
    change = apply_split_changes(db, changes, summary=f"비서 분류 후보 {len(notes)}건 승인")
    for note in notes:
        note.resolved_at = now
        note.details = {**note.details, "change_set": change.id}
    return change.id
