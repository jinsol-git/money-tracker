"""Grok Bot의 쓰기 범위를 비서 기록으로 제한하는 Streamable HTTP 도구."""

from __future__ import annotations

import hmac
import json
import re
from datetime import datetime
from typing import Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError
from sqlalchemy import select
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool

from app.assistant import brief, review, store
from app.assistant.models import AssistantConnection, AssistantEntry
from app.deps import get_db, now_of
from app.ops_models import Owner

MCP_PATH = "/api/assistant/mcp"
MAX_BODY_BYTES = 32_000
VERSIONS = ("2026-07-28", "2025-11-25", "2025-06-18", "2025-03-26")
SERVER = {"name": "money-tracker-assistant", "version": "1.0.0"}
CAPABILITIES = {"tools": {}}
router = APIRouter()


def authenticate(request: Request, db: Session) -> None:
    if request.headers.get("origin") is not None:
        raise HTTPException(403)
    match = re.fullmatch(r"Bearer ([a-f0-9]{64})", request.headers.get("authorization", ""), flags=re.IGNORECASE)
    if not match:
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
    connection = db.scalar(select(AssistantConnection).join(Owner, Owner.google_sub == AssistantConnection.owner_sub)
                           .where(AssistantConnection.id == 1, Owner.totp_enabled_at.is_not(None))
                           .with_for_update(read=True, of=AssistantConnection))
    if not connection or not connection.token_hash or not hmac.compare_digest(connection.token_hash, store.digest(match[1])):
        raise HTTPException(401, headers={"WWW-Authenticate": "Bearer"})
    request.state.assistant_connection = connection


class Inputs(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)


class QueueArgs(Inputs):
    offset: int = Field(default=0, ge=0, le=10_000)


class ReviewItem(Inputs):
    reference: str = Field(min_length=34, max_length=51)
    kind: Literal["question", "suggestion"]
    message: str = Field(min_length=1, max_length=700)
    nature: str | None = Field(default=None, max_length=32)
    category_key: str | None = Field(default=None, max_length=180)


class BatchArgs(Inputs):
    items: list[ReviewItem] = Field(min_length=1, max_length=12)


class ReportArgs(Inputs):
    report_key: str = Field(min_length=1, max_length=60)
    title: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=3000)


class OwnerRequestArgs(Inputs):
    request_id: UUID
    known_context_key: str | None = Field(default=None, max_length=32, description="Reuse the key already loaded for this conversation to skip an unchanged page summary.")


class NoteArgs(Inputs):
    request_id: UUID = Field(description="Reuse the same UUID if this save is retried.")
    reply_to: UUID | None = Field(default=None, description="Owner message ID, when replying to a shared message.")
    title: str | None = Field(default=None, max_length=120)
    body: str = Field(min_length=1, max_length=3000)


TOOLS = {
    "get_money_brief": (Inputs, "Read allowed weekly cash flow, estimated recurring costs, asset totals and review counts. Includes freshness, whether there is a new issue, and a save key."),
    "save_money_report": (ReportArgs, "Append a short Korean report with the exact report_key returned by get_money_brief. Include only supported figures and 1–3 concrete checks."),
    "list_review_queue": (QueueArgs, "Read up to 12 unresolved ledger entries currently allowed by the owner, plus valid category keys and answers they left to your questions. Follow next_offset if needed."),
    "save_review_batch": (BatchArgs, "Leave questions or classification suggestions for up to 12 different transactions. Use question when evidence is inconclusive; use only listed nature and category keys for suggestion. The owner reviews the batch in Money Tracker."),
    "read_owner_request": (OwnerRequestArgs, "Read the explicitly shared owner message and its allowed page summary. Pass known_context_key from an earlier call in the same conversation to avoid receiving duplicate page context."),
    "save_assistant_note": (NoteArgs, "Append a private assistant memo or reply to a shared owner message. This tool can be used for notes when none of the financial sections are enabled."),
}
READ_ONLY = frozenset({"get_money_brief", "list_review_queue", "read_owner_request"})


def _shared_note(db: Session, note_id: UUID) -> AssistantEntry:
    note = db.get(AssistantEntry, note_id)
    if not note or note.kind != "owner_note" or note.shared_at is None:
        raise review.ReviewInputError("소유자가 공유한 메시지를 찾을 수 없습니다.")
    return note


