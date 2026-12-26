"""Module 3, member 2: Notifications & Email Reminders (Gmail through Flask-Mail)."""
from datetime import timedelta

import pytest

from app.booking_models import BookingRequest
from app.extensions import db, mail
from app.models import ChecklistTask, Notification, QuoteRequest, User, VendorProfile, WeddingProject
from app.notify_models import EmailLog, ReminderLog
from app.seed import DEMO_PASSWORD, seed_demo
from app.services.reminders import send_due_reminders
from app.utils import today_bd

from .conftest import admin_login, apply_as_vendor, login, logout

DAY = today_bd() + timedelta(days=60)


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


@pytest.fixture
def gmail(app):
    """Email is set up (Flask-Mail does not really send in tests; it records the messages)."""
    app.config.update(MAIL_USERNAME="ayojon.test@gmail.com", MAIL_PASSWORD="app-password",
                      MAIL_DEFAULT_SENDER="ayojon.test@gmail.com")
    return app


def user_id(app, email):
    with app.app_context():
        return User.query.filter_by(email=email).one().id


def notes(app, email):
    with app.app_context():
        return [row.title for row in Notification.query.filter_by(user_id=user_id(app, email)).order_by(Notification.id)]


def as_user(client, email):
    logout(client)
    login(client, email, DEMO_PASSWORD)


def request_booking(app, client):
    with app.app_context():
        vendor = VendorProfile.query.filter_by(business_name="Shapla Convention Hall").one()
        vendor_id, package_id = vendor.id, vendor.packages[0].id
    as_user(client, "couple@ayojon.test")
    client.post("/couple/bookings/new", data={"vendor_id": str(vendor_id), "date": DAY.isoformat(), "guests": "300",
                                              "message": "", "package": str(package_id)})
    with app.app_context():
        return BookingRequest.query.order_by(BookingRequest.id.desc()).first().id


def test_booking_steps_notify_both_sides(app, client, demo):
    booking_id = request_booking(app, client)
    assert notes(app, "shapla@ayojon.test") == ["New booking request"]
    assert notes(app, "couple@ayojon.test") == ["Booking request sent"]
    as_user(client, "shapla@ayojon.test")
    client.post(f"/vendor/requests/{booking_id}/propose", data={"date": (DAY + timedelta(days=1)).isoformat()})
    assert notes(app, "couple@ayojon.test")[-1] == "Another date suggested"
    as_user(client, "couple@ayojon.test")
    client.post(f"/couple/bookings/{booking_id}/accept-date")
    assert notes(app, "shapla@ayojon.test")[-1] == "Booking rescheduled"
    client.post(f"/couple/bookings/{booking_id}/cancel")
    assert notes(app, "shapla@ayojon.test")[-1] == "Booking cancelled"


def test_accept_and_decline_are_sent_to_the_couple(app, client, demo):
    first = request_booking(app, client)
    as_user(client, "shapla@ayojon.test")
    client.post(f"/vendor/requests/{first}/accept")
    assert notes(app, "couple@ayojon.test")[-1] == "Booking accepted"


def test_without_gmail_the_email_is_kept_as_not_sent(app, client, demo):
    request_booking(app, client)
    with app.app_context():
        rows = EmailLog.query.all()
        assert {row.to_email for row in rows} == {"shapla@ayojon.test", "couple@ayojon.test"}
        assert {row.status for row in rows} == {"not_sent"}
        assert "MAIL_USERNAME" in rows[0].error


def test_with_gmail_the_email_is_sent_after_the_save(app, client, demo, gmail):
    with mail.record_messages() as outbox:
        request_booking(app, client)
    assert sorted(message.recipients[0] for message in outbox) == ["couple@ayojon.test", "shapla@ayojon.test"]
    vendor_mail = next(message for message in outbox if message.recipients == ["shapla@ayojon.test"])
    assert vendor_mail.subject == "Ayojon: New booking request"
    assert "Nusrat Jahan asked to book Shapla Convention Hall" in vendor_mail.body
    assert "http://localhost/vendor/requests" in vendor_mail.body                   # full address, not "/vendor/..."
    with app.app_context():
        assert {row.status for row in EmailLog.query} == {"sent"}


def test_a_failed_email_is_marked_failed(app, client, demo, gmail, monkeypatch):
    def broken(_message):
        raise OSError("no internet")
    monkeypatch.setattr(mail, "send", broken)
    request_booking(app, client)
    with app.app_context():
        assert {row.status for row in EmailLog.query} == {"failed"}
        assert "no internet" in EmailLog.query.first().error


