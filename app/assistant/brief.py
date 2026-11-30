"""장부 집계로 확인할 근거를 만들고, 선택한 묶음만 커넥터에 공개한다."""

from __future__ import annotations

import json
from calendar import monthrange
from datetime import date, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.assistant.models import AssistantEntry
from app.assistant.store import digest, latest_report
from app.format import kst_today, month_end
from app.ledger import reports
from app.ledger.models import ImportBatch

BRIEF_SCOPES = frozenset({"flow", "recurring", "assets", "checks"})
SOURCE_LINKS = {
    "flow": ("수입·지출", "/chart?tab=flow"), "recurring": ("반복 거래", "/recurring"),
    "assets": ("자산", "/chart?tab=assets"), "checks": ("검토", "/review"),
}


def _covered(db: Session, start: date, end: date) -> bool:
    spans = db.execute(select(ImportBatch.period_start, ImportBatch.period_end).where(
        ImportBatch.status == "applied", ImportBatch.period_start <= end, ImportBatch.period_end >= start,
    ).order_by(ImportBatch.period_start, ImportBatch.period_end)).all()
    covered = start
    for first, last in spans:
        if first > covered:
            return False
        covered = max(covered, last + timedelta(days=1))
        if covered > end:
            return True
    return False


def _flows(db: Session, start: date, end: date, daily: dict[date, reports.DayFlow]) -> dict:
    sums = None
    if _covered(db, start, end):
        days = [row for day, row in daily.items() if start <= day <= end]
        sums = {"income": sum(row.income for row in days), "spend": sum(row.spend for row in days)}
    return {"from": start.isoformat(), "through": end.isoformat(), "totals": sums}


def _flow_brief(db: Session, today: date, as_of: date | None) -> dict:
    if as_of is None:
        return {"current": None, "previous": None}
    end = min(as_of, today - timedelta(days=1))
    start = end - timedelta(days=6)
    previous_start = start - timedelta(days=7)
    months = {(previous_start + timedelta(days=offset)).strftime("%Y-%m") for offset in range(14)}
    daily = {day: row for month in sorted(months) for day, row in reports.daily_flow(db, month).items()}
    return {"current": _flows(db, start, end, daily), "previous": _flows(db, previous_start, start - timedelta(days=1), daily)}


def _next_monthly(last: date, wanted_day: int | None) -> date:
    month, year = (1, last.year + 1) if last.month == 12 else (last.month + 1, last.year)
    return date(year, month, min(wanted_day or last.day, monthrange(year, month)[1]))


def _recurring(db: Session, today: date, as_of: date | None) -> dict:
    end = today + timedelta(days=6)
    if as_of is None or as_of < today - timedelta(days=8):
        return {"from": today.isoformat(), "through": end.isoformat(), "estimate": None}
    matches = [group for group in reports.recurring_groups(db, today)
               if group.kind == "regular" and not group.tentative and group.nature == "expense"
               and group.direction == "out" and group.period == "매달" and today <= _next_monthly(group.last, group.typical_day) <= end]
    return {"from": today.isoformat(), "through": end.isoformat(),
            "estimate": {"count": len(matches), "total": sum(abs(group.typical_amount) for group in matches)}}


def _assets(db: Session, today: date) -> dict | None:
    point = reports.net_worth_on(db, today)
    if point is None:
        return None
    snapshot = reports.snapshot_on(db, today)
    return {"as_of": point.as_of.isoformat(), "import_snapshot": snapshot.as_of.isoformat() if snapshot else None,
            "assets": point.total_assets, "liabilities": point.total_liabilities, "net_worth": point.net_worth}