def _run(db: Session, now: datetime, scopes: list[str], name: str, args: Inputs) -> dict:
    if name == "get_money_brief":
        result = brief.build_brief(db, now, scopes)
        return {key: value for key, value in result.items() if key != "attention_key"}
    if name in {"list_review_queue", "save_review_batch"}:
        if "labels" not in scopes:
            return {"enabled": False, "items": []}
        if isinstance(args, QueueArgs):
            return {"enabled": True, **review.queue(db, args.offset)}
        assert isinstance(args, BatchArgs)
        receipts = review.save_reviews(db, now, [item.model_dump() for item in args.items])
        db.commit()
        return {"enabled": True, "receipts": receipts}
    if isinstance(args, ReportArgs):
        current = brief.build_brief(db, now, scopes)
        if current.get("report_key") != args.report_key:
            raise review.ReviewInputError("공유 범위나 자료가 바뀌었습니다. 보고에 사용할 집계를 다시 읽어 주세요.")
        entry_id, created = store.add_entry(db, now, kind="report", title=args.title, body=args.body,
                                            dedupe_key=args.report_key, details={"attention_key": current["attention_key"],
                                                                                 "sources": list(current["facts"])})
        db.commit()
        return {"id": str(entry_id), "created": created}
    if isinstance(args, OwnerRequestArgs):
        note = _shared_note(db, args.request_id)
        source = note.details.get("context")
        context = brief.page_context(db, now, scopes, source) if source else None
        if context and context["key"] == args.known_context_key:
            context = {"key": context["key"], "unchanged": True}
        return {"request_id": str(note.id), "thread_id": note.thread_id, "message": note.body, "context": context}
    assert isinstance(args, NoteArgs)
    note = _shared_note(db, args.reply_to) if args.reply_to else None
    entry_id, created = store.add_entry(db, now, kind="reply", title=args.title or None, body=args.body,
                                        thread_id=note.thread_id if note else store.DEFAULT_THREAD,
                                        dedupe_key=f"bot:{args.request_id}", details={"reply_to": str(note.id)} if note else None)
    db.commit()
    return {"id": str(entry_id), "created": created}


def _error(request_id: str | int | None, code: int, message: str, status: int = 200, data: dict | None = None) -> JSONResponse:
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": {
        "code": code, "message": message, **({"data": data} if data else {}),
    }}, status_code=status)


@router.get(MCP_PATH)
def no_event_stream() -> Response:
    return Response(status_code=405, headers={"Allow": "POST"})


@router.post(MCP_PATH)
async def mcp(request: Request, db: Session = Depends(get_db)) -> Response:
    if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
        return Response(status_code=415)
    raw = bytearray()
    async for part in request.stream():
        if len(raw) + len(part) > MAX_BODY_BYTES:
            return Response(status_code=413)
        raw.extend(part)
    try:
        message = json.loads(raw)
    except (ValueError, RecursionError):
        return _error(None, -32700, "Parse error", 400)
    if not isinstance(message, dict) or message.get("jsonrpc") != "2.0" or not isinstance(message.get("method"), str):
        return _error(None, -32600, "Invalid request", 400)
    method, request_id, params = message["method"], message.get("id"), message.get("params", {})
    if not isinstance(params, dict) or ("id" in message and type(request_id) not in (int, str)):
        return _error(None, -32600, "Invalid request", 400)
    version = request.headers.get("mcp-protocol-version")
    modern = version == VERSIONS[0]
    if version and version not in VERSIONS:
        return _error(request_id, -32022, "Unsupported protocol version", 400, {"requested": version, "supported": list(VERSIONS)})
    if "id" not in message:
        return Response(status_code=202)
    if modern:
        meta = params.get("_meta", {})
        if not isinstance(meta, dict) or meta.get("io.modelcontextprotocol/protocolVersion") != version or request.headers.get("mcp-method") != method or (
            method == "tools/call" and request.headers.get("mcp-name") != params.get("name")
        ):
            return _error(request_id, -32020, "MCP header mismatch", 400)

    def response(result: dict) -> JSONResponse:
        if modern:
            result = {"resultType": "complete", **result, "_meta": {"io.modelcontextprotocol/serverInfo": SERVER}}
        return JSONResponse({"jsonrpc": "2.0", "id": request_id, "result": result})

    if modern and method == "server/discover":
        return response({"supportedVersions": list(VERSIONS), "capabilities": CAPABILITIES})
    if not modern and method == "initialize":
        chosen = params.get("protocolVersion")
        return response({"protocolVersion": chosen if chosen in VERSIONS[1:] else VERSIONS[1], "serverInfo": SERVER, "capabilities": CAPABILITIES})
    if method == "ping" and not modern:
        return response({})
    if method == "tools/list":
        return response({"tools": [{"name": name, "description": text, "inputSchema": schema.model_json_schema(),
                                     "annotations": {"readOnlyHint": name in READ_ONLY, "destructiveHint": False,
                                                     "idempotentHint": True, "openWorldHint": False}}
                                    for name, (schema, text) in TOOLS.items()]})
    if method != "tools/call":
        return _error(request_id, -32601, "Method not found", 404 if modern else 200)
    name = params.get("name")
    if not isinstance(name, str) or name not in TOOLS:
        return _error(request_id, -32602, "Unknown tool", 400 if modern else 200)
    try:
        args = TOOLS[name][0].model_validate(params.get("arguments", {}))
        result = await run_in_threadpool(_run, db, now_of(request), request.state.assistant_connection.scopes, name, args)
    except ValidationError:
        return response({"isError": True, "content": [{"type": "text", "text": "도구 입력을 확인해 주세요."}]})
    except review.ReviewInputError as error:
        await run_in_threadpool(db.rollback)
        return response({"isError": True, "content": [{"type": "text", "text": str(error)}]})
    return response({"content": [{"type": "text", "text": json.dumps(result, ensure_ascii=False)}]})
