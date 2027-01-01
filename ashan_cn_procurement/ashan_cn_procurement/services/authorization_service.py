"""Central, server-side authorization policies for sensitive business flows.

Navigation is intentionally not treated as a security boundary.  Every
whitelisted operation that touches payroll, oil-card, billing, stock or
permission administration must use the checks in this module before it reads
or mutates business data.
"""

from __future__ import annotations

import json
import time
from contextvars import ContextVar
from typing import Any, Iterable

import frappe
from frappe.permissions import setup_custom_perms
from frappe.utils import cint


SYSTEM_ROLES = {"System Manager"}

# Every custom business module has exactly one operating role pair.  System
# Manager remains the platform-wide break-glass administrator and is not a
# third module role.  Older generic ERP roles are deliberately not listed:
# they retain their native ERPNext responsibilities but cannot open or call a
# custom workbench merely because they are in Finance, Purchase or Stock.
MODULE_ACCESS_MODEL = {
    "payroll": {
        "label": "人事薪酬",
        "manager_role": "Payroll Manager",
        "operator_role": "Payroll Operator",
    },
    "oil_card": {
        "label": "油卡与车辆",
        "manager_role": "Oil Card Manager",
        "operator_role": "Oil Card Operator",
    },
    "compliance": {
        "label": "合规与特种设备",
        "manager_role": "Compliance Manager",
        "operator_role": "Compliance Operator",
    },
    "property": {
        "label": "物业与租赁",
        "manager_role": "Property Manager",
        "operator_role": "Property Operator",
    },
    "tax_invoice": {
        "label": "税局发票",
        "manager_role": "Tax Invoice Manager",
        "operator_role": "Tax Invoice Operator",
    },
}

PAYROLL_ACCESS_MATRIX = {
    "read": {"System Manager", "Payroll Manager", "Payroll Operator"},
    "write": {"System Manager", "Payroll Manager", "Payroll Operator"},
    "export": {"System Manager", "Payroll Manager", "Payroll Operator"},
    "lock": {"System Manager", "Payroll Manager"},
    "unlock_request": {"System Manager", "Payroll Manager", "Payroll Operator"},
    "unlock": {"System Manager", "Payroll Manager"},
}

# One server-side state policy shared by payroll services, task aggregation and
# future UI components.  ``permission`` maps to PAYROLL_ACCESS_MATRIX and
# ``audit_fields`` identifies the immutable transition trail on the settlement.
PAYROLL_WORKFLOW_POLICY = {
    "草稿": {
        "next_stage": "已计算",
        "action": "计算薪酬",
        "permission": "write",
        "reason_required": False,
        "audit_fields": ("calculated_by", "calculated_at"),
    },
    "已计算": {
        "next_stage": "凭证核验通过",
        "action": "核验社保、公积金凭证",
        "permission": "write",
        "reason_required": False,
        "audit_fields": ("proof_verified_by", "proof_verified_at", "proof_verification_note"),
    },
    "凭证核验通过": {
        "next_stage": "已封账",
        "action": "最终核定封账",
        "permission": "lock",
        "reason_required": False,
        "audit_fields": ("confirmed_by", "confirmed_date"),
    },
    "已封账": {
        "next_stage": "解锁申请中",
        "action": "申请解锁",
        "permission": "unlock_request",
        "reason_required": True,
        "audit_fields": ("unlock_requested_by", "unlock_requested_at", "unlock_request_reason"),
    },
    "解锁申请中": {
        "next_stage": "已解锁",
        "action": "审批解锁",
        "permission": "unlock",
        "reason_required": True,
        "audit_fields": ("unlocked_by", "unlocked_at", "unlock_reason"),
    },
    "已解锁": {
        "next_stage": "已计算",
        "action": "重新计算薪酬",
        "permission": "write",
        "reason_required": False,
        "audit_fields": ("calculated_by", "calculated_at"),
    },
}

OIL_LEDGER_ACCESS_MATRIX = {
    "read": {
        "System Manager", "Oil Card Manager", "Oil Card Operator",
    },
    "write": {
        "System Manager", "Oil Card Manager", "Oil Card Operator",
    },
    "lock": {
        "System Manager", "Oil Card Manager",
    },
    "unlock_request": {
        "System Manager", "Oil Card Manager", "Oil Card Operator",
    },
    "unlock_approve": {
        "System Manager", "Oil Card Manager",
    },
}

BILL_FOLDING_ROLES = {"System Manager", "Accounts Manager"}

# Canonical Permission Center page metadata catalog (ordered by business domain).
# Actual page list is dynamically queried from tabPage (module = "Ashan CN Procurement",
# excluding "permission-center" and "ui-studio") and enriched with these attributes.
PERMISSION_PAGE_CATALOG: dict[str, dict[str, Any]] = {
    "qifu-billing-workbench": {
        "domain": "财务账单",
        "doctypes": ("Purchase Invoice", "Reimbursement Request", "Payment Entry"),
        "module": None,
        "full_note": "含账单折叠与月结锁定",
    },
    "jizhong-billing-workbench": {
        "domain": "财务账单",
        "doctypes": ("Purchase Invoice", "Reimbursement Request", "Payment Entry"),
        "module": None,
        "full_note": "含账单折叠与月结锁定",
    },
    "reimbursement-picker": {
        "domain": "财务账单",
        "doctypes": ("Reimbursement Request",),
        "module": None,
        "full_note": "含审单、作废与删单",
    },
    "wire-transfer-picker": {
        "domain": "财务账单",
        "doctypes": ("Purchase Invoice", "Payment Entry"),
        "module": None,
        "full_note": "含电汇复核与删单",
    },
    "monthly-settlement-picker": {
        "domain": "采购与报销",
        "doctypes": ("Purchase Receipt",),
        "module": None,
        "full_note": "采购补录，财务核票结算，仓库仅查看收货明细。还需相应原生单据权限。",
    },
    "purchase-invoice-center": {
        "domain": "财务账单",
        "doctypes": ("Purchase Invoice",),
        "module": None,
        "full_note": "含发票反审核与删除",
    },
    "payment-entry-workbench": {
        "domain": "财务账单",
        "doctypes": ("Purchase Invoice", "Payment Entry"),
        "module": None,
        "full_note": "含付款核销与冲销",
    },
    "tax-invoice-center": {
        "domain": "税务",
        "doctypes": ("Tax Invoice", "Tax Invoice Settings"),
        "module": "tax_invoice",
        "full_note": "含规则映射与作废清理",
    },
    "procurement-execution-workbench": {
        "domain": "采购",
        "doctypes": ("Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice"),
        "module": None,
        "full_note": "含合同修改与删单",
    },
    "purchase-order-workbench": {
        "domain": "采购",
        "doctypes": ("Material Request", "Purchase Order"),
        "module": None,
        "full_note": "含采购下单、修改与删单",
    },
    "procurement-flow-overview": {
        "domain": "采购",
        "doctypes": ("Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice"),
        "module": None,
        "full_note": "含全局状态穿透",
    },
    "material-request-workbench": {
        "domain": "采购",
        "doctypes": ("Material Request",),
        "module": None,
        "full_note": "含作废与删除",
    },
    "contract-workbench": {
        "domain": "采购",
        "doctypes": ("Purchase Order", "Procurement Contract"),
        "module": None,
        "full_note": "含合同变更与作废",
    },
    "material-receipt-workbench": {
        "domain": "仓储",
        "doctypes": ("Purchase Order", "Purchase Receipt"),
        "module": None,
        "full_note": "含收货撤销与删单",
    },
    "stock-issue-workbench": {
        "domain": "仓储",
        "doctypes": ("Stock Entry",),
        "module": None,
        "full_note": "含出库撤单与配置",
    },
    "stock-ledger-workbench": {
        "domain": "仓储",
        "doctypes": ("Stock Entry",),
        "module": None,
        "full_note": "含跨月调账与导出",
    },
    "qifu-hr-salary-workbench": {
        "domain": "薪酬",
        "doctypes": ("Ashan Monthly Payroll Settlement", "Ashan Employee Salary Profile", "Ashan Monthly Attendance"),
        "module": "payroll",
        "full_note": "含封账核定与审批解锁",
    },
    "jizhong-hr-salary-workbench": {
        "domain": "薪酬",
        "doctypes": ("Ashan Monthly Payroll Settlement", "Jizhong Employee Salary Profile", "Jizhong Monthly Attendance"),
        "module": "payroll",
        "full_note": "含封账核定与审批解锁",
    },
    "meal-settlement-workbench": {
        "domain": "薪酬/后勤",
        "doctypes": ("Ashan Monthly Meal Settlement",),
        "module": "payroll",
        "full_note": "含餐费月结锁定与解锁",
    },
    "oil-card-ledger": {
        "domain": "车队",
        "doctypes": ("Oil Card", "Oil Card Recharge", "Oil Card Refuel Log"),
        "module": "oil_card",
        "full_note": "含月度核定、解锁与主档调整",
    },
    "vehicle-toll-ledger": {
        "domain": "车队",
        "doctypes": ("Vehicle Toll Monthly Sheet",),
        "module": "oil_card",
        "full_note": "含高速费月结锁定与解锁",
    },
    "property-settlement-workbench": {
        "domain": "物业",
        "doctypes": ("Property Monthly Settlement",),
        "module": "property",
        "full_note": "含水电月结锁定与反审核",
    },
    "lease-settlement-workbench": {
        "domain": "物业",
        "doctypes": ("Property Lease", "Property Monthly Settlement"),
        "module": "property",
        "full_note": "含租赁档案与反审核",
    },
    "monthly-closing-center": {
        "domain": "月结",
        "doctypes": ("Monthly Invoice Closing",),
        "module": "closing",
        "full_note": "含跨模块全局封账与解锁",
    },
    "environmental-management": {
        "domain": "合规",
        "doctypes": ("Environmental Compliance Item",),
        "module": "compliance",
        "full_note": "含环保档案删除与配置",
    },
    "special-equipment-center": {
        "domain": "合规",
        "doctypes": ("Special Equipment",),
        "module": "compliance",
        "full_note": "含设备档案删除与核验",
    },
    "print-template-studio": {
        "domain": "财务/系统",
        "doctypes": ("Ashan Print Template",),
        "module": None,
        "full_note": "含模板发布、删除与还原",
    },
}

EXCLUDED_PERMISSION_CENTER_PAGES = {"permission-center", "ui-studio"}
RESTRICTED_FINANCE_PAGES = {
    "qifu-billing-workbench",
    "jizhong-billing-workbench",
    "reimbursement-picker",
    "wire-transfer-picker",
}
FINANCE_WORKSPACE_PAGES = RESTRICTED_FINANCE_PAGES | {
    "purchase-invoice-center",
    "payment-entry-workbench",
}
TIER_LABELS = {0: "禁止", 1: "只读", 2: "制单+导出", 3: "全权"}

NATIVE_PERMISSION_FLAGS: tuple[str, ...] = (
    "read",
    "select",
    "report",
    "export",
    "print",
    "email",
    "create",
    "write",
    "submit",
    "delete",
    "cancel",
    "amend",
    "lock",
    "if_owner",
)

NATIVE_DOCPERM_FLAGS: tuple[str, ...] = (
    "read",
    "select",
    "report",
    "export",
    "print",
    "email",
    "create",
    "write",
    "submit",
    "delete",
    "cancel",
    "amend",
    "if_owner",
)

_ACTION_TO_NATIVE_FLAG: dict[str, str] = {
    "read": "read",
    "view": "read",
    "list": "read",
    "select": "select",
    "report": "report",
    "export": "export",
    "print": "print",
    "email": "email",
    "create": "create",
    "write": "write",
    "edit": "write",
    "save": "write",
    "operate": "write",
    "calculate": "write",
    "import": "write",
    "unlock_request": "write",
    "submit": "submit",
    "delete": "delete",
    "cancel": "cancel",
    "amend": "amend",
    "lock": "lock",
    "unlock": "lock",
    "unlock_approve": "lock",
    "configure": "lock",
    "fold": "lock",
    "manage": "lock",
}

_LOCKABLE_PAGES: set[str] = {
    "qifu-billing-workbench",
    "jizhong-billing-workbench",
    "tax-invoice-center",
    "payroll-settlement-workbench",
    "qifu-hr-salary-workbench",
    "jizhong-hr-salary-workbench",
    "meal-settlement-workbench",
    "property-settlement-workbench",
    "lease-settlement-workbench",
    "oil-card-ledger",
    "monthly-closing-center",
    "environmental-management",
    "special-equipment-center",
    "print-template-studio",
    "holiday-calendar",
}

_KNOWN_SUBMITTABLE_DOCTYPES: set[str] = {
    "Material Request",
    "Purchase Order",
    "Purchase Receipt",
    "Purchase Invoice",
    "Reimbursement Request",
    "Payment Entry",
    "Journal Entry",
    "Stock Entry",
    "Delivery Note",
    "Procurement Contract",
    "Oil Card Topup",
    "Oil Card Transaction",
}

RESTRICTED_DOC_DOCTYPES: tuple[str, ...] = (
    "Material Request",
    "Purchase Order",
    "Purchase Receipt",
    "Purchase Invoice",
    "Reimbursement Request",
    "Payment Entry",
    "Stock Entry",
    "Delivery Note",
)

P2P_CONFIGURABLE_IF_OWNER_DOCTYPES: tuple[str, ...] = (
    "Purchase Order",
    "Purchase Receipt",
    "Purchase Invoice",
)
P2P_ROLE_IF_OWNER_DEFAULT_KEY = "ashan_p2p_role_if_owner_map"
P2P_USER_IF_OWNER_DEFAULT_KEY = "ashan_p2p_user_if_owner_map"
PROCUREMENT_P2P_FLAGS_DEFAULT_KEY = "ashan_procurement_p2p_flags"
P2P_NATIVE_STAGE_FLAG_KEYS: tuple[str, ...] = (
    "native_mr",
    "native_po",
    "native_pr",
    "native_pi",
    "native_rr",
    "native_pe",
)
PROCUREMENT_P2P_FLAG_KEYS: tuple[str, ...] = (
    "overview_readonly_v2",
    "stage_po_workbench",
    "stage_gr_return",
    "stage_pi_center_split",
    "stage_rr_pay_split",
    *P2P_NATIVE_STAGE_FLAG_KEYS,
)
PROCUREMENT_COMMERCIAL_ROLES: set[str] = {
    "System Manager",
    "Purchase User",
    "Purchase Manager",
    "Accounts User",
    "Accounts Manager",
}
PROCUREMENT_COMMERCIAL_PAGES: set[str] = {
    "procurement-execution-workbench",
    "purchase-order-workbench",
    "purchase-invoice-center",
    "reimbursement-picker",
    "payment-entry-workbench",
    "qifu-billing-workbench",
    "jizhong-billing-workbench",
    "wire-transfer-picker",
}
P2P_DOMAIN_MANAGER_ROLES: dict[str, set[str]] = {
    "Purchase Order": {"Purchase Manager"},
    "Purchase Receipt": {"Stock Manager"},
    "Purchase Invoice": {"Accounts Manager"},
}
P2P_MANAGER_ROLES: set[str] = {
    "Purchase Manager",
    "Stock Manager",
    "Accounts Manager",
}
MR_VIEW_ALL_ROLES: set[str] = {
    "Purchase Manager",
    "Stock Manager",
    "Accounts Manager",
    "Purchase User",
    "Restricted Document Super Viewer",
}
RR_VIEW_ALL_ROLES: set[str] = {
    "Accounts Manager",
    "Accounts User",
    "Restricted Document Super Viewer",
}
P2P_STAGE_PAGES_BY_DOCTYPE: dict[str, tuple[str, ...]] = {
    "Purchase Order": ("purchase-order-workbench", "procurement-execution-workbench"),
    "Purchase Receipt": ("material-receipt-workbench", "procurement-execution-workbench"),
    "Purchase Invoice": ("purchase-invoice-center", "procurement-execution-workbench"),
}

_PAGE_ACTION_REQUIRED_TIER = {
    "read": 1,
    "view": 1,
    "list": 1,
    "select": 1,
    "report": 1,
    "write": 2,
    "create": 2,
    "edit": 2,
    "save": 2,
    "submit": 2,
    "export": 2,
    "print": 2,
    "email": 2,
    "operate": 2,
    "calculate": 2,
    "import": 2,
    "unlock_request": 2,
    "delete": 3,
    "cancel": 3,
    "amend": 3,
    "lock": 3,
    "unlock": 3,
    "unlock_approve": 3,
    "configure": 3,
    "fold": 3,
    "manage": 3,
    "full": 3,
}

_AUDIT_REF_DOCTYPE = "DocType"
_AUDIT_REF_NAME = "Restricted Access Group"
_AUDIT_SUBJECT_PREFIX = "PERMISSION_CENTER:"


def _empty_flags() -> dict[str, int]:
    """Return all 14 permission flags initialized to 0."""
    return {flag: 0 for flag in NATIVE_PERMISSION_FLAGS}


def _tier_int_to_flags(tier_int: int) -> dict[str, int]:
    """Expand a legacy 0-3 scalar tier into its 14-flag permission map."""
    lvl = max(0, min(3, cint(tier_int)))
    flags = _empty_flags()
    if lvl <= 0:
        return flags
    flags["read"] = 1
    flags["select"] = 1
    flags["report"] = 1
    if lvl >= 2:
        flags["export"] = 1
        flags["print"] = 1
        flags["create"] = 1
        flags["write"] = 1
        flags["submit"] = 1
    if lvl >= 3:
        flags["email"] = 1
        flags["delete"] = 1
        flags["cancel"] = 1
        flags["amend"] = 1
        flags["lock"] = 1
    return flags


