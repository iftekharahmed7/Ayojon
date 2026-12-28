"""Module 2, feature 4: AI Wedding Chatbot (couples only).

The couples_only check in app/couple/__init__.py already makes sure the user is a logged-in
couple with a wedding project, so every page here can rely on current_project().
Messages are saved per user. Every route also works without JavaScript.
"""
from datetime import timedelta

from flask import flash, make_response, redirect, render_template, request, url_for
from flask_login import current_user

from .. import constants as c
from ..chat_models import ChatMessage
from ..extensions import db
from ..models import utcnow
from ..services import ai_chat
from ..services import chat_vendor_budget
from ..services.checklist import checklist_progress
from ..utils import clean_multiline, format_time, is_htmx, today_bd
from . import bp, current_project
from .ceremonies import ordered_ceremonies

MAX_MESSAGE_CHARS = 1000
HOURLY_LIMIT = 20          # questions per couple per hour, so the free Gemini quota lasts for everyone
SHOWN_MESSAGES = 60        # messages shown on the page
KEPT_MESSAGES = 200        # older ones are deleted when a couple goes over this


# ----- helpers ----------------------------------------------------------------
def _mine():
    return ChatMessage.query.filter_by(user_id=current_user.id)


def _recent(limit):
    rows = _mine().order_by(ChatMessage.created_at.desc(), ChatMessage.id.desc()).limit(limit).all()
    return list(reversed(rows))


def _facts(project):
    """The wedding details the assistant gets to see. No name, email or phone is sent."""
    done, total, _percent = checklist_progress(project.tasks)
    return {
        "title": project.title,
        "wedding_date": project.wedding_date,
        "days_left": (project.wedding_date - today_bd()).days,
        "city": project.city,
        "tradition": c.TRADITION_LABELS.get(project.tradition, project.tradition),
        "budget": project.total_budget,
        "expected_guests": project.expected_guest_count,
        "guest_list_count": project.guest_count,
        "tasks_done": done,
        "tasks_total": total,
        "ceremonies": [(item.name, f"{item.date:%d %B %Y}", format_time(item.time))
                       for item in ordered_ceremonies(project)[:8]],
    }


def _say(text, english, bangla):
    return bangla if ai_chat.is_bangla(text) else english


def _respond(notice=None, ok=False):
    """HTMX gets the refreshed chat log. A plain request is sent back to the chat page."""
    if is_htmx():
        response = make_response(render_template("couple/_chat_log.html",
                                                 messages=_recent(SHOWN_MESSAGES), notice=notice))
        if ok:
            response.headers["HX-Trigger"] = "chatSent"      # tells the page to empty the input box
        return response
    if notice:
        flash(notice[1], notice[0])
    return redirect(url_for("couple.chat"))


# ----- pages ------------------------------------------------------------------
@bp.route("/chat")
def chat():
    return render_template("couple/chat.html", project=current_project(), messages=_recent(SHOWN_MESSAGES),
                           notice=None, configured=ai_chat.is_configured(), limit=HOURLY_LIMIT,
                           max_chars=MAX_MESSAGE_CHARS)


@bp.route("/chat/send", methods=["POST"])
def chat_send():
    text = clean_multiline(request.form.get("message"), MAX_MESSAGE_CHARS + 1)
    if not text:
        return _respond(("warning", "Type a question first."))
    if len(text) > MAX_MESSAGE_CHARS:
        return _respond(("warning", _say(text, f"Please keep your question under {MAX_MESSAGE_CHARS} characters.",
                                         f"অনুগ্রহ করে প্রশ্ন {MAX_MESSAGE_CHARS} অক্ষরের মধ্যে রাখুন।")))

    asked_this_hour = (_mine().filter(ChatMessage.role == "user",
                                      ChatMessage.created_at > utcnow() - timedelta(hours=1)).count())
    if asked_this_hour >= HOURLY_LIMIT:
        return _respond(("warning", _say(text, f"You can ask up to {HOURLY_LIMIT} questions per hour. "
                                               "Please try again a little later.",
                                         f"এক ঘণ্টায় সর্বোচ্চ {HOURLY_LIMIT}টি প্রশ্ন করা যায়। "
                                         "একটু পরে আবার চেষ্টা করুন।")))

    earlier = [(row.role, row.content) for row in _recent(ai_chat.HISTORY_LIMIT)]
    project = current_project()
    found = chat_vendor_budget.lookup(project, text)
    system = ai_chat.system_prompt(_facts(project)) + (chat_vendor_budget.facts_block(found) if found else "")
    try:
        reply = ai_chat.ask(system, earlier + [("user", text)])
    except ai_chat.AIUnavailable as problem:
        if not found:
            return _respond(("danger", problem.message))
        reply = chat_vendor_budget.canned_reply(found)

    db.session.add(ChatMessage(user_id=current_user.id, role="user", content=text))
    db.session.add(ChatMessage(user_id=current_user.id, role="assistant", content=reply))
    db.session.flush()
    overflow = _mine().count() - KEPT_MESSAGES
    if overflow > 0:
        old_ids = [row.id for row in _mine().order_by(ChatMessage.created_at, ChatMessage.id).limit(overflow)]
        ChatMessage.query.filter(ChatMessage.id.in_(old_ids)).delete(synchronize_session=False)
    db.session.commit()
    return _respond(ok=True)


@bp.route("/chat/clear", methods=["POST"])
def chat_clear():
    _mine().delete(synchronize_session=False)
    db.session.commit()
    return _respond(("success", "Chat cleared.") if not is_htmx() else None)
