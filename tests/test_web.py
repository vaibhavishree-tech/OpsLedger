"""Checks the web API: approval clicks, limits, reset and the read-only tables."""
import pytest
from fastapi.testclient import TestClient

from app import agent, config, llm, main
from app.db import connect
from tests.test_agent import RULES_1003, refund, say

ASK = "I changed my mind about ORD-1003 and want to return it."


@pytest.fixture
def web(tmp_path, monkeypatch):
    monkeypatch.setattr(config, "DB_PATH", tmp_path / "web.db")
    monkeypatch.setattr(main, "limiter", main.Limiter())
    with TestClient(main.app, raise_server_exceptions=False) as client:
        yield client


@pytest.fixture
def proposal(web, monkeypatch):
    """A chat that is waiting for a click on a ₹1,700 refund."""
    replies = [refund("ORD-1003"), say(f"[POLICY] You get ₹1,700 {RULES_1003}.")]
    monkeypatch.setattr(llm, "chat", lambda *args: replies.pop(0))
    return web.post("/api/chat", json={"message": ASK}).json()


def click(web, proposal, decision="approve", **changes):
    approval = proposal["approval"]
    body = {"session_id": proposal["session_id"], "decision": decision,
            "idempotency_key": approval["idempotency_key"], **changes}
    return web.post(f"/api/approvals/{approval['approval_id']}", json=body)


def order(web, order_id):
    return next(o for o in web.get("/api/tables").json()["orders"] if o["id"] == order_id)


def payments():
    with connect() as conn:
        return conn.execute("SELECT COUNT(*) FROM gateway_payments").fetchone()[0]


def test_page_and_data_load_on_a_fresh_server(web):
    page = web.get("/")
    assert page.status_code == 200 and "OpsLedger" in page.text
    assert "default-src 'self'" in page.headers["Content-Security-Policy"]
    for file in ("app.js", "style.css", "icon.svg"):
        assert web.get(f"/static/{file}").status_code == 200
    assert len(web.get("/api/tables").json()["orders"]) == 40


def test_table_changes_only_after_the_click(web, proposal):
    assert proposal["approval"]["amount_paise"] == 170_000
    assert order(web, "ORD-1003")["refund"] is None
    assert click(web, proposal).json()["status"] == "succeeded"
    assert order(web, "ORD-1003")["refund"] == "succeeded"


def test_double_click_pays_once(web, proposal):
    first, second = click(web, proposal).json(), click(web, proposal).json()
    assert (first["replayed"], second["replayed"]) == (False, True)
    assert payments() == 1


def test_reject_pays_nothing(web, proposal):
    assert click(web, proposal, "reject").json()["status"] == "rejected"
    assert payments() == 0


@pytest.mark.parametrize("changes", [
    {"idempotency_key": "wrong"},
    {"session_id": "0" * 32},           # a chat that does not exist
])
def test_a_click_that_does_not_match_is_refused(web, proposal, changes):
    assert click(web, proposal, **changes).status_code == 404
    assert payments() == 0


@pytest.mark.parametrize("body", [
    {"message": ""}, {"message": "x" * 2001}, {}, {"message": "hi", "session_id": "../etc"},
    {"message": "hi", "model": "expensive/model"},
])
def test_bad_chat_requests_are_refused(web, body):
    assert web.post("/api/chat", json=body).status_code == 422


def test_message_limit(web, monkeypatch):
    monkeypatch.setattr(llm, "chat", lambda *args: say("[CHAT] Hello!"))
    codes = [web.post("/api/chat", json={"message": "hi"}).status_code
             for _ in range(main.MESSAGES_PER_MINUTE + 1)]
    assert codes == [200] * main.MESSAGES_PER_MINUTE + [429]


def test_reset_restores_the_data(web, proposal):
    click(web, proposal)
    assert web.post("/api/reset").status_code == 200
    assert order(web, "ORD-1003")["refund"] is None


def test_an_old_popup_cannot_pay_after_a_reset(web, proposal):
    web.post("/api/reset")
    assert click(web, proposal).status_code == 404
    assert payments() == 0


def test_unexpected_errors_do_not_leak_details(web, monkeypatch):
    def broken(*args):
        raise RuntimeError("secret detail")
    monkeypatch.setattr(agent, "run_turn", broken)
    response = web.post("/api/chat", json={"message": "hi"})
    assert response.status_code == 500 and "secret" not in response.text


@pytest.mark.parametrize("chaos, tries", [(True, 2), (False, 0)])
def test_chaos_toggle_is_sent_with_the_click(web, monkeypatch, chaos, tries):
    monkeypatch.setattr("app.refunds.time.sleep", lambda seconds: None)
    replies = [refund("ORD-5001"), say("[POLICY] You get ₹14,000 [Refund Policy, REF-1] [Refund Policy, REF-5].")]
    monkeypatch.setattr(llm, "chat", lambda *args: replies.pop(0))
    proposal = web.post("/api/chat", json={"message": "Return ORD-5001, I changed my mind"}).json()
    outcome = click(web, proposal, chaos=chaos).json()
    assert outcome["status"] == "succeeded"
    assert sum("503" in step for step in outcome["steps"]) == tries
    assert payments() == 1


def test_the_page_gets_everything_the_trace_view_shows(web, proposal):
    steps = {step["step"]: step for step in proposal["trace"]}
    assert {"search", "model", "tool", "check"} <= set(steps)
    assert all("ms" in step for step in proposal["trace"])
    assert all({"code", "score", "matched_by"} <= set(section) for section in steps["search"]["sections"])
    assert steps["tool"]["output"]["refund_amount"] == "₹1,700.00"


def test_policy_text_for_the_trace_view_matches_the_documents(web):
    policies = web.get("/api/policies").json()
    assert "15%" in policies["ADD-1"]["text"]
    assert set(policies) == set(main.SECTIONS)
