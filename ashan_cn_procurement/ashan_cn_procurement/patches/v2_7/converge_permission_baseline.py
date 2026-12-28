# -*- coding: utf-8 -*-
# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import json

import frappe

from ashan_cn_procurement.services.authorization_service import (
    PERMISSION_PAGE_CATALOG,
    _get_permission_audits,
    _record_permission_audit,
    resync_all_active_permission_groups,
)

BASELINE_PAGE_ROLES: dict[str, list[str]] = {
    "qifu-billing-workbench": ["Accounts Manager", "Accounts User", "System Manager"],
    "jizhong-billing-workbench": ["Accounts Manager", "Accounts User", "System Manager"],
    "reimbursement-picker": ["Accounts Manager", "Accounts User", "System Manager"],
    "wire-transfer-picker": ["Accounts Manager", "Accounts User", "System Manager"],
    "contract-workbench": ["Accounts Manager", "Purchase Manager", "Stock Manager", "System Manager"],
    "meal-settlement-workbench": [
        "Accounts Manager",
        "HR Manager",
        "HR User",
        "Payroll Manager",
        "Payroll Operator",
        "System Manager",
    ],
    "stock-ledger-workbench": [
        "Accounts Manager",
        "Accounts User",
        "Stock Manager",
        "Stock User",
        "System Manager",
    ],
    "permission-center": ["System Manager"],
}

ACCOUNTING_WORKSPACE_ROLES = ["Accounts Manager", "Accounts User", "System Manager"]


def _build_perms(page_tiers: dict[str, tuple[int, int]]) -> str:
    payload: dict[str, dict[str, int]] = {}
    for page_name in PERMISSION_PAGE_CATALOG:
        staff_tier, manager_tier = page_tiers.get(page_name, (0, 0))
        if staff_tier or manager_tier:
            payload[page_name] = {
                "staff": int(staff_tier),
                "manager": int(manager_tier),
            }
    return json.dumps(payload, ensure_ascii=False, sort_keys=True)


def _baseline_permission_groups() -> list[dict]:
    return [
        {
            "group_name": "财务组",
            "is_active": 1,
            "description": "财务日常对账、报销整算、自办电汇、发票与月结工作台基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 0,
            "page_permissions_json": _build_perms({
                "qifu-billing-workbench": (2, 3),
                "jizhong-billing-workbench": (2, 3),
                "reimbursement-picker": (2, 3),
                "wire-transfer-picker": (2, 3),
                "monthly-settlement-picker": (2, 3),
                "purchase-invoice-center": (2, 3),
                "tax-invoice-center": (2, 3),
                "stock-ledger-workbench": (1, 2),
                "monthly-closing-center": (2, 3),
                "print-template-studio": (1, 3),
            }),
        },
        {
            "group_name": "采购组",
            "is_active": 1,
            "description": "采购请购、合同执行、收货追踪与采购发票核对基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 1,
            "page_permissions_json": _build_perms({
                "procurement-execution-workbench": (2, 3),
                "procurement-flow-overview": (1, 2),
                "material-request-workbench": (2, 3),
                "contract-workbench": (2, 3),
                "purchase-invoice-center": (2, 2),
                "stock-ledger-workbench": (1, 1),
            }),
        },
        {
            "group_name": "仓库组",
            "is_active": 1,
            "description": "物料入库、领料出库与库存数量台账基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 1,
            "page_permissions_json": _build_perms({
                "material-receipt-workbench": (2, 3),
                "stock-issue-workbench": (2, 3),
                "stock-ledger-workbench": (2, 3),
            }),
        },
        {
            "group_name": "人事薪酬组",
            "is_active": 1,
            "description": "祺富薪酬、吉众薪酬与餐费结算基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 1,
            "page_permissions_json": _build_perms({
                "qifu-hr-salary-workbench": (2, 3),
                "jizhong-hr-salary-workbench": (2, 3),
                "meal-settlement-workbench": (2, 3),
            }),
        },
        {
            "group_name": "油卡车队组",
            "is_active": 1,
            "description": "油卡台账与车辆高速费结算基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 1,
            "page_permissions_json": _build_perms({
                "oil-card-ledger": (2, 3),
                "vehicle-toll-ledger": (2, 3),
            }),
        },
        {
            "group_name": "物业合规组",
            "is_active": 1,
            "description": "物业水电、租赁结算与环保特种设备合规基线权限组",
            "allow_confidential": 0,
            "mask_stock_amount": 1,
            "page_permissions_json": _build_perms({
                "property-settlement-workbench": (2, 3),
                "lease-settlement-workbench": (2, 3),
                "environmental-management": (2, 3),
                "special-equipment-center": (2, 3),
            }),
        },
        {
            "group_name": "总经办全览组",
            "is_active": 1,
            "description": "跨业务全模块全权督导与机密费用查阅基线权限组",
            "allow_confidential": 1,
            "mask_stock_amount": 0,
            "page_permissions_json": _build_perms(
                {page_name: (2, 3) for page_name in PERMISSION_PAGE_CATALOG}
            ),
        },
    ]


