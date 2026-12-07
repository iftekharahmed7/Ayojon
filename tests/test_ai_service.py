"""AI chatbot service: prompt, message order, reading Gemini's answer, and every way a call can fail."""
import io
import json
import urllib.error
from datetime import date

import pytest

from app.services import ai_chat

FACTS = {
    "title": "Tania & Arif's wedding", "wedding_date": date(2027, 4, 16), "days_left": 120, "city": "Chattogram",
    "tradition": "Muslim", "budget": 1500000, "expected_guests": 400, "guest_list_count": 35,
    "tasks_done": 3, "tasks_total": 20, "ceremonies": [("Gaye Holud", "14 April 2027", "6:00 PM")],
}


class FakeResponse:
    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self):
        return self.payload if isinstance(self.payload, bytes) else json.dumps(self.payload).encode()


def answer(text="Plan the venue first.", **extra):
    return {"candidates": [{"content": {"parts": [{"text": text}]}, "finishReason": "STOP", **extra}]}


@pytest.fixture
def key(monkeypatch):
    monkeypatch.setenv("GEMINI_API_KEY", "test-key-123")
    monkeypatch.delenv("GEMINI_MODEL", raising=False)
    monkeypatch.setattr(ai_chat, "ROUND_WAIT_SECONDS", 0)


def test_language_detection():
    assert ai_chat.is_bangla("আমার বাজেট কত?") is True
    assert ai_chat.is_bangla("What is my budget?") is False
    assert ai_chat.is_bangla("আমার budget কত লাগবে") is True      # mostly Bangla
    assert ai_chat.is_bangla("") is False


def test_system_prompt_holds_the_couples_details():
    prompt = ai_chat.system_prompt(FACTS)
    for expected in ("Chattogram", "Muslim", "1,500,000", "400", "35", "3 of 20", "16 April 2027",
                     "120 days", "Gaye Holud", "Bangla", "BDT"):
        assert expected in prompt, expected
    assert "@" not in prompt.replace("Tania & Arif's wedding", "")        # no email or phone is ever added
    assert "none yet" in ai_chat.system_prompt({**FACTS, "ceremonies": []})
    assert "not set" in ai_chat.system_prompt({})                           # works with missing facts


def test_messages_are_put_in_the_order_gemini_needs():
    contents = ai_chat.build_contents([
        ("assistant", "stray first reply"), ("user", "Hi"), ("user", "Budget?"),
        ("assistant", "Sure."), ("assistant", "More."), ("user", "  "), ("user", "Venue?")])
    assert [item["role"] for item in contents] == ["user", "model", "user"]
    assert contents[0]["parts"][0]["text"] == "Hi\n\nBudget?"
    assert contents[1]["parts"][0]["text"] == "Sure.\n\nMore."
    assert ai_chat.build_contents([("user", "Hi"), ("assistant", "Hello")]) == [
        {"role": "user", "parts": [{"text": "Hi"}]}]                      # must end with the user
    assert ai_chat.build_contents([]) == []


def test_markdown_is_removed_from_replies():
    text = "## Budget\n**Venue** is big.\n* Catering 40%\n* Photos 10%\n\n\n\nDone"
    assert ai_chat.plain_text(text) == "Budget\nVenue is big.\n- Catering 40%\n- Photos 10%\n\nDone"


def test_reading_the_answer():
    assert ai_chat.extract_text(answer("Hello **there**")) == "Hello there"
    assert ai_chat.extract_text(answer("Long", finishReason="MAX_TOKENS")).endswith("...")
    thought = {"candidates": [{"content": {"parts": [{"text": "thinking", "thought": True}, {"text": "Answer"}]}}]}
    assert ai_chat.extract_text(thought) == "Answer"
    for bad, reason in [({"promptFeedback": {"blockReason": "SAFETY"}}, "blocked"), ({}, "error"), ([], "error"),
                        ({"candidates": []}, "error"),
                        ({"candidates": [{"finishReason": "SAFETY", "content": {"parts": []}}]}, "blocked"),
                        ({"candidates": [{"finishReason": "STOP", "content": {"parts": []}}]}, "error")]:
        with pytest.raises(ai_chat.AIUnavailable) as problem:
            ai_chat.extract_text(bad)
        assert problem.value.reason == reason


def test_successful_call_sends_the_key_in_a_header_and_the_whole_chat(key, monkeypatch):
    seen = {}

    def fake_urlopen(request, timeout):
        seen["url"], seen["headers"] = request.full_url, dict(request.header_items())
        seen["body"], seen["timeout"] = json.loads(request.data), timeout
        return FakeResponse(answer())

    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", fake_urlopen)
    reply = ai_chat.ask("RULES", [("user", "Hi"), ("assistant", "Hello"), ("user", "Venue tips?")])
    assert reply == "Plan the venue first."
    assert seen["url"].endswith("/models/gemini-3.1-flash-lite:generateContent")
    assert "test-key-123" not in seen["url"]                              # never in the address
    assert seen["headers"]["X-goog-api-key"] == "test-key-123"
    assert seen["body"]["systemInstruction"]["parts"][0]["text"] == "RULES"
    assert [c["role"] for c in seen["body"]["contents"]] == ["user", "model", "user"]
    assert seen["body"]["generationConfig"]["maxOutputTokens"] == ai_chat.MAX_REPLY_TOKENS
    assert seen["timeout"] == ai_chat.TIMEOUT_SECONDS