def _flags_to_tier_int(flags: dict[str, Any] | None) -> int:
    """Summarize a 14-flag permission map into a compatible 0-3 scalar tier."""
    if not isinstance(flags, dict) or not cint(flags.get("read", 0)):
        return 0
    if any(cint(flags.get(k, 0)) for k in ("delete", "cancel", "amend", "lock")):
        return 3
    if any(cint(flags.get(k, 0)) for k in ("create", "write", "submit", "export", "print", "email")):
        return 2
    return 1


def _normalize_flags_dict(raw: Any) -> dict[str, int]:
    """Normalize a 14-flag dict with Frappe permission dependency rules."""
    flags = _empty_flags()
    if not isinstance(raw, dict):
        return flags
    for key in NATIVE_PERMISSION_FLAGS:
        flags[key] = 1 if cint(raw.get(key, 0)) else 0

    if any(
        flags[k]
        for k in (
            "select",
            "report",
            "export",
            "print",
            "email",
            "create",
            "write",
            "submit",
            "delete",
            "cancel",
            "amend",
            "lock",
        )
    ):
        flags["read"] = 1
    if flags["create"] or flags["submit"]:
        flags["write"] = 1
    if flags["amend"]:
        flags["cancel"] = 1
        flags["submit"] = 1
        flags["write"] = 1
        flags["create"] = 1
    if not flags["write"]:
        flags["submit"] = 0
    if not flags["cancel"]:
        flags["amend"] = 0
    if not flags["read"]:
        return _empty_flags()
    return flags


def _resolve_pair_flags(pair: dict[str, Any] | None, tier_key: str) -> dict[str, int]:
    """Resolve explicit 14-flag map or fall back cleanly to legacy scalar tier."""
    if not isinstance(pair, dict):
        return _empty_flags()
    flags_key = f"{tier_key}_flags"
    if isinstance(pair.get(flags_key), dict):
        return _normalize_flags_dict(pair[flags_key])
    return _tier_int_to_flags(cint(pair.get(tier_key, 0)))


def _resolve_group_page_pair(group_perms: dict[str, Any] | None, page_name: str) -> dict[str, Any]:
    """Read a group's page permission pair with safe dual-read inheritance for split P2P pages.

    If a newly split P2P stage page (purchase-order-workbench / payment-entry-workbench)
    is not explicitly present in ``group_perms`` yet, safely inherit from
    ``procurement-execution-workbench`` strictly within the matching business domain
    without modifying or removing legacy keys (preserving instant rollback).
    """
    perms = group_perms if isinstance(group_perms, dict) else {}
    if page_name in perms:
        return perms.get(page_name) or {}

    legacy_pair = perms.get("procurement-execution-workbench")
    if not isinstance(legacy_pair, dict) or not legacy_pair:
        return {}

    if page_name == "purchase-order-workbench":
        is_buyer_group = (
            _resolve_pair_flags(perms.get("material-request-workbench"), "staff")["read"] == 1
            or _resolve_pair_flags(perms.get("material-request-workbench"), "manager")["read"] == 1
            or not any(
                _resolve_pair_flags(perms.get(fp), tier)["read"] == 1
                for fp in RESTRICTED_FINANCE_PAGES
                for tier in ("staff", "manager")
            )
        )
        return legacy_pair if is_buyer_group else {}

    if page_name == "payment-entry-workbench":
        is_finance_group = any(
            _resolve_pair_flags(perms.get(fp), tier)["read"] == 1
            for fp in FINANCE_WORKSPACE_PAGES
            if fp != "payment-entry-workbench"
            for tier in ("staff", "manager")
        )
        return legacy_pair if is_finance_group else {}

    return {}


def _group_allows_confidential_for_tier(group: dict[str, Any], tier_key: str) -> bool:
    """Resolve per-tier restricted-document visibility with legacy fallback."""
    tier = "manager" if str(tier_key or "").strip().lower() == "manager" else "staff"
    split_key = f"allow_confidential_{tier}"
    if split_key in group:
        has_any_split = cint(group.get("allow_confidential_staff", 0)) or cint(
            group.get("allow_confidential_manager", 0)
        )
        if has_any_split or cint(group.get("allow_confidential", 0)) == 0:
            return cint(group.get(split_key, 0)) == 1
    return cint(group.get("allow_confidential", 0)) == 1


def _current_user(user: str | None = None) -> str:
    """Return an explicit user or the active session user."""
    return str(user or frappe.session.user or "Guest")


def _has_system_access(user: str) -> bool:
    """Return whether a user has the deliberate, global administrator scope."""
    if user == "Administrator":
        return True
    return bool(SYSTEM_ROLES & set(frappe.get_roles(user)))


def _assert_system_manager() -> str:
    """Enforce System Manager access for Permission Center endpoints."""
    user = _current_user()
    if user == "Guest" or not _has_system_access(user):
        frappe.throw("权限不足：仅系统管理员可操作权限中心。", frappe.PermissionError)
    return user


def _tier_role_name(group_name: str, tier: str) -> str:
    """Return the canonical Frappe Role / Role Profile name for one group tier."""
    suffix = "管理" if str(tier or "").strip().lower() == "manager" else "员工"
    return f"{str(group_name or '').strip()}-{suffix}"


def _parse_page_permissions_json(raw: Any) -> dict[str, dict[str, Any]]:
    """Parse stored page_permissions_json into normalized {page: {staff, manager, staff_flags, manager_flags}}."""
    if not raw:
        return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else dict(raw)
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    normalized: dict[str, dict[str, Any]] = {}
    for page_name, pair in parsed.items():
        if not isinstance(pair, dict):
            continue
        pname = str(page_name or "").strip()
        if not pname or pname in EXCLUDED_PERMISSION_CENTER_PAGES:
            continue
        staff_flags = _resolve_pair_flags(pair, "staff")
        manager_flags = _resolve_pair_flags(pair, "manager")
        normalized[pname] = {
            "staff": _flags_to_tier_int(staff_flags),
            "manager": _flags_to_tier_int(manager_flags),
            "staff_flags": staff_flags,
            "manager_flags": manager_flags,
        }
    return normalized


def _validate_and_normalize_page_permissions(raw: Any) -> dict[str, dict[str, Any]]:
    """Validate incoming page permission matrix payload (tiers 0-3 or 14-flag dicts)."""
    if raw is None or raw == "":
        return {}
    parsed = frappe.parse_json(raw) if isinstance(raw, str) else raw
    if not isinstance(parsed, dict):
        frappe.throw("页面权限矩阵格式无效。", frappe.ValidationError)
    normalized: dict[str, dict[str, Any]] = {}
    for page_name, pair in parsed.items():
        pname = str(page_name or "").strip()
        if not pname or pname in EXCLUDED_PERMISSION_CENTER_PAGES:
            continue
        if not isinstance(pair, dict):
            frappe.throw(f"页面 {pname} 权限档位格式无效。", frappe.ValidationError)

        entry: dict[str, Any] = {}
        for tier_key in ("staff", "manager"):
            flags_key = f"{tier_key}_flags"
            if flags_key in pair and pair[flags_key] is not None:
                if not isinstance(pair[flags_key], dict):
                    frappe.throw(f"页面 {pname} 的 {flags_key} 格式无效。", frappe.ValidationError)
                flags = _normalize_flags_dict(pair[flags_key])
                entry[flags_key] = flags
                entry[tier_key] = _flags_to_tier_int(flags)
            else:
                raw_val = pair.get(tier_key, 0)
                try:
                    int_val = int(raw_val)
                except (TypeError, ValueError):
                    frappe.throw(f"页面 {pname} 的 {tier_key} 档位必须为 0-3 整数。", frappe.ValidationError)
                if int_val not in {0, 1, 2, 3}:
                    frappe.throw(f"页面 {pname} 的 {tier_key} 档位 {int_val} 超出 0-3 范围。", frappe.ValidationError)
                flags = _tier_int_to_flags(int_val)
                entry[tier_key] = int_val
                entry[flags_key] = flags
        normalized[pname] = entry
    return normalized


def _table_exists_safe(doctype_name: str) -> bool:
    """Check DocType and DB table existence safely during pre-migrate or unit tests."""
    try:
        return bool(frappe.db.exists("DocType", doctype_name) and frappe.db.table_exists(doctype_name))
    except Exception:
        return False


def _has_column_safe(doctype_name: str, fieldname: str) -> bool:
    """Check column existence safely without crashing on mocked DBs."""
    try:
        return bool(frappe.db.has_column(doctype_name, fieldname))
    except Exception:
        return False


def _load_permission_groups_runtime(*, active_only: bool = True) -> list[dict[str, Any]]:
    """Load Restricted Access Group definitions and members safely from DB."""
    if not _table_exists_safe("Restricted Access Group"):
        return []
    has_ext_cols = _has_column_safe("Restricted Access Group", "page_permissions_json")
    has_split_conf_cols = _has_column_safe("Restricted Access Group", "allow_confidential_staff")
    fields = ["name", "group_name", "is_active", "description"]
    if has_ext_cols:
        fields.extend([
            "allow_confidential",
            "mask_stock_amount",
            "manager_role_profile",
            "staff_role_profile",
            "page_permissions_json",
        ])
    if has_split_conf_cols:
        fields.extend(["allow_confidential_staff", "allow_confidential_manager"])
    filters: dict[str, Any] = {"is_active": 1} if active_only else {}
    try:
        groups = frappe.get_all(
            "Restricted Access Group",
            filters=filters,
            fields=fields,
            order_by="group_name asc",
        )
    except Exception:
        return []

    if not groups:
        return []

    group_names = [g["name"] for g in groups]
    member_fields = ["parent", "user", "access_level"]
    if _has_column_safe("Restricted Access Group User", "tier"):
        member_fields.append("tier")
    try:
        member_rows = frappe.get_all(
            "Restricted Access Group User",
            filters={"parent": ["in", group_names], "parenttype": "Restricted Access Group"},
            fields=member_fields,
            order_by="idx asc",
        )
    except Exception:
        member_rows = []

    members_by_group: dict[str, dict[str, str]] = {}
    for row in member_rows:
        parent = str(row.get("parent") or "").strip()
        uid = str(row.get("user") or "").strip()
        if not parent or not uid:
            continue
        raw_tier = str(row.get("tier") or "").strip().lower()
        if raw_tier not in {"staff", "manager"}:
            raw_tier = "manager" if str(row.get("access_level") or "").strip().lower() == "manager" else "staff"
        prev = members_by_group.setdefault(parent, {}).get(uid)
        if prev != "manager":
            members_by_group[parent][uid] = raw_tier

    result: list[dict[str, Any]] = []
    for g in groups:
        gname = str(g.get("group_name") or g.get("name") or "").strip()
        legacy_conf = cint(g.get("allow_confidential", 0))
        if has_split_conf_cols:
            conf_staff = cint(g.get("allow_confidential_staff", 0))
            conf_manager = cint(g.get("allow_confidential_manager", 0))
            if legacy_conf == 1 and not conf_staff and not conf_manager:
                conf_staff = 1
                conf_manager = 1
        else:
            conf_staff = legacy_conf
            conf_manager = legacy_conf
        effective_conf = 1 if (conf_staff or conf_manager) else 0
        result.append({
            "name": g["name"],
            "group_name": gname,
            "is_active": cint(g.get("is_active")),
            "description": str(g.get("description") or ""),
            "allow_confidential": effective_conf,
            "allow_confidential_staff": conf_staff,
            "allow_confidential_manager": conf_manager,
            "mask_stock_amount": cint(g.get("mask_stock_amount", 1)),
            "manager_role_profile": str(g.get("manager_role_profile") or _tier_role_name(gname, "manager")),
            "staff_role_profile": str(g.get("staff_role_profile") or _tier_role_name(gname, "staff")),
            "perms": _parse_page_permissions_json(g.get("page_permissions_json")),
            "member_tiers": members_by_group.get(g["name"], {}),
        })
    return result


def _get_user_role_profile_names(user: str) -> set[str]:
    """Read Role Profile names assigned to a user from tabUser Role Profile."""
    if not _table_exists_safe("User Role Profile"):
        return set()
    try:
        rows = frappe.get_all(
            "User Role Profile",
            filters={"parent": user, "parenttype": "User"},
            pluck="role_profile",
        )
        return {str(r).strip() for r in rows if str(r).strip()}
    except Exception:
        return set()


def _get_user_active_group_memberships(user: str) -> list[dict[str, Any]]:
    """Return active Restricted Access Group records & tier for one user."""
    if not user or user == "Guest":
        return []
    groups = _load_permission_groups_runtime(active_only=True)
    if not groups:
        return []
    user_profiles = _get_user_role_profile_names(user)
    try:
        user_roles = set(frappe.get_roles(user))
    except Exception:
        user_roles = set()

    matched: list[dict[str, Any]] = []
    for g in groups:
        gname = str(g.get("group_name") or g.get("name") or "").strip()
        mgr_prof = g.get("manager_role_profile") or _tier_role_name(gname, "manager")
        stf_prof = g.get("staff_role_profile") or _tier_role_name(gname, "staff")
        mgr_role = _tier_role_name(gname, "manager")
        stf_role = _tier_role_name(gname, "staff")

        tier: str | None = (g.get("member_tiers") or {}).get(user)
        if mgr_prof in user_profiles or mgr_role in user_roles:
            tier = "manager"
        elif tier is None and (stf_prof in user_profiles or stf_role in user_roles):
            tier = "staff"

        if tier in {"staff", "manager"}:
            matched.append({"group": g, "tier": tier})
    return matched


def _all_managed_tier_roles(extra_group_names: Iterable[str] = ()) -> set[str]:
    """Collect all Role/Role Profile names managed by Permission Center groups."""
    managed: set[str] = set()
    for g in _load_permission_groups_runtime(active_only=False):
        gname = g["group_name"]
        managed.add(_tier_role_name(gname, "manager"))
        managed.add(_tier_role_name(gname, "staff"))
        if g.get("manager_role_profile"):
            managed.add(g["manager_role_profile"])
        if g.get("staff_role_profile"):
            managed.add(g["staff_role_profile"])
    for gname in extra_group_names:
        clean = str(gname or "").strip()
        if clean:
            managed.add(_tier_role_name(clean, "manager"))
            managed.add(_tier_role_name(clean, "staff"))
    return managed


def _get_page_baseline_roles(page_name: str, managed_roles: set[str] | None = None) -> set[str]:
    """Read non-Permission-Center baseline roles configured on a Page."""
    if not _table_exists_safe("Page"):
        return set()
    try:
        roles = frappe.get_all(
            "Has Role",
            filters={"parenttype": "Page", "parent": page_name},
            pluck="role",
        )
    except Exception:
        return set()
    excluded = managed_roles if managed_roles is not None else _all_managed_tier_roles()
    return {str(r).strip() for r in roles if str(r).strip() and str(r).strip() not in excluded}


def _get_baseline_page_tier(page_name: str, user: str) -> int:
    """Resolve fallback tier (0..3) from standard/module roles outside Permission Center."""
    if page_name in EXCLUDED_PERMISSION_CENTER_PAGES:
        return 3 if _has_system_access(user) else 0

    roles = set(frappe.get_roles(user))
    catalog_entry = PERMISSION_PAGE_CATALOG.get(page_name, {})
    module_key = catalog_entry.get("module")

    # 1. Custom two-role modules have strict canonical manager/operator pairs.
    if module_key and module_key in MODULE_ACCESS_MODEL:
        role_pair = MODULE_ACCESS_MODEL[module_key]
        if role_pair["manager_role"] in roles:
            return 3
        if role_pair["operator_role"] in roles:
            return 2
        if page_name == "meal-settlement-workbench":
            if roles & {"Accounts Manager", "HR Manager"}:
                return 3
            if "HR User" in roles:
                return 2
        return 0

    if module_key == "closing":
        if roles & {
            "Payroll Manager",
            "Tax Invoice Manager",
            "Property Manager",
            "Oil Card Manager",
            "Compliance Manager",
            "Accounts Manager",
            "HR Manager",
        }:
            return 3
        if roles & {
            "Payroll Operator",
            "Tax Invoice Operator",
            "Property Operator",
            "Oil Card Operator",
            "Compliance Operator",
            "Accounts User",
            "HR User",
        }:
            return 2
        return 0

    if page_name == _MONTHLY_PAGE:
        if not roles.intersection(_get_page_baseline_roles(page_name)):
            return 0
        if roles & _MONTHLY_BUYERS:
            return 2
        return 1 if roles & (_MONTHLY_FINANCE | {"Stock User", "Stock Manager"}) else 0

    # 2. The 4 restricted financial workbenches + split payment page strictly exclude Purchase/Stock roles.
    if page_name in RESTRICTED_FINANCE_PAGES or page_name == "payment-entry-workbench":
        if "Accounts Manager" in roles:
            return 3
        if "Accounts User" in roles:
            return 2
        return 0

    if page_name == "purchase-order-workbench":
        if "Purchase Manager" in roles:
            return 3
        if "Purchase User" in roles:
            return 2
        return 0

    if page_name == "print-template-studio":
        return 3 if "Accounts Manager" in roles else 0

    # 3. Remaining ERPNext/Procurement/Stock pages fall back safely to Page.roles.
    page_roles = _get_page_baseline_roles(page_name)
    matched = (roles & page_roles) - {"Guest"}
    if matched:
        manager_roles = {
            "Accounts Manager", "Purchase Manager", "Stock Manager",
            "Payroll Manager", "Oil Card Manager", "Property Manager",
            "Compliance Manager", "Tax Invoice Manager", "HR Manager",
        }
        operator_roles = {
            "Accounts User", "Purchase User", "Stock User",
            "Payroll Operator", "Oil Card Operator", "Property Operator",
            "Compliance Operator", "Tax Invoice Operator", "HR User",
        }
        if matched & manager_roles:
            return 3
        if matched & operator_roles:
            return 2
        if matched == {"Desk User"} or matched == {"All"}:
            return 1
        return 2

    if "All" in page_roles and user != "Guest":
        return 1
    return 0


