"""SSLCOMMERZ hosted checkout API client for Ayojon."""

import os
from decimal import Decimal, InvalidOperation
from urllib.parse import urlparse

import requests


BASE_URL = os.getenv(
    "SSLCOMMERZ_BASE_URL",
    "https://sandbox.sslcommerz.com",
).rstrip("/")

INITIATE_URL = f"{BASE_URL}/gwprocess/v4/api.php"

VALIDATE_URL = (
    f"{BASE_URL}/validator/api/validationserverAPI.php"
)

TIMEOUT = 30


class SSLCOMMERZError(Exception):
    """Raised when an SSLCOMMERZ API operation fails."""


def _credentials():
    store_id = os.getenv("SSLCOMMERZ_STORE_ID", "").strip()
    store_password = os.getenv(
        "SSLCOMMERZ_STORE_PASSWORD", ""
    ).strip()

    if not store_id or not store_password:
        raise SSLCOMMERZError(
            "Missing SSLCOMMERZ credentials. "
            "Set SSLCOMMERZ_STORE_ID and "
            "SSLCOMMERZ_STORE_PASSWORD."
        )

    return store_id, store_password


def _request(method, url, **kwargs):
    try:
        response = requests.request(
            method,
            url,
            timeout=TIMEOUT,
            **kwargs,
        )
        response.raise_for_status()

    except requests.Timeout as exc:
        raise SSLCOMMERZError(
            "SSLCOMMERZ request timed out."
        ) from exc

    except requests.RequestException as exc:
        raise SSLCOMMERZError(
            f"Could not communicate with SSLCOMMERZ: {exc}"
        ) from exc

    try:
        result = response.json()
    except ValueError as exc:
        raise SSLCOMMERZError(
            "SSLCOMMERZ returned an invalid JSON response."
        ) from exc

    if not isinstance(result, dict):
        raise SSLCOMMERZError(
            "Unexpected response from SSLCOMMERZ."
        )

    return result


def create_payment(
    amount,
    tran_id,
    success_url,
    fail_url,
    cancel_url,
    ipn_url,
    customer_name,
    customer_phone,
    customer_email,
):
    """Create a hosted SSLCOMMERZ checkout session."""

    try:
        payment_amount = Decimal(str(amount)).quantize(
            Decimal("0.01")
        )
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise SSLCOMMERZError(
            "Invalid payment amount."
        ) from exc

    if not payment_amount.is_finite():
        raise SSLCOMMERZError("Invalid payment amount.")

    if not Decimal("10.00") <= payment_amount <= Decimal("500000.00"):
        raise SSLCOMMERZError(
            "SSLCOMMERZ sandbox transactions must be "
            "between BDT 10.00 and BDT 500000.00."
        )

    if not tran_id or len(str(tran_id)) > 30:
        raise SSLCOMMERZError(
            "Transaction ID must contain 1–30 characters."
        )

    callback_urls = [
        success_url,
        fail_url,
        cancel_url,
        ipn_url,
    ]

    if not all(
        isinstance(value, str) and value.startswith("https://")
        for value in callback_urls
    ):
        raise SSLCOMMERZError(
            "All payment callback URLs must use public HTTPS."
        )

    if not all([
        customer_name,
        customer_phone,
        customer_email,
    ]):
        raise SSLCOMMERZError(
            "Customer name, phone and email are required."
        )

    store_id, store_password = _credentials()

    payload = {
        "store_id": store_id,
        "store_passwd": store_password,
        "total_amount": f"{payment_amount:.2f}",
        "currency": "BDT",
        "tran_id": str(tran_id),
        "success_url": success_url,
        "fail_url": fail_url,
        "cancel_url": cancel_url,
        "ipn_url": ipn_url,

        "cus_name": str(customer_name)[:100],
        "cus_email": str(customer_email)[:100],
        "cus_phone": str(customer_phone)[:20],
        "cus_add1": "Dhaka",
        "cus_city": "Dhaka",
        "cus_postcode": "1000",
        "cus_country": "Bangladesh",

        "shipping_method": "NO",
        "product_name": "Ayojon Booking Deposit",
        "product_category": "Wedding Services",
        "product_profile": "non-physical-goods",
        "num_of_item": "1",
    }

    result = _request(
        "POST",
        INITIATE_URL,
        data=payload,
        headers={"Accept": "application/json"},
    )

    if str(result.get("status", "")).upper() != "SUCCESS":
        reason = result.get(
            "failedreason",
            "SSLCOMMERZ rejected the checkout request.",
        )
        raise SSLCOMMERZError(str(reason))

    gateway_url = result.get("GatewayPageURL")
    session_key = result.get("sessionkey")

    if not gateway_url or not session_key:
        raise SSLCOMMERZError(
            "SSLCOMMERZ did not return a gateway URL "
            "or session key."
        )

    parsed_url = urlparse(gateway_url)

    if (
        parsed_url.scheme != "https"
        or parsed_url.hostname not in {
            "sandbox.sslcommerz.com",
            "securepay.sslcommerz.com",
        }
    ):
        raise SSLCOMMERZError(
            "SSLCOMMERZ returned an unexpected gateway URL."
        )

    return result


def validate_payment(val_id):
    """Validate a payment directly with SSLCOMMERZ."""

    if not val_id:
        raise SSLCOMMERZError(
            "SSLCOMMERZ validation ID is missing."
        )

    store_id, store_password = _credentials()

    result = _request(
        "GET",
        VALIDATE_URL,
        params={
            "val_id": str(val_id),
            "store_id": store_id,
            "store_passwd": store_password,
            "format": "json",
        },
        headers={"Accept": "application/json"},
    )

    if not isinstance(result.get("status"), str):
        raise SSLCOMMERZError(
            "SSLCOMMERZ validation response has no status."
        )

    return result