def test_only_the_latest_messages_are_sent(key, monkeypatch):
    sent = {}
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen",
                        lambda request, timeout: sent.update(body=json.loads(request.data)) or FakeResponse(answer()))
    history = []
    for number in range(30):
        history += [("user", f"q{number}"), ("assistant", f"a{number}")]
    ai_chat.ask("RULES", history + [("user", "last")])
    texts = [item["parts"][0]["text"] for item in sent["body"]["contents"]]
    assert texts[-1] == "last" and len(texts) <= ai_chat.HISTORY_LIMIT + 1


def test_model_name_can_be_changed_but_odd_values_are_ignored(key, monkeypatch):
    monkeypatch.setenv("GEMINI_MODEL", "gemini-2.5-flash")
    assert ai_chat.model_name() == "gemini-2.5-flash"
    monkeypatch.setenv("GEMINI_MODEL", "x/../../evil?key=1")
    assert ai_chat.model_name() == ai_chat.DEFAULT_MODEL


def test_every_failure_becomes_a_friendly_error(key, monkeypatch):
    def failing(error):
        def fake(request, timeout):
            raise error
        return fake

    def http(code):
        return urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b'{"error": {"message": "secret"}}'))

    cases = [(http(429), "busy"), (http(503), "busy"), (http(400), "error"), (http(403), "error"),
             (urllib.error.URLError("no internet"), "network"), (TimeoutError(), "network")]
    for error, reason in cases:
        monkeypatch.setattr(ai_chat.urllib.request, "urlopen", failing(error))
        with pytest.raises(ai_chat.AIUnavailable) as problem:
            ai_chat.ask("RULES", [("user", "Hi")])
        assert problem.value.reason == reason
        assert "secret" not in problem.value.message and "test-key-123" not in problem.value.message

    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", lambda request, timeout: FakeResponse(b"<html>oops"))
    with pytest.raises(ai_chat.AIUnavailable) as problem:
        ai_chat.ask("RULES", [("user", "Hi")])
    assert problem.value.reason == "error"


def test_no_key_means_no_call_and_the_message_follows_the_language(monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", lambda *a, **k: pytest.fail("must not call the network"))
    assert ai_chat.is_configured() is False
    with pytest.raises(ai_chat.AIUnavailable) as english:
        ai_chat.ask("RULES", [("user", "Hello")])
    with pytest.raises(ai_chat.AIUnavailable) as bangla:
        ai_chat.ask("RULES", [("user", "আমার বাজেট কত?")])
    assert english.value.reason == "no_key" == bangla.value.reason
    assert "not connected" in english.value.message and "এআই" in bangla.value.message


def fake_gemini(monkeypatch, *steps):
    """Answer each call with the next step: an HTTP error code, or None for a good answer. Returns the models asked."""
    asked, waiting = [], list(steps)

    def fake(request, timeout):
        asked.append(request.full_url.split("/models/")[1].split(":")[0])
        code = waiting.pop(0)
        if code:
            raise urllib.error.HTTPError("https://x", code, "err", {}, io.BytesIO(b"{}"))
        return FakeResponse(answer())

    monkeypatch.setattr(ai_chat.urllib.request, "urlopen", fake)
    return asked


def test_a_busy_model_is_replaced_by_the_next_one(key, monkeypatch):
    asked = fake_gemini(monkeypatch, 503, 429, None)
    assert ai_chat.ask("RULES", [("user", "Hi")]) == "Plan the venue first."
    assert asked == ["gemini-3.1-flash-lite", "gemini-3.5-flash-lite", "gemini-3.6-flash"]

    asked = fake_gemini(monkeypatch, 503, 503, 503, None)                  # all busy once, then the first is free
    assert ai_chat.ask("RULES", [("user", "Hi")]) and asked[0] == asked[3]

    monkeypatch.setenv("GEMINI_MODEL", "gemini-3.5-flash-lite")            # the chosen model always goes first
    asked = fake_gemini(monkeypatch, 404, None)
    assert ai_chat.ask("RULES", [("user", "Hi")]) and asked == ["gemini-3.5-flash-lite", "gemini-3.1-flash-lite"]


def test_it_gives_up_when_every_model_is_busy(key, monkeypatch):
    asked = fake_gemini(monkeypatch, *[503] * 6)
    with pytest.raises(ai_chat.AIUnavailable) as problem:
        ai_chat.ask("RULES", [("user", "Hi")])
    assert problem.value.reason == "busy" and len(asked) == 6

    monkeypatch.setattr(ai_chat, "GIVE_UP_SECONDS", -1)                    # too slow: no second try
    asked = fake_gemini(monkeypatch, 503)
    with pytest.raises(ai_chat.AIUnavailable):
        ai_chat.ask("RULES", [("user", "Hi")])
    assert len(asked) == 1


def test_a_wrong_key_is_not_tried_on_every_model(key, monkeypatch):
    asked = fake_gemini(monkeypatch, 403)
    with pytest.raises(ai_chat.AIUnavailable) as problem:
        ai_chat.ask("RULES", [("user", "Hi")])
    assert problem.value.reason == "error" and len(asked) == 1