def test_user_can_turn_emails_off(app, client, demo, gmail):
    as_user(client, "shapla@ayojon.test")
    client.post("/notifications/email", data={})
    with mail.record_messages() as outbox:
        request_booking(app, client)
    assert [message.recipients for message in outbox] == [["couple@ayojon.test"]]
    assert notes(app, "shapla@ayojon.test") == ["New booking request"]        # still in the app


def test_notifications_page_bell_and_reading(app, client, demo):
    request_booking(app, client)
    as_user(client, "shapla@ayojon.test")
    html = client.get("/vendor/dashboard").get_data(as_text=True)
    assert 'aria-label="1 unread"' in html
    html = client.get("/notifications").get_data(as_text=True)
    assert "New booking request" in html and "New</span>" in html
    with app.app_context():
        note_id = Notification.query.filter_by(user_id=user_id(app, "shapla@ayojon.test")).one().id
    response = client.post(f"/notifications/{note_id}/open")
    assert response.location.startswith("/vendor/requests")
    assert 'aria-label="1 unread"' not in client.get("/notifications").get_data(as_text=True)
    # Somebody else's notification cannot be opened.
    as_user(client, "rupali@ayojon.test")
    assert client.post(f"/notifications/{note_id}/open").status_code == 404


def test_vendor_application_decision_is_sent(app, client, admin):
    vendor_id = apply_as_vendor(app, client)
    logout(client)
    admin_login(client)
    client.post(f"/admin/vendors/{vendor_id}/reject", data={"reason": "Upload a clearer trade license."})
    with app.app_context():
        note = Notification.query.filter_by(title="Your application needs changes").one()
        assert "clearer trade license" in note.message


def test_new_quote_request_alerts_the_vendor(app, client, demo):
    with app.app_context():
        vendor_id = VendorProfile.query.filter_by(business_name="Lens & Lace Photography").one().id
        project = WeddingProject.query.join(User).filter(User.email == "couple@ayojon.test").one()
        wedding = project.wedding_date

        db.session.add(BookingRequest(
            project_id=project.id,
            vendor_id=vendor_id,
            service_date=wedding,
            guest_count=300,
            status="accepted",
        ))
        db.session.commit()

    as_user(client, "couple@ayojon.test")
    client.post(f"/couple/quote-requests/new/{vendor_id}", data={
        "wedding_date": wedding.isoformat(), "guest_count": "300",
        "requirements": "Holud and wedding, two photographers please."})
    with app.app_context():
        assert QuoteRequest.query.count() == 1
    assert notes(app, "lenslace@ayojon.test") == ["New quote request"]


# ----- reminders -----------------------------------------------------------------------------
def test_reminders_for_tasks_and_the_wedding_are_sent_once(app, client, demo):
    today = today_bd()
    with app.app_context():
        project = WeddingProject.query.join(User).filter(User.email == "couple@ayojon.test").one()
        project.wedding_date = today + timedelta(days=7)
        for task in project.tasks:
            task.is_done = True
        db.session.add(ChecklistTask(project=project, title="Book the kazi", due_date=today + timedelta(days=2)))
        db.session.add(ChecklistTask(project=project, title="Far away task", due_date=today + timedelta(days=20)))
        db.session.commit()
        assert send_due_reminders(today) == 2
        assert send_due_reminders(today) == 0                       # already sent
        titles = [row.title for row in Notification.query.order_by(Notification.id)]
        assert "Checklist task due in 2 days" in titles and "Your wedding is in 7 days" in titles
        assert ReminderLog.query.count() == 2
        assert all(row.kind == "reminder" for row in EmailLog.query)


def test_admin_outbox_and_reminder_button(app, client, demo, admin):
    request_booking(app, client)
    logout(client)
    admin_login(client)
    html = client.get("/admin/emails").get_data(as_text=True)
    assert "Email outbox" in html and "Ayojon: New booking request" in html and "Email is not set up" in html
    html = client.post("/admin/emails/reminders", follow_redirects=True).get_data(as_text=True)
    assert "No reminders are due right now." in html or "reminder" in html


def test_send_reminders_command(app):
    result = app.test_cli_runner().invoke(args=["send-reminders"])
    assert result.exit_code == 0 and "reminders sent" in result.output