_MONTHLY_PAGE = "monthly-settlement-picker"
_MONTHLY_BUYERS = {"Purchase User", "Purchase Manager"}
_MONTHLY_FINANCE = {"Accounts User", "Accounts Manager"}
# Only the bounded name lookup for the quantity-only receipt projection may select these IDs.
_receipt_name_lookup = ContextVar("ashan_monthly_receipt_name_lookup", default=None)


def _monthly_duties(user: str) -> tuple[bool, bool]:
    """Distinguish business duties from generic page tiers and broad DocPerm grants."""
    if _has_system_access(user):
        return True, True
    roles = set(frappe.get_roles(user))
    return bool(roles & _MONTHLY_BUYERS), bool(roles & _MONTHLY_FINANCE)


def _monthly_page_flags(user: str, granted: dict[str, int]) -> dict[str, int]:
    """Limit the existing page grant to actual receipt actions, including in the sandbox."""
    if not granted.get("read") or not frappe.has_permission("Purchase Receipt", "read", user=user):
        return _empty_flags()
    buyer, finance = _monthly_duties(user)
    if not buyer and not finance and not set(frappe.get_roles(user)) & {"Stock User", "Stock Manager"}:
        return _empty_flags()
    flags = _tier_int_to_flags(1)
    flags["if_owner"] = cint(granted.get("if_owner"))
    if (buyer and granted.get("create") and granted.get("submit")
            and frappe.has_permission("Item", "read", user=user)
            and all(frappe.has_permission(dt, op, user=user)
                    for dt in ("Purchase Order", "Purchase Receipt") for op in ("create", "submit"))):
        flags.update(create=1, write=1, submit=1)
    return flags


def monthly_purchase_access() -> dict[str, bool]:
    """Resolve the current caller's monthly purchasing capabilities without granting roles."""
    user = _current_user()
    flags = get_user_page_flags(_MONTHLY_PAGE, user)
    buyer, finance = _monthly_duties(user)
    read = bool(flags["read"] and frappe.has_permission("Purchase Receipt", "read"))
    create = bool(read and buyer and flags["create"] and flags["submit"])
    invoice = bool(read and finance and all(frappe.has_permission("Purchase Invoice", op)
                                          for op in ("read", "create", "write", "submit")))
    return {
        "can_read": read,
        "receipt_only": not (read and (buyer or finance)),
        "can_create_receipt": create,
        "can_invoice": invoice,
        "can_auto_invoice": bool(create and invoice),
        "can_auto_issue_stock": bool(create and all(frappe.has_permission("Stock Entry", op)
                                                   for op in ("create", "submit"))),
        "owner_only": bool(flags.get("if_owner")),
    }


def monthly_receipt_names(names: Iterable[str]) -> set[str]:
    """Return only IDs for the read-only receipt view with all normal row restrictions applied."""
    from ashan_cn_procurement.services.permission_query_service import permitted_document_names

    assert_page_access(_MONTHLY_PAGE, "read")
    candidates = tuple(dict.fromkeys(str(name) for name in names if name))
    if not candidates:
        return set()
    token = _receipt_name_lookup.set((_current_user(), candidates))
    try:
        return permitted_document_names("Purchase Receipt", candidates)
    finally:
        _receipt_name_lookup.reset(token)


_MONTHLY_SOURCES = (("purchase_receipt", "Purchase Receipt"), ("purchase_order", "Purchase Order"))


def _has_monthly_invoice_source(doc: Any) -> bool:
    """Check source documents even for historical invoices tagged as ordinary purchases."""
    for field, parent in _MONTHLY_SOURCES:
        names = {row.get(field) for row in (doc.get("items") or []) if row.get(field)}
        if names and _has_column_safe(parent, "custom_biz_mode") and frappe.db.exists(
            parent, {"name": ["in", sorted(names)], "custom_biz_mode": "月结补录"}
        ):
            return True
    return False


def assert_invoice_sources_readable(names: Iterable[str]) -> None:
    """Require the whole selection to be visible, including mixed and historical sources."""
    from ashan_cn_procurement.services.permission_query_service import permitted_document_names

    requested = {str(name).strip() for name in names if name}
    if requested and permitted_document_names("Purchase Invoice", requested) != requested:
        frappe.throw("所选发票中有不可用的来源，请重新选择。", frappe.PermissionError)


def _monthly_full_document_allowed(doctype: str, user: str) -> bool:
    """The warehouse view receives quantities, never the full commercial document."""
    buyer, finance = _monthly_duties(user)
    if doctype == "Purchase Invoice":
        return finance
    return buyer or finance


def get_user_page_flags(page_name: str, user: str | None = None) -> dict[str, int]:
    """Return effective 14 native permission flags for a user on one workbench page."""
    user = _current_user(user)
    if not user or user == "Guest":
        return _empty_flags()
    if _has_system_access(user):
        if page_name == _MONTHLY_PAGE:
            return _monthly_page_flags(user, _tier_int_to_flags(3))
        return _tier_int_to_flags(3)

    page_name = str(page_name or "").strip()
    if not page_name or page_name in EXCLUDED_PERMISSION_CENTER_PAGES:
        return _empty_flags()

    baseline_tier = _get_baseline_page_tier(page_name, user)
    merged = _tier_int_to_flags(baseline_tier)
    has_unrestricted_grant = baseline_tier > 0
    saw_group_read = False
    all_group_grants_if_owner = True

    for membership in _get_user_active_group_memberships(user):
        pair = _resolve_group_page_pair(membership["group"]["perms"], page_name)
        gflags = _resolve_pair_flags(pair, membership["tier"])
        if not gflags["read"]:
            continue
        saw_group_read = True
        if not gflags["if_owner"]:
            has_unrestricted_grant = True
            all_group_grants_if_owner = False
        for key in NATIVE_PERMISSION_FLAGS:
            if key != "if_owner" and gflags[key]:
                merged[key] = 1

    if merged["read"] and saw_group_read and not has_unrestricted_grant and all_group_grants_if_owner:
        merged["if_owner"] = 1
    else:
        merged["if_owner"] = 0
    if page_name == _MONTHLY_PAGE:
        return _monthly_page_flags(user, merged)
    return merged


def get_user_all_page_capabilities(user: str | None = None) -> dict[str, dict[str, int]]:
    """Return {page_name: flags_dict} across all registered pages for client button gating."""
    user = _current_user(user)
    if not user or user == "Guest":
        return {}
    return {
        pname: get_user_page_flags(pname, user=user)
        for pname in PERMISSION_PAGE_CATALOG
        if pname not in EXCLUDED_PERMISSION_CENTER_PAGES
    }


def get_user_page_tier(page_name: str, user: str | None = None) -> int:
    """Return effective tier (0=none, 1=read, 2=operate/export, 3=full) for a page."""
    return _flags_to_tier_int(get_user_page_flags(page_name, user=user))


def _resolve_effective_page_flags(page_name: str, user: str | None = None) -> dict[str, int]:
    """Resolve 14 flags while respecting tests that patch only get_user_page_tier."""
    flags = get_user_page_flags(page_name, user=user)
    derived_tier = _flags_to_tier_int(flags)
    actual_tier = get_user_page_tier(page_name, user=user)
    if actual_tier != derived_tier:
        return _tier_int_to_flags(actual_tier)
    return flags


def can_access_page(page_name: str, action: str = "read", user: str | None = None) -> bool:
    """Return whether a user has sufficient permission on a workbench page for an action."""
    action_key = str(action or "read").strip().lower()
    if action_key == "full":
        flags = _resolve_effective_page_flags(page_name, user=user)
        return any(cint(flags.get(k, 0)) for k in ("delete", "cancel", "amend", "lock"))
    flag_key = _ACTION_TO_NATIVE_FLAG.get(action_key)
    if flag_key is None:
        return False
    return bool(_resolve_effective_page_flags(page_name, user=user).get(flag_key, 0))


def assert_page_access(page_name: str, action: str = "read", user: str | None = None) -> None:
    """Raise frappe.PermissionError when user lacks page permission for the requested action."""
    user = _current_user(user)
    action_key = str(action or "read").strip().lower()
    if action_key not in _PAGE_ACTION_REQUIRED_TIER:
        frappe.throw(f"未知的页面授权动作：{action_key}", frappe.PermissionError)
    if not can_access_page(page_name, action_key, user=user):
        frappe.throw(
            f"权限不足：当前账号不具备页面【{page_name}】的【{action_key}】权限。",
            frappe.PermissionError,
        )


def should_mask_stock_amounts(user: str | None = None) -> bool:
    """Return True when stock unit price and amount fields must be stripped for user."""
    user = _current_user(user)
    if not user or user == "Guest":
        return True
    if _has_system_access(user):
        return False

    stock_page_groups = [
        m["group"]
        for m in _get_user_active_group_memberships(user)
        if _resolve_pair_flags(
            m["group"]["perms"].get("stock-ledger-workbench"), m["tier"]
        )["read"]
    ]
    if stock_page_groups:
        return not any(cint(g.get("mask_stock_amount", 1)) == 0 for g in stock_page_groups)

    roles = set(frappe.get_roles(user))
    if roles & {"Accounts Manager", "Accounts User"}:
        return False
    if roles & {"Stock Manager", "Stock User", "Purchase Manager", "Purchase User"}:
        return True
    return True


def can_view_procurement_commercial_info(user: str | None = None) -> bool:
    """Return True when user may view supplier, rate, and amount fields in P2P flows."""
    user = _current_user(user)
    if not user or user == "Guest":
        return False
    if _has_system_access(user):
        return True
    roles = set(frappe.get_roles(user))
    if roles & PROCUREMENT_COMMERCIAL_ROLES:
        return True
    for membership in _get_user_active_group_memberships(user):
        perms = membership["group"].get("perms") or {}
        tier = membership["tier"]
        for pname in PROCUREMENT_COMMERCIAL_PAGES:
            pair = _resolve_group_page_pair(perms, pname)
            if _resolve_pair_flags(pair, tier).get("read"):
                return True
    return False


def can_view_all_mr(user: str | None = None) -> bool:
    """Return True when user may view company-wide Material Requests instead of owner-only."""
    user = _current_user(user)
    if not user or user == "Guest":
        return False
    if _has_system_access(user):
        return True
    roles = set(frappe.get_roles(user))
    if roles & MR_VIEW_ALL_ROLES:
        return True
    for membership in _get_user_active_group_memberships(user):
        pair = _resolve_group_page_pair(membership["group"].get("perms"), "material-request-workbench")
        flags = _resolve_pair_flags(pair, membership["tier"])
        if flags.get("read") and not flags.get("if_owner"):
            return True
    return False


def can_view_all_rr(user: str | None = None) -> bool:
    """Return True when user may view company-wide Reimbursement Requests instead of owner-only."""
    user = _current_user(user)
    if not user or user == "Guest":
        return False
    if _has_system_access(user):
        return True
    roles = set(frappe.get_roles(user))
    if roles & RR_VIEW_ALL_ROLES:
        return True
    for membership in _get_user_active_group_memberships(user):
        pair = _resolve_group_page_pair(membership["group"].get("perms"), "reimbursement-picker")
        flags = _resolve_pair_flags(pair, membership["tier"])
        if flags.get("read") and not flags.get("if_owner"):
            return True
    return False


def _normalize_p2p_if_owner_doctypes(raw: Any, *, strict: bool = False) -> list[str]:
    """Normalize a list/JSON/string of P2P configurable DocTypes."""
    if raw is None or raw == "":
        return []
    items: Any = raw
    if isinstance(raw, str):
        stripped = raw.strip()
        if not stripped:
            return []
        if stripped.startswith("["):
            try:
                items = frappe.parse_json(stripped)
            except Exception:
                if strict:
                    frappe.throw("单据列表格式无效。", frappe.ValidationError)
                return []
        else:
            items = [stripped]
    if not isinstance(items, (list, tuple, set)):
        if strict:
            frappe.throw("单据列表格式无效。", frappe.ValidationError)
        return []
    selected: set[str] = set()
    for item in items:
        dt = str(item or "").strip()
        if not dt:
            continue
        if dt not in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES:
            if strict:
                frappe.throw(f"不支持按角色/用户配置仅看本人的单据类型：{dt}", frappe.ValidationError)
            continue
        selected.add(dt)
    return [dt for dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES if dt in selected]


def _load_p2p_if_owner_map(default_key: str) -> dict[str, list[str]]:
    """Safely read stored {target: [doctype, ...]} if_owner override mapping."""
    if not getattr(frappe, "db", None):
        return {}
    try:
        raw = frappe.db.get_default(default_key)
    except Exception:
        return {}
    if not raw:
        return {}
    try:
        parsed = json.loads(raw) if isinstance(raw, str) else raw
    except Exception:
        return {}
    if not isinstance(parsed, dict):
        return {}
    cleaned: dict[str, list[str]] = {}
    for target, doctypes in parsed.items():
        tname = str(target or "").strip()
        if not tname:
            continue
        norm_dts = _normalize_p2p_if_owner_doctypes(doctypes, strict=False)
        if norm_dts:
            cleaned[tname] = norm_dts
    return cleaned


def _save_p2p_if_owner_map(default_key: str, data: dict[str, list[str]]) -> dict[str, list[str]]:
    """Persist normalized {target: [doctype, ...]} mapping in frappe default."""
    cleaned: dict[str, list[str]] = {}
    for target, doctypes in (data or {}).items():
        tname = str(target or "").strip()
        if not tname:
            continue
        norm_dts = _normalize_p2p_if_owner_doctypes(doctypes, strict=False)
        if norm_dts:
            cleaned[tname] = norm_dts
    frappe.db.set_default(default_key, json.dumps(cleaned, ensure_ascii=False, sort_keys=True))
    return cleaned


def is_p2p_owner_only(doctype: str, user: str | None = None) -> bool:
    """Return True when PO/PR/PI must be strictly restricted to owner == user (AND semantics)."""
    dt = str(doctype or "").strip()
    if dt not in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES:
        return False
    user = _current_user(user)
    if _has_system_access(user):
        return False
    if not user or user == "Guest":
        return True

    user_map = _load_p2p_if_owner_map(P2P_USER_IF_OWNER_DEFAULT_KEY)
    if dt in (user_map.get(user) or []):
        return True

    roles = set(frappe.get_roles(user))
    role_map = _load_p2p_if_owner_map(P2P_ROLE_IF_OWNER_DEFAULT_KEY)
    domain_manager_roles = P2P_DOMAIN_MANAGER_ROLES.get(dt, set())
    held_manager_roles = roles & domain_manager_roles
    if held_manager_roles:
        if any(dt in (role_map.get(r) or []) for r in held_manager_roles):
            return True
        return False

    if any(dt in (role_map.get(r) or []) for r in roles):
        return True

    for membership in _get_user_active_group_memberships(user):
        perms = membership["group"].get("perms") or {}
        tier = membership["tier"]
        for pname in P2P_STAGE_PAGES_BY_DOCTYPE.get(dt, ()):
            gflags = _resolve_pair_flags(_resolve_group_page_pair(perms, pname), tier)
            if gflags.get("read") and gflags.get("if_owner"):
                return True

    return False


def ensure_p2p_baseline_permissions() -> None:
    """Idempotently grant Desk User baseline Custom DocPerm on MR, RR, Item, and Warehouse."""
    if not _table_exists_safe("DocType") or not _table_exists_safe("Custom DocPerm"):
        return

    owner_rw_vals = {
        "read": 1,
        "select": 1,
        "create": 1,
        "write": 1,
        "submit": 1,
        "print": 1,
        "export": 1,
        "if_owner": 1,
        "delete": 0,
        "cancel": 0,
        "amend": 0,
    }
    readonly_vals = {
        "read": 1,
        "select": 1,
        "create": 0,
        "write": 0,
        "submit": 0,
        "print": 0,
        "export": 0,
        "delete": 0,
        "cancel": 0,
        "amend": 0,
        "if_owner": 0,
    }
    baseline_targets = (
        ("Material Request", owner_rw_vals),
        ("Reimbursement Request", owner_rw_vals),
        ("Item", readonly_vals),
        ("Warehouse", readonly_vals),
    )

    for dt, target_vals in baseline_targets:
        if not frappe.db.exists("DocType", dt):
            continue
        if not frappe.db.exists("Custom DocPerm", {"parent": dt}):
            setup_custom_perms(dt)

        existing_name = frappe.db.get_value(
            "Custom DocPerm",
            {"parent": dt, "role": "Desk User", "permlevel": 0},
            "name",
        )
        changed = False
        if existing_name:
            dp_doc = frappe.get_doc("Custom DocPerm", existing_name)
            if any(cint(dp_doc.get(k)) != v for k, v in target_vals.items()):
                dp_doc.update(target_vals)
                dp_doc.save()
                changed = True
        else:
            dp_doc = frappe.new_doc("Custom DocPerm")
            dp_doc.parent = dt
            dp_doc.parenttype = "DocType"
            dp_doc.parentfield = "permissions"
            dp_doc.role = "Desk User"
            dp_doc.permlevel = 0
            dp_doc.update(target_vals)
            dp_doc.insert()
            changed = True

        if changed:
            frappe.clear_cache(doctype=dt)


