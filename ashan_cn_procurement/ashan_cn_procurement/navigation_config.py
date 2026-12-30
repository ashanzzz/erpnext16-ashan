"""Single source of truth for business Desk landing routes.

This module is intentionally Frappe-independent so hooks.py and boot.py can
share the same routing policy without importing UI or session state.
"""

from __future__ import annotations

import json
from typing import Any


ROLE_HOME_PAGE = {
    "System Manager": "desk/Workspaces/Home",
    "Administrator": "desk/Workspaces/Home",
    "Purchase User": "desk/Workspaces/Procurement Management",
    "Purchase Manager": "desk/Workspaces/Procurement Management",
    "Stock User": "desk/Workspaces/Stock and Inventory",
    "Stock Manager": "desk/Workspaces/Stock and Inventory",
    "Accounts User": "desk/Workspaces/Accounting and Finance",
    "Accounts Manager": "desk/Workspaces/Accounting and Finance",
    "Oil Card Operator": "desk/oil-card-ledger",
    "Oil Card Manager": "desk/oil-card-ledger",
    "油卡操作员": "desk/oil-card-ledger",
    "油卡管理员": "desk/oil-card-ledger",
    "All": "desk/Workspaces/Home",
}


def resolve_login_home_route(roles, user: str | None = None) -> str:
    """Return the canonical absolute Desk route for a user's role set."""
    role_set = set(roles or [])

    if user == "Administrator" or "System Manager" in role_set or "Administrator" in role_set:
        return "/desk/Workspaces/Home"
    if role_set.intersection({"Purchase User", "Purchase Manager"}):
        return "/desk/Workspaces/Procurement Management"
    if role_set.intersection({"Stock User", "Stock Manager"}):
        return "/desk/Workspaces/Stock and Inventory"
    if role_set.intersection({"Accounts User", "Accounts Manager"}):
        return "/desk/Workspaces/Accounting and Finance"
    if role_set.intersection({"Oil Card Operator", "Oil Card Manager", "油卡操作员", "油卡管理员"}):
        return "/desk/oil-card-ledger"
    return "/desk/Workspaces/Home"


DEFAULT_PROCUREMENT_P2P_FLAGS: dict[str, bool] = {
    "overview_readonly_v2": False,
    "stage_po_workbench": False,
    "stage_gr_return": False,
    "stage_pi_center_split": False,
    "stage_rr_pay_split": False,
    "native_mr": False,
    "native_po": False,
    "native_pr": False,
    "native_pi": False,
    "native_rr": False,
    "native_pe": False,
}


def _parse_flag_payload(raw_flags: Any) -> dict[str, Any]:
    """Parse raw feature flag input from dict or JSON string safely."""
    if isinstance(raw_flags, dict):
        return raw_flags
    if isinstance(raw_flags, str) and raw_flags.strip():
        try:
            parsed = json.loads(raw_flags)
            if isinstance(parsed, dict):
                return parsed
        except Exception:
            return {}
    return {}


def get_procurement_p2p_flags(raw_flags=None) -> dict[str, bool]:
    """Return merged P2P feature flags with safe False defaults for instant rollback."""
    flags = dict(DEFAULT_PROCUREMENT_P2P_FLAGS)
    parsed = _parse_flag_payload(raw_flags)
    for key in flags:
        if key in parsed:
            val = parsed[key]
            if isinstance(val, str):
                flags[key] = val.strip().lower() in {"1", "true", "yes", "on"}
            else:
                flags[key] = bool(val)
    return flags


def get_effective_procurement_p2p_flags() -> dict[str, bool]:
    """Merge default flags -> site config -> DB default without requiring live DB."""
    merged: dict[str, Any] = dict(DEFAULT_PROCUREMENT_P2P_FLAGS)
    try:
        import frappe
    except Exception:
        return get_procurement_p2p_flags(merged)

    conf = getattr(frappe, "conf", None)
    if conf is not None:
        try:
            raw_conf = (
                conf.get("ashan_procurement_p2p_flags")
                if hasattr(conf, "get")
                else getattr(conf, "ashan_procurement_p2p_flags", None)
            )
            merged.update(_parse_flag_payload(raw_conf))
        except Exception:
            pass

    db = getattr(frappe, "db", None)
    if db is not None and callable(getattr(db, "get_default", None)):
        try:
            raw_db = db.get_default("ashan_procurement_p2p_flags")
            merged.update(_parse_flag_payload(raw_db))
        except Exception:
            pass

    return get_procurement_p2p_flags(merged)


def resolve_procurement_stage_route(stage_key: str, raw_flags=None, *, flags=None) -> list[Any]:
    """Resolve Desk route parts for one procurement stage based on active P2P feature flags."""
    resolved = get_procurement_p2p_flags(flags if flags is not None else raw_flags)
    key = str(stage_key or "").strip().lower()
    mapping: dict[str, list[Any]] = {
        "mr": ["List", "Material Request"] if resolved["native_mr"] else ["material-request-workbench"],
        "item_to_mr": ["List", "Material Request"] if resolved["native_mr"] else ["material-request-workbench"],
        "po": (
            ["List", "Purchase Order"]
            if resolved["native_po"]
            else (["purchase-order-workbench"] if resolved["stage_po_workbench"] else ["procurement-execution-workbench", "mr_to_po"])
        ),
        "mr_to_po": (
            ["List", "Purchase Order"]
            if resolved["native_po"]
            else (["purchase-order-workbench"] if resolved["stage_po_workbench"] else ["procurement-execution-workbench", "mr_to_po"])
        ),
        "pr": ["List", "Purchase Receipt"] if resolved["native_pr"] else ["material-receipt-workbench"],
        "po_to_pr": ["List", "Purchase Receipt"] if resolved["native_pr"] else ["material-receipt-workbench"],
        "pi": (
            ["List", "Purchase Invoice"]
            if resolved["native_pi"]
            else (["purchase-invoice-center"] if resolved["stage_pi_center_split"] else ["procurement-execution-workbench", "pr_to_pi"])
        ),
        "pr_to_pi": (
            ["List", "Purchase Invoice"]
            if resolved["native_pi"]
            else (["purchase-invoice-center"] if resolved["stage_pi_center_split"] else ["procurement-execution-workbench", "pr_to_pi"])
        ),
        "rr": (
            ["List", "Reimbursement Request"]
            if resolved["native_rr"]
            else (["reimbursement-picker"] if resolved["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_rr"])
        ),
        "pi_to_rr": (
            ["List", "Reimbursement Request"]
            if resolved["native_rr"]
            else (["reimbursement-picker"] if resolved["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_rr"])
        ),
        "pe": (
            ["List", "Payment Entry", {"payment_type": "Pay"}]
            if resolved["native_pe"]
            else (["payment-entry-workbench"] if resolved["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_pay"])
        ),
        "pi_to_pay": (
            ["List", "Payment Entry", {"payment_type": "Pay"}]
            if resolved["native_pe"]
            else (["payment-entry-workbench"] if resolved["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_pay"])
        ),
        "monthly": ["monthly-settlement-picker"],
        "reim": ["reimbursement-picker"],
        "wire": ["wire-transfer-picker"],
        "stock_issue": ["stock-issue-workbench"],
    }
    return list(mapping.get(key, []))
