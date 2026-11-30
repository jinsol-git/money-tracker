from __future__ import annotations

import json
import re
from urllib.parse import parse_qs, urlsplit
from uuid import UUID, uuid4

from fastapi.testclient import TestClient
from sqlalchemy import select

from app.assistant.mcp import MCP_PATH
from app.assistant.models import AssistantEntry
from app.assistant.store import connection
from app.ledger.changes import apply_change
from app.ledger.models import Assignment, ChangeSet, TxnSplit
from app.ops.backup import build_payload
from fixtures import make_export as fx
from test_import_reports import BANK, category_id, load, split_of


def _key(browser) -> str:
    response = browser.post("/settings/connections/key", "/settings/connections", action="generate")
    assert response.status_code == 200 and "no-store" in response.headers["cache-control"]
    return re.search(r"Bearer [0-9a-f]{64}", response.text)[0]


def _scopes(browser, *keys):
    assert browser.post("/settings/connections/sharing", "/settings/connections", selected=keys).status_code == 303


def _rpc(client, bearer, method, params=None, **headers):
    return client.post(MCP_PATH, headers={"Authorization": bearer, **headers},
                       json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}})


def _tool(client, bearer, name, **arguments):
    response = _rpc(client, bearer, "tools/call", {"name": name, "arguments": arguments})
    assert response.status_code == 200, response.text
    result = response.json()["result"]
    if result.get("isError"):
        return {"error": result["content"][0]["text"]}
    return json.loads(result["content"][0]["text"])


def _pending(session):
    rows = [fx.tx(f"2026-11-0{i} 10:00:00", "이체", "이체", "미분류", desc, amount, BANK)
            for i, (desc, amount) in enumerate([("어떤사람", -70_000), ("송금수신자", -42_000),
                                                ("미확인결제 1234-5678-9012", -9_000)], 1)]
    load(session, rows=rows, inner_name="2026-10-01~2026-11-04.xlsx")


def _candidate(row, key):
    return {"reference": row["reference"], "kind": "suggestion", "message": "결제 설명을 바탕으로 고른 분류",
            "nature": "expense", "category_key": key}


def test_connection_requires_owner_key_and_permissions(signed_in, web_app, session, clock):
    browser, _, _ = signed_in
    grok = TestClient(web_app)
    assert browser.client.get(MCP_PATH).status_code == 401
    assert grok.get("/settings/connections").status_code == 401
    bearer = _key(browser)
    assert bearer not in browser.client.get("/settings/connections").text
    assert connection(session).token_hash not in bearer
    backup_row = build_payload(session, clock())["tables"]["assistant_connection"][0]
    assert "token_hash" not in backup_row and "owner_sub" not in backup_row
    assert grok.get(MCP_PATH, headers={"Authorization": bearer}).status_code == 405
    assert _rpc(grok, bearer, "tools/list", Origin="https://example.org").status_code == 403
    assert _rpc(grok, bearer, "initialize", {"protocolVersion": "2025-03-26"}).json()["result"]["protocolVersion"] == "2025-03-26"
    modern = "2026-07-28"
    discover = _rpc(grok, bearer, "server/discover", {"_meta": {"io.modelcontextprotocol/protocolVersion": modern}},
                    **{"MCP-Protocol-Version": modern, "MCP-Method": "server/discover"})
    assert modern in discover.json()["result"]["supportedVersions"]
    assert _tool(grok, bearer, "get_money_brief") == {"enabled": False}
    assert _tool(grok, bearer, "list_review_queue")["enabled"] is False
    assert "error" in _tool(grok, bearer, "save_money_report", report_key="arbitrary", title="보고", body="미공유")
    new_bearer = _key(browser)
    assert _rpc(grok, bearer, "tools/list").status_code == 401
    assert _rpc(grok, new_bearer, "tools/list").status_code == 200
    assert browser.post("/settings/connections/key", "/settings/connections", action="revoke").status_code == 303
    assert _rpc(grok, new_bearer, "tools/list").status_code == 401


def test_report_is_bounded_deduplicated_and_on_dashboard(signed_in, web_app, session):
    browser, _, _ = signed_in
    grok = TestClient(web_app)
    bearer = _key(browser)
    _pending(session)
    _scopes(browser, "flow", "checks")
    brief = _tool(grok, bearer, "get_money_brief")
    assert set(brief["facts"]) == {"flow", "checks"}
    assert brief["data_as_of"] == "2026-11-04"
    assert brief["facts"]["flow"]["current"]["totals"] == {"income": 0, "spend": 0}
    assert brief["facts"]["checks"]["undetermined"] == 3
    assert brief["new_attention"]
    args = {"report_key": brief["report_key"], "title": "월초 거래 확인", "body": "미확인 거래가 세 건 있습니다."}
    first = _tool(grok, bearer, "save_money_report", **args)
    assert first["created"]
    assert _tool(grok, bearer, "save_money_report", **args) == {"id": first["id"], "created": False}
    assert _tool(grok, bearer, "get_money_brief")["new_attention"] is False
    assert "월초 거래 확인" in browser.client.get("/").text
    assert "월초 거래 확인" in browser.client.get("/assistant").text
    _scopes(browser)
    assert "error" in _tool(grok, bearer, "save_money_report", **args)