def _is_payment_entry_linked_restricted(doc: Any) -> bool:
    """Return True when a Payment Entry references a restricted PI or RR."""
    if not doc:
        return False
    for row in doc.get("references") or []:
        ref_dt = str(row.get("reference_doctype") or row.get("voucher_type") or "").strip()
        ref_nm = str(row.get("reference_name") or row.get("voucher_no") or "").strip()
        if ref_dt in RESTRICTED_DOC_DOCTYPES and _doc_or_linked_item_is_restricted(ref_dt, ref_nm):
            return True
    ref_no = str(doc.get("reference_no") or "").strip()
    if ref_no and _doc_or_linked_item_is_restricted("Reimbursement Request", ref_no):
        return True
    linked_rr = doc.get("custom_reimbursement_request") or doc.get("reimbursement_request")
    if linked_rr and _doc_or_linked_item_is_restricted("Reimbursement Request", linked_rr):
        return True
    return False


def can_view_confidential_expenses(user: str | None = None) -> bool:
    """Return True when user is allowed to view confidential expenses and restricted docs."""
    user = _current_user(user)
    if not user or user == "Guest":
        return False
    roles = set(frappe.get_roles(user))
    if user == "Administrator" or bool(roles & {"System Manager", "Restricted Document Super Viewer"}):
        return True

    memberships = _get_user_active_group_memberships(user)
    if memberships:
        return any(_group_allows_confidential_for_tier(m["group"], m["tier"]) for m in memberships)

    return bool(roles & {"Accounts Manager", "Accounts User"})


def can_edit_restricted_doc_flag(user: str | None = None) -> bool:
    """Return whether the user may view or toggle custom_is_restricted_doc on documents."""
    return can_view_confidential_expenses(user)


def restricted_doc_permission_query_conditions(user: str | None = None, doctype: str | None = None) -> str:
    """Frappe permission_query_conditions hook isolating restricted docs, items, and if_owner."""
    user = _current_user(user)
    dt = str(doctype or "").strip()
    conditions: list[str] = []

    if not can_view_confidential_expenses(user):
        if dt == "Item":
            if _has_column_safe("Item", "custom_is_restricted_item"):
                conditions.append("COALESCE(`tabItem`.custom_is_restricted_item, 0) = 0")
        elif dt in RESTRICTED_DOC_DOCTYPES and _has_column_safe(dt, "custom_is_restricted_doc"):
            conditions.append(f"COALESCE(`tab{dt}`.custom_is_restricted_doc, 0) = 0")

        if dt == "Payment Entry":
            if _table_exists_safe("Payment Entry Reference") and _has_column_safe("Purchase Invoice", "custom_is_restricted_doc"):
                conditions.append(
                    "NOT EXISTS ("
                    "SELECT 1 FROM `tabPayment Entry Reference` per "
                    "INNER JOIN `tabPurchase Invoice` pi ON pi.name = per.reference_name "
                    "WHERE per.parent = `tabPayment Entry`.name "
                    "AND per.reference_doctype = 'Purchase Invoice' "
                    "AND COALESCE(pi.custom_is_restricted_doc, 0) = 1"
                    ")"
                )
            if _table_exists_safe("Payment Entry Reference") and _has_column_safe("Reimbursement Request", "custom_is_restricted_doc"):
                conditions.append(
                    "NOT EXISTS ("
                    "SELECT 1 FROM `tabPayment Entry Reference` per "
                    "INNER JOIN `tabReimbursement Request` rr ON rr.name = per.reference_name "
                    "WHERE per.parent = `tabPayment Entry`.name "
                    "AND per.reference_doctype = 'Reimbursement Request' "
                    "AND COALESCE(rr.custom_is_restricted_doc, 0) = 1"
                    ")"
                )
            if _has_column_safe("Reimbursement Request", "custom_is_restricted_doc"):
                conditions.append(
                    "NOT EXISTS ("
                    "SELECT 1 FROM `tabReimbursement Request` rr "
                    "WHERE rr.name = `tabPayment Entry`.reference_no "
                    "AND COALESCE(rr.custom_is_restricted_doc, 0) = 1"
                    ")"
                )

    if dt == "Material Request" and not can_view_all_mr(user):
        conditions.append(f"`tabMaterial Request`.owner = {frappe.db.escape(user)}")
    elif dt == "Reimbursement Request" and not can_view_all_rr(user):
        conditions.append(f"`tabReimbursement Request`.owner = {frappe.db.escape(user)}")
    elif dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES and is_p2p_owner_only(dt, user):
        conditions.append(f"`tab{dt}`.owner = {frappe.db.escape(user)}")

    if dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES and not _monthly_full_document_allowed(dt, user):
        if _has_column_safe(dt, "custom_biz_mode"):
            mode_filter = f"COALESCE(`tab{dt}`.custom_biz_mode, '') != '月结补录'"
            lookup = _receipt_name_lookup.get() if dt == "Purchase Receipt" else None
            if lookup and lookup[0] == user:
                permitted = ", ".join(frappe.db.escape(name) for name in lookup[1])
                mode_filter = f"({mode_filter} OR `tabPurchase Receipt`.name IN ({permitted}))"
            conditions.append(mode_filter)
        if dt == "Purchase Invoice":
            for field, parent in _MONTHLY_SOURCES:
                if _has_column_safe(parent, "custom_biz_mode"):
                    conditions.append(
                        "NOT EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` mi "
                        f"INNER JOIN `tab{parent}` ms ON ms.name = mi.{field} "
                        "WHERE mi.parent = `tabPurchase Invoice`.name AND ms.custom_biz_mode = '月结补录')"
                    )
    return " AND ".join(conditions)


def has_restricted_doc_permission(doc: Any, ptype: str | None = None, user: str | None = None, debug: bool = False) -> bool:
    """Frappe has_permission hook blocking restricted records and enforcing if_owner isolation."""
    user = _current_user(user)
    dt = str(getattr(doc, "doctype", None) or (doc.get("doctype") if isinstance(doc, dict) else "") or "").strip()
    if not dt and isinstance(doc, str):
        dt = doc.strip()
        doc = None

    if dt == "Purchase Invoice" and doc and not _monthly_duties(user)[1] and _has_monthly_invoice_source(doc):
        return False
    if dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES and doc and doc.get("custom_biz_mode") == "月结补录":
        if not _monthly_full_document_allowed(dt, user):
            return False
        if dt != "Purchase Invoice" and ptype in {"create", "write", "submit", "cancel", "delete", "amend"}:
            if not _monthly_duties(user)[0] and not _has_system_access(user):
                return False

    if not can_view_confidential_expenses(user) and doc:
        is_restricted = cint(doc.get("custom_is_restricted_doc") or 0) == 1
        if dt == "Item":
            is_restricted = is_restricted or cint(doc.get("custom_is_restricted_item") or 0) == 1
        elif dt == "Payment Entry" and not is_restricted:
            is_restricted = _is_payment_entry_linked_restricted(doc)
        if is_restricted:
            return False

    owner_restricted = False
    if dt == "Material Request" and not can_view_all_mr(user):
        owner_restricted = True
    elif dt == "Reimbursement Request" and not can_view_all_rr(user):
        owner_restricted = True
    elif dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES and is_p2p_owner_only(dt, user):
        owner_restricted = True

    if owner_restricted and doc:
        is_create = str(ptype or "").strip().lower() == "create"
        is_new_doc = callable(getattr(doc, "is_new", None)) and doc.is_new()
        owner = str(doc.get("owner") or "").strip()
        if is_create and (is_new_doc or not owner):
            if owner and owner != user:
                return False
        elif owner != user:
            return False

    return True


def _doc_or_linked_item_is_restricted(doctype: str, name: str | None, fieldname: str = "custom_is_restricted_doc") -> bool:
    """Safely inspect whether a referenced document or item carries a restriction marker."""
    docname = str(name or "").strip()
    if not docname or not _has_column_safe(doctype, fieldname):
        return False
    try:
        return cint(frappe.db.get_value(doctype, docname, fieldname) or 0) == 1
    except Exception:
        return False


def inherit_restricted_doc_flag(doc: Any, method: str | None = None) -> None:
    """Propagate custom_is_restricted_doc downstream and guard against unauthorized clearing."""
    if not doc:
        return
    if doc.doctype == "Payment Entry":
        assert_invoice_sources_readable(
            ref.get("reference_name") for ref in doc.get("references") or []
            if ref.get("reference_doctype") == "Purchase Invoice"
        )
    if doc.doctype == "Reimbursement Request":
        sources = {row.get("source_pi") for row in doc.get("invoice_items") or [] if row.get("source_pi")}
        if doc.get("source_purchase_invoice"):
            sources.add(doc.get("source_purchase_invoice"))
        if sources and cint(doc.get("docstatus")) == 1 and not frappe.has_permission("Reimbursement Request", "submit"):
            frappe.throw("当前账号没有提交整算单的权限。", frappe.PermissionError)
        assert_invoice_sources_readable(sources)
    if doc.doctype == "Purchase Invoice" and not _monthly_duties(_current_user())[1]:
        if doc.get("custom_biz_mode") == "月结补录" or _has_monthly_invoice_source(doc):
            frappe.throw("月结采购发票由财务人员处理。", frappe.PermissionError)
    meta = frappe.get_meta(doc.doctype) if getattr(doc, "doctype", None) else None
    if not meta or not meta.has_field("custom_is_restricted_doc"):
        return

    if not doc.is_new() and _has_column_safe(doc.doctype, "custom_is_restricted_doc"):
        prev_flag = cint(frappe.db.get_value(doc.doctype, doc.name, "custom_is_restricted_doc") or 0)
        if prev_flag == 1 and cint(doc.get("custom_is_restricted_doc") or 0) == 0:
            if not can_view_confidential_expenses():
                frappe.throw("权限不足：仅高权限授权人员可取消受限单据标记。", frappe.PermissionError)

    if cint(doc.get("custom_is_restricted_doc") or 0) == 1:
        return

    upstream_link_fields = (
        ("material_request", "Material Request"),
        ("purchase_order", "Purchase Order"),
        ("purchase_receipt", "Purchase Receipt"),
        ("purchase_invoice", "Purchase Invoice"),
        ("bill_no", "Purchase Invoice"),
        ("reimbursement_request", "Reimbursement Request"),
        ("custom_reimbursement_request", "Reimbursement Request"),
    )
    for fieldname, target_dt in upstream_link_fields:
        if _doc_or_linked_item_is_restricted(target_dt, doc.get(fieldname)):
            doc.custom_is_restricted_doc = 1
            return

    if getattr(doc, "doctype", "") == "Payment Entry":
        ref_no = str(doc.get("reference_no") or "").strip()
        if ref_no and _doc_or_linked_item_is_restricted("Reimbursement Request", ref_no):
            doc.custom_is_restricted_doc = 1
            return

    for child in doc.get("items") or []:
        if _doc_or_linked_item_is_restricted("Item", child.get("item_code"), "custom_is_restricted_item"):
            doc.custom_is_restricted_doc = 1
            return
        for fieldname, target_dt in upstream_link_fields:
            if _doc_or_linked_item_is_restricted(target_dt, child.get(fieldname)):
                doc.custom_is_restricted_doc = 1
                return

    for child_field in ("references", "invoices", "reimbursement_invoices"):
        for row in doc.get(child_field) or []:
            ref_dt = str(row.get("reference_doctype") or row.get("voucher_type") or "").strip()
            ref_nm = str(row.get("reference_name") or row.get("voucher_no") or row.get("purchase_invoice") or "").strip()
            if ref_dt in RESTRICTED_DOC_DOCTYPES and _doc_or_linked_item_is_restricted(ref_dt, ref_nm):
                doc.custom_is_restricted_doc = 1
                return
            for fieldname, target_dt in upstream_link_fields:
                if _doc_or_linked_item_is_restricted(target_dt, row.get(fieldname)):
                    doc.custom_is_restricted_doc = 1
                    return


def can_access_reimbursement_payment(action: str = "write", user: str | None = None) -> bool:
    """Authorize reimbursement quick-pay endpoints while blocking pure Purchase roles."""
    user = _current_user(user)
    if not user or user == "Guest":
        return False
    if _has_system_access(user):
        return True
    action_key = str(action or "write").strip().lower()
    required = _PAGE_ACTION_REQUIRED_TIER.get(action_key, 2)
    return get_user_page_tier("reimbursement-picker", user=user) >= required


def assert_reimbursement_payment_access(action: str = "write", user: str | None = None) -> None:
    """Raise frappe.PermissionError for unauthorized reimbursement quick-pay access."""
    if not can_access_reimbursement_payment(action=action, user=user):
        frappe.throw("权限不足：当前账号无权操作报销与电汇付款核销。", frappe.PermissionError)


def _get_user_module_permission_tier(module: str, user: str) -> int:
    """Return max active Permission Center tier on any page belonging to ``module``."""
    module_pages = [
        pname for pname, meta in PERMISSION_PAGE_CATALOG.items() if meta.get("module") == module
    ]
    if not module_pages:
        return 0
    best = 0
    for membership in _get_user_active_group_memberships(user):
        perms = membership["group"]["perms"]
        tier_key = membership["tier"]
        for pname in module_pages:
            val = _flags_to_tier_int(_resolve_pair_flags(perms.get(pname), tier_key))
            if val > best:
                best = val
    return best


def _user_has_module_action_in_groups(module: str, action: str, user: str) -> bool:
    """Check whether any active Permission Center group grants ``action`` on ``module``."""
    flag_key = _ACTION_TO_NATIVE_FLAG.get(str(action or "read").strip().lower())
    if not flag_key:
        return False
    module_pages = [
        pname for pname, meta in PERMISSION_PAGE_CATALOG.items() if meta.get("module") == module
    ]
    if not module_pages:
        return False
    for membership in _get_user_active_group_memberships(user):
        perms = membership["group"]["perms"]
        tier_key = membership["tier"]
        for pname in module_pages:
            if _resolve_pair_flags(perms.get(pname), tier_key).get(flag_key, 0):
                return True
    return False


def _company_values_from_user_permissions(user: str) -> set[str]:
    """Read only the explicit Company scopes assigned to a user."""
    values = frappe.get_all(
        "User Permission",
        filters={"user": user, "allow": "Company"},
        pluck="for_value",
    )
    return {str(value).strip() for value in values if str(value).strip()}


def _company_from_user_field(user: str) -> str:
    """Return a legacy User.company value only when the database stores it."""
    if not frappe.db.has_column("User", "company"):
        return ""
    return str(frappe.db.get_value("User", user, "company") or "").strip()


def get_allowed_companies(user: str | None = None) -> set[str] | None:
    """Return a user's company scope; ``None`` means deliberate global scope.

    Explicit User Permission entries take precedence.  For an operational user
    who has not been assigned one yet, the employee company and user default
    provide a safe single-company fallback.  An empty set is intentionally not
    treated as all companies.
    """
    user = _current_user(user)
    if _has_system_access(user):
        return None

    companies = _company_values_from_user_permissions(user)
    if companies:
        return companies

    if frappe.db.exists("DocType", "Employee"):
        employee_company = frappe.db.get_value("Employee", {"user_id": user}, "company")
        if employee_company:
            companies.add(str(employee_company).strip())

    default_company = (
        _company_from_user_field(user)
        or frappe.defaults.get_user_default("Company", user=user)
        or frappe.defaults.get_user_default("company", user=user)
    )
    if default_company:
        companies.add(str(default_company).strip())
    return companies


@frappe.whitelist()
def get_module_company_options(module: str) -> list[str]:
    """Return the current user's selectable companies for one custom module."""
    assert_module_access(module, "read")
    allowed_companies = get_allowed_companies()
    filters = {}
    if allowed_companies is not None:
        filters["name"] = ["in", sorted(allowed_companies)]
    return frappe.get_all("Company", filters=filters, pluck="name", order_by="name asc")


def assert_company_access(company: str, user: str | None = None) -> None:
    """Raise when a user attempts to cross a company data boundary."""
    user = _current_user(user)
    company = str(company or "").strip()
    if not company:
        frappe.throw("缺少公司参数，无法确认数据权限范围。", frappe.PermissionError)
    allowed_companies = get_allowed_companies(user)
    if allowed_companies is None:
        return
    if company not in allowed_companies:
        frappe.throw(
            f"权限不足：账号 {user} 未被授予【{company}】的数据操作范围。"
            "请由系统管理员在用户权限中配置 Company 后重试。",
            frappe.PermissionError,
        )


def _assert_role_for_action(action: str, matrix: dict[str, set[str]], label: str, user: str) -> None:
    """Enforce an action-specific role matrix without DocType permission fallbacks."""
    action = str(action or "read").strip().lower()
    if action not in matrix:
        frappe.throw(f"未知的{label}授权动作：{action}", frappe.PermissionError)
    if _has_system_access(user):
        return
    roles = set(frappe.get_roles(user))
    if roles & matrix[action]:
        return
    frappe.throw(f"权限不足：当前账号不具备{label}的【{action}】权限。", frappe.PermissionError)


def get_module_role_pair(module: str) -> dict[str, str]:
    """Return the canonical manager/operator role pair for a custom module."""
    module = str(module or "").strip().lower()
    role_pair = MODULE_ACCESS_MODEL.get(module)
    if not role_pair:
        frappe.throw(f"未知的业务模块授权标识：{module}", frappe.PermissionError)
    return role_pair