def page_context(db: Session, now: datetime, scopes: list[str], source: dict) -> dict:
    today = kst_today(now)
    view = source["key"].partition(":")[0]
    facts = {}
    month = source.get("month")
    period = month or today.strftime("%Y-%m")
    if view in {"home", "category", "flow", "transactions", "finance"} and "flow" in scopes:
        months = reports.monthly_summary(db, month, month)
        if months:
            row = months[-1]
            period = row.month
            facts["monthly_flow"] = {"income": row.income, "spend": row.spend_total}
            as_of = reports.data_status(db).data_as_of
            facts["transactions_as_of"] = as_of.isoformat() if as_of else None
            if view == "category":
                facts["top_expense_categories"] = [{"category": item.category_key, "spend": item.amount}
                                                    for item in reports.category_breakdown(db, period, period)[:8]]
    if view in {"home", "assets", "finance"} and "assets" in scopes:
        facts["assets"] = _assets(db, min(today, month_end(period)))
    if view in {"home", "review", "transactions"} and "checks" in scopes:
        counts = reports.review_counts(db)
        facts["review"] = {"undetermined": counts.undetermined, "uncategorized": counts.uncategorized}
    if view == "recurring" and "recurring" in scopes:
        facts["recurring"] = _recurring(db, today, reports.data_status(db).data_as_of)
    context = {"page": source["page"], **({"month": period} if month or "monthly_flow" in facts else {}), "facts": facts}
    return {**context, "key": digest(json.dumps(context, sort_keys=True))[:32]}


def build_brief(db: Session, now: datetime, scopes: list[str]) -> dict:
    allowed = set(scopes) & BRIEF_SCOPES
    if not allowed:
        return {"enabled": False}
    today = kst_today(now)
    status = reports.data_status(db) if allowed & {"flow", "recurring", "checks"} else None
    as_of = status.data_as_of if status else None
    facts: dict = {}
    attention: dict = {}
    if "flow" in allowed:
        flow = facts["flow"] = _flow_brief(db, today, as_of)
        recent = (flow["current"] or {}).get("totals")
        previous = (flow["previous"] or {}).get("totals")
        if recent and previous and as_of and as_of >= today - timedelta(days=8):
            delta = recent["spend"] - previous["spend"]
            if delta >= 50_000 and delta * 5 >= max(0, previous["spend"]):
                attention["spend_increase"] = {"increase": delta, "through": flow["current"]["through"]}
    if "recurring" in allowed:
        recurring = facts["recurring"] = _recurring(db, today, as_of)
        if recurring["estimate"] and recurring["estimate"]["count"]:
            attention["recurring_due"] = recurring["estimate"]
    if "assets" in allowed:
        assets = facts["assets"] = _assets(db, today)
        snapshot = assets["import_snapshot"] if assets else None
        if snapshot and date.fromisoformat(snapshot) < today - timedelta(days=31):
            attention["asset_snapshot_stale"] = {"import_snapshot": snapshot}
    if "checks" in allowed and status is not None:
        counts = reports.review_counts(db)
        facts["checks"] = {"undetermined": counts.undetermined, "uncategorized": counts.uncategorized,
                           "quarantined": status.quarantined}
        if counts.undetermined or counts.uncategorized or status.quarantined:
            attention["review_queue"] = facts["checks"]
    if allowed & {"flow", "recurring", "checks"} and (as_of is None or as_of < today - timedelta(days=8)):
        attention["import_missing_or_stale"] = {"data_as_of": as_of.isoformat() if as_of else None}
    period = today.isoformat()
    base = {"date_kst": period, "currency": "KRW", "facts": facts, "attention": attention}
    if status is not None:
        base["data_as_of"] = as_of.isoformat() if as_of else None
    attention_key = digest(json.dumps(attention, sort_keys=True))
    report_key = f"brief:{period}:{digest(json.dumps(base, sort_keys=True))[:32]}"
    latest = latest_report(db)
    saved = db.scalar(select(AssistantEntry.id).where(AssistantEntry.dedupe_key == report_key)) is not None
    has_data = bool(as_of or facts.get("assets") or attention)
    return {"enabled": True, **base, "report_key": report_key, "already_saved": saved,
            "new_attention": bool(attention) and (latest is None or latest.details.get("attention_key") != attention_key),
            "weekly_summary_due": has_data and (latest is None or now - latest.created_at >= timedelta(days=7)),
            "attention_key": attention_key}
