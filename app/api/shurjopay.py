"""ShurjoPay sandbox API client for Ayojon."""

import os

import requests


BASE_URL = os.getenv(
    "SHURJOPAY_BASE_URL",
    "https://sandbox.shurjopayment.com/api",
).rstrip("/")

USERNAME = os.getenv("SHURJOPAY_USERNAME", "sp_sandbox")
PASSWORD = os.getenv("SHURJOPAY_PASSWORD", "pyyk97hu&6u6")
PREFIX = os.getenv("SHURJOPAY_PREFIX", "NOK")
TIMEOUT = 30


class ShurjoPayError(Exception):
    """Raised when a ShurjoPay API operation fails."""


def _post(endpoint, payload, token=None, multipart=False):
    headers = {"Accept": "application/json"}

    if token:
        headers["Authorization"] = f"Bearer {token}"

    try:
        if multipart:
            response = requests.post(
                f"{BASE_URL}/{endpoint}",
                files={
                    key: (None, str(value))
                    for key, value in payload.items()
                },
                headers=headers,
                timeout=TIMEOUT,
            )
        else:
            headers["Content-Type"] = "application/json"
            response = requests.post(
                f"{BASE_URL}/{endpoint}",
                json=payload,
                headers=headers,
                timeout=TIMEOUT,
            )

        response.raise_for_status()
        result = response.json()

    except requests.RequestException as exc:
        raise ShurjoPayError(
            f"Could not communicate with ShurjoPay: {exc}"
        ) from exc
    except ValueError as exc:
        raise ShurjoPayError(
            "ShurjoPay returned an invalid response."
        ) from exc

    if not isinstance(result, (dict, list)):
        raise ShurjoPayError("Unexpected ShurjoPay response.")

    return result


def get_token():
    result = _post(
        "get_token",
        {"username": USERNAME, "password": PASSWORD},
    )

    token = result.get("token")
    store_id = result.get("store_id")

    if not token or not store_id:
        raise ShurjoPayError(
            result.get("message", "ShurjoPay authentication failed.")
        )

    return token, store_id


def create_payment(
    amount,
    order_id,
    return_url,
    cancel_url,
    customer_name,
    customer_phone,
    customer_email,
    client_ip,
):
    token, store_id = get_token()

    payload = {
        "prefix": PREFIX,
        "token": token,
        "store_id": str(store_id),
        "amount": str(amount),
        "order_id": str(order_id),
        "currency": "BDT",
        "return_url": return_url,
        "cancel_url": cancel_url,
        "customer_name": str(customer_name)[:100],
        "customer_address": "Dhaka",
        "customer_email": str(customer_email),
        "customer_phone": str(customer_phone),
        "customer_city": "Dhaka",
        "customer_post_code": "1212",
        "customer_country": "BD",
        "client_ip": client_ip or "127.0.0.1",
    }

    result = _post(
        "secret-pay",
        payload,
        token=token,
        multipart=True,
    )

    if not result.get("checkout_url") or not result.get("sp_order_id"):
        raise ShurjoPayError(
            result.get("message", "ShurjoPay did not return checkout details.")
        )

    return result


def verify_payment(order_id):
    token, _ = get_token()

    result = _post(
        "verification",
        {"order_id": str(order_id)},
        token=token,
    )

    if isinstance(result, list):
        if not result or not isinstance(result[0], dict):
            raise ShurjoPayError(
                "ShurjoPay returned no verification details."
            )
        return result[0]

    return result