def assert_module_access(
    module: str,
    action: str = "read",
    company: str | None = None,
    user: str | None = None,
) -> bool:
    """Authorize a custom module through its two-role model, Permission Center, and company scope."""
    user = _current_user(user)
    module_key = str(module or "").strip().lower()
    role_pair = get_module_role_pair(module_key)
    raw_action = str(action or "read").strip().lower()
    normalized_action = {
        "create": "write",
        "submit": "write",
        "operate": "write",
        "import": "write",
        "calculate": "write",
        "print": "export",
        "email": "export",
        "unlock_approve": "unlock",
    }.get(raw_action, raw_action)
    operator_actions = {"read", "write", "export", "unlock_request"}
    manager_actions = operator_actions | {"delete", "cancel", "amend", "configure", "lock", "unlock"}
    if normalized_action not in manager_actions:
        frappe.throw(f"未知的{role_pair['label']}授权动作：{normalized_action}", frappe.PermissionError)

    if not _user_has_module_action_in_groups(module_key, raw_action, user):
        allowed_roles = {"System Manager", role_pair["manager_role"]}
        if normalized_action in operator_actions:
            allowed_roles.add(role_pair["operator_role"])
        _assert_role_for_action(normalized_action, {normalized_action: allowed_roles}, role_pair["label"], user)

    requested_company = _request_company(company)
    if requested_company:
        assert_company_access(requested_company, user)
    return True


def can_module_access(module: str, action: str = "read", user: str | None = None) -> bool:
    """Return whether a user has the requested module role or Permission Center grant."""
    user = _current_user(user)
    module_key = str(module or "").strip().lower()
    try:
        role_pair = get_module_role_pair(module_key)
    except frappe.PermissionError:
        return False
    raw_action = str(action or "read").strip().lower()
    normalized_action = {
        "create": "write",
        "submit": "write",
        "operate": "write",
        "import": "write",
        "print": "export",
        "email": "export",
    }.get(raw_action, raw_action)
    operator_actions = {"read", "write", "export", "unlock_request"}
    manager_actions = operator_actions | {"delete", "cancel", "amend", "configure", "lock", "unlock"}
    if normalized_action not in manager_actions:
        return False
    roles = set(frappe.get_roles(user))
    if _has_system_access(user) or role_pair["manager_role"] in roles:
        return True
    if normalized_action in operator_actions and role_pair["operator_role"] in roles:
        return True
    return _user_has_module_action_in_groups(module_key, raw_action, user)


def can_payroll_access(action: str = "read", user: str | None = None) -> bool:
    """Return whether a user holds the role or Permission Center grant for a payroll action."""
    user = _current_user(user)
    raw_action = str(action or "read").strip().lower()
    normalized_action = {"create": "write", "submit": "write", "operate": "write", "calculate": "write", "import": "write"}.get(
        raw_action, raw_action
    )
    if normalized_action not in PAYROLL_ACCESS_MATRIX:
        return False
    if _has_system_access(user) or bool(set(frappe.get_roles(user)) & PAYROLL_ACCESS_MATRIX[normalized_action]):
        return True
    return _user_has_module_action_in_groups("payroll", raw_action, user)


def _request_company(company: str | None = None) -> str:
    """Resolve a company passed by Python callers or a Frappe RPC request."""
    return str(company or frappe.form_dict.get("company") or "").strip()


def assert_payroll_access(action: str = "read", company: str | None = None, user: str | None = None) -> bool:
    """Authorize a payroll action and, when available, its company scope."""
    user = _current_user(user)
    normalized_action = {"create": "write", "operate": "write", "calculate": "write", "import": "write"}.get(
        str(action or "read").strip().lower(), str(action or "read").strip().lower()
    )
    if normalized_action not in PAYROLL_ACCESS_MATRIX:
        frappe.throw(f"未知的人事薪酬授权动作：{normalized_action}", frappe.PermissionError)
    if not can_payroll_access(normalized_action, user=user):
        _assert_role_for_action(normalized_action, PAYROLL_ACCESS_MATRIX, "人事薪酬", user)
    requested_company = _request_company(company)
    if requested_company:
        assert_company_access(requested_company, user)
    return True


def _company_from_oil_card(oil_card: str | None) -> str:
    """Resolve the owning company for an oil-card operation."""
    card_name = str(oil_card or "").strip()
    if not card_name:
        frappe.throw("缺少油卡参数，无法确认数据权限范围。", frappe.PermissionError)
    company = frappe.db.get_value("Oil Card", card_name, "company")
    if not company:
        frappe.throw("油卡不存在或未设置所属公司。", frappe.PermissionError)
    return str(company)


def assert_oil_ledger_access(action: str = "read", oil_card: str | None = None, user: str | None = None) -> bool:
    """Authorize an oil-card ledger action and bind it to the card's company."""
    user = _current_user(user)
    raw_action = str(action or "read").strip().lower()
    normalized_action = {"create": "write", "operate": "write"}.get(raw_action, raw_action)
    if normalized_action not in OIL_LEDGER_ACCESS_MATRIX:
        frappe.throw(f"未知的油卡台账授权动作：{normalized_action}", frappe.PermissionError)
    if not _user_has_module_action_in_groups("oil_card", raw_action, user):
        _assert_role_for_action(normalized_action, OIL_LEDGER_ACCESS_MATRIX, "油卡台账", user)
    if oil_card:
        assert_company_access(_company_from_oil_card(oil_card), user)
    return True


def filter_rows_by_company(rows: Iterable[dict], company_field: str = "company", user: str | None = None) -> list[dict]:
    """Return only rows in the caller's company scope for shared dashboard APIs."""
    allowed_companies = get_allowed_companies(user)
    if allowed_companies is None:
        return list(rows)
    return [row for row in rows if str(row.get(company_field) or "").strip() in allowed_companies]


def can_manage_bill_folding(user: str | None = None) -> bool:
    """Return whether a user may view and toggle Reimbursement Request bill folding."""
    user = _current_user(user)
    if _has_system_access(user):
        return True
    if BILL_FOLDING_ROLES & set(frappe.get_roles(user)):
        return True
    return any(
        get_user_page_tier(pname, user=user) >= 3
        for pname in ("qifu-billing-workbench", "jizhong-billing-workbench", "reimbursement-picker")
    )


def apply_bill_folding_if_requested(
    doc,
    collapse_in_bill: int | bool = 0,
    fold_remark: str | None = None,
    require_fold_remark: bool = False,
    user: str | None = None,
) -> None:
    """Apply bill-folding flag on a Reimbursement Request for authorized managers."""
    if not int(collapse_in_bill or 0):
        return
    if not can_manage_bill_folding(user):
        frappe.throw("权限不足：仅管理员或财务管理员可设置账单折叠。", frappe.PermissionError)
    clean_fold_remark = str(fold_remark or "").strip()
    meta = frappe.get_meta(doc.doctype)
    if meta.has_field("custom_collapse_in_bill"):
        doc.custom_collapse_in_bill = 1
    if clean_fold_remark and meta.has_field("custom_fold_remark"):
        doc.custom_fold_remark = clean_fold_remark


# ---------------------------------------------------------------------------
# Permission Center Catalog, Synchronization & Whitelisted APIs
# ---------------------------------------------------------------------------


def _build_dynamic_page_catalog() -> list[dict[str, Any]]:
    """Query live tabPage metadata and merge with PERMISSION_PAGE_CATALOG."""
    db_pages = frappe.get_all(
        "Page",
        filters={"module": "Ashan CN Procurement"},
        fields=["name", "page_name", "title"],
        order_by="name asc",
    )
    db_by_name: dict[str, dict[str, Any]] = {}
    for row in db_pages:
        pname = str(row.get("page_name") or row.get("name") or "").strip()
        if not pname or pname in EXCLUDED_PERMISSION_CENTER_PAGES:
            continue
        db_by_name[pname] = {
            "name": row.get("name") or pname,
            "page_name": pname,
            "title": str(row.get("title") or pname).strip(),
        }

    page_names_list = sorted(db_by_name.keys())
    roles_by_page: dict[str, list[str]] = {}
    if page_names_list:
        role_rows = frappe.get_all(
            "Has Role",
            filters={"parenttype": "Page", "parent": ["in", page_names_list]},
            fields=["parent", "role"],
            order_by="idx asc",
        )
        for r in role_rows:
            roles_by_page.setdefault(str(r["parent"]), []).append(str(r["role"]))

    ordered_names = [p for p in PERMISSION_PAGE_CATALOG if p in db_by_name]
    for p in page_names_list:
        if p not in PERMISSION_PAGE_CATALOG:
            ordered_names.append(p)

    # In minimal isolated unit tests where tabPage isn't seeded, preserve catalog keys.
    if not ordered_names:
        for pname, meta in PERMISSION_PAGE_CATALOG.items():
            db_by_name[pname] = {"name": pname, "page_name": pname, "title": pname}
        ordered_names = list(PERMISSION_PAGE_CATALOG.keys())

    submittable_doctypes = set(_KNOWN_SUBMITTABLE_DOCTYPES)
    all_doctypes = sorted({dt for meta in PERMISSION_PAGE_CATALOG.values() for dt in (meta.get("doctypes") or ())})
    if all_doctypes and _table_exists_safe("DocType"):
        try:
            db_sub = frappe.get_all(
                "DocType",
                filters={"name": ["in", all_doctypes], "is_submittable": 1},
                pluck="name",
            )
            submittable_doctypes.update(str(d) for d in db_sub if d)
        except Exception:
            pass

    catalog: list[dict[str, Any]] = []
    for pname in ordered_names:
        meta = PERMISSION_PAGE_CATALOG.get(pname, {})
        db_row = db_by_name[pname]
        dts = list(meta.get("doctypes") or ())
        catalog.append({
            "name": db_row["name"],
            "page_name": pname,
            "title": db_row["title"],
            "domain": meta.get("domain") or "其他业务",
            "doctypes": dts,
            "module": meta.get("module") or "",
            "full_note": meta.get("full_note") or "含作废、删除与管理配置",
            "submittable": any(dt in submittable_doctypes for dt in dts),
            "lockable": pname in _LOCKABLE_PAGES,
            "roles": roles_by_page.get(db_row["name"], []),
        })
    return catalog


def _ensure_tier_role_and_profile(group_name: str, tier: str) -> str:
    """Create or update the managed Role and Role Profile for one group tier."""
    role_name = _tier_role_name(group_name, tier)
    tier_label = "管理岗" if tier == "manager" else "员工岗"
    if not frappe.db.exists("Role", role_name):
        role_doc = frappe.new_doc("Role")
        role_doc.role_name = role_name
        role_doc.desk_access = 1
        role_doc.description = f"权限中心自动同步角色：{group_name}（{tier_label}）"
        role_doc.insert()

    desired_roles = ["Desk User", role_name]
    if frappe.db.exists("Role Profile", role_name):
        rp_doc = frappe.get_doc("Role Profile", role_name)
        existing = [r.role for r in rp_doc.roles]
        if existing != desired_roles:
            rp_doc.set("roles", [{"role": r} for r in desired_roles])
            rp_doc.save()
    else:
        rp_doc = frappe.new_doc("Role Profile")
        rp_doc.role_profile = role_name
        rp_doc.set("roles", [{"role": r} for r in desired_roles])
        rp_doc.insert()
    return role_name


def _sync_user_role_profiles(user_id: str, managed_tier_roles: set[str]) -> None:
    """Sync User.role_profiles for one user without stripping non-group baseline roles."""
    uid = str(user_id or "").strip()
    if not uid or uid in {"Guest", "Administrator"} or not frappe.db.exists("User", uid):
        return

    active_groups = _load_permission_groups_runtime(active_only=True)
    desired_managed_profiles: list[str] = []
    for g in active_groups:
        tier = g["member_tiers"].get(uid)
        if tier == "manager":
            desired_managed_profiles.append(g["manager_role_profile"] or _tier_role_name(g["group_name"], "manager"))
        elif tier == "staff":
            desired_managed_profiles.append(g["staff_role_profile"] or _tier_role_name(g["group_name"], "staff"))

    user_doc = frappe.get_doc("User", uid)
    preserved_roles = [
        r.role for r in user_doc.get("roles", [])
        if r.role and r.role not in managed_tier_roles
    ]
    non_managed_profiles = [
        rp.role_profile for rp in user_doc.get("role_profiles", [])
        if rp.role_profile and rp.role_profile not in managed_tier_roles
    ]

    target_profiles: list[str] = []
    for rp_name in [*non_managed_profiles, *desired_managed_profiles]:
        if rp_name not in target_profiles and frappe.db.exists("Role Profile", rp_name):
            target_profiles.append(rp_name)

    current_profiles = [rp.role_profile for rp in user_doc.get("role_profiles", [])]
    if current_profiles != target_profiles or any(
        r.role in managed_tier_roles for r in user_doc.get("roles", [])
    ):
        user_doc.set("role_profiles", [{"role_profile": rp} for rp in target_profiles])
        if not target_profiles:
            user_doc.set("roles", [{"role": r} for r in preserved_roles])
        user_doc.save()

        # Frappe User.validate() replaces self.roles from self.role_profiles when
        # role_profiles is non-empty. Re-attach preserved non-group baseline roles
        # (such as System Manager or Employee) so admin/baseline access is never lost.
        if target_profiles and preserved_roles:
            current_roles = set(
                frappe.get_all(
                    "Has Role",
                    filters={"parent": uid, "parenttype": "User"},
                    pluck="role",
                )
            )
            for role_name in preserved_roles:
                if role_name not in current_roles and frappe.db.exists("Role", role_name):
                    frappe.get_doc({
                        "doctype": "Has Role",
                        "parent": uid,
                        "parenttype": "User",
                        "parentfield": "roles",
                        "role": role_name,
                    }).db_insert()
                    current_roles.add(role_name)
        frappe.clear_cache(user=uid)


def _sync_page_roles_and_docperms(managed_tier_roles: set[str]) -> None:
    """Sync Page.roles and Custom DocPerm from all active Restricted Access Groups."""
    active_groups = _load_permission_groups_runtime(active_only=True)
    catalog_pages = _build_dynamic_page_catalog()

    desired_page_tier_roles: dict[str, set[str]] = {}
    desired_doctype_tier_flags: dict[str, dict[str, dict[str, Any]]] = {}

    for page_meta in catalog_pages:
        pname = page_meta["page_name"]
        tier_roles_for_page: set[str] = set()
        for g in active_groups:
            pair = _resolve_group_page_pair(g["perms"], pname)
            for tier_key in ("staff", "manager"):
                flags = _resolve_pair_flags(pair, tier_key)
                if not flags["read"]:
                    continue
                rname = _tier_role_name(g["group_name"], tier_key)
                tier_roles_for_page.add(rname)
                # A workbench grant must never create native purchasing or invoice rights.
                if pname == _MONTHLY_PAGE:
                    continue
                for dt in page_meta["doctypes"]:
                    dt_map = desired_doctype_tier_flags.setdefault(dt, {})
                    acc = dt_map.setdefault(
                        rname,
                        {
                            "flags": _empty_flags(),
                            "has_unrestricted": False,
                            "saw_grant": False,
                        },
                    )
                    acc["saw_grant"] = True
                    if not flags["if_owner"]:
                        acc["has_unrestricted"] = True
                    for k in NATIVE_DOCPERM_FLAGS:
                        if k != "if_owner" and flags[k]:
                            acc["flags"][k] = 1
        desired_page_tier_roles[pname] = tier_roles_for_page

    # 1. Sync Page.roles without clobbering standard non-managed roles.
    for page_meta in catalog_pages:
        pname = page_meta["page_name"]
        if not frappe.db.exists("Page", pname):
            continue
        page_doc = frappe.get_doc("Page", pname)
        preserved = [r.role for r in page_doc.roles if r.role not in managed_tier_roles]
        target = preserved + sorted(r for r in desired_page_tier_roles.get(pname, set()) if r not in preserved)
        current = [r.role for r in page_doc.roles]
        if current != target:
            page_doc.set("roles", [{"role": r} for r in target])
            page_doc.save()

    # 2. Sync Custom DocPerm across all catalog DocTypes (plus any DocTypes holding managed rows).
    candidate_doctypes: set[str] = {
        dt for meta in catalog_pages for dt in meta["doctypes"]
    }
    if managed_tier_roles and _table_exists_safe("Custom DocPerm"):
        existing_custom_parents = frappe.get_all(
            "Custom DocPerm",
            filters={"role": ["in", sorted(managed_tier_roles)]},
            pluck="parent",
        )
        candidate_doctypes.update(str(dt) for dt in existing_custom_parents if dt)

    for dt in sorted(candidate_doctypes):
        if not frappe.db.exists("DocType", dt):
            continue
        desired_roles_map = desired_doctype_tier_flags.get(dt, {})
        has_existing_custom = bool(frappe.db.exists("Custom DocPerm", {"parent": dt}))
        if not desired_roles_map and not has_existing_custom:
            continue
        if desired_roles_map and not has_existing_custom:
            # Clone all standard DocPerm rows before adding Custom DocPerm rows
            # so native ERPNext roles are never locked out.
            setup_custom_perms(dt)

        is_submittable = cint(frappe.db.get_value("DocType", dt, "is_submittable") or 0) == 1
        changed = False
        existing_managed = frappe.get_all(
            "Custom DocPerm",
            filters={"parent": dt, "role": ["in", sorted(managed_tier_roles)], "permlevel": 0},
            fields=["name", "role"],
        ) if managed_tier_roles else []
        existing_by_role = {row["role"]: row["name"] for row in existing_managed}

        for rname, dp_name in existing_by_role.items():
            if rname not in desired_roles_map:
                frappe.delete_doc("Custom DocPerm", dp_name)
                changed = True

        for rname, acc in desired_roles_map.items():
            uflags = acc["flags"]
            if_owner_val = 1 if (acc["saw_grant"] and not acc["has_unrestricted"]) else 0
            perm_values = {
                "read": 1 if uflags["read"] else 0,
                "select": 1 if uflags["select"] else 0,
                "report": 1 if uflags["report"] else 0,
                "export": 1 if uflags["export"] else 0,
                "print": 1 if uflags["print"] else 0,
                "email": 1 if uflags["email"] else 0,
                "create": 1 if uflags["create"] else 0,
                "write": 1 if uflags["write"] else 0,
                "submit": 1 if (uflags["submit"] and is_submittable) else 0,
                "cancel": 1 if (uflags["cancel"] and is_submittable) else 0,
                "amend": 1 if (uflags["amend"] and is_submittable) else 0,
                "delete": 1 if uflags["delete"] else 0,
                "if_owner": if_owner_val,
            }
            if rname in existing_by_role:
                dp_doc = frappe.get_doc("Custom DocPerm", existing_by_role[rname])
                row_changed = any(cint(dp_doc.get(k)) != v for k, v in perm_values.items())
                if row_changed:
                    dp_doc.update(perm_values)
                    dp_doc.save()
                    changed = True
            else:
                dp_doc = frappe.new_doc("Custom DocPerm")
                dp_doc.parent = dt
                dp_doc.parenttype = "DocType"
                dp_doc.parentfield = "permissions"
                dp_doc.role = rname
                dp_doc.permlevel = 0
                dp_doc.update(perm_values)
                dp_doc.insert()
                changed = True

        if changed:
            frappe.clear_cache(doctype=dt)


