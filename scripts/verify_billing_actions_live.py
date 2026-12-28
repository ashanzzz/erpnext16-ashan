"""Explicitly gated live check for the Jizhong billing lock endpoint.

This check temporarily changes a real billing lock. It is disabled unless the
operator passes both an explicit mutation opt-in and a target period.
"""

from __future__ import annotations

import argparse
import os
import re
from pathlib import Path

import requests
from dotenv import load_dotenv

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

SITE_URL = os.getenv("ERPNEXT_SITE_URL")
TOKEN = os.getenv("ERPNEXT_TOKEN")
LOCK_METHOD = (
    "ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench."
    "jizhong_billing_workbench.toggle_jizhong_billing_lock"
)
DATA_METHOD = (
    "ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench."
    "jizhong_billing_workbench.get_jizhong_billing_data"
)


def parse_args() -> argparse.Namespace:
    """Parse explicit safeguards required for a live billing-state mutation."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--period-month", required=True, help="Billing period to inspect (YYYY-MM)")
    parser.add_argument(
        "--allow-live-billing-lock-mutation",
        action="store_true",
        help="Acknowledge that this check temporarily changes the selected live period lock.",
    )
    return parser.parse_args()


def _request(method: str, payload: dict) -> dict:
    """Send one authenticated billing request and return its message payload."""
    response = requests.post(
        f"{SITE_URL}/api/method/{method}",
        headers={"Authorization": TOKEN},
        json=payload,
        timeout=10,
    )
    response.raise_for_status()
    body = response.json()
    if body.get("exc"):
        raise RuntimeError("ERPNext returned an exception for the live billing check.")
    message = body.get("message")
    if not isinstance(message, dict):
        raise RuntimeError("ERPNext returned an invalid billing response.")
    return message


def get_lock_state(period_month: str) -> int:
    """Read the authoritative current lock state for the selected period."""
    message = _request(DATA_METHOD, {"period_month": period_month})
    if "is_locked" not in message:
        raise RuntimeError("The billing response did not include its lock state.")
    state = int(message["is_locked"])
    if state not in (0, 1):
        raise RuntimeError("ERPNext returned an unsupported billing lock state.")
    return state


def set_lock_state(period_month: str, state: int) -> None:
    """Set the selected period lock through the existing authorized endpoint."""
    _request(LOCK_METHOD, {"period_month": period_month, "lock": state})


def main() -> int:
    """Verify the lock endpoint and restore the original state even on failure."""
    args = parse_args()
    if not args.allow_live_billing_lock_mutation:
        raise SystemExit(
            "This check temporarily changes a live billing lock. Re-run only with "
            "--allow-live-billing-lock-mutation after confirming the target period."
        )
    if not all((SITE_URL, TOKEN)):
        raise SystemExit("Set ERPNEXT_SITE_URL and ERPNEXT_TOKEN in .env before running this live check.")
    if not re.fullmatch(r"\d{4}-(?:0[1-9]|1[0-2])", args.period_month):
        raise SystemExit("--period-month must use YYYY-MM format.")

    previous_lock_state = get_lock_state(args.period_month)
    try:
        set_lock_state(args.period_month, 1)
        if get_lock_state(args.period_month) != 1:
            raise RuntimeError("The selected billing period did not enter the locked state.")
        print("Verified the selected billing period lock endpoint.")
    finally:
        set_lock_state(args.period_month, previous_lock_state)
        restored_lock_state = get_lock_state(args.period_month)
        if restored_lock_state != previous_lock_state:
            raise RuntimeError("The original billing lock state could not be restored.")
    print("Restored the billing period to its original lock state.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