def _converge_page_roles() -> None:
    if not frappe.db.table_exists("Page"):
        return
    for page_name, roles in BASELINE_PAGE_ROLES.items():
        if not frappe.db.exists("Page", page_name):
            continue
        page_doc = frappe.get_doc("Page", page_name)
        current_roles = sorted(r.role for r in page_doc.get("roles", []))
        target_roles = sorted(roles)
        if current_roles != target_roles:
            page_doc.set("roles", [{"role": role} for role in target_roles])
            page_doc.save()


def _converge_accounting_workspace() -> None:
    ws_name = "Accounting and Finance"
    if not frappe.db.table_exists("Workspace") or not frappe.db.exists("Workspace", ws_name):
        return
    ws_doc = frappe.get_doc("Workspace", ws_name)
    current_roles = sorted(r.role for r in ws_doc.get("roles", []))
    target_roles = sorted(ACCOUNTING_WORKSPACE_ROLES)
    if int(ws_doc.public or 0) != 0 or current_roles != target_roles:
        ws_doc.public = 0
        ws_doc.set("roles", [{"role": role} for role in target_roles])
        ws_doc.save()


def _seed_baseline_permission_groups_if_empty() -> None:
    if not frappe.db.table_exists("Restricted Access Group"):
        return

    existing_count = frappe.db.count("Restricted Access Group")
    specs = _baseline_permission_groups()
    if existing_count == 0:
        for spec in specs:
            if frappe.db.exists("Restricted Access Group", spec["group_name"]):
                continue
            doc = frappe.new_doc("Restricted Access Group")
            doc.group_name = spec["group_name"]
            doc.is_active = spec["is_active"]
            doc.description = spec["description"]
            doc.allow_confidential = spec["allow_confidential"]
            doc.mask_stock_amount = spec["mask_stock_amount"]
            doc.page_permissions_json = spec["page_permissions_json"]
            doc.set("user_members", [])
            doc.set("role_members", [])
            doc.insert()
        return

    # Backfill baseline groups only if they were inserted before schema sync
    # left page_permissions_json blank/null and have no members yet.
    for spec in specs:
        if not frappe.db.exists("Restricted Access Group", spec["group_name"]):
            continue
        doc = frappe.get_doc("Restricted Access Group", spec["group_name"])
        if not str(doc.get("page_permissions_json") or "").strip() and not doc.get("user_members"):
            doc.is_active = spec["is_active"]
            doc.description = spec["description"]
            doc.allow_confidential = spec["allow_confidential"]
            doc.mask_stock_amount = spec["mask_stock_amount"]
            doc.page_permissions_json = spec["page_permissions_json"]
            doc.save()


def execute() -> None:
    """Idempotently converge R4 security baseline without altering any User Permission."""
    frappe.reload_doc("ashan_cn_procurement", "doctype", "restricted_access_group_user")
    frappe.reload_doc("ashan_cn_procurement", "doctype", "restricted_access_group")
    _converge_page_roles()
    _converge_accounting_workspace()
    _seed_baseline_permission_groups_if_empty()
    resync_all_active_permission_groups()
    if not _get_permission_audits(limit=1):
        _record_permission_audit(
            "基线收敛",
            "安全基线",
            "已完成采购移除账单/整算/电汇权限、仓库库存脱敏及业务权限组基线初始化",
            {"patch": "v2_7.converge_permission_baseline"},
        )
    frappe.clear_cache()