def _sync_accounting_workspace_roles(managed_tier_roles: set[str]) -> None:
    """Restrict Accounting and Finance Workspace to finance roles and authorized groups."""
    ws_name = "Accounting and Finance"
    if not _table_exists_safe("Workspace") or not frappe.db.exists("Workspace", ws_name):
        return
    active_groups = _load_permission_groups_runtime(active_only=True)
    desired_tier_roles: set[str] = set()
    for g in active_groups:
        for pname in FINANCE_WORKSPACE_PAGES:
            pair = g["perms"].get(pname) or {}
            if cint(pair.get("staff", 0)) >= 1:
                desired_tier_roles.add(_tier_role_name(g["group_name"], "staff"))
            if cint(pair.get("manager", 0)) >= 1:
                desired_tier_roles.add(_tier_role_name(g["group_name"], "manager"))

    ws_doc = frappe.get_doc("Workspace", ws_name)
    base_roles = {"System Manager", "Accounts Manager", "Accounts User"}
    target_roles = sorted(base_roles | desired_tier_roles)
    current_roles = sorted(r.role for r in ws_doc.get("roles", []))
    if cint(ws_doc.public) != 0 or current_roles != target_roles:
        ws_doc.public = 0
        ws_doc.set("roles", [{"role": r} for r in target_roles])
        ws_doc.save()


def resync_all_active_permission_groups() -> None:
    """Re-sync Role Profiles, Page.roles, Custom DocPerm, and Workspace from active groups."""
    ensure_p2p_baseline_permissions()
    if not _table_exists_safe("Restricted Access Group"):
        return
    groups = _load_permission_groups_runtime(active_only=False)
    if not groups:
        return
    managed_roles = _all_managed_tier_roles()
    affected_users: set[str] = set()
    for g in groups:
        if cint(g["is_active"]) == 1:
            _ensure_tier_role_and_profile(g["group_name"], "staff")
            _ensure_tier_role_and_profile(g["group_name"], "manager")
        affected_users.update(g["member_tiers"].keys())

    _sync_page_roles_and_docperms(managed_roles)
    _sync_accounting_workspace_roles(managed_roles)
    for uid in sorted(affected_users):
        _sync_user_role_profiles(uid, managed_roles)
    frappe.clear_cache()


def _ensure_initial_company_scope(user_id: str) -> str | None:
    """Grant default single-company User Permission from Employee.company only when absent."""
    uid = str(user_id or "").strip()
    if not uid or uid in {"Guest", "Administrator"} or not frappe.db.exists("User", uid):
        return None
    if _company_values_from_user_permissions(uid):
        return None
    if not _table_exists_safe("Employee"):
        return None

    emp_company = frappe.db.get_value("Employee", {"user_id": uid, "status": "Active"}, "company")
    if not emp_company:
        emp_company = frappe.db.get_value("Employee", {"user_id": uid}, "company")
    emp_company = str(emp_company or "").strip()
    if not emp_company or not frappe.db.exists("Company", emp_company):
        return None

    up = frappe.new_doc("User Permission")
    up.user = uid
    up.allow = "Company"
    up.for_value = emp_company
    up.is_default = 1
    up.apply_to_all_doctypes = 1
    up.insert()
    return emp_company


def _record_permission_audit(action: str, target: str, summary: str, details: dict[str, Any] | None = None) -> None:
    """Persist an immutable Permission Center audit record in Frappe Comment."""
    if not _table_exists_safe("Comment"):
        return
    actor = _current_user()
    actor_name = str(frappe.db.get_value("User", actor, "full_name") or actor)
    payload = {
        "action": str(action or "").strip(),
        "target": str(target or "").strip(),
        "summary": str(summary or "").strip(),
        "details": details or {},
    }
    comment = frappe.new_doc("Comment")
    comment.comment_type = "Info"
    comment.reference_doctype = _AUDIT_REF_DOCTYPE
    comment.reference_name = _AUDIT_REF_NAME
    comment.comment_email = actor
    comment.comment_by = actor_name
    comment.subject = f"{_AUDIT_SUBJECT_PREFIX}{payload['action']}"
    comment.content = json.dumps(payload, ensure_ascii=False)
    comment.insert()


def _get_permission_audits(limit: int = 100) -> list[dict[str, Any]]:
    """Query latest persisted Permission Center audit entries."""
    if not _table_exists_safe("Comment"):
        return []
    rows = frappe.get_all(
        "Comment",
        filters={
            "reference_doctype": _AUDIT_REF_DOCTYPE,
            "reference_name": _AUDIT_REF_NAME,
            "comment_type": "Info",
            "subject": ["like", f"{_AUDIT_SUBJECT_PREFIX}%"],
        },
        fields=["name", "creation", "comment_email", "comment_by", "subject", "content"],
        order_by="creation desc",
        limit=max(1, min(200, cint(limit or 100))),
    )
    audits: list[dict[str, Any]] = []
    for row in rows:
        try:
            parsed = json.loads(row.get("content") or "{}")
        except Exception:
            parsed = {"summary": str(row.get("content") or "")}
        audits.append({
            "id": row["name"],
            "timestamp": str(row.get("creation") or ""),
            "actor": str(row.get("comment_email") or ""),
            "actor_name": str(row.get("comment_by") or row.get("comment_email") or ""),
            "action": str(parsed.get("action") or str(row.get("subject") or "").replace(_AUDIT_SUBJECT_PREFIX, "")),
            "target": str(parsed.get("target") or ""),
            "summary": str(parsed.get("summary") or ""),
            "details": parsed.get("details") or {},
        })
    return audits