def test_questions_and_distinct_candidates_are_approved_as_one_batch(signed_in, web_app, session):
    browser, _, _ = signed_in
    grok = TestClient(web_app)
    _pending(session)
    bearer = _key(browser)
    _scopes(browser, "labels")
    queue = _tool(grok, bearer, "list_review_queue")
    items = queue["items"]
    assert len(items) == 3 and items[2]["description"].endswith("[가림]")
    assert BANK not in json.dumps(queue, ensure_ascii=False)
    expense_keys = [category["key"] for category in queue["categories"] if category["kind"] == "expense"]
    question = {"reference": items[1]["reference"], "kind": "question", "message": "11월 2일 송금수신자에게 보낸 42,000원은 어떤 지출인가요?"}
    batch = [_candidate(items[0], expense_keys[0]), question, _candidate(items[2], expense_keys[1])]
    receipts = _tool(grok, bearer, "save_review_batch", items=batch)["receipts"]
    assert all(receipt["created"] for receipt in receipts)
    assert session.scalar(select(ChangeSet)) is None
    assert not any(receipt["created"] for receipt in _tool(grok, bearer, "save_review_batch", items=batch)["receipts"])
    assert _tool(grok, bearer, "list_review_queue")["items"] == []
    page = browser.client.get("/assistant").text
    assert "현재 목록 전체 선택" in page and question["message"] in page
    assert "확인할 거래 3건" in browser.client.get("/").text
    assert browser.post(f"/assistant/questions/{receipts[1]['id']}/answer", "/assistant", answer="식사비 정산입니다.").status_code == 303
    answered = _tool(grok, bearer, "list_review_queue")["items"]
    assert len(answered) == 1 and answered[0]["owner_answer"] == "식사비 정산입니다."
    followup = _tool(grok, bearer, "save_review_batch", items=[_candidate(answered[0], expense_keys[2])])["receipts"][0]
    assert session.get_one(AssistantEntry, UUID(receipts[1]["id"])).resolved_at is not None
    approved = browser.post("/assistant/review/approve", "/assistant", selected=[receipts[0]["id"], followup["id"]])
    assert "approved" in approved.headers["location"]
    assert len(session.scalars(select(ChangeSet)).all()) == 1
    assert len({row.split_id for row in session.scalars(select(Assignment))}) == 2
    assert split_of(session, "어떤사람").category_id == category_id(session, expense_keys[0])
    assert split_of(session, "송금수신자").category_id == category_id(session, expense_keys[2])
    assert session.get_one(TxnSplit, int(items[2]["reference"].split(":")[0])).nature == "undetermined"


def test_stale_selection_keeps_entire_batch_unapplied(signed_in, web_app, session):
    browser, _, _ = signed_in
    grok = TestClient(web_app)
    _pending(session)
    bearer = _key(browser)
    _scopes(browser, "labels")
    queue = _tool(grok, bearer, "list_review_queue")
    key = next(category["key"] for category in queue["categories"] if category["kind"] == "expense")
    candidate_ids = [item["id"] for item in _tool(grok, bearer, "save_review_batch",
                                                 items=[_candidate(row, key) for row in queue["items"][:2]])["receipts"]]
    apply_change(session, [split_of(session, "송금수신자").id], nature="internal")
    session.commit()
    response = browser.post("/assistant/review/approve", "/assistant", selected=candidate_ids)
    assert "stale" in response.headers["location"]
    assert len(session.scalars(select(ChangeSet)).all()) == 1
    assert split_of(session, "어떤사람").nature == "undetermined"
    assert all(session.get_one(AssistantEntry, UUID(note_id)).resolved_at is None for note_id in candidate_ids)


def test_widget_preference_scoped_context_and_reply_stay_in_thread(signed_in, web_app, session, clock):
    browser, _, _ = signed_in
    grok = TestClient(web_app)
    _pending(session)
    bearer = _key(browser)
    _scopes(browser, "flow")
    assert browser.post("/assistant/preference", "/", share_page="true").status_code == 204
    assert "data-assistant-preference checked" in browser.client.get("/review").text
    thread = browser.post("/assistant/thread", "/assistant", title="이번 달 할 일")
    thread_id = parse_qs(urlsplit(thread.headers["location"]).query)["thread"][0]
    saved = browser.post("/assistant/message", "/assistant", thread=thread_id, body="개인 메모")
    assert saved.status_code == 303
    private = session.scalar(select(AssistantEntry.id).where(AssistantEntry.body == "개인 메모"))
    assert "error" in _tool(grok, bearer, "read_owner_request", request_id=str(private))
    context_key = None
    for text in ("지난 지출 정리", "다음에 확인할 것"):
        handoff = browser.post("/assistant/message", "/assistant", thread=thread_id, body=text, action="share",
                               share_page="true", page_view="home", page_month="2026-11")
        request_id = parse_qs(urlsplit(handoff.headers["location"]).query)["handoff"][0]
        assert "grokbot://app/v1/prompt" in browser.client.get(handoff.headers["location"]).text
        result = _tool(grok, bearer, "read_owner_request", request_id=request_id, known_context_key=context_key)
        assert result["message"] == text and result["thread_id"] == int(thread_id)
        context = result["context"]
        if context_key:
            assert context == {"key": context_key, "unchanged": True}
        else:
            assert context["month"] == "2026-11" and "monthly_flow" in context["facts"] and "assets" not in context["facts"]
            context_key = context["key"]
    reply = _tool(grok, bearer, "save_assistant_note", request_id=str(uuid4()), reply_to=request_id, body="질문에 대한 답변")
    assert reply["created"] and "질문에 대한 답변" in browser.client.get(thread.headers["location"]).text
    assert "질문에 대한 답변" not in browser.client.get("/assistant").text
    assert browser.post("/assistant/preference", "/", share_page="false").status_code == 204
    assert "data-assistant-preference checked" not in browser.client.get("/review").text
    assert reply["id"] in json.dumps(build_payload(session, clock()))
