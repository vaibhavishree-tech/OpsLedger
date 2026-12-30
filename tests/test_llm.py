"""Checks model fallbacks with fake HTTP replies."""
import httpx
import pytest

from app import llm


class FakeResponse:
    def __init__(self, status, body=None):
        self.status_code, self.body = status, body

    def json(self):
        return self.body


GOOD = FakeResponse(200, {"choices": [{"message": {"content": "[CHAT] Hello"}}],
                          "usage": {"prompt_tokens": 10, "completion_tokens": 5, "cost": 0.001}})
EMPTY = FakeResponse(200, {"choices": [{"message": {"content": ""}}]})


def script(monkeypatch, *replies):
    """Return each reply in order and record which models were asked."""
    asked, queue = [], list(replies)

    def post(url, headers, json):
        asked.append(json)
        reply = queue.pop(0)
        if isinstance(reply, Exception):
            raise reply
        return reply
    monkeypatch.setattr(llm._client, "post", post)
    return asked


@pytest.mark.parametrize("failure", [
    FakeResponse(429), FakeResponse(503), httpx.ReadTimeout("slow"), EMPTY,
    FakeResponse(200, {"error": "no choices"}),
])
def test_next_model_is_used_when_one_fails(monkeypatch, failure):
    asked = script(monkeypatch, failure, GOOD)
    reply = llm.chat([], [], ["first", "second"])
    assert (reply.model, reply.text, len(reply.failures)) == ("second", "[CHAT] Hello", 1)
    assert [a["model"] for a in asked] == ["first", "second"]


def test_all_models_failing_is_reported(monkeypatch):
    script(monkeypatch, FakeResponse(500), FakeResponse(500))
    with pytest.raises(llm.LLMUnavailable):
        llm.chat([], [], ["first", "second"])


def test_a_wrong_key_stops_at_once(monkeypatch):
    asked = script(monkeypatch, FakeResponse(401), GOOD)
    with pytest.raises(llm.LLMUnavailable, match="API key"):
        llm.chat([], [], ["first", "second"])
    assert len(asked) == 1


def test_private_notes_and_foreign_reasoning_are_not_sent(monkeypatch):
    asked = script(monkeypatch, FakeResponse(503), GOOD)
    message = {"role": "assistant", "content": "x", "_model": "first", "_click": True,
               "reasoning_details": [{"text": "..."}]}
    llm.chat([message], [], ["first", "second"])
    assert "reasoning_details" in asked[0]["messages"][0]
    assert asked[1]["messages"][0] == {"role": "assistant", "content": "x"}