def _build_people_directory(groups: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Combine live Employees and enabled System Users with company scopes and group assignments."""
    managed_roles = _all_managed_tier_roles()
    employees = []
    if _table_exists_safe("Employee"):
        employees = frappe.get_all(
            "Employee",
            filters={"status": ["!=", "Left"]},
            fields=["name", "employee_name", "company", "department", "designation", "user_id", "status"],
            order_by="name asc",
        )

    users = frappe.get_all(
        "User",
        filters={"enabled": 1, "user_type": "System User", "name": ["!=", "Guest"]},
        fields=["name", "full_name", "email", "enabled"],
        order_by="name asc",
    )
    users_by_id = {u["name"]: u for u in users}

    user_ids = sorted(users_by_id.keys())
    company_perms_map: dict[str, list[str]] = {}
    roles_map: dict[str, list[str]] = {}
    profiles_map: dict[str, list[str]] = {}

    if user_ids:
        for row in frappe.get_all(
            "User Permission",
            filters={"user": ["in", user_ids], "allow": "Company"},
            fields=["user", "for_value"],
            order_by="for_value asc",
        ):
            val = str(row.get("for_value") or "").strip()
            if val:
                company_perms_map.setdefault(row["user"], []).append(val)

        for row in frappe.get_all(
            "Has Role",
            filters={"parent": ["in", user_ids], "parenttype": "User"},
            fields=["parent", "role"],
            order_by="role asc",
        ):
            rname = str(row.get("role") or "").strip()
            if rname and rname not in managed_roles:
                roles_map.setdefault(row["parent"], []).append(rname)

        if _table_exists_safe("User Role Profile"):
            for row in frappe.get_all(
                "User Role Profile",
                filters={"parent": ["in", user_ids], "parenttype": "User"},
                fields=["parent", "role_profile"],
                order_by="idx asc",
            ):
                rp = str(row.get("role_profile") or "").strip()
                if rp:
                    profiles_map.setdefault(row["parent"], []).append(rp)

    assignments_by_user: dict[str, list[dict[str, str]]] = {}
    for g in groups:
        for uid, tier in g["member_tiers"].items():
            assignments_by_user.setdefault(uid, []).append({
                "group_name": g["group_name"],
                "tier": tier,
            })

    catalog_page_names = [p["page_name"] for p in _build_dynamic_page_catalog()]
    user_p2p_map = _load_p2p_if_owner_map(P2P_USER_IF_OWNER_DEFAULT_KEY)

    def _effective_page_count(uid: str) -> int:
        if not uid or uid not in users_by_id:
            return 0
        return sum(1 for pname in catalog_page_names if get_user_page_tier(pname, user=uid) >= 1)

    people: list[dict[str, Any]] = []
    seen_user_ids: set[str] = set()

    for emp in employees:
        uid = str(emp.get("user_id") or "").strip()
        user_rec = users_by_id.get(uid) if uid else None
        if uid:
            seen_user_ids.add(uid)
        scope_companies = sorted(set(company_perms_map.get(uid, []))) if uid else []
        people.append({
            "emp_id": emp["name"],
            "name": str(emp.get("employee_name") or emp["name"]),
            "dept": str(emp.get("department") or "-"),
            "post": str(emp.get("designation") or "-"),
            "hr_company": str(emp.get("company") or ""),
            "user_id": uid,
            "status": str(emp.get("status") or "Active"),
            "has_user": bool(user_rec),
            "scope_companies": scope_companies,
            "direct_roles": sorted(set(roles_map.get(uid, []))) if uid else [],
            "role_profiles": profiles_map.get(uid, []) if uid else [],
            "group_assignments": assignments_by_user.get(uid, []) if uid else [],
            "effective_page_count": _effective_page_count(uid) if user_rec else 0,
            "p2p_if_owner_doctypes": list(user_p2p_map.get(uid, [])) if uid else [],
        })

    for uid, u in users_by_id.items():
        if uid in seen_user_ids:
            continue
        scope_companies = sorted(set(company_perms_map.get(uid, [])))
        people.append({
            "emp_id": "",
            "name": str(u.get("full_name") or uid),
            "dept": "系统账号",
            "post": "-",
            "hr_company": "",
            "user_id": uid,
            "status": "Active",
            "has_user": True,
            "scope_companies": scope_companies,
            "direct_roles": sorted(set(roles_map.get(uid, []))),
            "role_profiles": profiles_map.get(uid, []),
            "group_assignments": assignments_by_user.get(uid, []),
            "effective_page_count": _effective_page_count(uid),
            "p2p_if_owner_doctypes": list(user_p2p_map.get(uid, [])),
        })

    return people


def _serialize_groups(
    groups: list[dict[str, Any]], people: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    """Format Restricted Access Group payloads with enriched member metadata."""
    people_by_uid = {p["user_id"]: p for p in people if p.get("user_id")}
    serialized: list[dict[str, Any]] = []
    for g in groups:
        members: list[dict[str, Any]] = []
        for uid, tier in g["member_tiers"].items():
            person = people_by_uid.get(uid) or {}
            members.append({
                "emp_id": person.get("emp_id") or "",
                "user_id": uid,
                "tier": tier,
                "name": person.get("name") or uid,
                "dept": person.get("dept") or "-",
                "post": person.get("post") or "-",
                "hr_company": person.get("hr_company") or "",
                "scope_companies": person.get("scope_companies") or [],
            })
        serialized.append({
            "name": g["name"],
            "group_name": g["group_name"],
            "is_active": g["is_active"],
            "description": g["description"],
            "allow_confidential": g["allow_confidential"],
            "allow_confidential_staff": g.get("allow_confidential_staff", g["allow_confidential"]),
            "allow_confidential_manager": g.get("allow_confidential_manager", g["allow_confidential"]),
            "mask_stock_amount": g["mask_stock_amount"],
            "manager_role_profile": g["manager_role_profile"],
            "staff_role_profile": g["staff_role_profile"],
            "perms": g["perms"],
            "members": members,
        })
    return serialized


def _build_baseline_status() -> dict[str, Any]:
    """Inspect live R4 security baseline status across DB pages and workspaces."""
    purchase_roles = {"Purchase Manager", "Purchase User"}
    stock_roles = {"Stock Manager", "Stock User"}
    page_issues: list[str] = []
    for pname in sorted(RESTRICTED_FINANCE_PAGES):
        if not frappe.db.exists("Page", pname):
            continue
        roles = set(
            frappe.get_all("Has Role", filters={"parenttype": "Page", "parent": pname}, pluck="role")
        )
        forbidden = purchase_roles | (stock_roles if pname == "wire-transfer-picker" else set())
        leaked = sorted(roles & forbidden)
        if leaked:
            page_issues.append(f"{pname}: {','.join(leaked)}")

    ws_restricted = True
    if _table_exists_safe("Workspace") and frappe.db.exists("Workspace", "Accounting and Finance"):
        ws_public = cint(frappe.db.get_value("Workspace", "Accounting and Finance", "public") or 0)
        ws_restricted = ws_public == 0

    return {
        "stock_mask_active": True,
        "restricted_finance_pages": sorted(RESTRICTED_FINANCE_PAGES),
        "purchase_roles_stripped": len(page_issues) == 0,
        "page_role_leaks": page_issues,
        "accounting_workspace_restricted": ws_restricted,
    }


def _get_p2p_if_owner_policy_payload() -> dict[str, Any]:
    """Return PO/PR/PI per-role and per-user if_owner policy state for Permission Center."""
    role_map = _load_p2p_if_owner_map(P2P_ROLE_IF_OWNER_DEFAULT_KEY)
    user_map = _load_p2p_if_owner_map(P2P_USER_IF_OWNER_DEFAULT_KEY)
    managed_roles = _all_managed_tier_roles()
    excluded = {"Guest", "All", "Administrator", "System Manager"} | managed_roles
    db_roles: list[str] = []
    if _table_exists_safe("Role"):
        try:
            db_roles = frappe.get_all(
                "Role",
                filters={"disabled": 0, "desk_access": 1},
                pluck="name",
                order_by="name asc",
            )
        except Exception:
            db_roles = []
    priority_order = [
        "Purchase User",
        "Purchase Manager",
        "Stock User",
        "Stock Manager",
        "Accounts User",
        "Accounts Manager",
        "Desk User",
    ]
    role_set = {
        str(r).strip()
        for r in db_roles
        if str(r).strip() and str(r).strip() not in excluded
    }
    role_set.update(r for r in role_map.keys() if r not in excluded)
    ordered_roles = [r for r in priority_order if r in role_set] + sorted(
        r for r in role_set if r not in priority_order
    )
    return {
        "doctypes": list(P2P_CONFIGURABLE_IF_OWNER_DOCTYPES),
        "role_map": role_map,
        "user_map": user_map,
        "roles": [{"role": r, "doctypes": list(role_map.get(r, []))} for r in ordered_roles],
    }


def _get_effective_p2p_flags_payload() -> dict[str, bool]:
    """Return merged procurement P2P feature flags across conf and DB defaults."""
    flags = {k: False for k in PROCUREMENT_P2P_FLAG_KEYS}
    sources: list[Any] = []
    try:
        conf = getattr(frappe, "conf", None)
        if conf:
            sources.append(conf.get(PROCUREMENT_P2P_FLAGS_DEFAULT_KEY))
    except Exception:
        pass
    try:
        if getattr(frappe, "db", None):
            sources.append(frappe.db.get_default(PROCUREMENT_P2P_FLAGS_DEFAULT_KEY))
    except Exception:
        pass
    for raw in sources:
        if not raw:
            continue
        try:
            parsed = json.loads(raw) if isinstance(raw, str) else raw
        except Exception:
            continue
        if isinstance(parsed, dict):
            for key in PROCUREMENT_P2P_FLAG_KEYS:
                if key in parsed:
                    val = parsed[key]
                    if isinstance(val, str):
                        flags[key] = val.strip().lower() in {"1", "true", "yes", "on"}
                    else:
                        flags[key] = bool(val)
    return flags


def _sync_role_custom_docperm_if_owner(role_name: str, checked_doctypes: list[str]) -> list[str]:
    """Sync Custom DocPerm.if_owner for one role on PO/PR/PI without clobbering standard perms."""
    if not _table_exists_safe("DocType") or not _table_exists_safe("Custom DocPerm"):
        return []
    checked_set = set(checked_doctypes)
    touched: list[str] = []
    for dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES:
        if not frappe.db.exists("DocType", dt):
            continue
        desired = 1 if dt in checked_set else 0
        has_custom = bool(frappe.db.exists("Custom DocPerm", {"parent": dt}))
        if not has_custom and desired == 1:
            setup_custom_perms(dt)
            has_custom = True
        if not has_custom:
            continue
        rows = frappe.get_all(
            "Custom DocPerm",
            filters={"parent": dt, "role": role_name, "permlevel": 0},
            fields=["name", "if_owner"],
        )
        changed = False
        for row in rows:
            if cint(row.get("if_owner")) != desired:
                dp_doc = frappe.get_doc("Custom DocPerm", row["name"])
                dp_doc.if_owner = desired
                dp_doc.save()
                changed = True
        if changed:
            frappe.clear_cache(doctype=dt)
            touched.append(dt)
    return touched


@frappe.whitelist(methods=["GET", "POST"])
def get_permission_center_bootstrap() -> dict[str, Any]:
    """Load live ERPNext 16 metadata, Permission Center groups, people, and audits."""
    _assert_system_manager()

    companies = frappe.get_all(
        "Company",
        fields=["name", "abbr"],
        order_by="name asc",
    )
    pages = _build_dynamic_page_catalog()
    workspaces: list[dict[str, Any]] = []
    if _table_exists_safe("Workspace"):
        ws_rows = frappe.get_all(
            "Workspace",
            fields=["name", "title", "public"],
            order_by="name asc",
        )
        ws_names = [w["name"] for w in ws_rows]
        ws_roles_map: dict[str, list[str]] = {}
        if ws_names:
            for r in frappe.get_all(
                "Has Role",
                filters={"parenttype": "Workspace", "parent": ["in", ws_names]},
                fields=["parent", "role"],
                order_by="idx asc",
            ):
                ws_roles_map.setdefault(str(r["parent"]), []).append(str(r["role"]))
        for w in ws_rows:
            workspaces.append({
                "name": w["name"],
                "title": str(w.get("title") or w["name"]),
                "public": cint(w.get("public")),
                "roles": ws_roles_map.get(w["name"], []),
            })

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    groups = _serialize_groups(groups_raw, people)

    return {
        "companies": companies,
        "pages": pages,
        "workspaces": workspaces,
        "people": people,
        "groups": groups,
        "audits": _get_permission_audits(limit=100),
        "baseline_status": _build_baseline_status(),
        "p2p_if_owner_policy": _get_p2p_if_owner_policy_payload(),
        "p2p_flags": _get_effective_p2p_flags_payload(),
    }


@frappe.whitelist(methods=["POST"])
def save_permission_group(group_data: str | dict[str, Any]) -> dict[str, Any]:
    """Create or update a Restricted Access Group and sync Frappe roles, profiles, and perms."""
    _assert_system_manager()
    payload = frappe.parse_json(group_data) if isinstance(group_data, str) else group_data
    if not isinstance(payload, dict):
        frappe.throw("权限组数据格式无效。", frappe.ValidationError)

    original_name = str(payload.get("name") or "").strip()
    group_name = str(payload.get("group_name") or original_name or "").strip()
    if not group_name:
        frappe.throw("请填写权限组名称。", frappe.ValidationError)
    if len(group_name) > 120:
        frappe.throw("权限组名称长度不能超过 120 个字符。", frappe.ValidationError)

    is_active = 1 if cint(payload.get("is_active", 1)) else 0
    if "allow_confidential_staff" in payload or "allow_confidential_manager" in payload:
        allow_conf_staff = 1 if cint(payload.get("allow_confidential_staff", 0)) else 0
        allow_conf_manager = 1 if cint(payload.get("allow_confidential_manager", 0)) else 0
        allow_confidential = 1 if (allow_conf_staff or allow_conf_manager) else 0
    else:
        allow_confidential = 1 if cint(payload.get("allow_confidential", 0)) else 0
        allow_conf_staff = allow_confidential
        allow_conf_manager = allow_confidential
    mask_stock_amount = 1 if cint(payload.get("mask_stock_amount", 1)) else 0
    description = str(payload.get("description") or "").strip()
    perms = _validate_and_normalize_page_permissions(payload.get("perms"))

    existing_doc = None
    if original_name and frappe.db.exists("Restricted Access Group", original_name):
        if group_name != original_name:
            if frappe.db.exists("Restricted Access Group", group_name):
                frappe.throw(f"权限组【{group_name}】已存在。", frappe.ValidationError)
            frappe.rename_doc("Restricted Access Group", original_name, group_name)
        existing_doc = frappe.get_doc("Restricted Access Group", group_name)
    elif frappe.db.exists("Restricted Access Group", group_name):
        existing_doc = frappe.get_doc("Restricted Access Group", group_name)

    old_member_uids = (
        {str(r.user).strip() for r in existing_doc.get("user_members", []) if r.user}
        if existing_doc
        else set()
    )

    # Validate members list if supplied; if omitted during matrix-only save, retain existing members.
    members_supplied = "members" in payload and payload.get("members") is not None
    normalized_members: dict[str, str] = {}
    if members_supplied:
        raw_members = payload.get("members")
        if isinstance(raw_members, str):
            raw_members = frappe.parse_json(raw_members)
        if not isinstance(raw_members, list):
            frappe.throw("成员列表格式无效。", frappe.ValidationError)
        for item in raw_members:
            if not isinstance(item, dict):
                frappe.throw("成员记录格式无效。", frappe.ValidationError)
            uid = str(item.get("user_id") or item.get("user") or "").strip()
            if not uid or uid == "Guest" or not frappe.db.exists("User", uid):
                frappe.throw(f"成员账号不存在或无效：{uid or '(空)'}", frappe.ValidationError)
            if not cint(frappe.db.get_value("User", uid, "enabled")):
                frappe.throw(f"成员账号已停用，无法加入权限组：{uid}", frappe.ValidationError)
            tier = str(item.get("tier") or "staff").strip().lower()
            if tier not in {"staff", "manager"}:
                frappe.throw(f"成员岗位层级无效：{tier}", frappe.ValidationError)
            if normalized_members.get(uid) != "manager":
                normalized_members[uid] = tier
    elif existing_doc:
        for row in existing_doc.get("user_members", []):
            uid = str(row.user or "").strip()
            if not uid:
                continue
            tier = str(row.get("tier") or "").strip().lower()
            if tier not in {"staff", "manager"}:
                tier = "manager" if str(row.get("access_level") or "").lower() == "manager" else "staff"
            normalized_members[uid] = tier

    staff_profile = _ensure_tier_role_and_profile(group_name, "staff")
    manager_profile = _ensure_tier_role_and_profile(group_name, "manager")
    managed_roles = _all_managed_tier_roles([original_name, group_name])

    doc = existing_doc or frappe.new_doc("Restricted Access Group")
    doc.group_name = group_name
    doc.is_active = is_active
    doc.description = description
    doc.allow_confidential = allow_confidential
    if _has_column_safe("Restricted Access Group", "allow_confidential_staff"):
        doc.allow_confidential_staff = allow_conf_staff
    if _has_column_safe("Restricted Access Group", "allow_confidential_manager"):
        doc.allow_confidential_manager = allow_conf_manager
    doc.mask_stock_amount = mask_stock_amount
    doc.staff_role_profile = staff_profile
    doc.manager_role_profile = manager_profile
    doc.page_permissions_json = json.dumps(perms, ensure_ascii=False, sort_keys=True)

    doc.set("user_members", [
        {
            "user": uid,
            "tier": tier,
            "access_level": "manager" if tier == "manager" else "viewer",
        }
        for uid, tier in normalized_members.items()
    ])

    preserved_role_members = [
        {"role": r.role, "access_level": r.access_level}
        for r in doc.get("role_members", [])
        if r.role not in {staff_profile, manager_profile}
    ]
    if is_active and allow_confidential:
        preserved_role_members.extend([
            {"role": manager_profile, "access_level": "manager"},
            {"role": staff_profile, "access_level": "viewer"},
        ])
    doc.set("role_members", preserved_role_members)

    if doc.is_new():
        doc.insert()
        action_key = "create_group"
    else:
        doc.save()
        action_key = "update_group"

    auto_scoped_users: list[str] = []
    new_member_uids = set(normalized_members.keys())
    for uid in sorted(new_member_uids - old_member_uids):
        granted = _ensure_initial_company_scope(uid)
        if granted:
            auto_scoped_users.append(f"{uid}->{granted}")

    affected_uids = old_member_uids | new_member_uids
    _sync_page_roles_and_docperms(managed_roles)
    _sync_accounting_workspace_roles(managed_roles)
    for uid in sorted(affected_uids):
        _sync_user_role_profiles(uid, managed_roles)

    frappe.clear_cache()

    auth_pages = sum(
        1 for pair in perms.values()
        if cint(pair.get("staff", 0)) >= 1 or cint(pair.get("manager", 0)) >= 1
    )
    summary = (
        f"{'新建' if action_key == 'create_group' else '保存'}权限组【{group_name}】"
        f"（成员 {len(normalized_members)} 人，已授权页 {auth_pages} 页"
        f"{'，自动初始化公司范围 ' + str(len(auto_scoped_users)) + ' 人' if auto_scoped_users else ''}）"
    )
    _record_permission_audit(
        action_key,
        group_name,
        summary,
        {
            "is_active": is_active,
            "allow_confidential": allow_confidential,
            "allow_confidential_staff": allow_conf_staff,
            "allow_confidential_manager": allow_conf_manager,
            "mask_stock_amount": mask_stock_amount,
            "member_count": len(normalized_members),
            "authorized_pages": auth_pages,
            "auto_scoped": auto_scoped_users,
        },
    )

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    serialized = _serialize_groups(groups_raw, people)
    saved_group = next((g for g in serialized if g["name"] == doc.name), None)

    return {
        "group": saved_group,
        "groups": serialized,
        "people": people,
        "audits": _get_permission_audits(limit=100),
        "baseline_status": _build_baseline_status(),
    }


@frappe.whitelist(methods=["POST"])
def delete_permission_group(group_name: str) -> dict[str, Any]:
    """Unbind and delete a Restricted Access Group and clean up its managed Role Profiles."""
    _assert_system_manager()
    gname = str(group_name or "").strip()
    if not gname or not frappe.db.exists("Restricted Access Group", gname):
        frappe.throw(f"权限组不存在：{gname or '(空)'}", frappe.ValidationError)

    doc = frappe.get_doc("Restricted Access Group", gname)
    display_name = str(doc.group_name or doc.name)
    staff_role = str(doc.get("staff_role_profile") or _tier_role_name(display_name, "staff"))
    manager_role = str(doc.get("manager_role_profile") or _tier_role_name(display_name, "manager"))
    managed_roles = _all_managed_tier_roles([display_name, gname]) | {staff_role, manager_role}

    affected_uids = {str(r.user).strip() for r in doc.get("user_members", []) if r.user}
    if _table_exists_safe("User Role Profile"):
        affected_uids.update(
            frappe.get_all(
                "User Role Profile",
                filters={"role_profile": ["in", [staff_role, manager_role]], "parenttype": "User"},
                pluck="parent",
            )
        )
    affected_uids.update(
        frappe.get_all(
            "Has Role",
            filters={"role": ["in", [staff_role, manager_role]], "parenttype": "User"},
            pluck="parent",
        )
    )

    frappe.delete_doc("Restricted Access Group", doc.name)

    _sync_page_roles_and_docperms(managed_roles)
    _sync_accounting_workspace_roles(managed_roles)
    for uid in sorted(affected_uids):
        _sync_user_role_profiles(uid, managed_roles)

    for rp_name in (manager_role, staff_role):
        if frappe.db.exists("Role Profile", rp_name):
            frappe.delete_doc("Role Profile", rp_name)
        if frappe.db.exists("Role", rp_name):
            frappe.delete_doc("Role", rp_name)

    frappe.clear_cache()

    _record_permission_audit(
        "delete_group",
        display_name,
        f"删除权限组【{display_name}】并解绑 {len(affected_uids)} 名成员授权",
        {"unbound_users": sorted(affected_uids)},
    )

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    return {
        "deleted": gname,
        "groups": _serialize_groups(groups_raw, people),
        "people": people,
        "audits": _get_permission_audits(limit=100),
        "baseline_status": _build_baseline_status(),
    }


@frappe.whitelist(methods=["POST"])
def save_user_permission_scope(
    user_id: str,
    group_assignments: str | list[dict[str, Any]] | None = None,
    scope_companies: str | list[str] | None = None,
) -> dict[str, Any]:
    """Update one user's superposed permission groups and Company User Permission scope."""
    _assert_system_manager()
    uid = str(user_id or "").strip()
    if not uid or uid == "Guest" or not frappe.db.exists("User", uid):
        frappe.throw(f"账号不存在或无效：{uid or '(空)'}", frappe.ValidationError)

    parsed_assignments: dict[str, str] = {}
    if group_assignments is not None:
        raw_assignments = frappe.parse_json(group_assignments) if isinstance(group_assignments, str) else group_assignments
        if not isinstance(raw_assignments, list):
            frappe.throw("权限组分配格式无效。", frappe.ValidationError)
        for item in raw_assignments:
            if not isinstance(item, dict):
                frappe.throw("权限组分配条目格式无效。", frappe.ValidationError)
            gname = str(item.get("group_name") or "").strip()
            tier = str(item.get("tier") or "staff").strip().lower()
            if not gname or not frappe.db.exists("Restricted Access Group", gname):
                frappe.throw(f"权限组不存在：{gname or '(空)'}", frappe.ValidationError)
            if tier not in {"staff", "manager"}:
                frappe.throw(f"岗位层级无效：{tier}", frappe.ValidationError)
            if parsed_assignments.get(gname) != "manager":
                parsed_assignments[gname] = tier

    target_companies: list[str] | None = None
    if scope_companies is not None:
        raw_companies = frappe.parse_json(scope_companies) if isinstance(scope_companies, str) else scope_companies
        if not isinstance(raw_companies, list):
            frappe.throw("公司范围列表格式无效。", frappe.ValidationError)
        cleaned: list[str] = []
        for comp in raw_companies:
            cname = str(comp or "").strip()
            if not cname:
                frappe.throw("公司名称不能为空。", frappe.ValidationError)
            if not frappe.db.exists("Company", cname):
                frappe.throw(f"公司不存在：{cname}", frappe.ValidationError)
            if cname not in cleaned:
                cleaned.append(cname)
        target_companies = cleaned

    # 1. Update Company User Permissions ONLY for this single user_id.
    if target_companies is not None:
        existing_rows = frappe.get_all(
            "User Permission",
            filters={"user": uid, "allow": "Company"},
            fields=["name", "for_value", "is_default"],
        )
        existing_by_val = {row["for_value"]: row["name"] for row in existing_rows}
        has_kept_default = any(
            int(row.get("is_default") or 0) == 1 and row["for_value"] in set(target_companies)
            for row in existing_rows
        )
        target_set = set(target_companies)
        for val, row_name in existing_by_val.items():
            if val not in target_set:
                frappe.delete_doc("User Permission", row_name)
        for idx, cname in enumerate(target_companies):
            if cname not in existing_by_val:
                up = frappe.new_doc("User Permission")
                up.user = uid
                up.allow = "Company"
                up.for_value = cname
                if not has_kept_default and idx == 0:
                    up.is_default = 1
                    has_kept_default = True
                up.apply_to_all_doctypes = 1
                up.insert()
            elif not has_kept_default and idx == 0:
                frappe.db.set_value("User Permission", existing_by_val[cname], "is_default", 1)
                has_kept_default = True

    # 2. Update Restricted Access Group membership rows when group_assignments is supplied.
    if group_assignments is not None and _table_exists_safe("Restricted Access Group"):
        all_groups = frappe.get_all("Restricted Access Group", pluck="name")
        for gname in all_groups:
            gdoc = frappe.get_doc("Restricted Access Group", gname)
            key = str(gdoc.group_name or gdoc.name)
            desired_tier = parsed_assignments.get(gdoc.name) or parsed_assignments.get(key)
            current_rows = list(gdoc.get("user_members", []))
            had_user = any(str(r.user or "").strip() == uid for r in current_rows)
            new_rows = []
            changed = False
            for r in current_rows:
                if str(r.user or "").strip() == uid:
                    if desired_tier:
                        cur_tier = str(r.get("tier") or ("manager" if r.access_level == "manager" else "staff")).lower()
                        if cur_tier != desired_tier:
                            changed = True
                        new_rows.append({
                            "user": uid,
                            "tier": desired_tier,
                            "access_level": "manager" if desired_tier == "manager" else "viewer",
                        })
                    else:
                        changed = True
                else:
                    new_rows.append({
                        "user": r.user,
                        "tier": str(r.get("tier") or ("manager" if r.access_level == "manager" else "staff")).lower(),
                        "access_level": r.access_level,
                    })
            if desired_tier and not had_user:
                new_rows.append({
                    "user": uid,
                    "tier": desired_tier,
                    "access_level": "manager" if desired_tier == "manager" else "viewer",
                })
                changed = True
            if changed:
                gdoc.set("user_members", new_rows)
                gdoc.save()

    managed_roles = _all_managed_tier_roles()
    _sync_user_role_profiles(uid, managed_roles)
    frappe.clear_cache(user=uid)

    person_label = str(frappe.db.get_value("User", uid, "full_name") or uid)
    company_desc = "、".join(target_companies) if target_companies is not None else "保持原范围"
    group_desc = "、".join(f"{k}({v})" for k, v in sorted(parsed_assignments.items())) if group_assignments is not None else "保持原组"
    _record_permission_audit(
        "update_user_scope",
        uid,
        f"更新成员【{person_label}】权限范围：组={group_desc or '无'}；公司={company_desc or '未设'}",
        {
            "user_id": uid,
            "group_assignments": parsed_assignments if group_assignments is not None else None,
            "scope_companies": target_companies,
        },
    )

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    person = next((p for p in people if p.get("user_id") == uid), None)
    return {
        "person": person,
        "people": people,
        "groups": _serialize_groups(groups_raw, people),
        "audits": _get_permission_audits(limit=100),
    }


@frappe.whitelist(methods=["POST"])
def batch_assign_permission_group(
    user_ids: str | list[str],
    group_name: str,
    tier: str = "staff",
) -> dict[str, Any]:
    """Batch-assign a permission group and tier to multiple users without overwriting scopes."""
    _assert_system_manager()
    raw_uids = frappe.parse_json(user_ids) if isinstance(user_ids, str) else user_ids
    if not isinstance(raw_uids, list) or not raw_uids:
        frappe.throw("请至少选择一名具备系统账号的员工。", frappe.ValidationError)

    gname = str(group_name or "").strip()
    if not gname or not frappe.db.exists("Restricted Access Group", gname):
        frappe.throw(f"权限组不存在：{gname or '(空)'}", frappe.ValidationError)

    clean_tier = str(tier or "staff").strip().lower()
    if clean_tier not in {"staff", "manager"}:
        frappe.throw(f"岗位层级无效：{clean_tier}", frappe.ValidationError)

    target_uids: list[str] = []
    for raw_uid in raw_uids:
        uid = str(raw_uid or "").strip()
        if not uid or uid == "Guest" or not frappe.db.exists("User", uid):
            frappe.throw(f"账号不存在或无效：{uid or '(空)'}", frappe.ValidationError)
        if not cint(frappe.db.get_value("User", uid, "enabled")):
            frappe.throw(f"账号已停用，无法加入权限组：{uid}", frappe.ValidationError)
        if uid not in target_uids:
            target_uids.append(uid)

    gdoc = frappe.get_doc("Restricted Access Group", gname)
    display_name = str(gdoc.group_name or gdoc.name)
    if not gdoc.get("staff_role_profile"):
        gdoc.staff_role_profile = _ensure_tier_role_and_profile(display_name, "staff")
    if not gdoc.get("manager_role_profile"):
        gdoc.manager_role_profile = _ensure_tier_role_and_profile(display_name, "manager")

    existing_map: dict[str, str] = {}
    ordered_existing: list[str] = []
    for r in gdoc.get("user_members", []):
        uid = str(r.user or "").strip()
        if not uid:
            continue
        cur_tier = str(r.get("tier") or ("manager" if r.access_level == "manager" else "staff")).lower()
        existing_map[uid] = cur_tier
        if uid not in ordered_existing:
            ordered_existing.append(uid)

    newly_added: list[str] = []
    for uid in target_uids:
        if uid not in existing_map:
            ordered_existing.append(uid)
            newly_added.append(uid)
        existing_map[uid] = clean_tier

    gdoc.set("user_members", [
        {
            "user": uid,
            "tier": existing_map[uid],
            "access_level": "manager" if existing_map[uid] == "manager" else "viewer",
        }
        for uid in ordered_existing
    ])
    gdoc.save()

    auto_scoped: list[str] = []
    for uid in newly_added:
        granted = _ensure_initial_company_scope(uid)
        if granted:
            auto_scoped.append(f"{uid}->{granted}")

    managed_roles = _all_managed_tier_roles([display_name])
    for uid in target_uids:
        _sync_user_role_profiles(uid, managed_roles)
    frappe.clear_cache()

    _record_permission_audit(
        "batch_assign",
        display_name,
        f"批量为 {len(target_uids)} 名账号叠加权限组【{display_name}】（{'管理岗' if clean_tier == 'manager' else '员工岗'}）",
        {
            "user_ids": target_uids,
            "group_name": display_name,
            "tier": clean_tier,
            "auto_scoped": auto_scoped,
        },
    )

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    return {
        "group_name": display_name,
        "tier": clean_tier,
        "assigned_count": len(target_uids),
        "auto_scoped": auto_scoped,
        "groups": _serialize_groups(groups_raw, people),
        "people": people,
        "audits": _get_permission_audits(limit=100),
    }


@frappe.whitelist(methods=["GET", "POST"])
def simulate_permission_sandbox(
    user_id: str,
    page_name: str,
    company: str = "",
    action: str = "read",
) -> dict[str, Any]:
    """Simulate real server-side authorization verdict for a user, page, company, and action."""
    _assert_system_manager()
    uid = str(user_id or "").strip()
    pname = str(page_name or "").strip()
    req_company = str(company or "").strip()
    req_action = str(action or "read").strip().lower()

    if not uid or not frappe.db.exists("User", uid):
        frappe.throw(f"目标账号不存在：{uid or '(空)'}", frappe.ValidationError)
    if not pname:
        frappe.throw("请选择需要验证的工作台页面。", frappe.ValidationError)
    if req_action not in _PAGE_ACTION_REQUIRED_TIER:
        frappe.throw(f"未知的验证动作：{req_action}", frappe.ValidationError)

    is_sys_mgr = _has_system_access(uid)
    required_tier = _PAGE_ACTION_REQUIRED_TIER[req_action]
    effective_flags = _resolve_effective_page_flags(pname, user=uid)
    effective_tier = get_user_page_tier(pname, user=uid)
    if req_action == "full":
        page_allowed = any(cint(effective_flags.get(k, 0)) for k in ("delete", "cancel", "amend", "lock"))
    else:
        flag_key = _ACTION_TO_NATIVE_FLAG.get(req_action, "read")
        page_allowed = bool(effective_flags.get(flag_key, 0))

    allowed_companies_set = get_allowed_companies(uid)
    allowed_companies = None if allowed_companies_set is None else sorted(allowed_companies_set)
    if is_sys_mgr or allowed_companies_set is None:
        company_allowed = True
    elif req_company:
        company_allowed = req_company in allowed_companies_set
    else:
        company_allowed = bool(allowed_companies_set)

    mask_stock = should_mask_stock_amounts(uid)
    allow_conf = can_view_confidential_expenses(uid)

    matched_groups: list[dict[str, Any]] = []
    for m in _get_user_active_group_memberships(uid):
        g = m["group"]
        pair = g["perms"].get(pname) or {}
        m_flags = _resolve_pair_flags(pair, m["tier"])
        matched_groups.append({
            "group_name": g["group_name"],
            "tier": m["tier"],
            "page_tier": _flags_to_tier_int(m_flags),
            "page_flags": m_flags,
            "allow_confidential": 1 if _group_allows_confidential_for_tier(g, m["tier"]) else 0,
            "mask_stock_amount": cint(g.get("mask_stock_amount", 1)),
        })

    allowed = bool(page_allowed and company_allowed)
    granted_flag_names = [k for k in NATIVE_PERMISSION_FLAGS if k != "if_owner" and effective_flags.get(k)]
    scope_owner_note = "（限本人创建）" if effective_flags.get("if_owner") else ""
    checks = [
        {
            "key": "page_tier",
            "label": "工作台原生动作能力",
            "passed": page_allowed,
            "detail": (
                f"已开通能力：{', '.join(granted_flag_names) or '无'}{scope_owner_note}；"
                f"请求动作【{req_action}】{'放行' if page_allowed else '被禁止'}"
            ),
        },
        {
            "key": "company_scope",
            "label": "公司数据范围",
            "passed": company_allowed,
            "detail": (
                "系统管理员全局范围"
                if allowed_companies is None
                else (
                    f"目标公司【{req_company}】在授权范围 {allowed_companies}"
                    if req_company and company_allowed
                    else (
                        f"已授权公司 {allowed_companies}"
                        if allowed_companies and company_allowed
                        else f"未授权访问【{req_company or '任意公司'}】（当前范围：{allowed_companies or '未配置'}）"
                    )
                )
            ),
        },
        {
            "key": "stock_mask",
            "label": "库存单价金额脱敏",
            "passed": True,
            "detail": "已强制屏蔽单价与金额（仅看数量）" if mask_stock else "允许查看库存单价与金额",
        },
        {
            "key": "confidential",
            "label": "高权限受限单据与机密费用",
            "passed": True,
            "detail": "允许查看高权限受限单据与机密条目" if allow_conf else "仅看普通单据（受限单据列表隐藏且直链 403）",
        },
    ]

    return {
        "user_id": uid,
        "page_name": pname,
        "company": req_company,
        "action": req_action,
        "required_tier": required_tier,
        "effective_tier": effective_tier,
        "effective_flags": effective_flags,
        "tier_label": TIER_LABELS.get(effective_tier, "禁止"),
        "is_system_manager": is_sys_mgr,
        "page_allowed": page_allowed,
        "company_allowed": company_allowed,
        "allowed_companies": allowed_companies,
        "allowed": allowed,
        "http_status": 200 if allowed else 403,
        "verdict": "200 允许" if allowed else "403 拒绝访问",
        "mask_stock_amount": mask_stock,
        "allow_confidential": allow_conf,
        "matched_groups": matched_groups,
        "checks": checks,
    }


def _run_with_deadlock_retry(callback, *, attempts: int = 4, delay: float = 0.08):
    """Execute a read-modify-write callback, retrying MariaDB/InnoDB deadlocks safely."""
    raw_exc = getattr(frappe, "QueryDeadlockError", None)
    deadlock_exc = (
        raw_exc
        if isinstance(raw_exc, type) and issubclass(raw_exc, BaseException)
        else ()
    )
    max_attempts = max(1, int(attempts or 1))
    for attempt in range(max_attempts):
        try:
            return callback()
        except deadlock_exc:
            if getattr(frappe, "db", None) and callable(getattr(frappe.db, "rollback", None)):
                frappe.db.rollback()
            if attempt >= max_attempts - 1:
                raise
            time.sleep(delay * (attempt + 1))
    return None


@frappe.whitelist(methods=["POST"])
def save_p2p_if_owner_policy(
    target_type: str,
    target_name: str = "",
    doctypes: str | list[str] | None = None,
    enabled: int | bool | None = None,
    policy_map: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Save per-role or per-user PO/PR/PI if_owner policy and sync Custom DocPerm."""
    _assert_system_manager()
    ttype = str(target_type or "").strip().lower()
    if ttype not in {"role", "user"}:
        frappe.throw("策略目标类型必须为 role 或 user。", frappe.ValidationError)

    default_key = P2P_ROLE_IF_OWNER_DEFAULT_KEY if ttype == "role" else P2P_USER_IF_OWNER_DEFAULT_KEY

    def _validate_target_exists(name: str) -> str:
        clean = str(name or "").strip()
        if not clean:
            frappe.throw("请提供有效的目标角色或账号名称。", frappe.ValidationError)
        if ttype == "role":
            if clean in {"Administrator", "System Manager", "Guest", "All"}:
                frappe.throw(f"系统内置角色不支持配置仅看本人限制：{clean}", frappe.ValidationError)
            if not frappe.db.exists("Role", clean):
                frappe.throw(f"角色不存在：{clean}", frappe.ValidationError)
        else:
            if clean in {"Administrator", "Guest"}:
                frappe.throw(f"系统内置账号不支持配置仅看本人限制：{clean}", frappe.ValidationError)
            if not frappe.db.exists("User", clean):
                frappe.throw(f"账号不存在：{clean}", frappe.ValidationError)
        return clean

    validated_map_items: list[tuple[str, list[str]]] | None = None
    clean_single_target = ""
    norm_single_dts: list[str] = []

    if policy_map is not None:
        parsed_map = frappe.parse_json(policy_map) if isinstance(policy_map, str) else policy_map
        if not isinstance(parsed_map, dict):
            frappe.throw("if_owner 策略映射格式无效。", frappe.ValidationError)
        validated_map_items = [
            (_validate_target_exists(raw_target), _normalize_p2p_if_owner_doctypes(raw_dts, strict=True))
            for raw_target, raw_dts in parsed_map.items()
        ]
    else:
        clean_single_target = _validate_target_exists(target_name)
        norm_single_dts = _normalize_p2p_if_owner_doctypes(doctypes, strict=True)

    def _apply_policy_update() -> dict[str, list[str]]:
        current_map = _load_p2p_if_owner_map(default_key)
        updated_targets: dict[str, list[str]] = {}

        if validated_map_items is not None:
            for clean_target, norm_dts in validated_map_items:
                if norm_dts:
                    current_map[clean_target] = norm_dts
                else:
                    current_map.pop(clean_target, None)
                updated_targets[clean_target] = norm_dts
        else:
            if enabled is None:
                next_dts = norm_single_dts
            else:
                existing_set = set(current_map.get(clean_single_target, []))
                turn_on = bool(cint(enabled)) if not isinstance(enabled, bool) else enabled
                if turn_on:
                    existing_set.update(norm_single_dts)
                else:
                    existing_set.difference_update(norm_single_dts)
                next_dts = [dt for dt in P2P_CONFIGURABLE_IF_OWNER_DOCTYPES if dt in existing_set]
            if next_dts:
                current_map[clean_single_target] = next_dts
            else:
                current_map.pop(clean_single_target, None)
            updated_targets[clean_single_target] = next_dts

        _save_p2p_if_owner_map(default_key, current_map)

        synced_doctypes: dict[str, list[str]] = {}
        if ttype == "role":
            for rname, r_doctypes in updated_targets.items():
                synced_doctypes[rname] = _sync_role_custom_docperm_if_owner(rname, r_doctypes)

        target_desc = "、".join(
            f"{k}=[{','.join(v) or '无'}]" for k, v in sorted(updated_targets.items())
        )
        summary = f"更新按{'角色' if ttype == 'role' else '用户'} PO/PR/PI 仅看本人策略：{target_desc}"
        _record_permission_audit(
            "save_p2p_if_owner_policy",
            ", ".join(sorted(updated_targets.keys())) or ttype,
            summary,
            {
                "target_type": ttype,
                "updated": updated_targets,
                "synced_custom_docperm": synced_doctypes,
            },
        )
        return updated_targets

    updated_targets = _run_with_deadlock_retry(_apply_policy_update)
    frappe.clear_cache()

    groups_raw = _load_permission_groups_runtime(active_only=False)
    people = _build_people_directory(groups_raw)
    return {
        "target_type": ttype,
        "target_name": str(target_name or "").strip(),
        "updated": updated_targets,
        "p2p_if_owner_policy": _get_p2p_if_owner_policy_payload(),
        "people": people,
        "groups": _serialize_groups(groups_raw, people),
        "audits": _get_permission_audits(limit=100),
    }


@frappe.whitelist(methods=["POST"])
def set_procurement_p2p_flags(
    p2p_flags: str | dict[str, Any] | None = None,
    rollback_all: int | bool = False,
    flags: str | dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Persist v2.2.0 procurement P2P routing flags or trigger instant rollback."""
    _assert_system_manager()
    effective_input = p2p_flags if p2p_flags is not None else flags
    parsed_updates: dict[str, bool] = {}

    if effective_input is not None and effective_input != "":
        parsed = frappe.parse_json(effective_input) if isinstance(effective_input, str) else effective_input
        if not isinstance(parsed, dict):
            frappe.throw("P2P 开关参数格式无效。", frappe.ValidationError)
        unknown_keys = sorted(set(parsed.keys()) - set(PROCUREMENT_P2P_FLAG_KEYS))
        if unknown_keys:
            frappe.throw(
                f"存在未注册的 P2P 开关：{', '.join(unknown_keys)}",
                frappe.ValidationError,
            )
        for key, raw_val in parsed.items():
            if isinstance(raw_val, str):
                parsed_updates[key] = raw_val.strip().lower() in {"1", "true", "yes", "on"}
            else:
                parsed_updates[key] = bool(raw_val)

    is_rollback = (
        rollback_all.strip().lower() in {"1", "true", "yes", "on"}
        if isinstance(rollback_all, str)
        else bool(cint(rollback_all) if not isinstance(rollback_all, bool) else rollback_all)
    )

    def _apply_flags_update() -> dict[str, bool]:
        merged = _get_effective_p2p_flags_payload()
        merged.update(parsed_updates)
        if is_rollback:
            for native_key in P2P_NATIVE_STAGE_FLAG_KEYS:
                merged[native_key] = False

        frappe.db.set_default(
            PROCUREMENT_P2P_FLAGS_DEFAULT_KEY,
            json.dumps(merged, ensure_ascii=False, sort_keys=True),
        )

        enabled_native = [k for k in P2P_NATIVE_STAGE_FLAG_KEYS if merged.get(k)]
        summary = (
            "一键回退全部 P2P 原生单据开关至原工作台"
            if is_rollback
            else f"更新 P2P 原生单据开关（已开启：{', '.join(enabled_native) or '无'}）"
        )
        _record_permission_audit(
            "set_procurement_p2p_flags",
            PROCUREMENT_P2P_FLAGS_DEFAULT_KEY,
            summary,
            {"flags": merged, "rollback_all": is_rollback},
        )
        return merged

    merged = _run_with_deadlock_retry(_apply_flags_update)
    frappe.clear_cache()

    return {
        "flags": merged,
        "rollback_all": is_rollback,
        "audits": _get_permission_audits(limit=100),
    }
