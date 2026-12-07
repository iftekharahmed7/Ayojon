"""Module 2, feature 4: the AI wedding chatbot pages (the Gemini call is replaced by a fake)."""
from datetime import timedelta

from app.couple import chat as chat_module
from app.extensions import db
from app.models import User
from app.chat_models import ChatMessage
from app.services import ai_chat

from .conftest import logout, make_couple, register

HTMX = {"HX-Request": "true"}


def fake_ai(calls=None, reply="Start with the venue."):
    def ask(system_text, messages):
        if calls is not None:
            calls.append((system_text, list(messages)))
        return reply
    return ask


def send(client, text, **headers):
    return client.post("/couple/chat/send", data={"message": text}, headers=headers or None)


def rows(app):
    with app.app_context():
        return [(m.role, m.content) for m in ChatMessage.query.order_by(ChatMessage.id).all()]


# ----- who can use it ----------------------------------------------------------
def test_only_couples_with_a_project_can_open_the_chat(app, client, approved_vendor):
    assert client.get("/couple/chat").status_code == 403                    # a vendor
    logout(client)
    anonymous = client.get("/couple/chat")
    assert anonymous.status_code == 302 and "/login" in anonymous.headers["Location"]
    register(client, "couple", "newcouple@example.com")
    no_project = client.get("/couple/chat")                                  # no wedding project yet
    assert no_project.status_code == 302 and "/couple/project/new" in no_project.headers["Location"]


def test_chat_page_opens_and_warns_when_there_is_no_key(client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    make_couple(client)
    page = client.get("/couple/chat").get_data(as_text=True)
    assert "AI wedding planner" in page and "Ask me anything" in page
    assert "not connected yet" in page and "Test wedding" in page
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    assert "not connected yet" not in client.get("/couple/chat").get_data(as_text=True)


# ----- asking questions --------------------------------------------------------
def test_question_is_answered_saved_and_the_assistant_knows_the_wedding(app, client, monkeypatch):
    calls = []
    monkeypatch.setattr(ai_chat, "ask", fake_ai(calls))
    make_couple(client)
    response = send(client, "How should I split my budget?", **HTMX)
    body = response.get_data(as_text=True)
    assert response.status_code == 200 and response.headers["HX-Trigger"] == "chatSent"
    assert "How should I split my budget?" in body and "Start with the venue." in body
    assert rows(app) == [("user", "How should I split my budget?"), ("assistant", "Start with the venue.")]

    system_text, messages = calls[0]
    for expected in ("Dhaka", "Muslim", "800,000", "300"):                   # from project_data()
        assert expected in system_text
    assert "Nusrat" not in system_text and "couple@example.com" not in system_text   # no personal details
    assert messages == [("user", "How should I split my budget?")]


def test_earlier_messages_are_sent_along_and_stay_in_order(app, client, monkeypatch):
    calls = []
    monkeypatch.setattr(ai_chat, "ask", fake_ai(calls, "Answer."))
    make_couple(client)
    send(client, "First question", **HTMX)
    send(client, "Second question", **HTMX)
    assert calls[1][1] == [("user", "First question"), ("assistant", "Answer."), ("user", "Second question")]
    page = client.get("/couple/chat").get_data(as_text=True)
    assert page.index("First question") < page.index("Second question")


def test_no_javascript_still_works(app, client, monkeypatch):
    monkeypatch.setattr(ai_chat, "ask", fake_ai())
    make_couple(client)
    response = send(client, "Plain form question")
    assert response.status_code == 302 and response.headers["Location"].endswith("/couple/chat")
    assert "Start with the venue." in client.get("/couple/chat").get_data(as_text=True)


def test_unavailable_ai_shows_a_message_and_keeps_nothing(app, client, monkeypatch):
    def broken(system_text, messages):
        raise ai_chat.AIUnavailable("busy", ai_chat.is_bangla(messages[-1][1]))
    monkeypatch.setattr(ai_chat, "ask", broken)
    make_couple(client)

    english = send(client, "Budget tips?", **HTMX)
    assert "busy right now" in english.get_data(as_text=True) and "HX-Trigger" not in english.headers
    bangla = send(client, "আমার বাজেট কত?", **HTMX).get_data(as_text=True)
    assert "এআই সহকারী এখন ব্যস্ত" in bangla
    assert rows(app) == []                                                    # nothing saved, so it can be sent again
    plain = send(client, "Budget tips?")                                      # without HTMX the message is a flash
    assert plain.status_code == 302
    assert "busy right now" in client.get("/couple/chat").get_data(as_text=True)


def test_without_a_key_the_real_service_answers_with_the_unavailable_message(app, client, monkeypatch):
    monkeypatch.delenv("GEMINI_API_KEY", raising=False)
    make_couple(client)
    body = send(client, "Hello", **HTMX).get_data(as_text=True)
    assert "not connected yet" in body and rows(app) == []


def test_bad_questions_are_refused_before_the_ai_is_called(app, client, monkeypatch):
    calls = []
    monkeypatch.setattr(ai_chat, "ask", fake_ai(calls))
    make_couple(client)
    assert "Type a question first." in send(client, "   ", **HTMX).get_data(as_text=True)
    assert "under 1000 characters" in send(client, "x" * 1001, **HTMX).get_data(as_text=True)
    assert calls == [] and rows(app) == []


def test_hourly_limit(app, client, monkeypatch):
    calls = []
    monkeypatch.setattr(ai_chat, "ask", fake_ai(calls))
    make_couple(client)
    with app.app_context():
        user_id = User.query.filter_by(email="couple@example.com").one().id
        for number in range(chat_module.HOURLY_LIMIT):
            db.session.add(ChatMessage(user_id=user_id, role="user", content=f"old {number}"))
        db.session.commit()
    body = send(client, "One more", **HTMX).get_data(as_text=True)
    assert "up to 20 questions per hour" in body and calls == []


def test_old_messages_are_pruned(app, client, monkeypatch):
    monkeypatch.setattr(ai_chat, "ask", fake_ai(reply="ok"))
    monkeypatch.setattr(chat_module, "KEPT_MESSAGES", 4)
    make_couple(client)
    for number in range(3):
        send(client, f"question {number}", **HTMX)
    saved = rows(app)
    assert len(saved) == 4 and saved[-2] == ("user", "question 2")            # newest kept, oldest dropped


# ----- privacy and clearing ----------------------------------------------------
def test_chats_are_private_and_clear_only_removes_your_own(app, client, monkeypatch):
    monkeypatch.setattr(ai_chat, "ask", fake_ai())
    make_couple(client)
    send(client, "My private question", **HTMX)
    logout(client)

    make_couple(client, email="other@example.com")
    assert "My private question" not in client.get("/couple/chat").get_data(as_text=True)
    send(client, "Other couple question", **HTMX)
    client.post("/couple/chat/clear", headers=HTMX)
    assert [content for _role, content in rows(app)] == ["My private question", "Start with the venue."]
    assert "Ask me anything" in client.get("/couple/chat").get_data(as_text=True)    # their own chat is empty again
