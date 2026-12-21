"""bKash Checkout API client for Ayyojon.

All credentials must be supplied through environment variables.
This module handles gateway communication only; booking/payment
database updates belong in the couple payment routes.
"""

import os
import time
from decimal import Decimal, InvalidOperation

import requests


BASE_URL = os.getenv(
    "BKASH_BASE_URL",
    "https://tokenized.sandbox.bka.sh/v1.2.0-beta/tokenized/checkout",
).rstrip("/")

TOKEN_URL = f"{BASE_URL}/token/grant"
CREATE_URL = f"{BASE_URL}/create"
EXECUTE_URL = f"{BASE_URL}/execute"
STATUS_URL = f"{BASE_URL}/payment/status"

TIMEOUT = 30

_cached_token = None
_token_expires_at = 0


class BkashError(Exception):
    """Raised when a bKash API operation fails."""


def _credentials():
    """Read merchant credentials from environment variables."""
    credentials = {
        "username": os.getenv("BKASH_USERNAME"),
        "password": os.getenv("BKASH_PASSWORD"),
        "app_key": os.getenv("BKASH_APP_KEY"),
        "app_secret": os.getenv("BKASH_APP_SECRET"),
    }

    missing = [key for key, value in credentials.items() if not value]

    if missing:
        raise BkashError(
            "Missing bKash environment variables: "
            + ", ".join(missing)
        )

    return credentials


def _request(url, payload, headers=None):
    """Send a JSON POST request and safely handle gateway errors."""
    request_headers = {
        "Accept": "application/json",
        "Content-Type": "application/json",
    }

    if headers:
        request_headers.update(headers)

    try:
        response = requests.post(
            url,
            json=payload,
            headers=request_headers,
            timeout=TIMEOUT,
        )
        response.raise_for_status()

    except requests.Timeout as exc:
        raise BkashError(
            "bKash request timed out. Check payment status before retrying."
        ) from exc

    except requests.RequestException as exc:
        raise BkashError(
            f"Could not communicate with bKash: {exc}"
        ) from exc

    try:
        result = response.json()
    except ValueError as exc:
        raise BkashError("bKash returned an invalid response.") from exc

    if not isinstance(result, dict):
        raise BkashError("Unexpected response from bKash.")

    if result.get("statusCode") not in (None, "0000", 0):
        raise BkashError(
            result.get("statusMessage", "bKash rejected the request.")
        )

    return result


def get_access_token(force_refresh=False):
    """Get and cache a bKash access token."""
    global _cached_token, _token_expires_at

    if (
        not force_refresh
        and _cached_token
        and time.time() < _token_expires_at
    ):
        return _cached_token

    credentials = _credentials()

    result = _request(
        TOKEN_URL,
        {
            "app_key": credentials["app_key"],
            "app_secret": credentials["app_secret"],
        },
        {
            "username": credentials["username"],
            "password": credentials["password"],
        },
    )

    token = result.get("id_token")

    if not token:
        raise BkashError("bKash did not return an access token.")

    expires_in = int(result.get("expires_in", 3600))

    _cached_token = token
    _token_expires_at = time.time() + max(expires_in - 60, 60)

    return token


def _payment_headers():
    """Build headers for authenticated payment operations."""
    credentials = _credentials()

    return {
        "Authorization": get_access_token(),
        "X-APP-Key": credentials["app_key"],
    }


def create_payment(
    amount,
    invoice_number,
    callback_url,
    payer_reference="Ayyojon",
):
    """Create a hosted bKash checkout payment.

    Returns the gateway response containing paymentID and bkashURL.
    """
    try:
        payment_amount = Decimal(str(amount))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise BkashError("Invalid payment amount.") from exc

    if not payment_amount.is_finite() or payment_amount <= 0:
        raise BkashError("Payment amount must be greater than zero.")

    if not invoice_number or len(str(invoice_number)) > 50:
        raise BkashError("A valid invoice number is required.")

    # Module 4: bKash sends the customer's browser back to this address, so a local
    # http://127.0.0.1 or http://localhost address also works while testing on a laptop.
    if not callback_url or not (
        callback_url.startswith("https://")
        or callback_url.startswith(("http://127.0.0.1", "http://localhost"))
    ):
        raise BkashError("A public HTTPS callback URL is required.")

    payload = {
        "mode": "0011",
        "payerReference": str(payer_reference)[:50],
        "callbackURL": callback_url,
        "amount": format(payment_amount.quantize(Decimal("0.01")), ".2f"),
        "currency": "BDT",
        "intent": "sale",
        "merchantInvoiceNumber": str(invoice_number),
    }

    result = _request(
        CREATE_URL,
        payload,
        _payment_headers(),
    )

    if not result.get("paymentID") or not result.get("bkashURL"):
        raise BkashError("bKash did not return a payment URL.")

    return result


def execute_payment(payment_id):
    """Execute a payment after the customer completes checkout."""
    if not payment_id:
        raise BkashError("Payment ID is required.")

    return _request(
        EXECUTE_URL,
        {"paymentID": str(payment_id)},
        _payment_headers(),
    )


def query_payment(payment_id):
    """Ask bKash for the current status of a payment."""
    if not payment_id:
        raise BkashError("Payment ID is required.")

    return _request(
        STATUS_URL,
        {"paymentID": str(payment_id)},
        _payment_headers(),
    )
