from datetime import timedelta
from decimal import Decimal

import pytest

from app.booking_models import BookingRequest
from app.extensions import db
from app.models import Booking, QuoteRequest, User, VendorProfile, VendorQuote
from app.seed import DEMO_PASSWORD, seed_demo
from app.utils import today_bd

from .conftest import login, logout


DAY = today_bd() + timedelta(days=60)


@pytest.fixture
def demo(app):
    with app.app_context():
        seed_demo()


def vendor_id(app):
    with app.app_context():
        user = User.query.filter_by(email="shapla@ayojon.test").one()
        return VendorProfile.query.filter_by(user_id=user.id).one().id


def as_couple(client):
    logout(client)
    login(client, "couple@ayojon.test", DEMO_PASSWORD)


def as_vendor(client):
    logout(client)
    login(client, "shapla@ayojon.test", DEMO_PASSWORD)


def create_quote_workflow(app, client, revisions=1):
    """Create an accepted availability request and one or more vendor quotations."""
    selected_vendor_id = vendor_id(app)

    # Couple requests availability.
    as_couple(client)
    client.post("/couple/bookings/new", data={
        "vendor_id": str(selected_vendor_id),
        "date": DAY.isoformat(),
        "guests": "300",
        "message": "Please confirm availability for our wedding.",
        "package": "",
    })

    with app.app_context():
        availability = BookingRequest.query.filter_by(
            vendor_id=selected_vendor_id,
            service_date=DAY,
        ).one()
        availability_id = availability.id

    # Vendor confirms availability.
    as_vendor(client)
    client.post(f"/vendor/requests/{availability_id}/accept")

    # Couple requests a quotation.
    as_couple(client)
    client.post(
        f"/couple/quote-requests/new/{selected_vendor_id}",
        data={
            "wedding_date": DAY.isoformat(),
            "guest_count": "300",
            "requirements": "Wedding photography and event coverage.",
        },
    )

    with app.app_context():
        quote_request = QuoteRequest.query.filter_by(
            booking_request_id=availability_id
        ).one()
        quote_request_id = quote_request.id

    # Vendor submits quotation revisions.
    as_vendor(client)
    quote_ids = []

    for revision in range(revisions):
        client.post(
            f"/vendor/quote-requests/{quote_request_id}",
            data={
                "item_description": ["Wedding photography service"],
                "item_quantity": ["1"],
                "item_unit_price": [str(50000 + revision * 5000)],
                "discount": "0",
                "notes": f"Quotation revision {revision + 1}",
                "valid_until": "",
            },
        )

        with app.app_context():
            latest = VendorQuote.query.filter_by(
                request_id=quote_request_id
            ).order_by(VendorQuote.revision.desc()).first()
            assert latest is not None
            quote_ids.append(latest.id)

    return availability_id, quote_request_id, quote_ids


def accept_quote(client, request_id, quote_id):
    as_couple(client)
    return client.post(
        f"/couple/quote-requests/{request_id}",
        data={"action": "accept_quote", "quote_id": str(quote_id)},
    )


def test_quote_request_requires_accepted_availability(app, client, demo):
    selected_vendor_id = vendor_id(app)

    as_couple(client)
    client.post("/couple/bookings/new", data={
        "vendor_id": str(selected_vendor_id),
        "date": DAY.isoformat(),
        "guests": "300",
        "message": "Please confirm availability.",
        "package": "",
    })

    response = client.post(
        f"/couple/quote-requests/new/{selected_vendor_id}",
        data={
            "wedding_date": DAY.isoformat(),
            "guest_count": "300",
            "requirements": "Wedding photography coverage.",
        },
        follow_redirects=True,
    )

    assert b"only after this vendor confirms" in response.data.lower()

    with app.app_context():
        assert QuoteRequest.query.count() == 0


def test_only_latest_quotation_can_be_accepted(app, client, demo):
    _, request_id, quote_ids = create_quote_workflow(
        app, client, revisions=2
    )

    # Attempt to accept the older revision.
    accept_quote(client, request_id, quote_ids[0])

    with app.app_context():
        assert Booking.query.filter_by(request_id=request_id).first() is None
        older = db.session.get(VendorQuote, quote_ids[0])
        latest = db.session.get(VendorQuote, quote_ids[1])
        assert older.status == "offered"
        assert latest.status == "offered"


def test_latest_quote_acceptance_waits_for_vendor_final_approval(
    app, client, demo
):
    availability_id, request_id, quote_ids = create_quote_workflow(app, client)

    accept_quote(client, request_id, quote_ids[0])

    with app.app_context():
        booking = Booking.query.filter_by(request_id=request_id).one()
        booking_id = booking.id
        assert booking.status == "awaiting_vendor"
        assert booking.booking_request_id == availability_id
        assert booking.deposit_amount == booking.agreed_amount * Decimal("0.20")

    # Vendor gives final approval.
    as_vendor(client)
    client.post(
        f"/vendor/quote-requests/{request_id}",
        data={"action": "final_approve"},
    )

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        availability = db.session.get(BookingRequest, availability_id)
        quote_request = db.session.get(QuoteRequest, request_id)

        assert booking.status == "pending_deposit"
        assert availability.status == "accepted"
        assert quote_request.status == "booking_approved"

    # Couple can now open checkout.
    as_couple(client)
    response = client.get(f"/couple/checkout/{booking_id}")
    assert response.status_code == 200


def test_vendor_final_rejection_releases_accepted_date(app, client, demo):
    availability_id, request_id, quote_ids = create_quote_workflow(app, client)

    accept_quote(client, request_id, quote_ids[0])

    with app.app_context():
        booking_id = Booking.query.filter_by(
            request_id=request_id
        ).one().id

    as_vendor(client)
    client.post(
        f"/vendor/quote-requests/{request_id}",
        data={"action": "final_reject"},
    )

    with app.app_context():
        booking = db.session.get(Booking, booking_id)
        availability = db.session.get(BookingRequest, availability_id)
        quote_request = db.session.get(QuoteRequest, request_id)

        assert booking.status == "declined"
        assert availability.status == "cancelled"
        assert quote_request.status == "booking_declined"


def test_couple_can_reject_latest_quotation(app, client, demo):
    _, request_id, quote_ids = create_quote_workflow(
        app, client, revisions=2
    )

    as_couple(client)
    client.post(
        f"/couple/quote-requests/{request_id}",
        data={
            "action": "reject_quote",
            "quote_id": str(quote_ids[1]),
        },
    )

    with app.app_context():
        rejected = db.session.get(VendorQuote, quote_ids[1])
        older = db.session.get(VendorQuote, quote_ids[0])

        assert rejected.status == "rejected"
        assert older.status == "offered"
        assert Booking.query.filter_by(request_id=request_id).first() is None
