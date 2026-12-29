"""Single source of truth for business Desk landing routes.

This module is intentionally Frappe-independent so hooks.py and boot.py can
share the same routing policy without importing UI or session state.
"""

from __future__ import annotations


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
}


def get_procurement_p2p_flags(raw_flags=None) -> dict[str, bool]:
    """Return merged P2P feature flags with safe False defaults for instant rollback."""
    flags = dict(DEFAULT_PROCUREMENT_P2P_FLAGS)
    if isinstance(raw_flags, dict):
        for key in flags:
            if key in raw_flags:
                val = raw_flags[key]
                if isinstance(val, str):
                    flags[key] = val.strip().lower() in {"1", "true", "yes", "on"}
                else:
                    flags[key] = bool(val)
    return flags


def resolve_procurement_stage_route(stage_key: str, raw_flags=None) -> list[str]:
    """Resolve Desk route parts for one procurement stage based on active P2P feature flags."""
    flags = get_procurement_p2p_flags(raw_flags)
    key = str(stage_key or "").strip().lower()
    mapping = {
        "mr": ["material-request-workbench"],
        "item_to_mr": ["material-request-workbench"],
        "po": ["purchase-order-workbench"] if flags["stage_po_workbench"] else ["procurement-execution-workbench", "mr_to_po"],
        "mr_to_po": ["purchase-order-workbench"] if flags["stage_po_workbench"] else ["procurement-execution-workbench", "mr_to_po"],
        "pr": ["material-receipt-workbench"],
        "po_to_pr": ["material-receipt-workbench"],
        "pi": ["purchase-invoice-center"] if flags["stage_pi_center_split"] else ["procurement-execution-workbench", "pr_to_pi"],
        "pr_to_pi": ["purchase-invoice-center"] if flags["stage_pi_center_split"] else ["procurement-execution-workbench", "pr_to_pi"],
        "rr": ["reimbursement-picker"] if flags["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_rr"],
        "pi_to_rr": ["reimbursement-picker"] if flags["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_rr"],
        "pe": ["payment-entry-workbench"] if flags["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_pay"],
        "pi_to_pay": ["payment-entry-workbench"] if flags["stage_rr_pay_split"] else ["procurement-execution-workbench", "pi_to_pay"],
        "monthly": ["monthly-settlement-picker"],
        "reim": ["reimbursement-picker"],
        "wire": ["wire-transfer-picker"],
        "stock_issue": ["stock-issue-workbench"],
    }
    return list(mapping.get(key, []))
