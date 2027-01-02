# ASHAN-UNIFIED-V2: permission-aware SQL read models
"""Procurement order picker and downstream document generation domain services.

Provides permission-aware candidate pooling and transactional draft document
generation across the full 5-step procurement business lifecycle in both
Detail View (明细视图) and Doc View (单号视图):
1. Material Request (采购申请 / 物料申请)
2. Material Request -> Purchase Order (采购订货)
3. Purchase Order -> Purchase Receipt (采购入库)
4. Purchase Receipt -> Purchase Invoice (采购开票)
5. Purchase Invoice -> Reimbursement Request (报销付款)
"""

from __future__ import annotations

from collections import defaultdict, deque
from collections.abc import Iterable
from decimal import Decimal
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, getdate, nowdate

from ashan_cn_procurement.reimbursement.service import (
    _allocate_invoice_remaining,
    _build_quota_conflict_message,
    get_purchase_invoice_item_candidates,
    get_purchase_invoices_quota_map,
    get_rr_expense_mode_profile,
    normalize_names,
    normalize_requested_amounts,
    prepare_settlement_sources,
    release_reservations_for_purchase_invoices,
    resolve_valid_reimbursement_payee,
    run_with_deadlock_retry,
)
from ashan_cn_procurement.services.authorization_service import (
    apply_bill_folding_if_requested,
    assert_company_access,
    assert_invoice_sources_readable,
    assert_module_access,
    can_view_all_mr,
    can_view_all_rr,
    can_view_confidential_expenses,
    can_view_procurement_commercial_info,
    ensure_p2p_baseline_permissions,
    get_allowed_companies,
    is_p2p_owner_only,
    monthly_purchase_access,
)
from ashan_cn_procurement.services.permission_query_service import (
    assert_doctype_permission,
    assert_standard_lifecycle_permissions,
    filter_rows_by_doctype_permission,
    permitted_document_names,
)
from ashan_cn_procurement.overrides.document_details import (
    attach_full_doc_details,
    patch_transaction_base_zero_rate_validation,
)
from ashan_cn_procurement.overrides.purchase_invoice_tax import (
    NO_INVOICE_SUPPLIER,
    ensure_no_invoice_supplier,
    reconcile_po_billed_amt_on_prs,
)
patch_transaction_base_zero_rate_validation()
from ashan_cn_procurement.services.work_context_service import get_effective_work_date
from ashan_cn_procurement.services.line_remark_guard import (
    assert_mr_origin_remark_unchanged,
    resolve_mr_origin_remark,
)


PROCUREMENT_STAGE_DOCUMENTS = {
    "item_to_mr": ("Material Request", "Material Request"),
    "mr_to_po": ("Material Request", "Purchase Order"),
    "po_to_pr": ("Purchase Order", "Purchase Receipt"),
    "pr_to_pi": ("Purchase Receipt", "Purchase Invoice"),
    "pi_to_rr": ("Purchase Invoice", "Reimbursement Request"),
    "pi_to_pay": ("Purchase Invoice", "Payment Entry"),
}

PROCUREMENT_WORKBENCH_STAGES = {
    "request": ("item_to_mr",),
    "execution": ("mr_to_po", "pr_to_pi", "pi_to_rr", "pi_to_pay"),
    "receipt": ("po_to_pr",),
    "overview": ("item_to_mr", "mr_to_po", "po_to_pr", "pr_to_pi", "pi_to_rr", "pi_to_pay"),
}

PROCUREMENT_MANAGER_ROLES = {
    "System Manager",
    "Purchase Manager",
    "Stock Manager",
    "Accounts Manager",
}

SETTLEMENT_METHOD_TO_BIZ_MODE = {
    "报销": "报销",
    "现金": "现金",
    "电汇": "电汇申请",
    "现金支付": "现金",
    "电汇支付": "电汇申请",
}


def _build_existing_row_lookup(existing_rows: Iterable[Any]) -> tuple[dict[str, Any], dict[str, deque]]:
    """Build row-name and per-item-code queue lookups to avoid duplicate item_code collisions."""
    by_name: dict[str, Any] = {}
    by_code: dict[str, deque] = defaultdict(deque)
    for row in existing_rows or []:
        row_name = getattr(row, "name", None)
        if row_name:
            by_name[row_name] = row
        code = (getattr(row, "item_code", None) or "").strip()
        if code:
            by_code[code].append(row)
    return by_name, by_code


def _pop_existing_row(it: dict, by_name: dict[str, Any], by_code: dict[str, deque]) -> Any:
    """Match an incoming item payload against existing child rows by row name first, then FIFO item_code."""
    row_name = (it.get("name") or it.get("row_name") or "").strip()
    if row_name and row_name in by_name:
        matched = by_name[row_name]
        code = (getattr(matched, "item_code", None) or "").strip()
        if code and code in by_code and matched in by_code[code]:
            by_code[code].remove(matched)
        return matched
    item_code = (it.get("item_code") or "").strip()
    if item_code and by_code.get(item_code):
        return by_code[item_code].popleft()
    return None


def _resolve_mr_provenance_for_pr_item(old_it: Any) -> tuple[str | None, str | None]:
    """Resolve (material_request, material_request_item) from an existing PR item or its linked PO item."""
    if not old_it:
        return None, None
    mr = getattr(old_it, "material_request", None) or None
    mri = getattr(old_it, "material_request_item", None) or None
    po_item = getattr(old_it, "purchase_order_item", None) or None
    if (not mr or not mri) and po_item and frappe.db.exists("Purchase Order Item", po_item):
        po_mr, po_mri = frappe.db.get_value(
            "Purchase Order Item", po_item, ["material_request", "material_request_item"]
        ) or (None, None)
        mr = mr or po_mr or None
        mri = mri or po_mri or None
    return mr, mri


def _resolve_mr_provenance_for_pi_item(old_it: Any) -> tuple[str | None, str | None]:
    """Resolve (material_request, material_request_item) from an existing PI item or its PR/PO item."""
    if not old_it:
        return None, None
    mr = getattr(old_it, "material_request", None) or None
    mri = getattr(old_it, "material_request_item", None) or None
    pr_detail = getattr(old_it, "pr_detail", None) or None
    po_detail = getattr(old_it, "po_detail", None) or None
    if (not mr or not mri) and pr_detail and frappe.db.exists("Purchase Receipt Item", pr_detail):
        pr_mr, pr_mri, pr_poi = frappe.db.get_value(
            "Purchase Receipt Item",
            pr_detail,
            ["material_request", "material_request_item", "purchase_order_item"],
        ) or (None, None, None)
        mr = mr or pr_mr or None
        mri = mri or pr_mri or None
        po_detail = po_detail or pr_poi or None
    if (not mr or not mri) and po_detail and frappe.db.exists("Purchase Order Item", po_detail):
        po_mr, po_mri = frappe.db.get_value(
            "Purchase Order Item", po_detail, ["material_request", "material_request_item"]
        ) or (None, None)
        mr = mr or po_mr or None
        mri = mri or po_mri or None
    return mr, mri


def _get_default_company_warehouse(company: str) -> str:
    """Return one deterministic active warehouse for a company."""
    configured_warehouse = (
        frappe.db.get_single_value("Stock Settings", "default_warehouse")
        if frappe.get_meta("Stock Settings").has_field("default_warehouse") else None
    )
    if configured_warehouse:
        warehouse = frappe.db.get_value(
            "Warehouse",
            configured_warehouse,
            ["name", "company", "is_group"],
            as_dict=True,
        )
        if warehouse and warehouse.company == company and not cint(warehouse.is_group):
            return warehouse.name

    warehouses = frappe.get_all(
        "Warehouse",
        filters={"company": company, "is_group": 0},
        pluck="name",
        order_by="warehouse_name ASC, name ASC",
        limit_page_length=1,
    )
    return warehouses[0] if warehouses else ""


def _allocate_invoice_outstanding(rows: list[dict], outstanding_amount: float) -> dict[str, float]:
    """Allocate one invoice balance across its source rows without duplication."""
    source_rows = [row for row in rows if flt(row.get("gross_amount")) > 0]
    source_total = sum(flt(row.get("gross_amount")) for row in source_rows)
    if not source_rows or source_total <= 0:
        return {}

    remaining = flt(outstanding_amount, 2)
    allocations: dict[str, float] = {}
    for index, row in enumerate(source_rows):
        row_name = row.get("pii_name")
        if not row_name:
            continue
        allocated_amount = (
            remaining
            if index == len(source_rows) - 1
            else flt(flt(row.get("gross_amount")) / source_total * outstanding_amount, 2)
        )
        allocations[row_name] = allocated_amount
        remaining = flt(remaining - allocated_amount, 2)
    return allocations


def _is_procurement_manager() -> bool:
    """Return whether the current user may perform procurement management actions."""
    if frappe.session.user == "Administrator":
        return True
    return bool(set(frappe.get_roles(frappe.session.user)) & PROCUREMENT_MANAGER_ROLES)


def _get_stage_capability(stage: str) -> dict:
    """Return current-user permissions for one procurement lifecycle stage."""
    if stage not in PROCUREMENT_STAGE_DOCUMENTS:
        frappe.throw(_("不支持的采购流程阶段：{0}").format(stage))

    source_doctype, target_doctype = PROCUREMENT_STAGE_DOCUMENTS[stage]
    if stage == "mr_to_po":
        can_read = bool(
            frappe.has_permission("Material Request", "read")
            and frappe.has_permission("Purchase Order", "read")
        )
        can_create = bool(can_read and frappe.has_permission("Purchase Order", "create"))
    else:
        can_read = bool(frappe.has_permission(source_doctype, "read"))
        can_create = bool(can_read and frappe.has_permission(target_doctype, "create"))
    can_cancel = bool(frappe.has_permission(source_doctype, "cancel"))
    can_delete = bool(frappe.has_permission(source_doctype, "delete"))
    return {
        "can_read": can_read,
        "can_create": can_create,
        "can_write": bool(frappe.has_permission(source_doctype, "write")),
        "can_cancel": can_cancel,
        "can_delete": can_delete,
    }


def _assert_stage_access(stage: str, action: str = "read") -> None:
    """Enforce stage permissions independently of Page visibility."""
    capability = _get_stage_capability(stage)
    capability_key = {
        "read": "can_read",
        "create": "can_create",
        "write": "can_write",
        "cancel": "can_cancel",
        "delete": "can_delete",
    }.get(action)
    if not capability_key:
        frappe.throw(_("不支持的采购权限动作：{0}").format(action))
    if not capability.get(capability_key):
        frappe.throw(_("当前账号没有执行此采购阶段的权限。"), frappe.PermissionError)


@frappe.whitelist()
def get_procurement_workbench_context(workbench: str) -> dict:
    """Return server-authoritative stages and actions for one role workbench."""
    workbench_key = (workbench or "").strip().lower()
    requested_stages = PROCUREMENT_WORKBENCH_STAGES.get(workbench_key)
    if not requested_stages:
        frappe.throw(_("不支持的采购工作台。"))

    is_manager = _is_procurement_manager()
    if workbench_key == "overview" and not is_manager:
        frappe.throw(_("采购总览仅向管理人员开放。"), frappe.PermissionError)

    capabilities = {stage: _get_stage_capability(stage) for stage in requested_stages}
    allowed_stages = [stage for stage in requested_stages if capabilities[stage]["can_read"]]
    if not allowed_stages:
        frappe.throw(_("当前账号没有此工作台的业务权限。"), frappe.PermissionError)

    return {
        "workbench": workbench_key,
        "allowed_stages": allowed_stages,
        "capabilities": capabilities,
        "is_manager": is_manager,
    }


@frappe.whitelist()
def get_user_procurement_companies() -> dict:
    """Return the list of companies the current user is authorized to access."""
    user = frappe.session.user
    allowed = get_allowed_companies(user)
    if allowed is None:
        all_companies = frappe.get_all("Company", fields=["name"], order_by="name asc")
        company_names = [c.name for c in all_companies]
    else:
        company_names = sorted(list(allowed))

    default_company = frappe.defaults.get_user_default("Company")
    if not default_company and company_names:
        default_company = company_names[0]

    return {
        "companies": company_names,
        "default_company": default_company,
        "is_all_allowed": allowed is None or len(company_names) > 1,
    }


def _resolve_companies(company: str | list[str] | None) -> list[str]:
    """Resolve active company scope list with server-side permission checks."""
    user_comps = get_user_procurement_companies()["companies"]
    if not user_comps:
        frappe.throw(_("当前账号未获得任何公司的访问权限。"))

    if not company or company == "All" or company == "全部公司":
        return user_comps

    if isinstance(company, str):
        target_comps = [c.strip() for c in company.split(",") if c.strip()]
    elif isinstance(company, list):
        target_comps = [str(c).strip() for c in company if str(c).strip()]
    else:
        target_comps = []

    if not target_comps or "All" in target_comps:
        return user_comps

    for comp in target_comps:
        assert_company_access(comp)

    return target_comps


def _meta_has(doctype: str, fieldname: str) -> bool:
    try:
        return bool(frappe.get_meta(doctype).has_field(fieldname))
    except Exception:
        return False


def _line_spec_sql(line: str, item: str) -> str:
    """Use the original line specification where installed, otherwise retain the Item fallback."""
    doctypes = {
        "mri": "Material Request Item",
        "poi": "Purchase Order Item",
        "pri": "Purchase Receipt Item",
        "pii": "Purchase Invoice Item",
    }
    if line not in doctypes or item not in ("item", "i"):
        raise ValueError("Unsupported procurement table alias")
    fallback = f"NULLIF({item}.custom_guige_xinghao, '')"
    if frappe.get_meta(doctypes[line]).has_field("custom_spec_model"):
        return f"COALESCE(NULLIF({line}.custom_spec_model, ''), {fallback}, '')"
    return f"COALESCE({fallback}, '')"


def _apply_subcent_rate_precision(doc) -> None:
    """Prevent ERPNext round_floats_in from truncating sub-cent unit rates."""
    if not hasattr(doc, "_precision"):
        doc._precision = frappe._dict()
    for df in doc.meta.get_table_fields():
        tbl_prec = doc._precision.setdefault(df.fieldname, frappe._dict())
        for fname in (
            "rate",
            "net_rate",
            "base_rate",
            "base_net_rate",
            "price_list_rate",
            "rate_with_margin",
            "custom_gross_rate",
        ):
            tbl_prec[fname] = 9


def _lock_source_rows(child_doctype: str, names: list[str]) -> None:
    """Serialize downstream generation for selected source rows."""
    table_map = {
        "Material Request Item": "tabMaterial Request Item",
        "Purchase Order Item": "tabPurchase Order Item",
        "Purchase Receipt Item": "tabPurchase Receipt Item",
    }
    table = table_map.get(child_doctype)
    normalized = list(dict.fromkeys(str(name).strip() for name in (names or []) if str(name or "").strip()))
    if not table or not normalized:
        return
    frappe.db.sql(f"SELECT name FROM `{table}` WHERE name IN %s FOR UPDATE", (normalized,))


# =========================================================================
# Item Search & Quick Creation Helpers
# =========================================================================


def _sync_wl_item_series_if_needed() -> int:
    """Keep tabSeries['WL-'] at or above the max numeric suffix in tabItem."""
    row = frappe.db.sql(
        """
        SELECT COALESCE(MAX(CAST(SUBSTRING(name, 4) AS UNSIGNED)), 0) AS max_num
        FROM `tabItem`
        WHERE name REGEXP '^WL-[0-9]+$'
        """,
        as_dict=True,
    )
    max_num = int((row[0].get("max_num") if row else 0) or 0)
    current_row = frappe.db.sql(
        "SELECT `current` FROM `tabSeries` WHERE `name` = %s FOR UPDATE",
        ("WL-",),
        as_dict=True,
    )
    if not current_row:
        frappe.db.sql(
            "INSERT INTO `tabSeries` (`name`, `current`) VALUES (%s, %s)",
            ("WL-", max_num),
        )
    elif int(current_row[0].get("current") or 0) < max_num:
        frappe.db.sql(
            "UPDATE `tabSeries` SET `current` = %s WHERE `name` = %s AND `current` < %s",
            (max_num, "WL-", max_num),
        )
    return max_num


def _needs_new_wl_item(item_code: str) -> bool:
    """Return True when the given item_code requires creating a fresh WL-##### Item."""
    return not item_code or item_code == "WL-######" or not frappe.db.exists("Item", item_code)


def _populate_wl_stock_item(new_it, raw_item_code: str, raw_item_name: str, row_dict: dict) -> str:
    """Populate a new stock Item document with unified WL-.##### naming and metadata."""
    clean_code = (raw_item_code or "").strip()
    clean_name = (raw_item_name or "").strip()
    if not clean_name and clean_code and clean_code != "WL-######":
        clean_name = clean_code
    if not clean_name:
        frappe.throw(_("物料名称不能为空。"))

    new_it.item_name = clean_name
    _sync_wl_item_series_if_needed()
    if frappe.db.get_default("item_naming_by") == "Naming Series":
        new_it.naming_series = "WL-.#####"
        new_it.item_code = ""
    else:
        from frappe.model.naming import make_autoname

        new_it.item_code = make_autoname("WL-.#####", "Item", new_it)

    new_it.item_group = frappe.db.get_value("Item Group", {"is_group": 0}, "name") or "All Item Groups"
    new_it.stock_uom = row_dict.get("uom") or "Nos"
    new_it.is_stock_item = 1
    spec_val = (row_dict.get("spec") or row_dict.get("description") or "").strip()
    if spec_val:
        new_it.description = spec_val
    return clean_name

@frappe.whitelist()
def search_picker_items(
    query: str | None = None,
    company: str | None = None,
) -> dict:
    """Search items for the quick Material Request modal with rates, UOM, and tax details."""
    _assert_stage_access("item_to_mr", "read")
    assert_doctype_permission("Item", "read")
    companies = _resolve_companies(company)
    target_comp = companies[0] if companies else ""
    query_str = (query or "").strip()

    conditions = ["item.disabled = 0"]
    params: dict[str, Any] = {"comp": target_comp}

    if query_str:
        conditions.append("(item.name LIKE %(q)s OR item.item_name LIKE %(q)s OR item.description LIKE %(q)s)")
        params["q"] = f"%{query_str}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            item.name AS item_code,
            item.item_name,
            item.item_group,
            item.stock_uom,
            item.description,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(item.standard_rate, 0) AS standard_rate,
            COALESCE(item_def.default_supplier, item_sup.supplier, '') AS default_supplier,
            COALESCE(item_def.default_warehouse, '') AS default_warehouse
        FROM `tabItem` item
        LEFT JOIN `tabItem Default` item_def ON (item_def.parent = item.name AND item_def.company = %(comp)s)
        LEFT JOIN `tabItem Supplier` item_sup ON item_sup.parent = item.name
        WHERE {where_clause}
        GROUP BY item.name
        ORDER BY item.item_name ASC, item.name ASC
        LIMIT 30
    """
    raw_items = frappe.db.sql(sql, params, as_dict=True)

    items = []
    for r in raw_items:
        clean_desc = frappe.utils.strip_html(r.description or "").strip()
        clean_legacy = frappe.utils.strip_html(r.custom_guige_xinghao or "").strip()
        clean_name = (r.item_name or "").strip()
        clean_spec = clean_desc if (clean_desc and clean_desc != clean_name) else (clean_legacy or clean_desc)
        items.append({
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "item_group": r.item_group or "",
            "uom": r.stock_uom or "Nos",
            "stock_uom": r.stock_uom or "Nos",
            "spec": clean_spec,
            "custom_guige_xinghao": clean_spec,
            "custom_spec_model": clean_spec,
            "description": r.description or r.item_name or "",
            "standard_rate": flt(r.standard_rate, 9),
            "rate": flt(r.standard_rate, 9),
            "tax_rate": 13.0,
            "default_supplier": r.default_supplier or "",
            "default_warehouse": r.default_warehouse or "",
        })

    return {"items": items}


# =========================================================================
# Step 1: Material Request (采购申请 / 物料申请)
# =========================================================================

def _request_scope(filters: dict, conditions: list[str], params: dict) -> dict:
    """Narrow the existing authorized list by creator before the SQL result limit."""
    requested = filters.get("request_scope") or "authorized"
    if requested not in ("mine", "authorized"):
        frappe.throw(_("请选择有效的申请范围。"))
    can_view_others = bool(can_view_all_mr())
    if requested == "mine" or not can_view_others:
        conditions.append("mr.owner = %(request_owner)s")
        params["request_owner"] = frappe.session.user
        requested = "mine"
    return {"request_scope": requested, "can_view_others": can_view_others}


def _filter_request_order_links(rows: list) -> None:
    """Use one permission-aware lookup for the order identifiers on visible requests."""
    names = {name for row in rows for name in (row.get("linked_po_names") or "").split("、") if name}
    if not names:
        return
    allowed = permitted_document_names("Purchase Order", names) if frappe.has_permission("Purchase Order", "read") else set()
    for row in rows:
        row["linked_po_names"] = "、".join(
            name for name in (row.get("linked_po_names") or "").split("、") if name in allowed
        )


def _filter_fulfilment_document(stage: str, filters: dict, conditions: list[str], params: dict) -> None:
    """Match a source line without narrowing the document totals or pending counts."""
    if not filters.get("item_code") and not (stage == "request" and filters.get("supplier")) and not (
        stage == "receipt" and filters.get("po_name")
    ):
        return
    child, parent = {
        "request": ("Material Request Item", "mr"),
        "order": ("Purchase Order Item", "po"),
        "receipt": ("Purchase Receipt Item", "pr"),
    }[stage]
    match = [f"line.parent = {parent}.name"]
    if filters.get("match_status", "pending") == "pending":
        if stage == "request":
            match.append("line.stock_qty - COALESCE(line.ordered_qty, 0) - COALESCE(line.custom_invoice_covered_qty, 0) > 0.0001")
        elif stage == "order":
            match.append("line.qty - COALESCE(line.received_qty, 0) > 0.0001")
    if filters.get("item_code"):
        match.append("(line.item_code LIKE %(item_code)s OR line.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"
    if stage == "request" and filters.get("supplier"):
        match.append("""(EXISTS (SELECT 1 FROM `tabItem Default` d WHERE d.parent = line.item_code
                        AND d.company = mr.company AND d.default_supplier = %(supplier)s)
                     OR EXISTS (SELECT 1 FROM `tabItem Supplier` alt WHERE alt.parent = line.item_code
                        AND alt.supplier = %(supplier)s))""")
        params["supplier"] = filters["supplier"]
    if stage == "receipt" and filters.get("po_name"):
        match.append("line.purchase_order LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"
    conditions.append(f"EXISTS (SELECT 1 FROM `tab{child}` line WHERE {' AND '.join(match)})")


def _apply_request_progress(filters: dict, conditions: list[str], params: dict) -> None:
    """Filter submitted purchase requests by their native document status, before paging."""
    progress = filters.get("request_progress")
    if not progress or filters.get("match_status") != "submitted":
        return
    if progress not in ("Pending", "Partially Ordered", "Ordered", "Partially Received", "Received", "Stopped"):
        frappe.throw(_("请选择有效的采购进度。"))
    conditions.append("mr.status = %(request_progress)s")
    params["request_progress"] = progress


@frappe.whitelist()
def get_material_request_picker_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Material Request Items for Step 1 Detail View (Read-Only Detail)."""
    _assert_stage_access("item_to_mr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    has_mr_dept = _meta_has("Material Request", "department")
    dept_col = "COALESCE(mr.department, '')" if has_mr_dept else "''"

    status_filter = filters.get("match_status") or filters.get("purchase_status") or "all"

    conditions = [
        "mr.material_request_type = 'Purchase'",
        "mr.docstatus < 2",
        "mr.company IN %(companies)s",
    ]
    params: dict[str, Any] = {"companies": companies}
    scope = _request_scope(filters, conditions, params)

    if status_filter == "draft":
        conditions.append("mr.docstatus = 0")
    elif status_filter in ("submitted", "formal"):
        conditions.append("mr.docstatus = 1")
    elif status_filter == "pending":
        conditions.append("mr.docstatus = 0")
    _apply_request_progress(filters, conditions, params)

    if filters.get("mr_names"):
        mr_names = filters["mr_names"]
        if isinstance(mr_names, str):
            mr_names = [x.strip() for x in mr_names.split(",") if x.strip()]
        if mr_names:
            conditions.append("mr.name IN %(mr_names)s")
            params["mr_names"] = tuple(mr_names)
    elif filters.get("mr_name"):
        conditions.append("mr.name LIKE %(mr_name)s")
        params["mr_name"] = f"%{filters['mr_name']}%"

    if filters.get("item_code"):
        conditions.append("(mri.item_code LIKE %(item_code)s OR mri.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("item_group"):
        conditions.append("mri.item_group = %(item_group)s")
        params["item_group"] = filters["item_group"]

    if filters.get("department") and has_mr_dept:
        conditions.append("mr.department = %(department)s")
        params["department"] = filters["department"]

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            mri.name AS mri_name,
            mr.name AS mr_name,
            mr.company,
            mr.transaction_date,
            mr.owner,
            COALESCE(mri.schedule_date, mr.schedule_date) AS schedule_date,
            {dept_col} AS department,
            mr.docstatus,
            mr.status,
            mri.item_code,
            mri.item_name,
            mri.description,
            {_line_spec_sql('mri', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            mri.item_group,
            COALESCE(mri.uom, mri.stock_uom, '') AS uom,
            COALESCE(mri.qty, 0) AS qty,
            COALESCE(mri.stock_qty, 0) AS stock_qty,
            COALESCE(mri.conversion_factor, 1.0) AS conversion_factor,
            COALESCE(mri.ordered_qty, 0) AS ordered_qty,
            COALESCE(mri.received_qty, 0) AS received_qty,
            COALESCE(mri.custom_invoice_covered_qty, 0) AS invoice_covered_qty,
            COALESCE(mri.rate, item.standard_rate, 0) AS rate,
            COALESCE(item_def.default_supplier, item_sup.supplier, '') AS default_supplier,
            COALESCE(mri.warehouse, item_def.default_warehouse, '') AS warehouse,
            (
                SELECT GROUP_CONCAT(DISTINCT poi.parent ORDER BY poi.parent DESC SEPARATOR '、')
                FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
                WHERE poi.material_request_item = mri.name AND po.company = mr.company AND po.docstatus < 2
            ) AS linked_po_names
        FROM `tabMaterial Request Item` mri
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN `tabItem` item ON item.name = mri.item_code
        LEFT JOIN `tabItem Default` item_def ON (item_def.parent = mri.item_code AND item_def.company = mr.company)
        LEFT JOIN `tabItem Supplier` item_sup ON item_sup.name = (
            SELECT MIN(candidate.name) FROM `tabItem Supplier` candidate
            WHERE candidate.parent = mri.item_code HAVING COUNT(DISTINCT candidate.supplier) = 1
        )
        WHERE {where_clause}
        ORDER BY mr.transaction_date DESC, mr.name DESC, mri.idx ASC
        LIMIT 1000
    """

    raw_rows = frappe.db.sql(sql, params, as_dict=True)
    raw_rows = filter_rows_by_doctype_permission(raw_rows, "Material Request", "mr_name")
    _filter_request_order_links(raw_rows)

    rows = []
    for r in raw_rows:
        spec, remarks = extract_spec_and_remarks(r)
        qty = flt(r.qty, 4)
        rate = flt(r.rate, 9)
        cf = flt(r.conversion_factor) or 1.0
        ordered_qty = flt(r.ordered_qty) / cf
        stock_qty = flt(r.stock_qty)
        pending_stock_qty = max(stock_qty - flt(r.ordered_qty) - flt(r.get("invoice_covered_qty")), 0.0)
        pending_qty = pending_stock_qty / cf
        rows.append({
            "mri_name": r.mri_name,
            "mr_name": r.mr_name,
            "company": r.company,
            "transaction_date": str(r.transaction_date or ""),
            "schedule_date": str(r.schedule_date or ""),
            "department": r.department or "",
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "description": r.description or "",
            "item_group": r.item_group or "",
            "uom": r.uom or "",
            "qty": qty,
            "ordered_qty": flt(ordered_qty, 2),
            "owner": r.owner,
            "pending_qty": flt(pending_qty, 6),
            "received_qty": flt(flt(r.received_qty) / cf, 6),
            "unreceived_qty": flt(max(stock_qty - flt(r.received_qty), 0) / cf, 6),
            "rate": rate,
            "amount": flt(qty * rate, 2),
            "spec": spec,
            "custom_spec_model": spec,
            "custom_guige_xinghao": spec,
            "remarks": remarks,
            "supplier": r.default_supplier or "",
            "warehouse": r.warehouse or "",
            "linked_po_names": r.linked_po_names or "",
            "docstatus": r.docstatus,
            "status": r.status or "Draft",
        })

    return {
        **scope,
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


@frappe.whitelist()
def get_material_request_doc_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Material Request Documents for Step 1 Header/Doc View."""
    _assert_stage_access("item_to_mr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    has_mr_dept = _meta_has("Material Request", "department")
    dept_col = "COALESCE(mr.department, '')" if has_mr_dept else "''"
    has_custom_doc_details = _meta_has("Material Request", "custom_doc_details")
    doc_details_col = "COALESCE(mr.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_pending_details = _meta_has("Material Request", "custom_pending_doc_details")
    pending_details_col = "COALESCE(mr.custom_pending_doc_details, '')" if has_pending_details else "''"

    status_filter = filters.get("match_status") or filters.get("purchase_status") or "all"

    conditions = [
        "mr.material_request_type = 'Purchase'",
        "mr.docstatus < 2",
        "mr.company IN %(companies)s",
    ]
    params: dict[str, Any] = {"companies": companies}
    scope = _request_scope(filters, conditions, params)

    if status_filter == "draft":
        conditions.append("mr.docstatus = 0")
    elif status_filter in ("submitted", "formal"):
        conditions.append("mr.docstatus = 1")
    elif status_filter == "pending":
        conditions.append("mr.docstatus = 0")
    _apply_request_progress(filters, conditions, params)

    if filters.get("mr_names"):
        mr_names = filters["mr_names"]
        if isinstance(mr_names, str):
            mr_names = [x.strip() for x in mr_names.split(",") if x.strip()]
        if mr_names:
            conditions.append("mr.name IN %(mr_names)s")
            params["mr_names"] = tuple(mr_names)
    elif filters.get("mr_name"):
        conditions.append("mr.name LIKE %(mr_name)s")
        params["mr_name"] = f"%{filters['mr_name']}%"

    if filters.get("department") and has_mr_dept:
        conditions.append("mr.department = %(department)s")
        params["department"] = filters["department"]

    # Match the document without narrowing the lines used to calculate its totals.
    if filters.get("item_code"):
        conditions.append("""
            EXISTS (
                SELECT 1 FROM `tabMaterial Request Item` matching_item
                WHERE matching_item.parent = mr.name
                  AND (matching_item.item_code LIKE %(item_code)s OR matching_item.item_name LIKE %(item_code)s)
            )
        """)
        params["item_code"] = f"%{filters['item_code']}%"

    where_clause = " AND ".join(conditions)

    having_clause = ""

    sql = f"""
        SELECT
            mr.name AS mr_name,
            mr.company,
            mr.transaction_date,
            mr.schedule_date,
            {dept_col} AS department,
            {doc_details_col} AS custom_doc_details,
            {pending_details_col} AS custom_pending_doc_details,
            mr.docstatus,
            mr.status,
            mr.owner,
            CASE WHEN COUNT(DISTINCT COALESCE(NULLIF(mri.uom, ''), mri.stock_uom, '')) = 1
                THEN MAX(COALESCE(NULLIF(mri.uom, ''), mri.stock_uom, '')) ELSE '' END AS uom,
            COUNT(mri.name) AS item_count,
            SUM(GREATEST(mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0), 0)
                / COALESCE(NULLIF(mri.conversion_factor, 0), 1)) AS pending_qty,
            SUM(GREATEST(mri.stock_qty - COALESCE(mri.received_qty, 0), 0)
                / COALESCE(NULLIF(mri.conversion_factor, 0), 1)) AS unreceived_qty,
            SUM(CASE WHEN mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0) > 0.0001 THEN 1 ELSE 0 END) AS pending_lines,
            SUM(CASE WHEN mri.stock_qty - COALESCE(mri.received_qty, 0) > 0.0001 THEN 1 ELSE 0 END) AS unreceived_lines,
            COALESCE(SUM(mri.qty), 0) AS total_qty,
            COALESCE(SUM(mri.ordered_qty / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0)), 0) AS total_ordered_qty,
            COALESCE(SUM(COALESCE(mri.amount, mri.qty * COALESCE(mri.rate, item.standard_rate, 0))), 0) AS total_amount,
            GROUP_CONCAT(DISTINCT CONCAT(mri.item_name, ' (', ROUND(mri.qty, 2), ' ', COALESCE(mri.uom, mri.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT poi.parent ORDER BY poi.parent DESC SEPARATOR '、')
                FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
                WHERE poi.material_request = mr.name AND po.company = mr.company AND po.docstatus < 2
            ) AS linked_po_names
        FROM `tabMaterial Request` mr
        LEFT JOIN `tabMaterial Request Item` mri ON mri.parent = mr.name
        LEFT JOIN `tabItem` item ON item.name = mri.item_code
        WHERE {where_clause}
        GROUP BY mr.name
        {having_clause}
        ORDER BY mr.transaction_date DESC, mr.name DESC
        LIMIT 1000
    """

    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Material Request", "mr_name")
    _filter_request_order_links(docs)
    for d in docs:
        if not d.get("custom_doc_details"):
            d["custom_doc_details"] = d.get("synthesized_details") or ""
        if not d.get("uom"):
            d["pending_qty"] = d["unreceived_qty"] = None
        d["total_qty"] = flt(d.get("total_qty"), 2)
        d["total_amount"] = flt(d.get("total_amount"), 2)

    attach_full_doc_details(docs, "mr_name", "Material Request Item")
    return {
        **scope,
        "companies": companies,
        "count": len(docs),
        "rows": docs,
    }


def _resolve_line_rate_and_amount(it: dict, qty: float, fallback_rate: float = 0.0) -> tuple[float, float]:
    """Return (rate_9dec, amount_2dec) while preserving explicit zero prices."""
    raw_rate = it.get("rate")
    has_rate = raw_rate is not None and raw_rate != ""
    rate = flt(raw_rate, 9) if has_rate else flt(fallback_rate or 0.0, 9)
    raw_amount = it.get("amount")
    has_amount = raw_amount is not None and raw_amount != ""
    amount = flt(raw_amount, 2) if has_amount else flt(qty * rate, 2)
    return rate, amount


def _resolve_tax_fields(
    it: dict,
    qty: float,
    rate: float,
    amount: float,
    is_no_invoice: bool = False,
    default_rate: float = 13.0,
    fallback_tax_rate=None,
) -> tuple[float, float, float, float]:
    """Return (tax_rate, tax_amount, gross_amount, gross_rate) preserving explicit 0% tax rates."""
    if is_no_invoice:
        gross_amount = flt(amount, 2)
        gross_rate = flt(gross_amount / qty, 9) if qty > 0 else flt(rate, 9)
        return 0.0, 0.0, gross_amount, gross_rate

    raw_rate = it.get("tax_rate")
    if raw_rate is None or raw_rate == "":
        raw_rate = it.get("custom_tax_rate")
    if raw_rate is not None and raw_rate != "":
        tax_rate = flt(raw_rate, 2)
    elif fallback_tax_rate is not None and fallback_tax_rate != "":
        tax_rate = flt(fallback_tax_rate, 2)
    else:
        tax_rate = flt(default_rate, 2)

    raw_tax = it.get("tax_amount")
    if raw_tax is None or raw_tax == "":
        raw_tax = it.get("custom_tax_amount")
    if raw_tax is not None and raw_tax != "":
        tax_amount = flt(raw_tax, 2)
    else:
        tax_amount = flt(amount * (tax_rate / 100.0), 2)

    raw_total = it.get("total_amount")
    if raw_total is None or raw_total == "":
        raw_total = it.get("custom_gross_amount")
    if raw_total is None or raw_total == "":
        raw_total = it.get("custom_total_amount")
    if raw_total is not None and raw_total != "":
        gross_amount = flt(raw_total, 2)
    else:
        gross_amount = flt(amount + tax_amount, 2)

    gross_rate = flt(gross_amount / qty, 9) if qty > 0 else flt(rate, 9)
    return tax_rate, tax_amount, gross_amount, gross_rate


def _apply_tax_custom_fields(
    row_dict: dict,
    doctype: str,
    tax_rate: float,
    tax_amount: float,
    gross_amount: float,
    gross_rate: float | None = None,
) -> None:
    if _meta_has(doctype, "custom_tax_rate"):
        row_dict["custom_tax_rate"] = tax_rate
    if _meta_has(doctype, "custom_tax_amount"):
        row_dict["custom_tax_amount"] = tax_amount
    if gross_rate is not None and _meta_has(doctype, "custom_gross_rate"):
        row_dict["custom_gross_rate"] = gross_rate
    if _meta_has(doctype, "custom_gross_amount"):
        row_dict["custom_gross_amount"] = gross_amount
    if _meta_has(doctype, "custom_total_amount"):
        row_dict["custom_total_amount"] = gross_amount


@frappe.whitelist(methods=["POST"])
def quick_create_material_request(
    company: str,
    items: list[dict] | str,
    department: str | None = None,
    schedule_date: str | None = None,
    purpose: str | None = None,
    submit_doc: int | bool | str = 0,
) -> dict:
    """Quickly create a new Material Request (Purchase) from the lightweight modal with rates and taxes."""
    _assert_stage_access("item_to_mr", "create")
    if isinstance(items, str):
        items = frappe.parse_json(items) or []

    if not company:
        frappe.throw(_("请指定所属公司。"))

    assert_company_access(company)

    if not items:
        frappe.throw(_("请至少添加一行物料申请明细。"))

    default_company_wh = _get_default_company_warehouse(company)

    mr = frappe.new_doc("Material Request")
    mr.material_request_type = "Purchase"
    mr.company = company
    mr.transaction_date = get_effective_work_date()
    mr.schedule_date = schedule_date or frappe.utils.add_months(nowdate(), 1)
    if default_company_wh and _meta_has("Material Request", "set_warehouse"):
        mr.set_warehouse = default_company_wh
    if department and _meta_has("Material Request", "department"):
        mr.department = department

    total_amount = 0.0
    for it in items:
        item_code = (it.get("item_code") or "").strip()
        item_name = (it.get("item_name") or "").strip() or item_code

        if _needs_new_wl_item(item_code):
            if not frappe.has_permission("Item", "create"):
                frappe.throw(
                    _("物料 {0} 不存在，且当前账号没有新建物料的权限。请先由物料管理员建立档案。").format(item_code),
                    frappe.PermissionError,
                )
            new_it = frappe.new_doc("Item")
            item_name = _populate_wl_stock_item(new_it, item_code, item_name, it)
            new_it.insert()
            item_code = new_it.name
            item_doc = new_it
        else:
            item_doc = frappe.get_cached_doc("Item", item_code)

        qty = flt(it.get("qty") or 1.0, 4)
        if qty <= 0:
            qty = 1.0

        rate, amount = _resolve_line_rate_and_amount(it, qty, getattr(item_doc, "standard_rate", 0.0) or 0.0)
        tax_rate, tax_amount, total_price, gross_rate = _resolve_tax_fields(it, qty, rate, amount)
        total_amount += total_price

        uom = it.get("uom") or getattr(item_doc, "stock_uom", "Nos") or "Nos"
        item_wh = (
            it.get("warehouse")
            or frappe.db.get_value("Item Default", {"parent": item_code, "company": company}, "default_warehouse")
            or default_company_wh
        )

        item_name = (it.get("item_name") or "").strip() or item_doc.item_name
        item_spec = (
            it.get("spec")
            or it.get("custom_spec_model")
            or getattr(item_doc, "custom_guige_xinghao", "")
            or ""
        ).strip()
        if "<" in item_spec and ">" in item_spec:
            item_spec = frappe.utils.strip_html(item_spec).strip()
        item_remarks = (it.get("remarks") or it.get("custom_line_remark") or it.get("description") or "").strip()

        row_dict = {
            "item_code": item_code,
            "item_name": item_name,
            "description": item_spec or item_doc.description or item_name,
            "item_group": item_doc.item_group,
            "uom": uom,
            "stock_uom": item_doc.stock_uom or uom,
            "qty": qty,
            "rate": rate,
            "amount": amount,
            "schedule_date": schedule_date or str(getdate(nowdate())),
            "warehouse": item_wh,
        }
        if _meta_has("Material Request Item", "custom_spec_model"):
            row_dict["custom_spec_model"] = item_spec
        if _meta_has("Material Request Item", "custom_line_remark"):
            row_dict["custom_line_remark"] = item_remarks
        _apply_tax_custom_fields(row_dict, "Material Request Item", tax_rate, tax_amount, total_price, gross_rate)

        mr.append("items", row_dict)

    if not mr.items:
        frappe.throw(_("未能录入有效的物料明细。"))

    mr.flags.ignore_permissions = False
    _apply_subcent_rate_precision(mr)
    mr.insert()
    if cint(submit_doc):
        mr.submit()

    return {
        "success": True,
        "name": mr.name,
        "company": mr.company,
        "item_count": len(mr.items),
        "total_amount": total_amount,
        "message": _("成功创建并正式提交采购申请单：{0}").format(mr.name) if cint(submit_doc) else _("成功保存采购申请草稿：{0}").format(mr.name),
    }


@frappe.whitelist(methods=["POST"])
def update_quick_material_request(
    name: str,
    items: list[dict] | str,
    company: str | None = None,
    schedule_date: str | None = None,
    department: str | None = None,
) -> dict:
    """Update an existing Material Request before any Purchase Order is generated."""
    _assert_stage_access("item_to_mr", "write")
    if not name:
        frappe.throw(_("缺少申请单号。"))

    if isinstance(items, str):
        items = frappe.parse_json(items) or []

    if not items:
        frappe.throw(_("请至少保留一行物料申请明细。"))

    mr = frappe.get_doc("Material Request", name)
    assert_company_access(mr.company)
    if mr.docstatus == 2:
        frappe.throw(_("已作废的采购申请单不可直接修改，请通过修订重新发起。"))

    linked_downstream = _get_mr_downstream_links(name, include_all=False)
    if linked_downstream:
        frappe.throw(_("该采购申请单已生成下游关联单据（{0}），禁止直接修改。若需修改请先撤销或删除关联的下级单据。").format("；".join(linked_downstream)))

    was_submitted = mr.docstatus == 1
    if was_submitted:
        if not (frappe.has_permission("Material Request", "write", mr) and frappe.has_permission("Material Request", "cancel", mr)):
            frappe.throw(_("您没有修改已提交采购申请单的权限。"), frappe.PermissionError)
        mr.cancel()
        frappe.db.set_value("Material Request", name, "docstatus", 0)
        mr.reload()
    else:
        if not frappe.has_permission("Material Request", "write", mr):
            frappe.throw(_("您没有编辑该采购申请单的权限。"), frappe.PermissionError)

    if company:
        assert_company_access(company)
        mr.company = company
    if schedule_date:
        mr.schedule_date = schedule_date
    if department and _meta_has("Material Request", "department"):
        mr.department = department

    default_company_wh = _get_default_company_warehouse(mr.company)

    # Clear old items and append updated items
    mr.set("items", [])
    total_amount = 0.0

    for it in items:
        item_code = (it.get("item_code") or "").strip()
        if not item_code:
            continue

        item_name = (it.get("item_name") or "").strip() or item_code

        if _needs_new_wl_item(item_code):
            new_it = frappe.new_doc("Item")
            item_name = _populate_wl_stock_item(new_it, item_code, item_name, it)
            new_it.flags.ignore_permissions = True
            new_it.insert()
            item_code = new_it.name
            item_doc = new_it
        else:
            item_doc = frappe.get_cached_doc("Item", item_code)

        qty = flt(it.get("qty") or 1.0, 4)
        if qty <= 0:
            qty = 1.0

        rate, amount = _resolve_line_rate_and_amount(it, qty, getattr(item_doc, "standard_rate", 0.0) or 0.0)
        tax_rate, tax_amount, total_price, gross_rate = _resolve_tax_fields(it, qty, rate, amount)
        total_amount += total_price

        uom = it.get("uom") or item_doc.stock_uom or "Nos"
        item_wh = (
            it.get("warehouse")
            or frappe.db.get_value("Item Default", {"parent": item_code, "company": mr.company}, "default_warehouse")
            or default_company_wh
        )

        item_name = (it.get("item_name") or "").strip() or item_doc.item_name
        item_spec = (
            it.get("spec")
            or it.get("custom_spec_model")
            or getattr(item_doc, "custom_guige_xinghao", "")
            or ""
        ).strip()
        if "<" in item_spec and ">" in item_spec:
            item_spec = frappe.utils.strip_html(item_spec).strip()
        item_remarks = (it.get("remarks") or it.get("custom_line_remark") or it.get("description") or "").strip()

        row_dict = {
            "item_code": item_code,
            "item_name": item_name,
            "description": item_spec or item_doc.description or item_name,
            "item_group": item_doc.item_group,
            "uom": uom,
            "stock_uom": item_doc.stock_uom or uom,
            "qty": qty,
            "rate": rate,
            "amount": amount,
            "schedule_date": schedule_date or str(mr.schedule_date or getdate(nowdate())),
            "warehouse": item_wh,
        }
        if _meta_has("Material Request Item", "custom_spec_model"):
            row_dict["custom_spec_model"] = item_spec
        if _meta_has("Material Request Item", "custom_line_remark"):
            row_dict["custom_line_remark"] = item_remarks
        _apply_tax_custom_fields(row_dict, "Material Request Item", tax_rate, tax_amount, total_price, gross_rate)

        mr.append("items", row_dict)

    if not mr.items:
        frappe.throw(_("未能录入有效的物料明细。"))

    _apply_subcent_rate_precision(mr)
    mr.save()
    if was_submitted:
        mr.submit()
    mr.add_comment("Edit", _("就地修改采购申请单：更新了 {0} 项物料明细，需求日期 {1}").format(len(mr.items), mr.schedule_date or "-"))

    return {
        "success": True,
        "name": mr.name,
        "company": mr.company,
        "docstatus": mr.docstatus,
        "item_count": len(mr.items),
        "total_amount": total_amount,
        "message": _("成功修改并重新提交采购申请单：{0}").format(mr.name) if was_submitted else _("成功保存采购申请单草稿：{0}").format(mr.name),
    }


def _get_mr_downstream_links(mr_name: str, include_all: bool = False) -> list[str]:
    """Check whether a Material Request has any downstream linked documents."""
    links = []

    # 1. Purchase Order
    docstatus_cond_po = "" if include_all else "AND po.docstatus < 2"
    pos = frappe.db.sql(f"""
        SELECT DISTINCT poi.parent, po.name, po.status, po.docstatus
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
        WHERE poi.material_request = %s {docstatus_cond_po}
    """, (mr_name,), as_dict=True)
    if pos:
        po_labels = [f"{p.name} ({_('草稿') if p.docstatus == 0 else (_('已作废') if p.docstatus == 2 else _('已提交'))})" for p in pos]
        links.append(f"采购订单: {', '.join(po_labels)}")

    # 2. Request for Quotation
    docstatus_cond_rfq = "" if include_all else "AND rfq.docstatus < 2"
    rfqs = frappe.db.sql(f"""
        SELECT DISTINCT rfqi.parent, rfq.name, rfq.status, rfq.docstatus
        FROM `tabRequest for Quotation Item` rfqi
        INNER JOIN `tabRequest for Quotation` rfq ON rfq.name = rfqi.parent
        WHERE rfqi.material_request = %s {docstatus_cond_rfq}
    """, (mr_name,), as_dict=True)
    if rfqs:
        rfq_labels = [f"{r.name} ({_('草稿') if r.docstatus == 0 else (_('已作废') if r.docstatus == 2 else _('已提交'))})" for r in rfqs]
        links.append(f"询价单: {', '.join(rfq_labels)}")

    # 3. Supplier Quotation
    docstatus_cond_sq = "" if include_all else "AND sq.docstatus < 2"
    sqs = frappe.db.sql(f"""
        SELECT DISTINCT sqi.parent, sq.name, sq.status, sq.docstatus
        FROM `tabSupplier Quotation Item` sqi
        INNER JOIN `tabSupplier Quotation` sq ON sq.name = sqi.parent
        WHERE sqi.material_request = %s {docstatus_cond_sq}
    """, (mr_name,), as_dict=True)
    if sqs:
        sq_labels = [f"{s.name} ({_('草稿') if s.docstatus == 0 else (_('已作废') if s.docstatus == 2 else _('已提交'))})" for s in sqs]
        links.append(f"供应商报价单: {', '.join(sq_labels)}")

    # 4. Stock Entry
    docstatus_cond_se = "" if include_all else "AND se.docstatus < 2"
    ses = frappe.db.sql(f"""
        SELECT DISTINCT sed.parent, se.name, se.docstatus
        FROM `tabStock Entry Detail` sed
        INNER JOIN `tabStock Entry` se ON se.name = sed.parent
        WHERE sed.material_request = %s {docstatus_cond_se}
    """, (mr_name,), as_dict=True)
    if ses:
        se_labels = [f"{s.name} ({_('草稿') if s.docstatus == 0 else (_('已作废') if s.docstatus == 2 else _('已提交'))})" for s in ses]
        links.append(f"库存出入库单: {', '.join(se_labels)}")

    return links


@frappe.whitelist(methods=["POST"])
def batch_cancel_material_requests(names: list[str] | str) -> dict:
    """Safely cancel selected Material Requests (docstatus=1 -> 2), ensuring no downstream links exist."""
    _assert_stage_access("item_to_mr", "cancel")
    if isinstance(names, str):
        names = frappe.parse_json(names) or []

    if not names:
        frappe.throw(_("请指定需要撤单的采购申请单。"))

    unique_names = list(dict.fromkeys(names))
    cancelled = []

    for name in unique_names:
        if not frappe.db.exists("Material Request", name):
            frappe.throw(_("采购申请单【{0}】不存在。").format(name))

        mr = frappe.get_doc("Material Request", name)
        assert_company_access(mr.company)

        if mr.docstatus == 0:
            frappe.throw(_("采购申请单【{0}】为草稿状态，尚未正式提交，无需撤单；如不再需要请直接执行【删除单据】。").format(name))
        elif mr.docstatus == 2:
            frappe.throw(_("采购申请单【{0}】已经处于撤单/作废状态，无需重复撤单。").format(name))

        # Check downstream links (active ones block cancellation)
        linked_info = _get_mr_downstream_links(name, include_all=False)
        if linked_info:
            frappe.throw(
                _("采购申请单【{0}】无法撤单：已生成关联下游单据（{1}）。必须先取消或删除关联单据后方可撤单。").format(
                    name, "；".join(linked_info)
                )
            )

        if not frappe.has_permission("Material Request", "cancel", mr):
            frappe.throw(_("您没有撤销采购申请单【{0}】的权限。").format(name), frappe.PermissionError)

        mr.cancel()
        cancelled.append(name)

    return {
        "success": True,
        "count": len(cancelled),
        "names": cancelled,
        "message": _("成功撤单 {0} 张采购申请单：{1}").format(len(cancelled), "、".join(cancelled)),
    }


@frappe.whitelist(methods=["POST"])
def batch_delete_material_requests(names: list[str] | str) -> dict:
    """Safely delete selected Material Requests. Strictly enforce: 仅限没有关联单据情况允许删除."""
    _assert_stage_access("item_to_mr", "delete")
    if isinstance(names, str):
        names = frappe.parse_json(names) or []

    if not names:
        frappe.throw(_("请指定需要删除的采购申请单。"))

    unique_names = list(dict.fromkeys(names))
    deleted = []

    for name in unique_names:
        if not frappe.db.exists("Material Request", name):
            continue

        mr = frappe.get_doc("Material Request", name)
        assert_company_access(mr.company)

        # Strictly enforce: 仅限没有关联单据情况允许删除 (check ALL links including drafts/cancelled)
        linked_info = _get_mr_downstream_links(name, include_all=True)
        if linked_info:
            frappe.throw(
                _("采购申请单【{0}】存在关联单据（{1}），根据管理规范【仅限没有关联单据情况允许删除】！无法执行删除。").format(
                    name, "；".join(linked_info)
                )
            )

        if not frappe.has_permission("Material Request", "delete", mr):
            frappe.throw(_("您没有删除采购申请单【{0}】的权限。").format(name), frappe.PermissionError)

        # In ERPNext, if submitted, it must be cancelled first before deletion
        if mr.docstatus == 1:
            if frappe.has_permission("Material Request", "cancel", mr):
                mr.cancel()
            else:
                # AI-GOVERNANCE-EXCEPTION: ignore_permissions Cancel required by Frappe prior to physical delete after verified delete permission and zero downstream links
                mr.flags.ignore_permissions = True
                mr.cancel()

        mr.delete()
        deleted.append(name)

    return {
        "success": True,
        "count": len(deleted),
        "names": deleted,
        "message": _("成功删除 {0} 张采购申请单：{1}").format(len(deleted), "、".join(deleted)),
    }


def extract_spec_and_remarks(item_row: dict | Any) -> tuple[str, str]:
    """Extract pure spec and pure remarks from item row with backward compatibility."""
    if isinstance(item_row, dict):
        spec = (
            item_row.get("custom_guige_xinghao")
            or item_row.get("custom_spec_model")
            or item_row.get("custom_item_spec")
            or item_row.get("spec")
            or ""
        ).strip()
        remarks = (item_row.get("custom_line_remark") or item_row.get("remarks") or "").strip()
        raw_desc = (item_row.get("description") or "").strip()
        item_name = (item_row.get("item_name") or "").strip()
        item_code = (item_row.get("item_code") or "").strip()
    else:
        spec = (
            getattr(item_row, "custom_guige_xinghao", None)
            or getattr(item_row, "custom_spec_model", None)
            or getattr(item_row, "custom_item_spec", None)
            or getattr(item_row, "spec", None)
            or ""
        ).strip()
        remarks = (getattr(item_row, "custom_line_remark", None) or getattr(item_row, "remarks", None) or "").strip()
        raw_desc = (getattr(item_row, "description", None) or "").strip()
        item_name = (getattr(item_row, "item_name", None) or "").strip()
        item_code = (getattr(item_row, "item_code", None) or "").strip()

    if "<" in spec and ">" in spec:
        spec = frappe.utils.strip_html(spec).strip()

    # If pure remarks is empty, sanitize from raw_desc
    if not remarks and raw_desc:
        if " | " in raw_desc:
            parts = [p.strip() for p in raw_desc.split(" | ") if p.strip()]
            clean_parts = []
            for p in parts:
                if p.startswith("规格:"):
                    if not spec:
                        spec = p[3:].strip()
                elif p.startswith("规格型号:"):
                    if not spec:
                        spec = p[5:].strip()
                elif item_name and p == item_name:
                    continue
                elif item_code and p == item_code:
                    continue
                else:
                    clean_parts.append(p)
            remarks = " | ".join(clean_parts)
        elif raw_desc.startswith("规格:"):
            if not spec:
                spec = raw_desc[3:].strip()
        elif raw_desc.startswith("规格型号:"):
            if not spec:
                spec = raw_desc[5:].strip()
        elif raw_desc != item_name and raw_desc != item_code:
            remarks = raw_desc

    if not spec and item_code and frappe.db.exists("Item", item_code):
        db_spec = (frappe.db.get_value("Item", item_code, "custom_guige_xinghao") or "").strip()
        if "<" in db_spec and ">" in db_spec:
            db_spec = frappe.utils.strip_html(db_spec).strip()
        if db_spec:
            spec = db_spec

    return spec, remarks


def parse_description_parts(desc: str | None, item_name: str | None = None) -> tuple[str, str]:
    """Backward-compatible alias for extract_spec_and_remarks."""
    return extract_spec_and_remarks({"description": desc, "item_name": item_name})


# =========================================================================
# Step 2: Material Request (Item/Doc) -> Purchase Order (采购订货)
# =========================================================================

@frappe.whitelist()
def get_pending_material_request_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Material Request Items for Step 2 Detail View with match_status and linked POs."""
    _assert_stage_access("mr_to_po", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_order_items(company, filters)

    conditions = [
        "mr.docstatus = 1",
        "mr.material_request_type = 'Purchase'",
        "mr.company IN %(companies)s",
        "mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed')",
    ]
    params: dict[str, Any] = {"companies": companies}
    scope = _request_scope(filters, conditions, params)

    if match_status == "pending":
        if _meta_has("Material Request", "custom_pending_item_count"):
            conditions.append("mr.custom_pending_item_count > 0")
        conditions.append("(mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001")
    elif match_status == "linked":
        conditions.append("COALESCE(mri.ordered_qty, 0) > 0.0001")

    has_mr_dept = _meta_has("Material Request", "department")
    has_mri_dept = _meta_has("Material Request Item", "department")

    if filters.get("mr_names"):
        mr_names = filters["mr_names"]
        if isinstance(mr_names, str):
            mr_names = [x.strip() for x in mr_names.split(",") if x.strip()]
        if mr_names:
            conditions.append("mr.name IN %(mr_names)s")
            params["mr_names"] = tuple(mr_names)
    elif filters.get("mr_name"):
        mr_name_val = filters["mr_name"]
        if isinstance(mr_name_val, (list, tuple, set)):
            conditions.append("mr.name IN %(mr_name)s")
            params["mr_name"] = tuple(mr_name_val)
        elif filters.get("exact_mr_name"):
            conditions.append("mr.name = %(mr_name)s")
            params["mr_name"] = str(mr_name_val)
        elif "%" in str(mr_name_val):
            conditions.append("mr.name LIKE %(mr_name)s")
            params["mr_name"] = str(mr_name_val)
        else:
            conditions.append("(mr.name = %(mr_name)s OR mr.name LIKE %(mr_name_like)s)")
            params["mr_name"] = str(mr_name_val)
            params["mr_name_like"] = f"%{mr_name_val}%"

    if filters.get("department"):
        if has_mr_dept:
            conditions.append("mr.department = %(department)s")
            params["department"] = filters["department"]
        elif has_mri_dept:
            conditions.append("mri.department = %(department)s")
            params["department"] = filters["department"]

    if filters.get("owner"):
        conditions.append("mr.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    if filters.get("item_code"):
        conditions.append("(mri.item_code LIKE %(item_code)s OR mri.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("supplier"):
        conditions.append("(item_def.default_supplier = %(supplier)s OR EXISTS (SELECT 1 FROM `tabItem Supplier` alt WHERE alt.parent = mri.item_code AND alt.supplier = %(supplier)s))")
        params["supplier"] = filters["supplier"]

    if filters.get("from_date"):
        conditions.append("mr.transaction_date >= %(from_date)s")
        params["from_date"] = filters["from_date"]

    if filters.get("to_date"):
        conditions.append("mr.transaction_date <= %(to_date)s")
        params["to_date"] = filters["to_date"]

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi_flt WHERE poi_flt.material_request_item = mri.name AND poi_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)

    dept_col = "COALESCE(mr.department, '')" if has_mr_dept else "''"

    sql = f"""
        SELECT
            mri.name AS mri_name,
            mr.name AS mr_name,
            mr.company,
            mr.transaction_date,
            COALESCE(mri.schedule_date, mr.schedule_date) AS schedule_date,
            {dept_col} AS department,
            mr.owner AS requested_by,
            mri.item_code,
            mri.item_name,
            mri.description,
            {_line_spec_sql('mri', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(mri.custom_line_remark, '') AS custom_line_remark,
            mri.item_group,
            COALESCE(mri.uom, mri.stock_uom, '') AS uom,
            COALESCE(mri.qty, 0) AS qty,
            COALESCE(mri.stock_qty, 0) AS stock_qty,
            COALESCE(mri.conversion_factor, 1.0) AS conversion_factor,
            COALESCE(mri.ordered_qty, 0) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0) AS ordered_qty,
            GREATEST((COALESCE(mri.stock_qty, 0) - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0), 0) AS pending_qty,
            COALESCE(mri.rate, item.standard_rate, 0) AS rate,
            (GREATEST((COALESCE(mri.stock_qty, 0) - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0), 0) * COALESCE(mri.rate, item.standard_rate, 0)) AS estimated_amount,
            COALESCE(item_def.default_supplier, item_sup.supplier, '') AS default_supplier,
            COALESCE(mri.warehouse, item_def.default_warehouse, '') AS warehouse,
            (
                SELECT GROUP_CONCAT(DISTINCT poi.parent ORDER BY poi.parent DESC SEPARATOR '、')
                FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po_inner ON po_inner.name = poi.parent
                WHERE poi.material_request_item = mri.name AND po_inner.company = mr.company AND po_inner.docstatus < 2
            ) AS linked_po_names
        FROM `tabMaterial Request Item` mri
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN `tabItem` item ON item.name = mri.item_code
        LEFT JOIN `tabItem Default` item_def ON (item_def.parent = mri.item_code AND item_def.company = mr.company)
        LEFT JOIN `tabItem Supplier` item_sup ON item_sup.name = (
            SELECT MIN(candidate.name) FROM `tabItem Supplier` candidate
            WHERE candidate.parent = mri.item_code HAVING COUNT(DISTINCT candidate.supplier) = 1
        )
        WHERE {where_clause}
        ORDER BY mr.transaction_date DESC, mr.name DESC, mri.idx ASC
        LIMIT 1000
    """

    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Material Request", "mr_name")
    _filter_request_order_links(raw_items)
    today = str(getdate(nowdate()))

    rows = []
    for r in raw_items:
        sched = str(r.schedule_date or "")
        is_overdue = bool(sched and sched < today)
        is_urgent = bool(sched and sched <= today)

        rate = flt(r.rate, 9)
        pending_qty = flt(r.pending_qty, 4)
        amount = flt(pending_qty * rate, 2)
        tax_rate = 13.0
        tax_amount = flt(amount * (tax_rate / 100.0), 2)
        total_amount = flt(amount + tax_amount, 2)

        spec, remarks = extract_spec_and_remarks(r)

        rows.append({
            "mri_name": r.mri_name,
            "mr_name": r.mr_name,
            "company": r.company,
            "transaction_date": str(r.transaction_date or ""),
            "schedule_date": sched,
            "is_overdue": is_overdue,
            "is_urgent": is_urgent,
            "department": r.department or "",
            "requested_by": r.requested_by or "",
            "owner": r.requested_by or "",
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "spec": spec,
            "custom_spec_model": spec,
            "custom_guige_xinghao": spec,
            "remarks": remarks,
            "description": remarks,
            "item_group": r.item_group or "",
            "uom": r.uom or "",
            "qty": flt(r.qty, 2),
            "ordered_qty": flt(r.ordered_qty, 2),
            "pending_qty": pending_qty,
            "this_qty": pending_qty,
            "rate": rate,
            "amount": amount,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
            "estimated_amount": amount,
            "supplier": r.default_supplier or "",
            "warehouse": r.warehouse or "",
            "linked_po_names": r.linked_po_names or "",
        })

    return {
        **scope,
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


# -------------------------------------------------------------------------
# Material Request Pending Status Materialized Cache Engine
# -------------------------------------------------------------------------

def compute_mr_pending_cache(mr_name: str) -> dict:
    """Compute and update materialized pending count, qty and doc details on tabMaterial Request.

    Uses exact unit-of-measure conversion factor formula consistent with ERPNext 16:
    pending_qty = (stock_qty - ordered_qty) / conversion_factor.
    Updates database directly with minimal overhead without triggering document cycles.
    """
    if not _meta_has("Material Request", "custom_pending_item_count"):
        return {}

    items = frappe.db.sql("""
        SELECT
            mri.name,
            mri.item_code,
            mri.item_name,
            mri.description,
            mri.uom,
            mri.stock_uom,
            mri.conversion_factor,
            mri.stock_qty,
            mri.ordered_qty,
            COALESCE(mri.custom_invoice_covered_qty, 0) AS invoice_covered_qty,
            mri.amount
        FROM `tabMaterial Request Item` mri
        WHERE mri.parent = %(mr_name)s
        ORDER BY mri.idx ASC
    """, {"mr_name": mr_name}, as_dict=True)

    pending_item_count = 0
    pending_qty_total = 0.0
    pending_item_list = []

    for item in items:
        stk = flt(item.stock_qty)
        ord_q = flt(item.ordered_qty)
        rem_stk = stk - ord_q - flt(item.get("invoice_covered_qty"))
        if rem_stk > 0.0001:
            cf = flt(item.conversion_factor) or 1.0
            rem_uom_qty = rem_stk / cf
            pending_item_count += 1
            pending_qty_total += rem_uom_qty

            i_name = item.item_name or item.item_code or item.description or ""
            i_uom = item.uom or item.stock_uom or ""
            pending_item_list.append({
                "name": i_name,
                "qty": rem_uom_qty,
                "uom": i_uom,
                "amount": flt(item.amount),
            })

    from ashan_cn_procurement.overrides.document_details import format_pending_doc_details
    pending_doc_details = format_pending_doc_details(pending_item_list)

    values_to_set = {
        "custom_pending_item_count": pending_item_count,
        "custom_pending_qty_total": round(pending_qty_total, 2),
    }
    if _meta_has("Material Request", "custom_pending_doc_details"):
        values_to_set["custom_pending_doc_details"] = pending_doc_details

    frappe.db.set_value(
        "Material Request",
        mr_name,
        values_to_set,
        update_modified=False,
    )

    return {
        "pending_item_count": pending_item_count,
        "pending_qty_total": round(pending_qty_total, 2),
        "pending_doc_details": pending_doc_details,
    }


def on_mr_submit(doc, method=None):
    """Initialize pending cache upon Material Request submission."""
    try:
        compute_mr_pending_cache(doc.name)
    except Exception:
        frappe.logger("mr_pending_cache").warning(f"Failed to compute pending cache for {doc.name}")


def on_mr_cancel(doc, method=None):
    """Clear pending cache upon Material Request cancellation."""
    try:
        if _meta_has("Material Request", "custom_pending_item_count"):
            fields_to_clear = {
                "custom_pending_item_count": 0,
                "custom_pending_qty_total": 0.0,
            }
            if _meta_has("Material Request", "custom_pending_doc_details"):
                fields_to_clear["custom_pending_doc_details"] = ""
            frappe.db.set_value(
                "Material Request",
                doc.name,
                fields_to_clear,
                update_modified=False,
            )
    except Exception:
        frappe.logger("mr_pending_cache").warning(f"Failed to clear pending cache for {doc.name}")


def on_po_submit(doc, method=None):
    """Refresh pending cache on referenced Material Requests after Purchase Order submission."""
    _refresh_pending_cache_for_po(doc)


def on_po_cancel(doc, method=None):
    """Refresh pending cache on referenced Material Requests after Purchase Order cancellation."""
    _refresh_pending_cache_for_po(doc)


def _refresh_pending_cache_for_po(po_doc):
    """Extract distinct material_request names from PO items and recompute their cache."""
    try:
        items = po_doc.get("items") or []
        mr_names = {it.material_request for it in items if it.get("material_request")}
        for mr_name in mr_names:
            compute_mr_pending_cache(mr_name)
    except Exception:
        frappe.logger("mr_pending_cache").warning(
            f"Failed to refresh MR pending cache for PO {po_doc.name}"
        )


def backfill_all_mr_pending_cache() -> int:
    """Backfill materialized pending cache for all submitted Material Requests."""
    if not _meta_has("Material Request", "custom_pending_item_count"):
        return 0

    mr_names = frappe.db.sql_list(
        "SELECT name FROM `tabMaterial Request` WHERE docstatus = 1 ORDER BY creation ASC"
    )
    for mr_name in mr_names:
        try:
            compute_mr_pending_cache(mr_name)
        except Exception as e:
            frappe.logger("mr_pending_cache").warning(f"Failed backfilling {mr_name}: {e}")
    return len(mr_names)


@frappe.whitelist()
def get_pending_material_request_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Material Request Documents for Step 2 Doc View with match_status and linked POs."""
    _assert_stage_access("mr_to_po", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_order_docs(company, filters)

    has_mr_dept = _meta_has("Material Request", "department")
    dept_col = "COALESCE(mr.department, '')" if has_mr_dept else "''"
    has_custom_doc_details = _meta_has("Material Request", "custom_doc_details")
    doc_details_col = "COALESCE(mr.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_pending_details = _meta_has("Material Request", "custom_pending_doc_details")
    pending_details_col = "COALESCE(mr.custom_pending_doc_details, '')" if has_pending_details else "''"

    conditions = [
        "mr.docstatus = 1",
        "mr.material_request_type = 'Purchase'",
        "mr.company IN %(companies)s",
        "mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed')",
    ]
    params: dict[str, Any] = {"companies": companies}
    scope = _request_scope(filters, conditions, params)

    has_pending_cache = _meta_has("Material Request", "custom_pending_item_count")
    if match_status == "pending":
        if has_pending_cache:
            conditions.append("mr.custom_pending_item_count > 0")
        else:
            conditions.append("EXISTS (SELECT 1 FROM `tabMaterial Request Item` mri_chk WHERE mri_chk.parent = mr.name AND (mri_chk.stock_qty - COALESCE(mri_chk.ordered_qty, 0) - COALESCE(mri_chk.custom_invoice_covered_qty, 0)) > 0.0001)")
    elif match_status == "linked":
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi_chk INNER JOIN `tabPurchase Order` po_chk ON po_chk.name = poi_chk.parent WHERE poi_chk.material_request = mr.name AND po_chk.docstatus < 2)")

    if filters.get("mr_names"):
        mr_names = filters["mr_names"]
        if isinstance(mr_names, str):
            mr_names = [x.strip() for x in mr_names.split(",") if x.strip()]
        if mr_names:
            conditions.append("mr.name IN %(mr_names)s")
            params["mr_names"] = tuple(mr_names)
    elif filters.get("mr_name"):
        conditions.append("mr.name LIKE %(mr_name)s")
        params["mr_name"] = f"%{filters['mr_name']}%"

    if filters.get("department") and has_mr_dept:
        conditions.append("mr.department = %(department)s")
        params["department"] = filters["department"]

    if filters.get("from_date"):
        conditions.append("mr.transaction_date >= %(from_date)s")
        params["from_date"] = filters["from_date"]

    if filters.get("to_date"):
        conditions.append("mr.transaction_date <= %(to_date)s")
        params["to_date"] = filters["to_date"]

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi_flt WHERE poi_flt.material_request = mr.name AND poi_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    _filter_fulfilment_document("request", filters, conditions, params)
    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            mr.name AS mr_name,
            mr.company,
            mr.transaction_date,
            mr.schedule_date,
            {dept_col} AS department,
            {doc_details_col} AS custom_doc_details,
            {pending_details_col} AS custom_pending_doc_details,
            mr.docstatus,
            mr.status,
            mr.owner,
            CASE WHEN COUNT(DISTINCT COALESCE(NULLIF(mri.uom, ''), mri.stock_uom, '')) = 1
                THEN MAX(COALESCE(NULLIF(mri.uom, ''), mri.stock_uom, '')) ELSE '' END AS uom,
            COUNT(DISTINCT CASE WHEN (mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001 THEN mri.name END) AS pending_item_count,
            COALESCE(SUM(GREATEST((mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0), 0)), 0) AS pending_qty,
            COALESCE(SUM(GREATEST((mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0), 0) * COALESCE(mri.rate, item.standard_rate, 0)), 0) AS estimated_amount,
            GROUP_CONCAT(DISTINCT COALESCE(item_def.default_supplier, item_sup.supplier, '') SEPARATOR '、') AS suppliers,
            GROUP_CONCAT(DISTINCT CASE WHEN (mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001 THEN CONCAT(mri.item_name, ' (', ROUND((mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0), 2), ' ', COALESCE(mri.uom, mri.stock_uom, ''), ')') END SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT poi.parent ORDER BY poi.parent DESC SEPARATOR '、')
                FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po_inner ON po_inner.name = poi.parent
                WHERE poi.material_request = mr.name AND po_inner.company = mr.company AND po_inner.docstatus < 2
            ) AS linked_po_names
        FROM `tabMaterial Request` mr
        INNER JOIN `tabMaterial Request Item` mri ON mri.parent = mr.name
        LEFT JOIN `tabItem` item ON item.name = mri.item_code
        LEFT JOIN `tabItem Default` item_def ON (item_def.parent = mri.item_code AND item_def.company = mr.company)
        LEFT JOIN `tabItem Supplier` item_sup ON item_sup.name = (
            SELECT MIN(candidate.name) FROM `tabItem Supplier` candidate
            WHERE candidate.parent = mri.item_code HAVING COUNT(DISTINCT candidate.supplier) = 1
        )
        WHERE {where_clause}
        GROUP BY mr.name
        ORDER BY mr.transaction_date DESC, mr.name DESC
        LIMIT 500
    """

    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Material Request", "mr_name")
    _filter_request_order_links(docs)
    for d in docs:
        if not d.get("custom_doc_details"):
            d["custom_doc_details"] = d.get("synthesized_details") or ""
        if not d.get("custom_pending_doc_details"):
            d["custom_pending_doc_details"] = d.get("custom_doc_details") or ""
        d["pending_qty"] = flt(d.get("pending_qty"), 2)
        d["estimated_amount"] = flt(d.get("estimated_amount"), 2)
        d["supplier"] = (d.get("suppliers") or "").strip("、")
        d["linked_po_names"] = d.get("linked_po_names") or ""

    attach_full_doc_details(docs, "mr_name", "Material Request Item")
    return {
        **scope,
        "companies": companies,
        "count": len(docs),
        "rows": docs,
    }


def _ensure_supplier(supplier_name: str) -> str:
    """Ensure supplier exists in ERPNext Supplier DocType, create if missing."""
    supplier_name = (supplier_name or "").strip()
    if not supplier_name:
        frappe.throw(_("供应商名称不能为空。"))
    existing = frappe.db.get_value("Supplier", {"supplier_name": supplier_name}, "name") or frappe.db.exists("Supplier", supplier_name)
    if not existing:
        assert_doctype_permission("Supplier", "create")
        supp_doc = frappe.new_doc("Supplier")
        supp_doc.supplier_name = supplier_name
        supp_doc.supplier_group = "All Supplier Groups"
        supp_doc.supplier_type = "Company"
        supp_doc.insert()
        return supp_doc.name
    return existing


def _validate_fulfilment_sources(doctype: str, company: str | None, selected: list, rows: list) -> None:
    """Check the whole batch against current parents before any downstream write."""
    line_key, parent_key = {
        "Material Request": ("mri_name", "mr_name"),
        "Purchase Order": ("poi_name", "po_name"),
    }[doctype]
    by_name = {row.name: row for row in rows}
    requested = [item.get(line_key) for item in selected]
    if len(set(requested)) != len(requested) or set(requested) != set(by_name):
        frappe.throw(_("所选明细重复或已变化，请刷新后重新选择。"))
    parents = {row[parent_key] for row in rows}
    companies = {row.company for row in rows}
    if len(companies) != 1 or (company and company != "All" and company not in companies):
        frappe.throw(_("请在同一公司内选择单据。"), frappe.PermissionError)
    assert_company_access(next(iter(companies)))
    if parents != permitted_document_names(doctype, parents):
        frappe.throw(_("无权处理所选单据。"), frappe.PermissionError)
    for item in selected:
        row = by_name[item[line_key]]
        if item.get(parent_key) and item[parent_key] != row[parent_key]:
            frappe.throw(_("明细与来源单据不一致，请重新选择。"))
        if row.source_docstatus != 1 or row.source_status in ("Stopped", "Closed", "Cancelled", "Completed"):
            frappe.throw(_("来源单据已不可办理，请刷新后重新选择。"))


def _assert_not_invoice_covered(mri_names: list[str]) -> None:
    """已开票覆盖的申请行不允许再转采购订单。

    报销直通（有票无订单）的申请由发票冲抵后，剩余量归零但单据仍在，
    如果不拦一下，同一笔采购会再生成一张重复的采购订单。
    """
    if not mri_names:
        return
    if not frappe.db.has_column("Material Request Item", "custom_invoice_covered_qty"):
        return
    rows = frappe.db.sql(
        """
        SELECT mri.name, mri.parent, mri.item_code,
               (mri.stock_qty - COALESCE(mri.ordered_qty, 0)
                - COALESCE(mri.custom_invoice_covered_qty, 0)) AS remaining
        FROM `tabMaterial Request Item` mri
        WHERE mri.name IN %(names)s
        """,
        {"names": tuple(mri_names)},
        as_dict=True,
    )
    blocked = [r for r in rows if flt(r.remaining) <= 0.0001]
    if blocked:
        detail = "、".join(f"{r.parent}/{r.item_code}" for r in blocked[:5])
        frappe.throw(
            _("{0} 行需求已由采购发票覆盖，不能再转采购订单。如确需下单，请先调整采购申请数量。（{1}）").format(
                len(blocked), detail
            )
        )


@frappe.whitelist(methods=["POST"])
def make_purchase_orders_from_mr_items(
    company: str | None,
    selected_items: list[dict] | str,
    supplier_override: str | None = None,
    schedule_date: str | None = None,
    submit_doc: int | bool = 1,
) -> dict:
    """Generate Draft or Submitted Purchase Order(s) grouped by Supplier from selected MR items or MR docs."""
    _assert_stage_access("mr_to_po", "create")
    if isinstance(selected_items, str):
        selected_items = frappe.parse_json(selected_items) or []

    if not selected_items:
        frappe.throw(_("请至少选择一项采购需求明细或单据。"))

    # If docs were passed (e.g. objects with mr_name only), expand to pending items
    expanded_items = []
    for it in selected_items:
        if it.get("mri_name"):
            expanded_items.append(it)
        elif it.get("mr_name"):
            doc_items = frappe.db.sql("""
                SELECT mri.name AS mri_name, 
                       ((mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0)) AS this_qty, 
                       mri.rate, mri.parent AS mr_name
                FROM `tabMaterial Request Item` mri
                WHERE mri.parent = %s AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001
            """, (it["mr_name"],), as_dict=True)
            if not doc_items:
                frappe.throw(_("所选单据已无待处理明细，请刷新后重新选择。"))
            expanded_items.extend(doc_items)
        else:
            frappe.throw(_("请选择有效的来源单据或明细。"))

    if not expanded_items:
        frappe.throw(_("所选单据中没有待采购的物料明细。"))

    mri_names = [it["mri_name"] for it in expanded_items if it.get("mri_name")]
    if not mri_names:
        frappe.throw(_("未提供有效的需求明细行。"))

    _lock_source_rows("Material Request Item", mri_names)
    db_items = frappe.db.sql(f"""
        SELECT
            mri.name,
            mr.docstatus AS source_docstatus,
            mr.status AS source_status,
            mri.parent AS mr_name,
            mri.item_code,
            mri.item_name,
            mri.description,
            {_line_spec_sql('mri', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(mri.custom_line_remark, '') AS custom_line_remark,
            mri.item_group,
            mri.uom,
            mri.stock_uom,
            mri.qty,
            mri.stock_qty,
            COALESCE(mri.conversion_factor, 1.0) AS conversion_factor,
            (COALESCE(mri.ordered_qty, 0) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0)) AS ordered_qty,
            ((mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) / COALESCE(NULLIF(mri.conversion_factor, 0), 1.0)) AS pending_qty,
            COALESCE(mri.rate, item.standard_rate, 0) AS rate,
            COALESCE(mri.warehouse, item_def.default_warehouse, '') AS warehouse,
            COALESCE(item_def.default_supplier, item_sup.supplier, '') AS default_supplier,
            mr.company,
            mr.schedule_date
        FROM `tabMaterial Request Item` mri
        INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent
        LEFT JOIN `tabItem` item ON item.name = mri.item_code
        LEFT JOIN `tabItem Default` item_def ON (item_def.parent = mri.item_code AND item_def.company = mr.company)
        LEFT JOIN `tabItem Supplier` item_sup ON item_sup.parent = mri.item_code
        WHERE mri.name IN %s
    """, (mri_names,), as_dict=True)

    _validate_fulfilment_sources("Material Request", company, expanded_items, db_items)
    _assert_not_invoice_covered(mri_names)
    db_map = {r.name: r for r in db_items}

    # Group by (company, supplier)
    supplier_groups = defaultdict(list)
    for user_row in expanded_items:
        mri_name = user_row.get("mri_name")
        db_row = db_map.get(mri_name)
        if not db_row:
            continue

        row_company = db_row.company
        assert_company_access(row_company)

        target_supplier = (supplier_override or "").strip() or db_row.default_supplier or user_row.get("supplier")
        if not target_supplier:
            frappe.throw(
                _("物料 {0} 未设置默认供应商。请在物料档案中维护默认供应商，或在本次订货中明确选择供应商。").format(
                    db_row.item_code
                )
            )
        target_supplier = _ensure_supplier(target_supplier)

        this_qty = flt(user_row.get("this_qty") if user_row.get("this_qty") is not None else user_row.get("qty"))
        if this_qty <= 0:
            continue
        if this_qty > flt(db_row.pending_qty) + 0.0001:
            frappe.throw(_("物料 [{0}] 本次订购数量 ({1}) 超过了申请未订数量 ({2})！").format(
                db_row.item_code, this_qty, flt(db_row.pending_qty)
            ))

        is_free_item = cint(user_row.get("is_free_item") or 0)
        user_rate = flt(user_row.get("rate"), 9) if user_row.get("rate") is not None else flt(db_row.rate, 9)
        if user_rate < 0:
            frappe.throw(_("物料 [{0}] 的单价不能小于 0！").format(db_row.item_code))

        if is_free_item:
            user_rate = 0.0
            amount = 0.0
            tax_rate = 0.0
            tax_amount = 0.0
            total_amount = 0.0
            gross_rate = 0.0
        else:
            amount = flt(user_row.get("amount")) if (user_row.get("amount") is not None and user_row.get("amount") != "") else flt(this_qty * user_rate, 2)
            if amount < 0:
                frappe.throw(_("物料 [{0}] 的金额不能小于 0！").format(db_row.item_code))
            tax_rate, tax_amount, total_amount, gross_rate = _resolve_tax_fields(
                user_row, this_qty, user_rate, amount
            )

        expected_mr_remark = (db_row.custom_line_remark or "").strip()
        explicit_user_remark = (
            user_row.get("remarks")
            if user_row.get("remarks") is not None
            else user_row.get("custom_line_remark")
        )
        if expected_mr_remark and explicit_user_remark is not None:
            if (str(explicit_user_remark) or "").strip() != expected_mr_remark:
                frappe.throw(
                    _("物料 [{0}] 源自购买申请 {1}，备注已锁定为「{2}」，禁止修改或清空！").format(
                        db_row.item_code, db_row.mr_name, expected_mr_remark
                    ),
                    title=_("来源备注不可修改"),
                )
        locked_remarks = expected_mr_remark or (
            (str(explicit_user_remark or "").strip())
            or (user_row.get("description") or "").strip()
        )

        supplier_groups[(row_company, target_supplier)].append({
            "db_row": db_row,
            "this_qty": this_qty,
            "rate": user_rate,
            "amount": amount,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
            "gross_rate": gross_rate,
            "is_free_item": is_free_item,
            "spec": (
                user_row.get("spec")
                or user_row.get("custom_spec_model")
                or getattr(db_row, "custom_spec_model", None)
                or getattr(db_row, "custom_guige_xinghao", None)
                or frappe.db.get_value("Item", db_row.item_code, "custom_guige_xinghao")
                or ""
            ).strip(),
            "description": locked_remarks,
        })

    created_orders = []
    is_submitted = cint(submit_doc) != 0
    for (comp, sup), items_to_order in supplier_groups.items():
        po = frappe.new_doc("Purchase Order")
        po.company = comp
        po.supplier = sup
        po.transaction_date = get_effective_work_date()
        po.schedule_date = schedule_date or nowdate()

        for item_data in items_to_order:
            db_row = item_data["db_row"]
            this_qty = item_data["this_qty"]
            rate = item_data["rate"]
            amount = item_data["amount"]
            tax_rate = item_data["tax_rate"]
            tax_amount = item_data["tax_amount"]
            total_amount = item_data["total_amount"]
            item_spec = (item_data["spec"] or "").strip()
            item_remarks = (item_data["description"] or "").strip()

            row_dict = {
                "item_code": db_row.item_code,
                "item_name": db_row.item_name,
                "description": item_spec or db_row.description or db_row.item_name,
                "item_group": db_row.item_group,
                "uom": db_row.uom or db_row.stock_uom,
                "stock_uom": db_row.stock_uom,
                "conversion_factor": db_row.conversion_factor or 1.0,
                "qty": this_qty,
                "rate": rate,
                "amount": amount,
                "schedule_date": po.schedule_date,
                "warehouse": db_row.warehouse or _get_default_company_warehouse(comp),
                "material_request": db_row.mr_name,
                "material_request_item": db_row.name,
            }

            if _meta_has("Purchase Order Item", "custom_spec_model"):
                row_dict["custom_spec_model"] = item_spec
            if _meta_has("Purchase Order Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = item_remarks
            _apply_tax_custom_fields(
                row_dict,
                "Purchase Order Item",
                tax_rate,
                tax_amount,
                total_amount,
                item_data.get("gross_rate"),
            )
            if _meta_has("Purchase Order Item", "is_free_item"):
                row_dict["is_free_item"] = item_data.get("is_free_item", 0)

            if item_data.get("is_free_item") or (rate <= 0.0 and amount <= 0.0):
                row_dict["price_list_rate"] = 0.0
                row_dict["discount_percentage"] = 0.0
                row_dict["discount_amount"] = 0.0
                row_dict["rate"] = 0.0
                row_dict["amount"] = 0.0

            po.append("items", row_dict)

        _apply_subcent_rate_precision(po)
        po.insert()
        if is_submitted:
            po.submit()

        # Ensure touched MR pending cache is instantly refreshed in-process
        touched_mrs = {it["db_row"].mr_name for it in items_to_order if it.get("db_row")}
        for tm in touched_mrs:
            compute_mr_pending_cache(tm)

        created_orders.append({
            "name": po.name,
            "company": po.company,
            "supplier": po.supplier,
            "docstatus": po.docstatus,
            "status": "Submitted" if po.docstatus == 1 else "Draft",
            "total_qty": sum(item_data["this_qty"] for item_data in items_to_order),
            "grand_total": flt(po.grand_total or po.total),
            "item_count": len(items_to_order),
        })

    msg = _("成功生成并正式提交 {0} 张采购订单。").format(len(created_orders)) if is_submitted else _("成功生成并保存 {0} 张采购订单草稿。").format(len(created_orders))

    return {
        "success": True,
        "created_count": len(created_orders),
        "orders": created_orders,
        "purchase_orders": created_orders,
        "is_submitted": is_submitted,
        "message": msg,
    }


@frappe.whitelist(methods=["POST"])
def update_quick_purchase_order(
    name: str,
    schedule_date: str | None = None,
    supplier: str | None = None,
    items: list[dict] | str | None = None,
) -> dict:
    """Quick edit and update Purchase Order with 12-column live calculation fields."""
    _assert_stage_access("mr_to_po", "write")
    if not frappe.db.exists("Purchase Order", name):
        frappe.throw(_("采购订单 {0} 不存在").format(name))

    po = frappe.get_doc("Purchase Order", name)
    assert_company_access(po.company)

    # 检查下游是否已有未作废的入库单或发票
    has_downstream = (
        frappe.db.exists("Purchase Receipt Item", {"purchase_order": name, "docstatus": ["<", 2]})
        or frappe.db.exists("Purchase Invoice Item", {"purchase_order": name, "docstatus": ["<", 2]})
    )
    if has_downstream:
        frappe.throw(_("采购订单 {0} 已有关联的入库单或发票，无法直接就地修改。请先处理或撤销下游单据。").format(name))

    was_submitted = po.docstatus == 1
    if was_submitted:
        if not (frappe.has_permission("Purchase Order", "write", po) and frappe.has_permission("Purchase Order", "cancel", po)):
            frappe.throw(_("您没有修改已提交采购订单的权限。"), frappe.PermissionError)
        # 1. 撤销已提交单据，释放并还原采购申请的待采购数量
        po.cancel()
        # 2. 将 docstatus 重置为草稿状态，以便安全修改明细并重新生效
        frappe.db.set_value("Purchase Order", name, "docstatus", 0)
        po.reload()
    else:
        if not frappe.has_permission("Purchase Order", "write", po):
            frappe.throw(_("您没有编辑该采购订单的权限。"), frappe.PermissionError)

    if isinstance(items, str):
        items = frappe.parse_json(items) or []

    if supplier:
        po.supplier = supplier
    if schedule_date:
        po.schedule_date = schedule_date

    default_company_wh = (
        frappe.db.get_value("Warehouse", {"company": po.company, "is_group": 0}, "name")
        or ""
    )

    if items:
        old_by_name, old_by_code = _build_existing_row_lookup(po.get("items") or [])
        po.set("items", [])
        total_amount = 0.0

        for it in items:
            item_code = (it.get("item_code") or "").strip()
            if not item_code:
                continue

            item_name = (it.get("item_name") or "").strip() or item_code

            if _needs_new_wl_item(item_code):
                new_it = frappe.new_doc("Item")
                item_name = _populate_wl_stock_item(new_it, item_code, item_name, it)
                new_it.flags.ignore_permissions = True
                new_it.insert()
                item_code = new_it.name
                item_doc = new_it
            else:
                item_doc = frappe.get_cached_doc("Item", item_code)

            old_it = _pop_existing_row(it, old_by_name, old_by_code)
            qty = flt(it.get("qty") or 1.0, 4)
            if qty <= 0:
                qty = 1.0

            rate, amount = _resolve_line_rate_and_amount(
                it, qty, getattr(old_it, "rate", None) if old_it else getattr(item_doc, "standard_rate", 0.0)
            )
            old_tr = getattr(old_it, "custom_tax_rate", None) if old_it else None
            tax_rate, tax_amount, total_price, gross_rate = _resolve_tax_fields(
                it, qty, rate, amount, fallback_tax_rate=old_tr
            )
            total_amount += total_price

            item_spec = (it.get("spec") or it.get("custom_spec_model") or "").strip()
            incoming_explicit_remark = (
                it.get("remarks")
                if it.get("remarks") is not None
                else it.get("custom_line_remark")
            )
            item_remarks = (
                (str(incoming_explicit_remark) if incoming_explicit_remark is not None else None)
                or it.get("description")
                or ""
            ).strip()

            row_dict = {
                "item_code": item_code,
                "item_name": item_name,
                "description": item_spec or getattr(old_it, "description", None) or getattr(item_doc, "description", None) or item_name,
                "qty": qty,
                "rate": rate,
                "amount": amount,
                "uom": it.get("uom") or getattr(item_doc, "stock_uom", "Nos") or "Nos",
                "stock_uom": getattr(item_doc, "stock_uom", "Nos") or "Nos",
                "warehouse": it.get("warehouse") or getattr(old_it, "warehouse", None) or default_company_wh,
                "schedule_date": po.schedule_date,
                "material_request": getattr(old_it, "material_request", None),
                "material_request_item": getattr(old_it, "material_request_item", None),
            }
            _mr_name, mri_name, expected_mr_remark = resolve_mr_origin_remark(old_it or row_dict)
            if mri_name and expected_mr_remark:
                if incoming_explicit_remark is not None:
                    assert_mr_origin_remark_unchanged(
                        old_it or row_dict,
                        incoming_remark=str(incoming_explicit_remark),
                    )
                item_remarks = expected_mr_remark

            if _meta_has("Purchase Order Item", "custom_spec_model"):
                row_dict["custom_spec_model"] = item_spec
            if _meta_has("Purchase Order Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = item_remarks
            _apply_tax_custom_fields(
                row_dict, "Purchase Order Item", tax_rate, tax_amount, total_price, gross_rate
            )

            po.append("items", row_dict)

    _apply_subcent_rate_precision(po)
    po.save()
    if was_submitted:
        po.submit()
    po.add_comment("Edit", _("就地修改采购订单：更新了 {0} 项物料明细，订单总额 ¥{1:,.2f}").format(len(po.items), flt(po.grand_total or po.total)))

    return {
        "success": True,
        "name": po.name,
        "company": po.company,
        "item_count": len(po.items),
        "grand_total": flt(po.grand_total or po.total),
        "docstatus": po.docstatus,
        "message": _("成功修改并重新提交生效采购订单：{0}").format(po.name) if was_submitted else _("成功保存采购订单草稿：{0}").format(po.name),
    }


@frappe.whitelist(methods=["POST"])
def update_quick_purchase_receipt(
    name: str,
    posting_date: str | None = None,
    items: list[dict] | str | None = None,
    no_invoice_supplier: int | bool | None = None,
) -> dict:
    """Quick edit and update Purchase Receipt (items, qty, warehouse, remarks) with downstream lock protection."""
    _assert_stage_access("po_to_pr", "write")
    if not frappe.db.exists("Purchase Receipt", name):
        frappe.throw(_("采购入库单 {0} 不存在").format(name))

    pr = frappe.get_doc("Purchase Receipt", name)
    assert_company_access(pr.company)

    if pr.get("custom_biz_mode") == "月结补录" and cint(no_invoice_supplier) and not monthly_purchase_access()["can_invoice"]:
        frappe.throw(_("月结采购发票由财务人员处理。"), frappe.PermissionError)

    # 快捷勾选「无票供应商」触发补生无票发票（不修改已有明细时无需撤单重提）
    if (
        no_invoice_supplier is not None
        and items is None
        and posting_date is None
        and pr.docstatus == 1
        and cint(no_invoice_supplier) == 1
    ):
        if not frappe.has_permission("Purchase Receipt", "write", pr):
            frappe.throw(_("您没有修改该采购入库单的权限。"), frappe.PermissionError)
        assert_standard_lifecycle_permissions("Purchase Invoice", create=True, submit=True)
        if _meta_has("Purchase Receipt", "custom_no_invoice_supplier"):
            pr.custom_no_invoice_supplier = 1
            pr.save()
        else:
            on_purchase_receipt_no_invoice_trigger(pr)
        linked_pis = frappe.db.sql_list(
            """
            SELECT DISTINCT pii.parent
            FROM `tabPurchase Invoice Item` pii
            INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
            WHERE pii.purchase_receipt = %s AND pi.docstatus = 1
            ORDER BY pi.posting_date DESC, pi.name DESC
            """,
            (pr.name,),
        )
        return {
            "success": True,
            "name": pr.name,
            "company": pr.company,
            "docstatus": pr.docstatus,
            "custom_no_invoice_supplier": 1,
            "generated_invoices": linked_pis,
            "message": _("已勾选无票供应商并自动生成同日无票发票：{0}").format("、".join(linked_pis)) if linked_pis else _("已勾选无票供应商。"),
        }

    # 铁律：检查下游是否已有未作废的采购发票
    has_downstream = frappe.db.exists(
        "Purchase Invoice Item",
        {"purchase_receipt": name, "docstatus": ["<", 2]}
    )
    if has_downstream:
        frappe.throw(_("采购入库单 {0} 已有关联的采购发票，处于下游财务锁定状态，禁止直接修改源头单据。如需纠错，请从做账层面处理或先处理下游发票。").format(name))

    was_submitted = pr.docstatus == 1
    if was_submitted:
        if not (frappe.has_permission("Purchase Receipt", "write", pr) and frappe.has_permission("Purchase Receipt", "cancel", pr)):
            frappe.throw(_("您没有修改已提交采购入库单的权限。"), frappe.PermissionError)
        # 1. 撤销已提交入库单，回滚库存账簿 (SLE) 与采购订单已收货量
        pr.cancel()
        # 2. 将 docstatus 重置为草稿状态，以便安全修改明细并重新生效
        frappe.db.set_value("Purchase Receipt", name, "docstatus", 0)
        pr.reload()
    else:
        if not frappe.has_permission("Purchase Receipt", "write", pr):
            frappe.throw(_("您没有编辑该采购入库单的权限。"), frappe.PermissionError)

    if isinstance(items, str):
        items = frappe.parse_json(items) or []

    if posting_date:
        pr.set_posting_time = 1
        pr.posting_date = posting_date
    if no_invoice_supplier is not None and _meta_has("Purchase Receipt", "custom_no_invoice_supplier"):
        pr.custom_no_invoice_supplier = cint(no_invoice_supplier)

    if items:
        old_by_name, old_by_code = _build_existing_row_lookup(pr.get("items") or [])
        pr.set("items", [])
        total_amount = 0.0

        for it in items:
            item_code = (it.get("item_code") or "").strip()
            if not item_code:
                continue

            old_it = _pop_existing_row(it, old_by_name, old_by_code)
            qty = flt(it.get("qty") or 0.0, 4)
            if qty <= 0:
                continue

            rate, amount = _resolve_line_rate_and_amount(it, qty, getattr(old_it, "rate", 0.0) if old_it else 0.0)
            old_tr = getattr(old_it, "custom_tax_rate", None) if old_it else None
            has_explicit_tax = any(
                it.get(k) is not None and it.get(k) != ""
                for k in ("tax_rate", "custom_tax_rate", "tax_amount", "custom_tax_amount", "total_amount", "custom_gross_amount")
            )
            old_is_zero_tax_inclusive = (
                old_it is not None
                and flt(pr.get("total_taxes_and_charges")) <= 0.0001
                and flt(getattr(old_it, "custom_gross_amount", 0.0)) <= flt(getattr(old_it, "amount", 0.0)) + 0.01
            )
            tax_rate, tax_amount, gross_amount, gross_rate = _resolve_tax_fields(
                it,
                qty,
                rate,
                amount,
                default_rate=(0.0 if old_is_zero_tax_inclusive and not has_explicit_tax else 13.0),
                fallback_tax_rate=old_tr,
            )
            if old_is_zero_tax_inclusive and not has_explicit_tax:
                gross_amount = flt(amount, 2)
                gross_rate = flt(rate, 9)
            total_amount += amount
            warehouse = (it.get("warehouse") or getattr(old_it, "warehouse", None) or "").strip()
            incoming_explicit_remark = (
                it.get("remarks")
                if it.get("remarks") is not None
                else it.get("custom_line_remark")
            )
            remarks = (
                (str(incoming_explicit_remark) if incoming_explicit_remark is not None else None)
                or it.get("description")
                or ""
            ).strip()
            item_spec = (it.get("spec") or it.get("custom_spec_model") or getattr(old_it, "custom_spec_model", "") or "").strip()
            mr_name, mri_name = _resolve_mr_provenance_for_pr_item(old_it)

            row_dict = {
                "item_code": item_code,
                "item_name": it.get("item_name") or getattr(old_it, "item_name", item_code),
                "description": item_spec or getattr(old_it, "description", None) or item_code,
                "qty": qty,
                "rate": rate,
                "amount": amount,
                "uom": it.get("uom") or getattr(old_it, "uom", "Nos") or "Nos",
                "stock_uom": getattr(old_it, "stock_uom", "Nos") or "Nos",
                "warehouse": warehouse,
                "purchase_order": getattr(old_it, "purchase_order", None),
                "purchase_order_item": getattr(old_it, "purchase_order_item", None),
                "material_request": mr_name,
                "material_request_item": mri_name,
            }
            _resolved_mr, resolved_mri, expected_mr_remark = resolve_mr_origin_remark(row_dict)
            if resolved_mri and expected_mr_remark:
                if incoming_explicit_remark is not None:
                    assert_mr_origin_remark_unchanged(
                        row_dict,
                        incoming_remark=str(incoming_explicit_remark),
                    )
                remarks = expected_mr_remark

            if _meta_has("Purchase Receipt Item", "custom_spec_model"):
                row_dict["custom_spec_model"] = (it.get("spec") or getattr(old_it, "custom_spec_model", "") or "").strip()
            if _meta_has("Purchase Receipt Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = remarks
            _apply_tax_custom_fields(
                row_dict, "Purchase Receipt Item", tax_rate, tax_amount, gross_amount, gross_rate
            )

            pr.append("items", row_dict)

    _apply_subcent_rate_precision(pr)
    pr.save()
    if was_submitted:
        pr.submit()
    pr.add_comment("Edit", _("就地修改采购入库单：更新了 {0} 项实收数量与仓库仓位，入库总额 ¥{1:,.2f}").format(len(pr.items), flt(pr.grand_total or pr.total)))

    return {
        "success": True,
        "name": pr.name,
        "company": pr.company,
        "item_count": len(pr.items),
        "grand_total": flt(pr.grand_total or pr.total),
        "docstatus": pr.docstatus,
        "message": _("成功修改并重新提交生效采购入库单：{0}").format(pr.name) if was_submitted else _("成功保存采购入库单草稿：{0}").format(pr.name),
    }


# =========================================================================
# Step 3: Purchase Order -> Purchase Receipt (采购入库)
# =========================================================================

@frappe.whitelist()
def get_pending_purchase_order_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Purchase Order Items for Step 3 Detail View with match_status and linked PRs."""
    _assert_stage_access("po_to_pr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_receipt_items(company, filters)

    conditions = [
        "po.docstatus = 1",
        "po.company IN %(companies)s",
        "po.status NOT IN ('Closed', 'Cancelled', 'Delivered')",
    ]
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("(poi.qty - COALESCE(poi.received_qty, 0)) > 0.0001")
    elif match_status == "linked":
        conditions.append("COALESCE(poi.received_qty, 0) > 0.0001")

    if filters.get("supplier"):
        conditions.append("po.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("po_name"):
        conditions.append("po.name LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"

    if filters.get("po_names"):
        po_names = filters["po_names"]
        if isinstance(po_names, str):
            po_names = [x.strip() for x in po_names.split(",") if x.strip()]
        if po_names:
            conditions.append("po.name IN %(po_names)s")
            params["po_names"] = tuple(po_names)

    if filters.get("item_code"):
        conditions.append("(poi.item_code LIKE %(item_code)s OR poi.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("warehouse"):
        conditions.append("poi.warehouse LIKE %(warehouse)s")
        params["warehouse"] = f"%{filters['warehouse']}%"

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_flt WHERE pri_flt.purchase_order_item = poi.name AND pri_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            poi.name AS poi_name,
            po.name AS po_name,
            po.company,
            po.supplier,
            po.status,
            po.docstatus,
            po.transaction_date AS po_date,
            poi.schedule_date,
            poi.item_code,
            poi.item_name,
            poi.description,
            {_line_spec_sql('poi', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(poi.custom_line_remark, '') AS custom_line_remark,
            poi.item_group,
            COALESCE(poi.uom, poi.stock_uom, '') AS uom,
            poi.stock_uom,
            COALESCE(poi.qty, 0) AS qty,
            COALESCE(poi.received_qty, 0) AS received_qty,
            GREATEST(COALESCE(poi.qty, 0) - COALESCE(poi.received_qty, 0), 0) AS pending_qty,
            COALESCE(poi.rate, 0) AS rate,
            COALESCE(poi.amount, poi.qty * poi.rate, 0) AS amount,
            COALESCE(poi.custom_tax_rate, 13.0) AS custom_tax_rate,
            COALESCE(poi.custom_tax_amount, 0) AS custom_tax_amount,
            COALESCE(poi.custom_gross_rate, 0) AS custom_gross_rate,
            COALESCE(poi.custom_gross_amount, 0) AS custom_gross_amount,
            (GREATEST(COALESCE(poi.qty, 0) - COALESCE(poi.received_qty, 0), 0) * COALESCE(poi.rate, 0)) AS pending_amount,
            COALESCE(poi.warehouse, '') AS warehouse,
            COALESCE(poi.is_free_item, 0) AS is_free_item,
            COALESCE(poi.material_request, '') AS material_request,
            COALESCE(poi.material_request_item, '') AS material_request_item,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr_inner ON pr_inner.name = pri.parent
                WHERE pri.purchase_order_item = poi.name AND pr_inner.docstatus < 2
            ) AS linked_pr_names
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabItem` item ON item.name = poi.item_code
        WHERE {where_clause}
        ORDER BY po.transaction_date DESC, po.name DESC, poi.idx ASC
        LIMIT 1000
    """

    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Purchase Order", "po_name")

    rows = []
    for r in raw_items:
        spec, remarks = extract_spec_and_remarks(r)
        tax_rate = flt(r.get("custom_tax_rate") if r.get("custom_tax_rate") is not None else 13.0, 2)
        qty = flt(r.qty, 4)
        received_qty = flt(r.received_qty, 4)
        pending_qty = flt(r.pending_qty, 4)
        rate = flt(r.rate, 9)
        amount = flt(r.get("amount") or (qty * rate), 2)

        custom_gross_rate = flt(r.get("custom_gross_rate"), 9)
        if custom_gross_rate > 0:
            gross_rate = custom_gross_rate
        else:
            gross_rate = flt(rate * (1.0 + tax_rate / 100.0), 9)

        custom_gross_amount = flt(r.get("custom_gross_amount"), 2)
        if custom_gross_amount > 0:
            gross_amount = custom_gross_amount
        else:
            tax_amount = flt(r.get("custom_tax_amount") or (amount * (tax_rate / 100.0)), 2)
            gross_amount = flt(amount + tax_amount, 2)

        pending_amount = flt(pending_qty * rate, 2)
        pending_gross_amount = flt(pending_qty * gross_rate, 2)
        tax_amount = flt(r.get("custom_tax_amount") or (amount * (tax_rate / 100.0)), 2)

        rows.append({
            "poi_name": r.poi_name,
            "po_name": r.po_name,
            "status": r.status or "To Receive",
            "docstatus": r.docstatus or 1,
            "company": r.company,
            "supplier": r.supplier,
            "po_date": str(r.po_date or ""),
            "schedule_date": str(r.schedule_date or ""),
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "spec": spec,
            "custom_spec_model": spec,
            "custom_guige_xinghao": spec,
            "remarks": remarks,
            "description": remarks,
            "item_group": r.item_group or "",
            "uom": r.uom or "",
            "qty": qty,
            "received_qty": received_qty,
            "pending_qty": pending_qty,
            "this_qty": pending_qty,
            "rate": rate,
            "amount": amount,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "gross_rate": gross_rate,
            "gross_amount": gross_amount,
            "pending_amount": pending_amount,
            "pending_gross_amount": pending_gross_amount,
            "warehouse": r.warehouse or "",
            "is_free_item": cint(r.get("is_free_item") or 0),
            "material_request": r.get("material_request") or "",
            "material_request_item": r.get("material_request_item") or "",
            "is_no_invoice_po": 1 if (r.get("supplier") or "").strip() == NO_INVOICE_SUPPLIER else 0,
            "linked_pr_names": r.linked_pr_names or "",
        })

    return {
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


@frappe.whitelist()
def get_pending_purchase_order_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Purchase Order Documents for Step 3 Doc View with match_status and linked PRs."""
    _assert_stage_access("po_to_pr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_receipt_docs(company, filters)

    has_custom_doc_details = _meta_has("Purchase Order", "custom_doc_details")
    doc_details_col = "COALESCE(po.custom_doc_details, '')" if has_custom_doc_details else "''"

    conditions = [
        "po.docstatus = 1",
        "po.company IN %(companies)s",
        "po.status NOT IN ('Closed', 'Cancelled', 'Delivered')",
    ]
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi_chk WHERE poi_chk.parent = po.name AND (poi_chk.qty - COALESCE(poi_chk.received_qty, 0)) > 0.0001)")
    elif match_status == "linked":
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_chk INNER JOIN `tabPurchase Receipt` pr_chk ON pr_chk.name = pri_chk.parent WHERE pri_chk.purchase_order = po.name AND pr_chk.docstatus < 2)")

    if filters.get("supplier"):
        conditions.append("po.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("po_name"):
        conditions.append("po.name LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"

    if filters.get("po_names"):
        po_names = filters["po_names"]
        if isinstance(po_names, str):
            po_names = [x.strip() for x in po_names.split(",") if x.strip()]
        if po_names:
            conditions.append("po.name IN %(po_names)s")
            params["po_names"] = tuple(po_names)

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_flt WHERE pri_flt.purchase_order = po.name AND pri_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    _filter_fulfilment_document("order", filters, conditions, params)
    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            po.name AS po_name,
            po.company,
            po.supplier,
            po.transaction_date AS po_date,
            po.schedule_date,
            {doc_details_col} AS custom_doc_details,
            po.status,
            po.docstatus,
            po.currency,
            po.grand_total,
            COUNT(DISTINCT CASE WHEN poi.qty - COALESCE(poi.received_qty, 0) > 0.0001 THEN poi.name END) AS pending_item_count,
            CASE WHEN COUNT(DISTINCT COALESCE(NULLIF(poi.uom, ''), poi.stock_uom, '')) = 1
                THEN MAX(COALESCE(NULLIF(poi.uom, ''), poi.stock_uom, '')) ELSE '' END AS uom,
            COALESCE(SUM(GREATEST(poi.qty - COALESCE(poi.received_qty, 0), 0)), 0) AS pending_qty,
            COALESCE(SUM(GREATEST(poi.qty - COALESCE(poi.received_qty, 0), 0) * poi.rate), 0) AS pending_amount,
            GROUP_CONCAT(DISTINCT COALESCE(poi.warehouse, '') SEPARATOR '、') AS warehouses,
            GROUP_CONCAT(DISTINCT CONCAT(poi.item_name, ' (', ROUND(GREATEST(poi.qty - COALESCE(poi.received_qty, 0), 0), 2), ' ', COALESCE(poi.uom, poi.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr_inner ON pr_inner.name = pri.parent
                WHERE pri.purchase_order = po.name AND pr_inner.docstatus < 2
            ) AS linked_pr_names
        FROM `tabPurchase Order` po
        INNER JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
        WHERE {where_clause}
        GROUP BY po.name
        ORDER BY po.transaction_date DESC, po.name DESC
        LIMIT 500
    """

    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Order", "po_name")
    for d in docs:
        if not d.get("custom_doc_details"):
            d["custom_doc_details"] = d.get("synthesized_details") or ""
        d["pending_qty"] = flt(d.get("pending_qty"), 2)
        d["pending_amount"] = flt(d.get("pending_amount"), 2)
        d["grand_total"] = flt(d.get("grand_total"), 2)
        d["warehouse"] = (d.get("warehouses") or "").strip("、")
        d["is_no_invoice_po"] = 1 if (d.get("supplier") or "").strip() == NO_INVOICE_SUPPLIER else 0
        d["linked_pr_names"] = d.get("linked_pr_names") or ""

    attach_full_doc_details(docs, "po_name", "Purchase Order Item")
    return {
        "companies": companies,
        "count": len(docs),
        "rows": docs,
    }


def _backfill_zero_rate_pos_from_rows(
    source_doc,
    candidate_rows: list[dict],
    source_label: str,
    action_rate_label: str,
    audit_title: str,
    operator_user: str | None = None,
) -> list[str]:
    """Backfill zero-rate Purchase Order items from submitted PR/PI rows with PO Timeline audit log."""
    if not source_doc or not candidate_rows:
        return []

    operator = operator_user or getattr(frappe.session, "user", "Administrator")
    user_fullname = frappe.utils.get_fullname(operator) or operator

    po_item_updates = defaultdict(list)
    for row in candidate_rows:
        if cint(row.get("is_free_item")):
            continue
        new_rate = flt(row.get("rate"), 9)
        if new_rate <= 0:
            continue
        po_name = row.get("po_name")
        poi_name = row.get("poi_name")
        if not (po_name and poi_name):
            continue

        poi_row = frappe.db.get_value(
            "Purchase Order Item",
            poi_name,
            ["rate", "amount", "qty", "item_code", "item_name", "custom_tax_rate", "is_free_item"],
            as_dict=True,
        )
        if not poi_row or cint(poi_row.get("is_free_item")):
            continue

        if flt(poi_row.rate) <= 0.0 and flt(poi_row.amount) <= 0.0:
            raw_tax_rate = row.get("tax_rate")
            if raw_tax_rate is None:
                raw_tax_rate = poi_row.custom_tax_rate
            po_item_updates[po_name].append({
                "poi_name": poi_name,
                "item_code": poi_row.item_code or row.get("item_code"),
                "item_name": poi_row.item_name or row.get("item_name"),
                "qty": flt(poi_row.qty),
                "new_rate": new_rate,
                "tax_rate": flt(raw_tax_rate) if raw_tax_rate is not None else 13.0,
            })

    if not po_item_updates:
        return []

    updated_pos = []
    for po_name, items in po_item_updates.items():
        try:
            old_grand_total = flt(frappe.db.get_value("Purchase Order", po_name, "grand_total"))
            changed_lines_log = []

            for it in items:
                poi_name = it["poi_name"]
                new_rate = it["new_rate"]
                qty = it["qty"]
                amount = round(qty * new_rate, 2)
                tax_rate = it["tax_rate"]
                tax_amount = round(amount * (tax_rate / 100.0), 2)
                total_amount = round(amount + tax_amount, 2)
                gross_rate = round(total_amount / qty, 9) if qty > 0 else new_rate

                poi_values = {
                    "rate": new_rate,
                    "price_list_rate": new_rate,
                    "amount": amount,
                    "base_rate": new_rate,
                    "base_amount": amount,
                    "net_rate": new_rate,
                    "net_amount": amount,
                }
                if _meta_has("Purchase Order Item", "custom_tax_rate"):
                    poi_values["custom_tax_rate"] = tax_rate
                if _meta_has("Purchase Order Item", "custom_tax_amount"):
                    poi_values["custom_tax_amount"] = tax_amount
                if _meta_has("Purchase Order Item", "custom_total_amount"):
                    poi_values["custom_total_amount"] = total_amount
                if _meta_has("Purchase Order Item", "custom_gross_rate"):
                    poi_values["custom_gross_rate"] = gross_rate
                if _meta_has("Purchase Order Item", "custom_gross_amount"):
                    poi_values["custom_gross_amount"] = total_amount

                frappe.db.set_value("Purchase Order Item", poi_name, poi_values, update_modified=False)

                rate_str = (
                    f"{new_rate:,.2f}"
                    if abs(new_rate - round(new_rate, 2)) < 1e-6
                    else f"{new_rate:,.6f}".rstrip("0").rstrip(".")
                )
                changed_lines_log.append(
                    f"• 物料【{it['item_name']} ({it['item_code']})】：原单价 ¥0.00 → {action_rate_label} ¥{rate_str}，金额 ¥{amount:,.2f}"
                )

            gross_col = "amount"
            if _meta_has("Purchase Order Item", "custom_gross_amount"):
                gross_col = "CASE WHEN COALESCE(custom_gross_amount, 0) > 0 THEN custom_gross_amount ELSE amount END"
            elif _meta_has("Purchase Order Item", "custom_total_amount"):
                gross_col = "CASE WHEN COALESCE(custom_total_amount, 0) > 0 THEN custom_total_amount ELSE amount END"

            sum_res = frappe.db.sql(f"""
                SELECT
                    COALESCE(SUM(amount), 0) AS net_total,
                    COALESCE(SUM({gross_col}), 0) AS grand_total
                FROM `tabPurchase Order Item`
                WHERE parent = %(po_name)s
            """, {"po_name": po_name}, as_dict=True)

            new_net_total = flt(sum_res[0].net_total, 2) if sum_res else 0.0
            new_grand_total = flt(sum_res[0].grand_total, 2) if sum_res else new_net_total

            frappe.db.set_value("Purchase Order", po_name, {
                "total": new_net_total,
                "net_total": new_net_total,
                "base_net_total": new_net_total,
                "grand_total": new_grand_total,
                "base_grand_total": new_grand_total,
                "rounded_total": round(new_grand_total),
                "base_rounded_total": round(new_grand_total),
            }, update_modified=True)

            po_doc = frappe.get_doc("Purchase Order", po_name)
            from ashan_cn_procurement.overrides.document_details import update_doc_details
            update_doc_details(po_doc)
            frappe.db.set_value("Purchase Order", po_name, "custom_doc_details", po_doc.custom_doc_details, update_modified=False)

            comment_text = (
                f"【{frappe.utils.escape_html(audit_title)}】<br>"
                f"经由 <b>{frappe.utils.escape_html(user_fullname)} ({frappe.utils.escape_html(operator)})</b> 在{source_label} <b>{frappe.utils.escape_html(source_doc.name)}</b> 中录入单价，系统已自动反向更新本采购订单单价：<br>"
                + "<br>".join(changed_lines_log) + "<br>"
                f"采购订单总额由 <b>¥{old_grand_total:,.2f}</b> 自动重算变更为 <b>¥{new_grand_total:,.2f}</b>。"
            )
            po_doc.add_comment("Comment", text=comment_text)
            updated_pos.append(po_name)
        except Exception as e:
            frappe.logger("po_backfill").warning(f"Failed backfilling PO {po_name} from {source_doc.name}: {e}")

    return updated_pos


def backfill_po_from_purchase_receipt(pr_doc, operator_user: str | None = None) -> list[str]:
    """Backfill zero-rate Purchase Order items when real unit prices are entered upon Purchase Receipt."""
    if not pr_doc or not getattr(pr_doc, "items", None):
        return []
    rows = [
        {
            "po_name": it.get("purchase_order"),
            "poi_name": it.get("purchase_order_item"),
            "item_code": it.item_code,
            "item_name": it.item_name,
            "rate": flt(it.rate, 9),
            "tax_rate": getattr(it, "custom_tax_rate", None),
            "is_free_item": cint(getattr(it, "is_free_item", 0)),
        }
        for it in pr_doc.items
    ]
    return _backfill_zero_rate_pos_from_rows(
        pr_doc,
        rows,
        source_label="采购入库单",
        action_rate_label="实际到货单价",
        audit_title="入库单反填金额审计记录",
        operator_user=operator_user,
    )


def backfill_po_from_purchase_invoice(pi_doc, operator_user: str | None = None) -> list[str]:
    """Backfill zero-rate Purchase Order items when PO-based Purchase Invoice is submitted before receipt."""
    if not pi_doc or not getattr(pi_doc, "items", None) or cint(getattr(pi_doc, "is_return", 0)):
        return []
    rows = [
        {
            "po_name": it.get("purchase_order"),
            "poi_name": it.get("po_detail"),
            "item_code": it.item_code,
            "item_name": it.item_name,
            "rate": flt(it.rate, 9),
            "tax_rate": getattr(it, "custom_tax_rate", None),
            "is_free_item": cint(getattr(it, "is_free_item", 0)),
        }
        for it in pi_doc.items
    ]
    return _backfill_zero_rate_pos_from_rows(
        pi_doc,
        rows,
        source_label="采购发票",
        action_rate_label="开票单价",
        audit_title="发票反填金额审计记录",
        operator_user=operator_user,
    )


@frappe.whitelist(methods=["POST"])
def make_purchase_receipts_from_po_items(
    company: str | None,
    selected_items: list[dict] | str,
    warehouse_override: str | None = None,
    posting_date: str | None = None,
    no_invoice_supplier: int | bool = 0,
) -> dict:
    """Generate Draft Purchase Receipt(s) grouped by Supplier from PO items or PO docs."""
    _assert_stage_access("po_to_pr", "create")
    mark_no_invoice = bool(cint(no_invoice_supplier))
    if mark_no_invoice:
        assert_standard_lifecycle_permissions("Purchase Invoice", create=True, submit=True)
    if isinstance(selected_items, str):
        selected_items = frappe.parse_json(selected_items) or []

    if not selected_items:
        frappe.throw(_("请至少选择一项订单明细或单据。"))

    expanded_items = []
    for it in selected_items:
        if it.get("poi_name"):
            expanded_items.append(it)
        elif it.get("po_name"):
            doc_items = frappe.db.sql("""
                SELECT poi.name AS poi_name, (poi.qty - COALESCE(poi.received_qty, 0)) AS this_qty, poi.warehouse, poi.parent AS po_name
                FROM `tabPurchase Order Item` poi
                WHERE poi.parent = %s AND (poi.qty - COALESCE(poi.received_qty, 0)) > 0.0001
            """, (it["po_name"],), as_dict=True)
            if not doc_items:
                frappe.throw(_("所选单据已无待处理明细，请刷新后重新选择。"))
            expanded_items.extend(doc_items)
        else:
            frappe.throw(_("请选择有效的来源单据或明细。"))

    if not expanded_items:
        frappe.throw(_("所选订单中没有待收货的明细行。"))

    poi_names = [it["poi_name"] for it in expanded_items if it.get("poi_name")]
    if not poi_names:
        frappe.throw(_("未提供有效的订单明细行。"))

    _lock_source_rows("Purchase Order Item", poi_names)
    db_items = frappe.db.sql(f"""
        SELECT
            poi.name,
            po.docstatus AS source_docstatus,
            po.status AS source_status,
            poi.parent AS po_name,
            poi.item_code,
            poi.item_name,
            poi.description,
            {_line_spec_sql('poi', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(poi.custom_line_remark, '') AS custom_line_remark,
            poi.item_group,
            poi.uom,
            poi.stock_uom,
            COALESCE(poi.conversion_factor, 1.0) AS conversion_factor,
            poi.qty,
            COALESCE(poi.received_qty, 0) AS received_qty,
            (poi.qty - COALESCE(poi.received_qty, 0)) AS pending_qty,
            COALESCE(poi.rate, 0) AS rate,
            COALESCE(poi.warehouse, '') AS warehouse,
            COALESCE(poi.is_free_item, 0) AS is_free_item,
            COALESCE(poi.material_request, '') AS material_request,
            COALESCE(poi.material_request_item, '') AS material_request_item,
            COALESCE(poi.material_request, '') AS material_request,
            COALESCE(poi.material_request_item, '') AS material_request_item,
            po.company,
            po.supplier
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabItem` item ON item.name = poi.item_code
        WHERE poi.name IN %s
    """, (poi_names,), as_dict=True)

    _validate_fulfilment_sources("Purchase Order", company, expanded_items, db_items)
    if mark_no_invoice:
        ensure_no_invoice_supplier()
    db_map = {r.name: r for r in db_items}

    # Group by (company, supplier)
    supplier_groups = defaultdict(list)
    for user_row in expanded_items:
        poi_name = user_row.get("poi_name")
        db_row = db_map.get(poi_name)
        if not db_row:
            continue

        row_company = db_row.company
        assert_company_access(row_company)

        this_qty = flt(user_row.get("this_qty") if user_row.get("this_qty") is not None else user_row.get("qty"))
        if this_qty <= 0:
            continue
        if this_qty > flt(db_row.pending_qty) + 0.0001:
            frappe.throw(_("物料 [{0}] 本次实收数量 ({1}) 超过了订单未收数量 ({2})！").format(
                db_row.item_code, this_qty, flt(db_row.pending_qty)
            ))

        is_free_item = cint(user_row.get("is_free_item") if user_row.get("is_free_item") is not None else getattr(db_row, "is_free_item", 0))
        user_rate = flt(user_row.get("rate"), 9) if user_row.get("rate") is not None else flt(db_row.rate, 9)
        if is_free_item:
            user_rate = 0.0
        else:
            if user_rate <= 0:
                frappe.throw(_("物料 [{0}] 在采购订单中单价为 0，入库时必须填写实际到货单价与金额！").format(
                    db_row.item_code
                ))

        target_wh = (warehouse_override or "").strip() or user_row.get("warehouse") or db_row.warehouse
        if target_wh and not frappe.db.exists("Warehouse", target_wh):
            matched_wh = frappe.db.get_value("Warehouse", {"company": row_company, "is_group": 0, "warehouse_name": ["like", f"%{target_wh}%"]}, "name")
            if not matched_wh:
                matched_wh = frappe.db.get_value("Warehouse", {"company": row_company, "is_group": 0, "name": ["like", f"%{target_wh}%"]}, "name")
            target_wh = matched_wh
        if not target_wh or not frappe.db.exists("Warehouse", target_wh):
            target_wh = _get_default_company_warehouse(row_company)

        supplier_groups[(row_company, db_row.supplier)].append({
            "db_row": db_row,
            "this_qty": this_qty,
            "rate": user_rate,
            "warehouse": target_wh,
            "is_free_item": is_free_item,
            "spec": (
                user_row.get("spec")
                or user_row.get("custom_spec_model")
                or getattr(db_row, "custom_spec_model", None)
                or getattr(db_row, "custom_guige_xinghao", None)
                or frappe.db.get_value("Item", db_row.item_code, "custom_guige_xinghao")
                or ""
            ).strip(),
        })

    created_receipts = []
    created_invoices = []
    for (comp, sup), items_to_receive in supplier_groups.items():
        pr = frappe.new_doc("Purchase Receipt")
        pr.company = comp
        pr.supplier = sup
        if posting_date:
            pr.set_posting_time = 1
        pr.posting_date = get_effective_work_date(posting_date)
        auto_no_invoice_po = (
            sup == NO_INVOICE_SUPPLIER
            and frappe.has_permission("Purchase Invoice", "create")
            and frappe.has_permission("Purchase Invoice", "submit")
        )
        effective_no_invoice = mark_no_invoice or auto_no_invoice_po
        if effective_no_invoice and _meta_has("Purchase Receipt", "custom_no_invoice_supplier"):
            pr.custom_no_invoice_supplier = 1

        for item_data in items_to_receive:
            db_row = item_data["db_row"]
            this_qty = item_data["this_qty"]
            rate = item_data.get("rate", db_row.rate)
            wh = item_data["warehouse"]
            is_free = item_data.get("is_free_item", 0)

            pr_item_dict = {
                "item_code": db_row.item_code,
                "item_name": db_row.item_name,
                "description": item_data.get("spec") or db_row.description or db_row.item_name,
                "item_group": db_row.item_group,
                "uom": db_row.uom or db_row.stock_uom,
                "stock_uom": db_row.stock_uom,
                "conversion_factor": db_row.conversion_factor or 1.0,
                "qty": this_qty,
                "rate": rate,
                "amount": flt(this_qty * rate, 2),
                "warehouse": wh,
                "purchase_order": db_row.po_name,
                "purchase_order_item": db_row.name,
                "material_request": db_row.material_request or None,
                "material_request_item": db_row.material_request_item or None,
                "is_free_item": is_free,
            }
            if is_free:
                pr_item_dict["price_list_rate"] = 0.0
                pr_item_dict["discount_percentage"] = 0.0
                pr_item_dict["discount_amount"] = 0.0
                pr_item_dict["rate"] = 0.0
                pr_item_dict["amount"] = 0.0
            else:
                pr_item_dict["price_list_rate"] = rate
            if _meta_has("Purchase Receipt Item", "custom_spec_model"):
                pr_item_dict["custom_spec_model"] = item_data.get("spec") or db_row.custom_spec_model
            if _meta_has("Purchase Receipt Item", "custom_line_remark"):
                pr_item_dict["custom_line_remark"] = db_row.custom_line_remark

            pr.append("items", pr_item_dict)

        pr.flags.ignore_permissions = False
        _apply_subcent_rate_precision(pr)
        pr.insert()
        pr.submit()

        # 反向回填 0元暂定价采购订单并记录审计日志
        backfill_po_from_purchase_receipt(pr)

        created_receipts.append({
            "name": pr.name,
            "company": pr.company,
            "supplier": pr.supplier,
            "total_qty": sum(item_data["this_qty"] for item_data in items_to_receive),
            "grand_total": flt(pr.grand_total or pr.total),
            "item_count": len(items_to_receive),
        })
        if mark_no_invoice or (sup == NO_INVOICE_SUPPLIER and _meta_has("Purchase Receipt", "custom_no_invoice_supplier") and cint(pr.get("custom_no_invoice_supplier"))):
            pi_names = frappe.db.sql_list(
                """
                SELECT DISTINCT pii.parent
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_receipt = %s AND pi.docstatus = 1
                ORDER BY pi.name DESC
                """,
                (pr.name,),
            )
            created_invoices.extend(pi_names)

    return {
        "success": True,
        "created_count": len(created_receipts),
        "receipts": created_receipts,
        "generated_invoices": created_invoices,
        "message": _("成功生成并正式提交 {0} 张采购入库单{1}。").format(
            len(created_receipts),
            _("，并自动生成 {0} 张无票采购发票").format(len(created_invoices)) if created_invoices else "",
        ),
    }


# =========================================================================
# Step 4: Purchase Receipt / Unreceived Purchase Order -> Purchase Invoice (采购开票)
# =========================================================================

def _should_include_unreceived_po_billing(
    source_type: str,
    match_status: str,
    has_pr_names: bool,
    has_po_names: bool,
) -> bool:
    """Include unreceived PO billing candidates only when the caller may read Purchase Orders."""
    can_read_po = bool(frappe.has_permission("Purchase Order", "read"))
    if source_type == "po" and not can_read_po:
        assert_doctype_permission("Purchase Order", "read")
    return bool(
        can_read_po
        and match_status == "pending"
        and (has_po_names or not has_pr_names)
        and source_type in ("all", "po")
    )


@frappe.whitelist()
def get_pending_purchase_receipt_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query unbilled PR Items and unreceived/unbilled PO Items for Step 4 Detail View."""
    _assert_stage_access("pr_to_pi", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_invoice_items(company, filters)

    source_type = (filters.get("source_type") or "all").strip().lower()
    has_pr_names = bool(filters.get("pr_names"))
    has_po_names = bool(filters.get("po_names"))
    include_pr = (has_pr_names or not has_po_names) and source_type in ("all", "pr")
    include_po = _should_include_unreceived_po_billing(
        source_type, match_status, has_pr_names, has_po_names
    )

    po_rows = _query_unreceived_po_billing_items(companies, filters) if include_po else []
    if not include_pr:
        return {
            "companies": companies,
            "count": len(po_rows),
            "rows": po_rows,
        }

    conditions = [
        "pr.docstatus = 1",
        "pr.company IN %(companies)s",
        "pr.status NOT IN ('Closed', 'Cancelled', 'Return Issued')",
    ]
    if not monthly_purchase_access()["can_invoice"]:
        conditions.append("COALESCE(pr.custom_biz_mode, '') != '月结补录'")
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("(pri.amount - COALESCE(pri.billed_amt, 0)) > 0.01")
    elif match_status == "linked":
        conditions.append("COALESCE(pri.billed_amt, 0) > 0.01")

    if filters.get("supplier"):
        conditions.append("pr.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("pr_name"):
        conditions.append("(pr.name LIKE %(pr_name)s OR EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_po WHERE pri_po.parent = pr.name AND pri_po.purchase_order LIKE %(pr_name)s))")
        params["pr_name"] = f"%{filters['pr_name']}%"

    if filters.get("pr_names"):
        pr_names = filters["pr_names"]
        if isinstance(pr_names, str):
            pr_names = [x.strip() for x in pr_names.split(",") if x.strip()]
        if pr_names:
            conditions.append("pr.name IN %(pr_names)s")
            params["pr_names"] = tuple(pr_names)

    if filters.get("item_code"):
        conditions.append("(pri.item_code LIKE %(item_code)s OR pri.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` pii_flt WHERE pii_flt.pr_detail = pri.name AND pii_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            pri.name AS pri_name,
            pr.name AS pr_name,
            pr.company,
            pr.supplier,
            pr.posting_date AS pr_date,
            pr.owner,
            pri.item_code,
            pri.item_name,
            pri.description,
            {_line_spec_sql('pri', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(pri.custom_line_remark, '') AS custom_line_remark,
            pri.item_group,
            COALESCE(pri.uom, pri.stock_uom, '') AS uom,
            pri.stock_uom,
            COALESCE(pri.qty, 0) AS qty,
            COALESCE(pri.amount, 0) AS amount,
            COALESCE(pri.billed_amt, 0) AS billed_amt,
            GREATEST(COALESCE(pri.amount, 0) - COALESCE(pri.billed_amt, 0), 0) AS pending_amount,
            COALESCE(pri.rate, 0) AS rate,
            COALESCE(pri.warehouse, '') AS warehouse,
            COALESCE(pri.purchase_order, '') AS purchase_order,
            COALESCE(pri.purchase_order_item, '') AS purchase_order_item,
            COALESCE(pri.material_request, '') AS material_request,
            COALESCE(pri.material_request_item, '') AS material_request_item,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi_inner ON pi_inner.name = pii.parent
                WHERE pii.pr_detail = pri.name AND pi_inner.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Receipt Item` pri
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        LEFT JOIN `tabItem` item ON item.name = pri.item_code
        WHERE {where_clause}
        ORDER BY pr.posting_date DESC, pr.name DESC, pri.idx ASC
        LIMIT 1000
    """

    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Purchase Receipt", "pr_name")

    rows = []
    for r in raw_items:
        unit_rate = flt(r.rate) or 1.0
        pending_qty = flt(r.pending_amount) / unit_rate if unit_rate else flt(r.qty)
        billed_qty = max(0.0, flt(r.qty) - pending_qty)
        spec, remarks = extract_spec_and_remarks(r)

        rows.append({
            "source_doctype": "Purchase Receipt",
            "pri_name": r.pri_name,
            "pr_name": r.pr_name,
            "poi_name": "",
            "po_name": "",
            "company": r.company,
            "supplier": r.supplier,
            "pr_date": str(r.pr_date or ""),
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "spec": spec,
            "custom_spec_model": spec,
            "custom_guige_xinghao": spec,
            "remarks": remarks,
            "description": remarks,
            "item_group": r.item_group or "",
            "uom": r.uom or "",
            "qty": flt(r.qty, 2),
            "billed_qty": flt(billed_qty, 2),
            "pending_qty": flt(pending_qty, 2),
            "this_qty": flt(pending_qty, 2),
            "rate": flt(r.rate, 9),
            "pending_amount": flt(r.pending_amount, 2),
            "purchase_order": r.purchase_order or "",
            "material_request": r.get("material_request") or "",
            "material_request_item": r.get("material_request_item") or "",
            "linked_pi_names": r.linked_pi_names or "",
            "owner": r.owner or "",
        })

    if po_rows:
        rows.extend(po_rows)
        rows.sort(
            key=lambda row: (row.get("pr_date") or "", row.get("pr_name") or row.get("po_name") or ""),
            reverse=True,
        )
        rows = rows[:1000]

    return {
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


@frappe.whitelist()
def get_pending_purchase_receipt_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query unbilled PR docs and unreceived/unbilled PO docs for Step 4 Doc View."""
    _assert_stage_access("pr_to_pi", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_purchase_invoice_docs(company, filters)

    source_type = (filters.get("source_type") or "all").strip().lower()
    has_pr_names = bool(filters.get("pr_names"))
    has_po_names = bool(filters.get("po_names"))
    include_pr = (has_pr_names or not has_po_names) and source_type in ("all", "pr")
    include_po = _should_include_unreceived_po_billing(
        source_type, match_status, has_pr_names, has_po_names
    )

    po_docs = _query_unreceived_po_billing_docs(companies, filters) if include_po else []
    if not include_pr:
        return {
            "companies": companies,
            "count": len(po_docs),
            "rows": po_docs,
        }

    has_custom_doc_details = _meta_has("Purchase Receipt", "custom_doc_details")
    doc_details_col = "COALESCE(pr.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_no_inv_flag = _meta_has("Purchase Receipt", "custom_no_invoice_supplier")
    no_inv_col = "COALESCE(pr.custom_no_invoice_supplier, 0)" if has_no_inv_flag else "0"

    conditions = [
        "pr.docstatus = 1",
        "pr.company IN %(companies)s",
        "pr.status NOT IN ('Closed', 'Cancelled', 'Return Issued')",
    ]
    if not monthly_purchase_access()["can_invoice"]:
        conditions.append("COALESCE(pr.custom_biz_mode, '') != '月结补录'")
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_chk WHERE pri_chk.parent = pr.name AND (pri_chk.amount - COALESCE(pri_chk.billed_amt, 0)) > 0.01)")
    elif match_status == "linked":
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` pii_chk INNER JOIN `tabPurchase Invoice` pi_chk ON pi_chk.name = pii_chk.parent WHERE pii_chk.purchase_receipt = pr.name AND pi_chk.docstatus < 2)")

    if filters.get("supplier"):
        conditions.append("pr.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("pr_name"):
        conditions.append("pr.name LIKE %(pr_name)s")
        params["pr_name"] = f"%{filters['pr_name']}%"

    if filters.get("pr_names"):
        pr_names = filters["pr_names"]
        if isinstance(pr_names, str):
            pr_names = [x.strip() for x in pr_names.split(",") if x.strip()]
        if pr_names:
            conditions.append("pr.name IN %(pr_names)s")
            params["pr_names"] = tuple(pr_names)

    if filters.get("item_code"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri_ic WHERE pri_ic.parent = pr.name AND (pri_ic.item_code LIKE %(item_code)s OR pri_ic.item_name LIKE %(item_code)s))")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` pii_flt WHERE pii_flt.purchase_receipt = pr.name AND pii_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            pr.name AS pr_name,
            pr.company,
            pr.supplier,
            pr.posting_date AS pr_date,
            pr.owner,
            {doc_details_col} AS custom_doc_details,
            {no_inv_col} AS custom_no_invoice_supplier,
            pr.status,
            pr.currency,
            pr.grand_total,
            COUNT(DISTINCT pri.name) AS unbilled_item_count,
            COALESCE(SUM(pri.qty * (1.0 - COALESCE(pri.billed_amt, 0) / NULLIF(pri.amount, 0))), 0) AS pending_qty,
            COALESCE(SUM(GREATEST(pri.amount - COALESCE(pri.billed_amt, 0), 0)), 0) AS pending_amount,
            GROUP_CONCAT(DISTINCT COALESCE(pri.purchase_order, '') SEPARATOR '、') AS purchase_orders,
            GROUP_CONCAT(DISTINCT CONCAT(pri.item_name, ' (', ROUND(pri.qty, 2), ' ', COALESCE(pri.uom, pri.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi_inner ON pi_inner.name = pii.parent
                WHERE pii.purchase_receipt = pr.name AND pi_inner.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Receipt` pr
        INNER JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
        WHERE {where_clause}
        GROUP BY pr.name
        ORDER BY pr.posting_date DESC, pr.name DESC
        LIMIT 500
    """

    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Receipt", "pr_name")
    for d in docs:
        if not d.get("custom_doc_details"):
            d["custom_doc_details"] = d.get("synthesized_details") or ""
        d["source_doctype"] = "Purchase Receipt"
        d["po_name"] = ""
        d["pr_date"] = str(d.get("pr_date") or "")
        d["pending_qty"] = flt(d.get("pending_qty"), 2)
        d["pending_amount"] = flt(d.get("pending_amount"), 2)
        d["grand_total"] = flt(d.get("grand_total"), 2)
        d["purchase_order"] = (d.get("purchase_orders") or "").strip("、")
        d["linked_pi_names"] = d.get("linked_pi_names") or ""
        d["owner"] = d.get("owner") or ""

    attach_full_doc_details(docs, "pr_name", "Purchase Receipt Item")

    if po_docs:
        docs.extend(po_docs)
        docs.sort(
            key=lambda row: (row.get("pr_date") or "", row.get("pr_name") or row.get("po_name") or ""),
            reverse=True,
        )
        docs = docs[:500]

    return {
        "companies": companies,
        "count": len(docs),
        "rows": docs,
    }



_PO_BILLED_QTY_SQL = """
COALESCE((
    SELECT SUM(pii_b.qty * COALESCE(pii_b.conversion_factor, 1.0))
           / NULLIF(COALESCE(poi.conversion_factor, 1.0), 0)
    FROM `tabPurchase Invoice Item` pii_b
    INNER JOIN `tabPurchase Invoice` pi_b ON pi_b.name = pii_b.parent
    WHERE pii_b.po_detail = poi.name
      AND pi_b.docstatus = 1
      AND (pi_b.is_return = 0 OR pi_b.update_billed_amount_in_purchase_order = 1)
), 0)
""".strip()


def _unreceived_po_available_qty_expr() -> str:
    return f"GREATEST(COALESCE(poi.qty, 0) - GREATEST(COALESCE(poi.received_qty, 0), {_PO_BILLED_QTY_SQL}), 0)"


def _build_unreceived_po_billing_where(companies: list[str], filters: dict[str, Any]) -> tuple[str, dict[str, Any]]:
    avail_expr = _unreceived_po_available_qty_expr()
    conditions = [
        "po.docstatus = 1",
        "po.company IN %(companies)s",
        "po.status NOT IN ('Closed', 'Cancelled', 'Delivered', 'Completed')",
        "po.supplier != %(no_invoice_supplier)s",
        "COALESCE(poi.is_free_item, 0) = 0",
        f"{avail_expr} > 0.0001",
    ]
    if not monthly_purchase_access()["can_invoice"]:
        conditions.append("COALESCE(po.custom_biz_mode, '') != '月结补录'")
    params: dict[str, Any] = {
        "companies": companies,
        "no_invoice_supplier": NO_INVOICE_SUPPLIER,
    }

    if filters.get("supplier"):
        conditions.append("po.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    po_name_filter = filters.get("po_name") or filters.get("pr_name")
    if po_name_filter:
        conditions.append("po.name LIKE %(po_name_flt)s")
        params["po_name_flt"] = f"%{po_name_filter}%"

    if filters.get("po_names"):
        po_names = filters["po_names"]
        if isinstance(po_names, str):
            po_names = [x.strip() for x in po_names.split(",") if x.strip()]
        if po_names:
            conditions.append("po.name IN %(po_names)s")
            params["po_names"] = tuple(po_names)

    if filters.get("item_code"):
        conditions.append("(poi.item_code LIKE %(item_code)s OR poi.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("linked_doc"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabPurchase Invoice Item` pii_flt "
            "INNER JOIN `tabPurchase Invoice` pi_flt ON pi_flt.name = pii_flt.parent "
            "WHERE pii_flt.po_detail = poi.name AND pii_flt.parent LIKE %(linked_doc)s AND pi_flt.docstatus < 2)"
        )
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    return " AND ".join(conditions), params


def _query_unreceived_po_billing_items(companies: list[str], filters: dict[str, Any]) -> list[dict[str, Any]]:
    where_clause, params = _build_unreceived_po_billing_where(companies, filters)
    avail_expr = _unreceived_po_available_qty_expr()
    sql = f"""
        SELECT
            poi.name AS poi_name,
            po.name AS po_name,
            po.company,
            po.supplier,
            po.transaction_date AS po_date,
            po.owner,
            poi.item_code,
            poi.item_name,
            poi.description,
            {_line_spec_sql('poi', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(poi.custom_line_remark, '') AS custom_line_remark,
            poi.item_group,
            COALESCE(poi.uom, poi.stock_uom, '') AS uom,
            poi.stock_uom,
            COALESCE(poi.qty, 0) AS qty,
            COALESCE(poi.received_qty, 0) AS received_qty,
            {_PO_BILLED_QTY_SQL} AS billed_qty,
            {avail_expr} AS pending_qty,
            COALESCE(poi.amount, 0) AS amount,
            COALESCE(poi.billed_amt, 0) AS billed_amt,
            COALESCE(poi.rate, 0) AS rate,
            poi.custom_tax_rate,
            COALESCE(poi.warehouse, '') AS warehouse,
            COALESCE(poi.material_request, '') AS material_request,
            COALESCE(poi.material_request_item, '') AS material_request_item,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr_inner ON pr_inner.name = pri.parent
                WHERE pri.purchase_order_item = poi.name AND pr_inner.docstatus < 2
            ) AS linked_pr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi_inner ON pi_inner.name = pii.parent
                WHERE pii.po_detail = poi.name AND pi_inner.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabItem` item ON item.name = poi.item_code
        WHERE {where_clause}
        ORDER BY po.transaction_date DESC, po.name DESC, poi.idx ASC
        LIMIT 1000
    """
    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Purchase Order", "po_name")

    rows = []
    for r in raw_items:
        pending_qty = flt(r.pending_qty, 4)
        billed_qty = flt(r.billed_qty, 4)
        rate = flt(r.rate, 9)
        pending_amount = flt(pending_qty * rate, 2) if rate > 0 else 0.0
        if rate > 0 and flt(r.received_qty) <= 0.0001 and flt(r.amount) > 0:
            rem_po_amt = max(0.0, flt(r.amount) - flt(r.billed_amt))
            if flt(r.billed_amt) > 0 and rem_po_amt < pending_amount:
                pending_amount = flt(rem_po_amt, 2)
        tax_rate = flt(r.custom_tax_rate, 2) if r.custom_tax_rate is not None else 13.0
        spec, remarks = extract_spec_and_remarks(r)
        date_str = str(r.po_date or "")

        rows.append({
            "source_doctype": "Purchase Order",
            "poi_name": r.poi_name,
            "po_name": r.po_name,
            "pri_name": "",
            "pr_name": "",
            "company": r.company,
            "supplier": r.supplier,
            "pr_date": date_str,
            "po_date": date_str,
            "item_code": r.item_code,
            "item_name": r.item_name or r.item_code,
            "spec": spec,
            "custom_spec_model": spec,
            "custom_guige_xinghao": spec,
            "remarks": remarks,
            "description": remarks,
            "item_group": r.item_group or "",
            "uom": r.uom or "",
            "qty": flt(r.qty, 2),
            "billed_qty": flt(billed_qty, 2),
            "received_qty": flt(r.received_qty, 2),
            "pending_qty": pending_qty,
            "this_qty": pending_qty,
            "rate": rate,
            "tax_rate": tax_rate,
            "pending_amount": pending_amount,
            "is_free_item": 0,
            "purchase_order": r.po_name,
            "po_detail": r.poi_name,
            "material_request": r.get("material_request") or "",
            "material_request_item": r.get("material_request_item") or "",
            "linked_pr_names": r.linked_pr_names or "",
            "linked_pi_names": r.linked_pi_names or "",
            "owner": r.owner or "",
        })
    return rows


def _query_unreceived_po_billing_docs(companies: list[str], filters: dict[str, Any]) -> list[dict[str, Any]]:
    where_clause, params = _build_unreceived_po_billing_where(companies, filters)
    avail_expr = _unreceived_po_available_qty_expr()
    has_custom_doc_details = _meta_has("Purchase Order", "custom_doc_details")
    doc_details_col = "COALESCE(po.custom_doc_details, '')" if has_custom_doc_details else "''"

    sql = f"""
        SELECT
            po.name AS po_name,
            po.company,
            po.supplier,
            po.transaction_date AS po_date,
            po.owner,
            {doc_details_col} AS custom_doc_details,
            po.status,
            po.currency,
            po.grand_total,
            COUNT(DISTINCT poi.name) AS unbilled_item_count,
            COALESCE(SUM({avail_expr}), 0) AS pending_qty,
            COALESCE(SUM(CASE WHEN COALESCE(poi.rate, 0) > 0 THEN {avail_expr} * poi.rate ELSE 0 END), 0) AS pending_amount,
            GROUP_CONCAT(DISTINCT CONCAT(poi.item_name, ' (', ROUND({avail_expr}, 2), ' ', COALESCE(poi.uom, poi.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr_inner ON pr_inner.name = pri.parent
                WHERE pri.purchase_order = po.name AND pr_inner.docstatus < 2
            ) AS linked_pr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi_inner ON pi_inner.name = pii.parent
                WHERE pii.purchase_order = po.name AND pi_inner.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Order` po
        INNER JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
        WHERE {where_clause}
        GROUP BY po.name
        ORDER BY po.transaction_date DESC, po.name DESC
        LIMIT 500
    """
    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Order", "po_name")
    for d in docs:
        if not d.get("custom_doc_details"):
            d["custom_doc_details"] = d.get("synthesized_details") or ""
        date_str = str(d.get("po_date") or "")
        d["source_doctype"] = "Purchase Order"
        d["pr_name"] = ""
        d["pr_date"] = date_str
        d["po_date"] = date_str
        d["custom_no_invoice_supplier"] = 0
        d["pending_qty"] = flt(d.get("pending_qty"), 2)
        d["pending_amount"] = flt(d.get("pending_amount"), 2)
        d["grand_total"] = flt(d.get("grand_total"), 2)
        d["purchase_order"] = d.get("po_name") or ""
        d["linked_pr_names"] = d.get("linked_pr_names") or ""
        d["linked_pi_names"] = d.get("linked_pi_names") or ""
        d["owner"] = d.get("owner") or ""

    attach_full_doc_details(docs, "po_name", "Purchase Order Item")
    return docs

def on_purchase_receipt_no_invoice_trigger(doc, method=None):
    """Sync PO-billed amounts on submitted PRs and auto-generate 1:1 no-invoice PI when flagged."""
    if cint(doc.docstatus) == 1 and not cint(doc.get("is_return")):
        po_details = sorted({
            d.get("purchase_order_item")
            for d in (doc.get("items") or [])
            if d.get("purchase_order_item") and not d.get("purchase_invoice_item")
        })
        if po_details:
            reconcile_po_billed_amt_on_prs(po_details, pr_doc=doc, update_modified=True)

    if getattr(frappe.flags, "_in_no_invoice_pr_auto_pi", False):
        return
    if cint(doc.docstatus) != 1 or cint(doc.get("custom_no_invoice_supplier")) != 1:
        return
    # v15 同步过来的入库单，v15 侧本来就有自己的发票与报销链，
    # 这里再自动开票只会造出重复票（真实事故：RK-00021 → FP-00121）。
    if (doc.get("custom_v15_voucher_no") or "").strip():
        return
    if not doc.company:
        return
    if doc.get("custom_biz_mode") == "月结补录" and not monthly_purchase_access()["can_invoice"]:
        frappe.throw(_("月结采购发票由财务人员处理。"), frappe.PermissionError)

    draft_pi = frappe.db.sql(
        """
        SELECT DISTINCT pii.parent
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        WHERE pii.purchase_receipt = %s AND pi.docstatus = 0
        LIMIT 1
        """,
        (doc.name,),
    )
    if draft_pi:
        frappe.throw(
            _("采购入库单 {0} 已存在草稿采购发票 {1}，请先处理或删除草稿发票后再勾选无票供应商。").format(
                doc.name, draft_pi[0][0]
            )
        )

    unbilled_rows = frappe.db.sql(
        """
        SELECT pri.name
        FROM `tabPurchase Receipt Item` pri
        WHERE pri.parent = %s
          AND (COALESCE(pri.amount, 0) - COALESCE(pri.billed_amt, 0)) > 0.01
        LIMIT 1
        """,
        (doc.name,),
    )
    if not unbilled_rows:
        return

    # 防重复开票：v15 同步过来的无票发票不挂 purchase_receipt，billed_amt 永远是 0，
    # 光看「未开票金额」会发现不了已经存在的同业务发票，于是重复开第二张。
    # 这里再按「同公司 + 同记账日期 + 同金额 + 同供应商（原供应商或无票供应商）」兜一层。
    twin_pi = frappe.db.sql(
        """
        SELECT name FROM `tabPurchase Invoice`
        WHERE company = %s AND docstatus = 1
          AND posting_date = %s
          AND ROUND(COALESCE(grand_total, 0), 2) = ROUND(%s, 2)
          AND supplier IN (%s, %s)
        LIMIT 1
        """,
        (doc.company, doc.posting_date, flt(doc.grand_total), doc.supplier or "", NO_INVOICE_SUPPLIER),
        pluck=True,
    )
    if twin_pi:
        frappe.msgprint(
            _("入库单 {0} 已存在同日期同金额的有效采购发票 {1}，本次不再自动开票。").format(doc.name, twin_pi[0]),
            indicator="orange",
            alert=True,
        )
        return

    assert_company_access(doc.company)
    assert_standard_lifecycle_permissions("Purchase Invoice", create=True, submit=True)

    frappe.flags._in_no_invoice_pr_auto_pi = True
    try:
        make_purchase_invoices_from_pr_items(
            company=doc.company,
            selected_items=[{"pr_name": doc.name}],
            bill_no="",
            bill_date=str(doc.posting_date),
            invoice_type="无发票",
            no_invoice_supplier=1,
        )
    finally:
        frappe.flags._in_no_invoice_pr_auto_pi = False


@frappe.whitelist(methods=["POST"])
def make_purchase_invoices_from_pr_items(
    company: str | None,
    selected_items: list[dict] | str,
    bill_no: str | None = None,
    bill_date: str | None = None,
    invoice_type: str | None = "专用发票",
    no_invoice_supplier: int | bool = 0,
) -> dict:
    """Generate Purchase Invoice(s) from PR items/docs, unreceived PO items/docs, or a mix of both."""
    _assert_stage_access("pr_to_pi", "create")
    if isinstance(selected_items, str):
        selected_items = frappe.parse_json(selected_items) or []

    if not selected_items:
        frappe.throw(_("请至少选择一项入库或采购订单明细。"))

    is_no_invoice = (str(invoice_type or "").strip() == "无发票") or bool(cint(no_invoice_supplier))
    if is_no_invoice:
        invoice_type = "无发票"
        bill_no = ""

    avail_po_expr = _unreceived_po_available_qty_expr()
    expanded_items = []
    for it in selected_items:
        if it.get("pri_name"):
            expanded_items.append({"src_kind": "pr", **it})
        elif it.get("pr_name"):
            doc_items = frappe.db.sql("""
                SELECT
                    pri.name AS pri_name,
                    CASE
                        WHEN COALESCE(pri.rate, 0) > 0
                        THEN GREATEST(pri.qty - COALESCE(pri.billed_amt, 0) / pri.rate, 0)
                        ELSE pri.qty
                    END AS this_qty,
                    pri.parent AS pr_name
                FROM `tabPurchase Receipt Item` pri
                WHERE pri.parent = %s AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0.01
            """, (it["pr_name"],), as_dict=True)
            for row in doc_items:
                expanded_items.append({"src_kind": "pr", **row})
        elif it.get("poi_name"):
            expanded_items.append({"src_kind": "po", **it})
        elif it.get("po_name"):
            sql_po = f"""
                SELECT
                    poi.name AS poi_name,
                    {avail_po_expr} AS this_qty,
                    poi.parent AS po_name
                FROM `tabPurchase Order Item` poi
                WHERE poi.parent = %s
                  AND COALESCE(poi.is_free_item, 0) = 0
                  AND {avail_po_expr} > 0.0001
            """
            doc_items = frappe.db.sql(sql_po, (it["po_name"],), as_dict=True)
            for row in doc_items:
                expanded_items.append({"src_kind": "po", **row})

    if not expanded_items:
        frappe.throw(_("所选单据中没有待开票的明细行。"))

    pri_names = [it["pri_name"] for it in expanded_items if it.get("src_kind") == "pr" and it.get("pri_name")]
    poi_names = [it["poi_name"] for it in expanded_items if it.get("src_kind") == "po" and it.get("poi_name")]
    if not pri_names and not poi_names:
        frappe.throw(_("未提供有效的入库或采购订单明细行。"))

    pr_db_map: dict[str, Any] = {}
    if pri_names:
        _lock_source_rows("Purchase Receipt Item", pri_names)
        pr_db_items = frappe.db.sql(f"""
            SELECT
                pri.name,
                pri.parent AS pr_name,
                pri.item_code,
                pri.item_name,
                pri.description,
                {_line_spec_sql('pri', 'item')} AS custom_spec_model,
                COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
                COALESCE(pri.custom_line_remark, '') AS custom_line_remark,
                pri.item_group,
                pri.uom,
                pri.stock_uom,
                COALESCE(pri.conversion_factor, 1.0) AS conversion_factor,
                pri.qty,
                pri.amount,
                COALESCE(pri.billed_amt, 0) AS billed_amt,
                (pri.amount - COALESCE(pri.billed_amt, 0)) AS pending_amount,
                COALESCE(pri.rate, 0) AS rate,
                COALESCE(pri.warehouse, '') AS warehouse,
                COALESCE(pri.purchase_order, '') AS purchase_order,
                COALESCE(pri.purchase_order_item, '') AS purchase_order_item,
                COALESCE(NULLIF(pri.material_request, ''), NULLIF(poi.material_request, ''), '') AS material_request,
                COALESCE(NULLIF(pri.material_request_item, ''), NULLIF(poi.material_request_item, ''), '') AS material_request_item,
                pr.company,
                pr.supplier,
                pr.custom_biz_mode AS source_biz_mode,
                pr.posting_date AS pr_posting_date
            FROM `tabPurchase Receipt Item` pri
            INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
            LEFT JOIN `tabPurchase Order Item` poi ON poi.name = pri.purchase_order_item
            LEFT JOIN `tabItem` item ON item.name = pri.item_code
            WHERE pri.name IN %s
        """, (pri_names,), as_dict=True)
        pr_db_map = {r.name: r for r in pr_db_items}

    po_db_map: dict[str, Any] = {}
    if poi_names:
        _lock_source_rows("Purchase Order Item", poi_names)
        sql_po_rows = f"""
            SELECT
                poi.name,
                poi.parent AS po_name,
                poi.item_code,
                poi.item_name,
                poi.description,
                {_line_spec_sql('poi', 'item')} AS custom_spec_model,
                COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
                COALESCE(poi.custom_line_remark, '') AS custom_line_remark,
                poi.item_group,
                poi.uom,
                poi.stock_uom,
                COALESCE(poi.conversion_factor, 1.0) AS conversion_factor,
                poi.qty,
                COALESCE(poi.received_qty, 0) AS received_qty,
                {_PO_BILLED_QTY_SQL} AS billed_qty,
                {avail_po_expr} AS available_qty,
                COALESCE(poi.amount, 0) AS amount,
                COALESCE(poi.billed_amt, 0) AS billed_amt,
                COALESCE(poi.rate, 0) AS rate,
                COALESCE(poi.is_free_item, 0) AS is_free_item,
                poi.custom_tax_rate,
                COALESCE(poi.warehouse, '') AS warehouse,
                COALESCE(poi.material_request, '') AS material_request,
                COALESCE(poi.material_request_item, '') AS material_request_item,
                po.company,
                po.supplier,
                po.docstatus AS po_docstatus,
                po.status AS po_status,
                po.custom_biz_mode AS source_biz_mode,
                po.transaction_date AS po_date
            FROM `tabPurchase Order Item` poi
            INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
            LEFT JOIN `tabItem` item ON item.name = poi.item_code
            WHERE poi.name IN %s
        """
        po_db_items = frappe.db.sql(sql_po_rows, (poi_names,), as_dict=True)
        po_db_map = {r.name: r for r in po_db_items}

    monthly_sources = [row for source in (pr_db_map, po_db_map) for row in source.values()
                       if row.get("source_biz_mode") == "月结补录"]
    if monthly_sources:
        if not monthly_purchase_access()["can_invoice"]:
            frappe.throw(_("月结采购发票由财务人员处理。"), frappe.PermissionError)
        for row in monthly_sources:
            assert_company_access(row.company)
            source_type, source_name = ("Purchase Receipt", row.pr_name) if row.get("pr_name") else ("Purchase Order", row.po_name)
            assert_doctype_permission(source_type, "read", source_name)
    forced_supplier = ensure_no_invoice_supplier() if is_no_invoice else None

    def _build_validated_item_entry(src_kind: str, db_row, user_row: dict) -> tuple[tuple, dict] | None:
        row_company = db_row.company
        assert_company_access(row_company)

        this_qty = flt(user_row.get("this_qty") or user_row.get("qty"))
        if this_qty <= 0:
            return None

        user_rate = flt(user_row.get("rate"), 9) if user_row.get("rate") is not None else flt(db_row.rate, 9)
        if user_rate <= 0:
            frappe.throw(_("物料 [{0}] 的单价为 0，金额不能为 0！请输入有效单价。").format(db_row.item_code))

        amount = flt(user_row.get("amount")) or flt(this_qty * user_rate, 2)
        if amount <= 0:
            frappe.throw(_("物料 [{0}] 的开票金额不能为 0！").format(db_row.item_code))

        if src_kind == "pr":
            unit_rate = flt(db_row.rate) or 1.0
            pending_qty = flt(db_row.pending_amount) / unit_rate if unit_rate else flt(db_row.qty)
            if this_qty > flt(pending_qty) + 0.0001:
                frappe.throw(_("物料 [{0}] 本次开票数量 ({1}) 超过了入库待开票数量 ({2})！").format(
                    db_row.item_code, this_qty, flt(pending_qty, 2)
                ))
            if amount > flt(db_row.pending_amount) + 0.01:
                frappe.throw(_("物料 [{0}] 本次开票金额 (¥ {1}) 超过了入库待开票金额上限 (¥ {2})！").format(
                    db_row.item_code, amount, flt(db_row.pending_amount, 2)
                ))
            if this_qty < flt(pending_qty) - 0.0001:
                max_allowed_amt = flt(user_rate * this_qty * 1.0005 + 0.05, 2)
                if amount > max_allowed_amt:
                    frappe.throw(_("物料 [{0}] 在开票数量 ({1}) 尚未全部开完剩余数量 ({2}) 的情况下，不允许提前透支全部待开金额！本次最大允许开票金额为 ¥ {3}").format(
                        db_row.item_code, this_qty, flt(pending_qty, 2), max_allowed_amt
                    ))
            remark_ctx = {
                "material_request": db_row.material_request,
                "material_request_item": db_row.material_request_item,
                "purchase_order_item": db_row.purchase_order_item,
                "pr_detail": db_row.name,
            }
            group_doc = db_row.pr_name
        else:
            if cint(db_row.po_docstatus) != 1 or db_row.po_status in ("Closed", "Cancelled", "Delivered", "Completed"):
                frappe.throw(_("采购订单 {0} 当前状态（{1}）不允许开具发票。").format(db_row.po_name, db_row.po_status))
            if cint(db_row.is_free_item):
                frappe.throw(_("物料 [{0}] 在采购订单 {1} 中已标记为赠品，无需开具采购发票！").format(
                    db_row.item_code, db_row.po_name
                ))
            pending_qty = flt(db_row.available_qty, 4)
            if this_qty > pending_qty + 0.0001:
                frappe.throw(_("物料 [{0}] 本次开票数量 ({1}) 超过了采购订单未收未开数量 ({2})！").format(
                    db_row.item_code, this_qty, flt(pending_qty, 2)
                ))
            if flt(db_row.rate) > 0:
                max_po_amt = flt(pending_qty * flt(db_row.rate), 2)
                if flt(db_row.received_qty) <= 0.0001 and flt(db_row.amount) > 0:
                    max_po_amt = min(max_po_amt, max(0.0, flt(db_row.amount) - flt(db_row.billed_amt)))
                if amount > max_po_amt + 0.05:
                    frappe.throw(_("物料 [{0}] 本次开票金额 (¥ {1}) 超过了订单未开票金额上限 (¥ {2})！").format(
                        db_row.item_code, amount, flt(max_po_amt, 2)
                    ))
                if this_qty < pending_qty - 0.0001:
                    max_allowed_amt = flt(user_rate * this_qty * 1.0005 + 0.05, 2)
                    if amount > max_allowed_amt:
                        frappe.throw(_("物料 [{0}] 在开票数量 ({1}) 尚未全部开完剩余数量 ({2}) 的情况下，不允许提前透支全部待开金额！本次最大允许开票金额为 ¥ {3}").format(
                            db_row.item_code, this_qty, flt(pending_qty, 2), max_allowed_amt
                        ))
            remark_ctx = {
                "material_request": db_row.material_request,
                "material_request_item": db_row.material_request_item,
                "purchase_order_item": db_row.name,
                "pr_detail": None,
            }
            group_doc = db_row.po_name

        fallback_tax = getattr(db_row, "custom_tax_rate", None)
        tax_rate, tax_amount, total_amount, gross_rate = _resolve_tax_fields(
            user_row, this_qty, user_rate, amount, is_no_invoice=is_no_invoice, fallback_tax_rate=fallback_tax
        )
        group_key = (
            (row_company, forced_supplier, src_kind, group_doc)
            if is_no_invoice
            else (row_company, db_row.supplier, None, None)
        )

        _resolved_mr, resolved_mri, expected_mr_remark = resolve_mr_origin_remark(remark_ctx)
        explicit_user_remark = (
            user_row.get("remarks")
            if user_row.get("remarks") is not None
            else user_row.get("custom_line_remark")
        )
        if resolved_mri and expected_mr_remark:
            if explicit_user_remark is not None:
                assert_mr_origin_remark_unchanged(
                    {
                        "item_code": db_row.item_code,
                        "material_request": db_row.material_request,
                        "material_request_item": resolved_mri,
                    },
                    incoming_remark=str(explicit_user_remark),
                )
            locked_pi_remark = expected_mr_remark
        else:
            locked_pi_remark = (
                (str(explicit_user_remark) if explicit_user_remark is not None else None)
                or user_row.get("description")
                or db_row.custom_line_remark
                or ""
            )

        return group_key, {
            "src_kind": src_kind,
            "db_row": db_row,
            "this_qty": this_qty,
            "rate": user_rate,
            "amount": amount,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
            "gross_rate": gross_rate,
            "spec": (
                user_row.get("spec")
                or user_row.get("custom_spec_model")
                or getattr(db_row, "custom_spec_model", None)
                or getattr(db_row, "custom_guige_xinghao", None)
                or frappe.db.get_value("Item", db_row.item_code, "custom_guige_xinghao")
                or ""
            ).strip(),
            "remarks": locked_pi_remark,
            "warehouse": user_row.get("warehouse") or db_row.warehouse or _get_default_company_warehouse(row_company),
        }

    # Group by (company, supplier, src_kind, src_doc) in no-invoice mode, or (company, supplier, None, None) for standard invoices
    supplier_groups = defaultdict(list)
    for user_row in expanded_items:
        src_kind = user_row.get("src_kind") or ("pr" if user_row.get("pri_name") else "po")
        key_id = user_row.get("pri_name") if src_kind == "pr" else user_row.get("poi_name")
        db_row = (pr_db_map if src_kind == "pr" else po_db_map).get(key_id)
        if not db_row:
            continue
        built = _build_validated_item_entry(src_kind, db_row, user_row)
        if built:
            gkey, entry = built
            supplier_groups[gkey].append(entry)

    if not supplier_groups:
        frappe.throw(_("所选单据明细均已完成开票或无可开票数量。"))

    created_invoices = []
    for (comp, sup, group_kind, group_doc_name), items_to_invoice in supplier_groups.items():
        pi = frappe.new_doc("Purchase Invoice")
        pi.company = comp
        pi.supplier = sup
        pi.update_stock = 0
        if all(entry["db_row"].source_biz_mode == "月结补录" for entry in items_to_invoice):
            pi.custom_biz_mode = "月结补录"
        if is_no_invoice:
            if group_kind == "pr":
                src_date = str(items_to_invoice[0]["db_row"].pr_posting_date or get_effective_work_date())
                pi.set_posting_time = 1
                pi.posting_date = src_date
                pi.bill_date = src_date
                orig_sup = (items_to_invoice[0]["db_row"].supplier or "").strip()
                if orig_sup and orig_sup != NO_INVOICE_SUPPLIER:
                    pi.remarks = _("无票供应商自动开票 · 原入库单: {0} · 原送货供应商: {1}").format(group_doc_name, orig_sup)
                else:
                    pi.remarks = _("无票供应商自动开票 · 原入库单: {0}").format(group_doc_name)
            else:
                src_date = str(bill_date or get_effective_work_date())
                pi.set_posting_time = 1
                pi.posting_date = src_date
                pi.bill_date = src_date
                orig_sup = (items_to_invoice[0]["db_row"].supplier or "").strip()
                if orig_sup and orig_sup != NO_INVOICE_SUPPLIER:
                    pi.remarks = _("无票供应商开票 · 原采购订单: {0} · 原供应商: {1}").format(group_doc_name, orig_sup)
                else:
                    pi.remarks = _("无票供应商开票 · 原采购订单: {0}").format(group_doc_name)
            pi.bill_no = ""
        else:
            pi.posting_date = get_effective_work_date()
            if bill_no:
                pi.bill_no = bill_no
            if bill_date:
                pi.bill_date = bill_date

        if _meta_has("Purchase Invoice", "custom_invoice_type"):
            pi.custom_invoice_type = invoice_type or "专用发票"

        for item_data in items_to_invoice:
            db_row = item_data["db_row"]
            src_kind = item_data["src_kind"]
            this_qty = item_data["this_qty"]
            user_rate = item_data["rate"]
            user_amount = item_data["amount"]
            user_spec = (item_data["spec"] or "").strip()
            user_remarks = (item_data["remarks"] or "").strip()

            row_dict = {
                "item_code": db_row.item_code,
                "item_name": db_row.item_name,
                "description": user_spec or db_row.description or db_row.item_name,
                "item_group": db_row.item_group,
                "uom": db_row.uom or db_row.stock_uom,
                "stock_uom": db_row.stock_uom,
                "conversion_factor": db_row.conversion_factor or 1.0,
                "qty": this_qty,
                "rate": user_rate,
                "price_list_rate": user_rate,
                "discount_percentage": 0.0,
                "discount_amount": 0.0,
                "amount": user_amount,
                "warehouse": item_data["warehouse"],
                "purchase_receipt": db_row.pr_name if src_kind == "pr" else "",
                "pr_detail": db_row.name if src_kind == "pr" else "",
                "purchase_order": db_row.purchase_order if src_kind == "pr" else db_row.po_name,
                "po_detail": db_row.purchase_order_item if src_kind == "pr" else db_row.name,
                "material_request": db_row.material_request or None,
                "material_request_item": db_row.material_request_item or None,
            }

            if _meta_has("Purchase Invoice Item", "custom_spec_model"):
                row_dict["custom_spec_model"] = user_spec
            if _meta_has("Purchase Invoice Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = user_remarks
            _apply_tax_custom_fields(
                row_dict,
                "Purchase Invoice Item",
                item_data["tax_rate"],
                item_data["tax_amount"],
                item_data["total_amount"],
                item_data.get("gross_rate"),
            )

            pi.append("items", row_dict)

        _apply_subcent_rate_precision(pi)
        pi.insert()
        pi.submit()

        if is_no_invoice and group_kind == "pr" and group_doc_name and _meta_has("Purchase Receipt", "custom_no_invoice_supplier"):
            if not cint(frappe.db.get_value("Purchase Receipt", group_doc_name, "custom_no_invoice_supplier")):
                frappe.db.set_value("Purchase Receipt", group_doc_name, "custom_no_invoice_supplier", 1, update_modified=False)

        created_invoices.append({
            "name": pi.name,
            "company": pi.company,
            "supplier": pi.supplier,
            "posting_date": str(pi.posting_date),
            "pr_name": group_doc_name if group_kind == "pr" else "",
            "po_name": group_doc_name if group_kind == "po" else "",
            "total_qty": sum(item_data["this_qty"] for item_data in items_to_invoice),
            "grand_total": flt(pi.grand_total or pi.total),
            "item_count": len(items_to_invoice),
        })

    return {
        "success": True,
        "created_count": len(created_invoices),
        "invoices": created_invoices,
        "message": _("成功生成并正式提交 {0} 张采购发票。").format(len(created_invoices)),
    }


@frappe.whitelist(methods=["POST"])
def update_quick_purchase_invoice(
    name: str,
    bill_no: str | None = None,
    bill_date: str | None = None,
    posting_date: str | None = None,
    invoice_type: str | None = None,
    remarks: str | None = None,
    items: list[dict] | str | None = None,
) -> dict:
    """Quick edit and update Purchase Invoice (bill_no, bill_date, remarks, items, qty, rate, amount) with downstream lock protection."""
    _assert_stage_access("pr_to_pi", "write")
    if not frappe.db.exists("Purchase Invoice", name):
        frappe.throw(_("采购发票 {0} 不存在").format(name))

    pi = frappe.get_doc("Purchase Invoice", name)
    assert_company_access(pi.company)

    # 1. 检查下游是否已有报销申请单 (Reimbursement Request)
    has_rr = frappe.db.exists(
        "Reimbursement Invoice Item",
        {"source_pi": name, "docstatus": ["<", 2]}
    )
    if has_rr:
        frappe.throw(_("采购发票 {0} 已关联下游报销申请单，处于下游财务锁定状态，禁止直接修改源头单据。根据会计凭证严肃性原则，已有下游关联或付款的单据必须通过做账层面（红冲/借贷更正/补记）处理。").format(name))

    # 2. 检查下游是否已有付款凭证 (Payment Entry)
    has_pe = frappe.db.exists(
        "Payment Entry Reference",
        {"reference_doctype": "Purchase Invoice", "reference_name": name, "docstatus": ["<", 2]}
    )
    if has_pe:
        frappe.throw(_("采购发票 {0} 已关联下游付款凭证，处于下游财务锁定状态，禁止直接修改源头单据。如需纠错，请从做账层面处理。").format(name))

    # 3. 检查是否有已付金额
    if flt(pi.get("paid_amount") or 0.0) > 0.0001:
        frappe.throw(_("采购发票 {0} 已发生部分或全额付款，处于财务结清锁定状态，禁止修改。").format(name))

    was_submitted = pi.docstatus == 1
    if was_submitted:
        if not (frappe.has_permission("Purchase Invoice", "write", pi) and frappe.has_permission("Purchase Invoice", "cancel", pi)):
            frappe.throw(_("您没有修改已提交采购发票的权限。"), frappe.PermissionError)
        # 撤销已提交发票
        pi.cancel()
        frappe.db.set_value("Purchase Invoice", name, "docstatus", 0)
        pi.reload()
    else:
        if not frappe.has_permission("Purchase Invoice", "write", pi):
            frappe.throw(_("您没有编辑该采购发票草稿的权限。"), frappe.PermissionError)

    if bill_no is not None:
        pi.bill_no = (bill_no or "").strip()
    if bill_date:
        pi.bill_date = bill_date
    if posting_date:
        pi.set_posting_time = 1
        pi.posting_date = posting_date
    if invoice_type and _meta_has("Purchase Invoice", "custom_invoice_type"):
        pi.custom_invoice_type = invoice_type
    is_no_invoice_doc = (pi.get("custom_invoice_type") or "").strip() == "无发票"
    if is_no_invoice_doc:
        pi.supplier = ensure_no_invoice_supplier()
        pi.bill_no = ""
        pi.set("taxes", [])
    if remarks is not None:
        pi.remarks = (remarks or "").strip()

    if isinstance(items, str):
        items = frappe.parse_json(items) or []

    if items:
        was_zero_tax_inclusive = (
            (not is_no_invoice_doc)
            and flt(pi.get("total_taxes_and_charges")) <= 0.0001
            and flt(pi.get("grand_total")) <= flt(pi.get("total")) + 0.01
        )
        old_by_name, old_by_code = _build_existing_row_lookup(pi.get("items") or [])
        pi.set("items", [])
        pi.set("taxes", [])
        total_amount = 0.0

        for it in items:
            item_code = (it.get("item_code") or "").strip()
            if not item_code:
                continue

            old_it = _pop_existing_row(it, old_by_name, old_by_code)
            qty = flt(it.get("qty") or getattr(old_it, "qty", 0.0) or 0.0, 4)
            if qty <= 0:
                continue

            rate, amount = _resolve_line_rate_and_amount(it, qty, getattr(old_it, "rate", 0.0) if old_it else 0.0)
            fallback_tr = 0.0 if was_zero_tax_inclusive else (getattr(old_it, "custom_tax_rate", None) if old_it else None)
            tax_rate, tax_amount, gross_amount, gross_rate = _resolve_tax_fields(
                it,
                qty,
                rate,
                amount,
                is_no_invoice=is_no_invoice_doc,
                default_rate=13.0,
                fallback_tax_rate=fallback_tr,
            )
            total_amount += gross_amount
            incoming_explicit_remark = (
                it.get("remarks")
                if it.get("remarks") is not None
                else it.get("custom_line_remark")
            )
            item_remarks = (
                (str(incoming_explicit_remark) if incoming_explicit_remark is not None else None)
                or it.get("description")
                or ""
            ).strip()
            item_spec = (it.get("spec") or it.get("custom_spec_model") or getattr(old_it, "custom_spec_model", "") or "").strip()
            mr_name, mri_name = _resolve_mr_provenance_for_pi_item(old_it)

            row_dict = {
                "item_code": item_code,
                "item_name": it.get("item_name") or getattr(old_it, "item_name", item_code),
                "description": item_spec or getattr(old_it, "description", None) or item_code,
                "item_group": getattr(old_it, "item_group", None),
                "uom": it.get("uom") or getattr(old_it, "uom", "Nos") or "Nos",
                "stock_uom": getattr(old_it, "stock_uom", "Nos") or "Nos",
                "conversion_factor": getattr(old_it, "conversion_factor", 1.0) or 1.0,
                "qty": qty,
                "rate": rate,
                "price_list_rate": rate,
                "discount_percentage": 0.0,
                "discount_amount": 0.0,
                "amount": amount,
                "warehouse": (it.get("warehouse") or getattr(old_it, "warehouse", None) or "").strip(),
                "purchase_receipt": getattr(old_it, "purchase_receipt", None),
                "pr_detail": getattr(old_it, "pr_detail", None),
                "purchase_order": getattr(old_it, "purchase_order", None),
                "po_detail": getattr(old_it, "po_detail", None),
                "material_request": mr_name,
                "material_request_item": mri_name,
            }
            _resolved_mr, resolved_mri, expected_mr_remark = resolve_mr_origin_remark(row_dict)
            if resolved_mri and expected_mr_remark:
                if incoming_explicit_remark is not None:
                    assert_mr_origin_remark_unchanged(
                        row_dict,
                        incoming_remark=str(incoming_explicit_remark),
                    )
                item_remarks = expected_mr_remark

            if _meta_has("Purchase Invoice Item", "custom_spec_model"):
                row_dict["custom_spec_model"] = (it.get("spec") or getattr(old_it, "custom_spec_model", "") or "").strip()
            if _meta_has("Purchase Invoice Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = item_remarks
            _apply_tax_custom_fields(
                row_dict, "Purchase Invoice Item", tax_rate, tax_amount, gross_amount, gross_rate
            )

            pi.append("items", row_dict)

    _apply_subcent_rate_precision(pi)
    pi.save()
    if was_submitted:
        pi.submit()
    pi.add_comment("Edit", _("就地修改采购发票：更新发票号【{0}】，发票总额 ¥{1:,.2f}").format(pi.bill_no or "未填写", flt(pi.grand_total or pi.total)))

    return {
        "success": True,
        "name": pi.name,
        "company": pi.company,
        "bill_no": pi.bill_no,
        "item_count": len(pi.items),
        "grand_total": flt(pi.grand_total or pi.total),
        "docstatus": pi.docstatus,
        "message": _("成功修改并重新提交生效采购发票：{0}").format(pi.name) if was_submitted else _("成功保存采购发票草稿：{0}").format(pi.name),
    }


# =========================================================================
# Step 5: Purchase Invoice -> Reimbursement Request (报销付款)
# =========================================================================

@frappe.whitelist()
def get_pending_reimbursement_invoice_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Return settlement-ready Purchase Invoice rows with line-level allocations."""
    _assert_stage_access("pi_to_rr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_reimbursement_request_items(company, filters)

    invoice_type_col = (
        "COALESCE(pi.custom_invoice_type, '普通发票')"
        if _meta_has("Purchase Invoice", "custom_invoice_type")
        else "'普通发票'"
    )
    gross_amount_col = (
        "COALESCE(pii.custom_gross_amount, pii.amount, 0)"
        if _meta_has("Purchase Invoice Item", "custom_gross_amount")
        else "COALESCE(pii.amount, 0)"
    )
    conditions = [
        "pi.docstatus = 1",
        "pi.company IN %(companies)s",
        "pi.outstanding_amount > 0.0001",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"

    if filters.get("owner"):
        conditions.append("pi.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    if filters.get("linked_doc"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii_flt "
            "WHERE rii_flt.source_pi = pi.name AND rii_flt.parent LIKE %(linked_doc)s)"
        )
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            pii.name AS pii_name,
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pi.owner,
            pi.grand_total,
            pi.outstanding_amount,
            {invoice_type_col} AS invoice_type,
            pii.item_code,
            pii.item_name,
            pii.description,
            {_line_spec_sql('pii', 'item')} AS custom_spec_model,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            COALESCE(pii.custom_line_remark, '') AS custom_line_remark,
            COALESCE(pii.uom, pii.stock_uom, '') AS uom,
            COALESCE(pii.qty, 1) AS qty,
            COALESCE(pii.rate, 0) AS rate,
            COALESCE(pii.amount, 0) AS amount,
            {gross_amount_col} AS gross_amount,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_inner ON rr_inner.name = rii.parent
                WHERE rii.source_pi_item = pii.name AND rr_inner.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        LEFT JOIN `tabItem` item ON item.name = pii.item_code
        WHERE {where_clause}
        ORDER BY pi.posting_date DESC, pi.name DESC, pii.idx ASC
        LIMIT 1000
    """
    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Purchase Invoice", "pi_name")

    quota_map = get_purchase_invoices_quota_map([item.pi_name for item in raw_items])
    grouped_rows: dict[str, list[dict]] = defaultdict(list)
    for item in raw_items:
        grouped_rows[item.pi_name].append(item)

    rows = []
    for pi_name, invoice_rows in grouped_rows.items():
        pi_doc = frappe.get_doc("Purchase Invoice", pi_name)
        snapshot = quota_map.get(pi_name) or {}
        allocations = _allocate_invoice_remaining(pi_doc, quota_snapshot=snapshot)
        is_overclaimed = bool(snapshot.get("is_overclaimed"))

        for item in invoice_rows:
            allocated_amount = flt(allocations.get(item.pii_name), 2)
            if not is_overclaimed and allocated_amount <= 0.0001:
                continue

            has_link = bool(item.linked_rr_names) or bool(snapshot.get("occupancies"))
            if match_status == "linked" and not has_link:
                continue

            spec, remarks = extract_spec_and_remarks(item)
            rows.append({
                "pii_name": item.pii_name,
                "pi_name": item.pi_name,
                "company": item.company,
                "supplier": item.supplier,
                "bill_no": item.bill_no,
                "bill_date": str(item.bill_date) if item.bill_date else "",
                "posting_date": str(item.posting_date) if item.posting_date else "",
                "invoice_type": item.invoice_type or "普通发票",
                "invoice_grand_total": flt(item.grand_total, 2),
                "outstanding_amount": flt(item.outstanding_amount, 2),
                "occupied_amount": flt(snapshot.get("occupied_amount", 0.0), 2),
                "is_overclaimed": is_overclaimed,
                "overclaimed_amount": flt(snapshot.get("overclaimed_amount", 0.0), 2),
                "occupancies": snapshot.get("occupancies") or [],
                "item_code": item.item_code,
                "item_name": item.item_name or item.item_code,
                "spec": spec,
                "remarks": remarks,
                "description": remarks,
                "uom": item.uom,
                "qty": flt(item.qty, 2),
                "rate": flt(item.rate, 9),
                "amount": flt(item.amount, 2),
                "net_available_amount": 0.0 if is_overclaimed else allocated_amount,
                "this_amount": 0.0 if is_overclaimed else allocated_amount,
                "owner": item.owner or "",
                "linked_rr_names": item.linked_rr_names or "、".join(o["rr_name"] for o in (snapshot.get("occupancies") or [])),
            })

    return {
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


@frappe.whitelist()
def get_pending_reimbursement_invoices(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Purchase Invoices for Step 5 Doc View with match_status and linked RRs."""
    _assert_stage_access("pi_to_rr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_reimbursement_request_docs(company, filters)

    has_custom_doc_details = _meta_has("Purchase Invoice", "custom_doc_details")
    doc_details_col = "COALESCE(pi.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_invoice_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    type_col = "COALESCE(pi.custom_invoice_type, '普通发票')" if has_invoice_type else "'普通发票'"

    conditions = [
        "pi.company IN %(companies)s",
        "pi.docstatus = 1",
    ]
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("pi.outstanding_amount > 0")

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"

    if filters.get("owner"):
        conditions.append("pi.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    if filters.get("linked_doc"):
        conditions.append("EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii_flt WHERE rii_flt.source_pi = pi.name AND rii_flt.parent LIKE %(linked_doc)s)")
        params["linked_doc"] = f"%{filters['linked_doc']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pi.grand_total,
            pi.outstanding_amount,
            pi.owner,
            pi.currency,
            {doc_details_col} AS custom_doc_details,
            {type_col} AS invoice_type,
            GROUP_CONCAT(DISTINCT CONCAT(pii.item_name, ' (', ROUND(pii.qty, 2), ' ', COALESCE(pii.uom, pii.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_inner ON rr_inner.name = rii.parent
                WHERE rii.source_pi = pi.name AND rr_inner.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice` pi
        LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
        WHERE {where_clause}
        GROUP BY pi.name
        ORDER BY pi.posting_date DESC, pi.name DESC
        LIMIT 1000
    """

    invoices = frappe.db.sql(sql, params, as_dict=True)
    invoices = filter_rows_by_doctype_permission(invoices, "Purchase Invoice", "pi_name")

    quota_map = get_purchase_invoices_quota_map([inv.pi_name for inv in invoices])

    rows = []
    total_outstanding = 0.0

    for inv in invoices:
        snapshot = quota_map.get(inv.pi_name) or {}
        occupied = flt(snapshot.get("occupied_amount", 0.0), 2)
        net_outstanding = flt(snapshot.get("available_amount", inv.outstanding_amount), 2)
        is_overclaimed = bool(snapshot.get("is_overclaimed"))
        occupancies = snapshot.get("occupancies") or []
        linked_rr_str = inv.linked_rr_names or "、".join(o["rr_name"] for o in occupancies)
        has_link = bool(linked_rr_str)

        if match_status == "pending" and net_outstanding <= 0.0001 and not is_overclaimed:
            continue
        if match_status == "linked" and not has_link and net_outstanding > 0.0001:
            continue

        rows.append({
            "pi_name": inv.pi_name,
            "company": inv.company,
            "supplier": inv.supplier,
            "bill_no": inv.bill_no or "",
            "bill_date": str(inv.bill_date) if inv.bill_date else "",
            "posting_date": str(inv.posting_date) if inv.posting_date else "",
            "grand_total": flt(inv.grand_total, 2),
            "outstanding_amount": flt(inv.outstanding_amount, 2),
            "occupied_amount": occupied,
            "is_overclaimed": is_overclaimed,
            "overclaimed_amount": flt(snapshot.get("overclaimed_amount", 0.0), 2),
            "occupancies": occupancies,
            "net_available_amount": 0.0 if is_overclaimed else flt(net_outstanding, 2),
            "this_amount": 0.0 if is_overclaimed else flt(net_outstanding, 2),
            "owner": inv.owner or "",
            "invoice_type": inv.invoice_type or "普通发票",
            "currency": inv.currency or "CNY",
            "custom_doc_details": inv.custom_doc_details or inv.synthesized_details or "",
            "linked_rr_names": linked_rr_str,
        })
        if not is_overclaimed:
            total_outstanding += net_outstanding

    attach_full_doc_details(rows, "pi_name", "Purchase Invoice Item")
    return {
        "companies": companies,
        "count": len(rows),
        "total_outstanding": total_outstanding,
        "rows": rows,
    }


@frappe.whitelist(methods=["POST"])
def make_reimbursement_from_invoices(
    company: str | None,
    selected_invoices: list[str] | str | None,
    applicant: str | None = None,
    purpose: str | None = None,
    selected_invoice_items: list[str] | str | None = None,
    settlement_method: str | None = "电汇支付",
    collapse_in_bill: int | bool = 0,
    fold_remark: str | None = None,
    requested_amounts: dict | str | None = None,
    reimbursement_payee: str | None = None,
    posting_date: str | None = None,
) -> dict:
    """Create one submitted settlement request from selected invoice sources."""
    _assert_stage_access("pi_to_rr", "create")
    assert_standard_lifecycle_permissions("Reimbursement Request", create=True, submit=True)
    invoice_names = normalize_names(selected_invoices)
    item_names = normalize_names(selected_invoice_items)
    if not invoice_names and not item_names:
        frappe.throw(_("请选择至少一张采购发票或一条发票明细。"))

    if item_names and not invoice_names:
        invoice_names = frappe.get_all(
            "Purchase Invoice Item",
            filters={"name": ["in", item_names]},
            pluck="parent",
            order_by="parent ASC, idx ASC",
        )
    invoice_names = list(dict.fromkeys(invoice_names))
    assert_invoice_sources_readable(invoice_names)

    invoices = frappe.get_all(
        "Purchase Invoice",
        filters={"name": ["in", invoice_names]},
        fields=["name", "company"],
        order_by="name ASC",
    )
    if not invoices:
        frappe.throw(_("未找到所选采购发票。"))

    distinct_companies = {invoice.company for invoice in invoices}
    if len(distinct_companies) != 1:
        frappe.throw(_("单次整算单仅支持同一公司的采购发票。"))

    target_company = next(iter(distinct_companies))
    if company and company not in {"All", "全部公司", target_company}:
        frappe.throw(_("所选采购发票与当前公司不一致，请刷新后重新选择。"))
    assert_company_access(target_company)

    settlement_method = (settlement_method or "").strip()
    biz_mode = SETTLEMENT_METHOD_TO_BIZ_MODE.get(settlement_method)
    if not biz_mode:
        frappe.throw(_("结算方式必须选择「报销」「现金」或「电汇」。"))

    profile = get_rr_expense_mode_profile(biz_mode)
    resolved_payee = (
        resolve_valid_reimbursement_payee(reimbursement_payee, required=True)
        if profile["requires_payee"]
        else ""
    )

    # 结算来源校验必须在同一个临界区内完成：先按稳定顺序对采购发票加行锁，
    # 再用锁定读取得最新已提交的额度/占用，最后判定权威发票类型纯度与资金轨。
    # 任何一步失败都不会写库，客户端也无法用 invoice_type 绕过。
    source_snapshot = run_with_deadlock_retry(
        lambda: prepare_settlement_sources(target_company, invoice_names, biz_mode)
    ) or {}
    invalid_sources = sorted(
        name
        for name, row in source_snapshot.items()
        if row.get("missing") or row.get("company") != target_company
    )
    if invalid_sources:
        frappe.throw(
            _("所选采购发票不存在或不属于当前公司【{0}】：{1}").format(
                target_company, "、".join(invalid_sources)
            )
        )

    settlement_posting_date = get_effective_work_date(posting_date)

    candidates = get_purchase_invoice_item_candidates(
        company=target_company,
        purchase_invoice_names=invoice_names,
        purchase_invoice_item_names=item_names or None,
        requested_amounts=normalize_requested_amounts(requested_amounts),
        locked=True,
    )
    if not candidates:
        frappe.throw(_("所选采购发票没有可用的整算明细行。"))

    rr = frappe.new_doc("Reimbursement Request")
    rr.company = target_company
    rr.posting_date = settlement_posting_date
    rr.title = (purpose or "").strip() or f"采购整算_{settlement_method}_{nowdate()}"
    apply_bill_folding_if_requested(
        rr,
        collapse_in_bill,
        fold_remark=fold_remark,
        require_fold_remark=True,
    )
    if _meta_has("Reimbursement Request", "custom_biz_mode"):
        rr.custom_biz_mode = profile["canonical_biz_mode"]
    if _meta_has("Reimbursement Request", "reimbursement_payee"):
        rr.reimbursement_payee = resolved_payee
    if len(invoice_names) == 1 and _meta_has("Reimbursement Request", "source_purchase_invoice"):
        rr.source_purchase_invoice = invoice_names[0]

    if applicant:
        if _meta_has("Reimbursement Request", "applicant"):
            rr.applicant = applicant
        elif _meta_has("Reimbursement Request", "employee"):
            rr.employee = applicant
    else:
        current_emp = frappe.db.get_value("Employee", {"user_id": frappe.session.user}, "name")
        if _meta_has("Reimbursement Request", "applicant"):
            rr.applicant = current_emp or frappe.session.user
        elif _meta_has("Reimbursement Request", "employee"):
            rr.employee = current_emp

    for candidate in candidates:
        rr.append("invoice_items", candidate["row"])

    _apply_subcent_rate_precision(rr)
    rr.insert()
    rr.submit()

    return {
        "success": True,
        "reimbursement_name": rr.name,
        "company": target_company,
        "settlement_method": settlement_method,
        "posting_date": settlement_posting_date,
        "invoice_count": len(invoice_names),
        "total_amount": flt(rr.get("total_amount") or sum(flt(c["row"]["amount"]) for c in candidates)),
        "message": _("成功生成并正式提交采购整算单：{0}").format(rr.name),
    }


# =========================================================================
# Stage 4: 付款单 (对公电汇 / Payment Entry & 下级账单穿透) APIs
# =========================================================================

@frappe.whitelist()
@frappe.whitelist(methods=["GET", "POST"])
def get_pending_payment_reimbursement_rows(
    companies: list[str] | str | None = None,
    filters: dict | str | None = None,
    company: str | None = None,
) -> dict:
    """待付款（pi_to_pay）以整算单为单位返回：一张整算单一行，附其名下待付发票。"""
    _assert_stage_access("pi_to_pay", "read")
    resolved_companies = _resolve_companies(companies if companies is not None else company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "rr.company IN %(companies)s",
        "rr.docstatus = 1",
        "IFNULL(rr.outstanding_amount, 0) > 0.0001",
    ]
    rr_rest = _restricted_sql_clause("rr", "Reimbursement Request")
    if rr_rest:
        conditions.append("1=1 " + rr_rest)
    params: dict[str, Any] = {"companies": resolved_companies}

    if filters.get("supplier"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii_f " 
            "INNER JOIN `tabPurchase Invoice` pi_f ON pi_f.name = rii_f.source_pi " 
            "WHERE rii_f.parent = rr.name AND pi_f.supplier LIKE %(supplier)s)"
        )
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("bill_no"):
        conditions.append(
            "EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii_b " 
            "INNER JOIN `tabPurchase Invoice` pi_b ON pi_b.name = rii_b.source_pi " 
            "WHERE rii_b.parent = rr.name AND (pi_b.bill_no LIKE %(bill_no)s OR rii_b.invoice_no LIKE %(bill_no)s))"
        )
        params["bill_no"] = f"%{filters['bill_no']}%"
    if filters.get("owner"):
        conditions.append("rr.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)
    rrs = frappe.db.sql(
        f"""
        SELECT
            rr.name AS rr_name,
            rr.company,
            COALESCE(rr.employee_name, rr.employee, rr.owner) AS applicant,
            rr.posting_date,
            COALESCE(rr.title, '') AS purpose,
            COALESCE(rr.total_amount, 0) AS total_amount,
            COALESCE(rr.paid_amount, 0) AS paid_amount,
            COALESCE(rr.outstanding_amount, 0) AS outstanding_amount,
            COALESCE(rr.payment_status, '未付款') AS payment_status,
            COALESCE(rr.custom_biz_mode, '') AS biz_mode,
            rr.owner,
            rr.docstatus
        FROM `tabReimbursement Request` rr
        WHERE {where_clause}
        ORDER BY rr.posting_date DESC, rr.name DESC
        LIMIT 500
        """,
        params,
        as_dict=True,
    )
    rrs = filter_rows_by_doctype_permission(rrs, "Reimbursement Request", "rr_name")
    if not rrs:
        return {"companies": resolved_companies, "count": 0, "rows": []}

    rr_names = [r.rr_name for r in rrs]
    sub_rows = frappe.db.sql(
        """
        SELECT rii.parent AS rr_name, pi.name AS pi_name, pi.supplier, pi.bill_no,
               pi.posting_date, pi.grand_total, pi.outstanding_amount
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = rii.source_pi
        WHERE rii.parent IN %(rr_names)s AND pi.docstatus = 1
        GROUP BY rii.parent, pi.name
        ORDER BY rii.parent, pi.posting_date, pi.name
        """,
        {"rr_names": rr_names},
        as_dict=True,
    )
    subs: dict[str, list[dict]] = {}
    for r in sub_rows:
        subs.setdefault(r.rr_name, []).append(
            {
                "name": r.pi_name,
                "pi_name": r.pi_name,
                "supplier": r.supplier or "",
                "bill_no": r.bill_no or "",
                "posting_date": str(r.posting_date or ""),
                "grand_total": flt(r.grand_total, 2),
                "outstanding_amount": flt(r.outstanding_amount, 2),
            }
        )

    rows = []
    total_outstanding = 0.0
    for r in rrs:
        sub_invoices = subs.get(r.rr_name, [])
        suppliers = list(dict.fromkeys([s["supplier"] for s in sub_invoices if s["supplier"]]))
        outstanding = flt(r.outstanding_amount, 2)
        total_outstanding += outstanding
        rows.append(
            {
                "rr_name": r.rr_name,
                "company": r.company,
                "applicant": r.applicant or "",
                "posting_date": str(r.posting_date or ""),
                "purpose": r.purpose or "",
                "supplier": "、".join(suppliers) if suppliers else "",
                "supplier_count": len(suppliers),
                "pi_count": len(sub_invoices),
                "pi_names": [s["name"] for s in sub_invoices],
                "sub_invoices": sub_invoices,
                "grand_total": flt(r.total_amount, 2),
                "paid_amount": flt(r.paid_amount, 2),
                "outstanding_amount": outstanding,
                "this_amount": outstanding,
                "payment_status": r.payment_status,
                "biz_mode": r.biz_mode,
                "owner": r.owner,
                "docstatus": int(r.docstatus or 0),
            }
        )

    return {"companies": resolved_companies, "count": len(rows), "rows": rows, "total_outstanding": flt(total_outstanding, 2)}


@frappe.whitelist()
def get_pending_payment_invoices(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Purchase Invoices for Stage 4 (付款单) Detail View with payment status and supplier bank info."""
    _assert_stage_access("pi_to_pay", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"
    if match_status == "all":
        return get_all_payment_entry_references(company, filters)

    conditions = [
        "pi.company IN %(companies)s",
        "pi.docstatus = 1",
    ]
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("pi.outstanding_amount > 0.0001")
    elif match_status == "completed" or match_status == "linked":
        conditions.append("pi.outstanding_amount <= 0.0001")

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"

    if filters.get("owner"):
        conditions.append("pi.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pi.due_date,
            pi.grand_total,
            pi.outstanding_amount,
            (pi.grand_total - pi.outstanding_amount) AS paid_amount,
            pi.owner,
            pi.currency,
            (
                SELECT GROUP_CONCAT(DISTINCT per.parent ORDER BY per.parent DESC SEPARATOR '、')
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe_inner ON pe_inner.name = per.parent
                WHERE per.reference_name = pi.name AND pe_inner.docstatus = 1
            ) AS paid_via_pe_names
        FROM `tabPurchase Invoice` pi
        WHERE {where_clause}
        ORDER BY pi.posting_date DESC, pi.name DESC
        LIMIT 1000
    """

    invoices = frappe.db.sql(sql, params, as_dict=True)
    invoices = filter_rows_by_doctype_permission(invoices, "Purchase Invoice", "pi_name")

    rows = []
    total_outstanding = 0.0
    for inv in invoices:
        out_amt = flt(inv.outstanding_amount, 2)
        grand = flt(inv.grand_total, 2)
        paid = flt(inv.paid_amount, 2)
        pay_status = "未付款" if paid <= 0.0001 else ("已付款" if out_amt <= 0.0001 else "部分付款")

        # Bank info for supplier
        bank_acc = frappe.db.get_value(
            "Bank Account",
            {"party_type": "Supplier", "party": inv.supplier, "is_default": 1},
            ["bank", "bank_account_no"],
            as_dict=True,
        ) or frappe.db.get_value(
            "Bank Account",
            {"party_type": "Supplier", "party": inv.supplier},
            ["bank", "bank_account_no"],
            as_dict=True,
        ) or {}

        rows.append({
            "pi_name": inv.pi_name,
            "company": inv.company,
            "supplier": inv.supplier,
            "bill_no": inv.bill_no or "",
            "bill_date": str(inv.bill_date) if inv.bill_date else "",
            "posting_date": str(inv.posting_date) if inv.posting_date else "",
            "due_date": str(inv.due_date) if inv.due_date else "",
            "grand_total": grand,
            "paid_amount": paid,
            "outstanding_amount": out_amt,
            "this_amount": out_amt,
            "owner": inv.owner or "",
            "currency": inv.currency or "CNY",
            "payment_status": pay_status,
            "bank_name": bank_acc.get("bank") or "",
            "bank_account_no": bank_acc.get("bank_account_no") or "",
            "paid_via_pe_names": inv.paid_via_pe_names or "",
        })
        total_outstanding += out_amt

    attach_full_doc_details(rows, "pi_name", "Purchase Invoice Item")
    return {
        "companies": companies,
        "count": len(rows),
        "total_outstanding": total_outstanding,
        "rows": rows,
    }


@frappe.whitelist()
def get_pending_payment_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query Payment Entries or Invoices for Stage 4 Doc View (with sub-bills / allocated invoices)."""
    _assert_stage_access("pi_to_pay", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or "pending"

    # 待付款视图以「整算单」为单位：付款对象是整算单，不是单张发票。
    if match_status == "pending":
        return get_pending_payment_reimbursement_rows(companies, filters)

    # If completed or all: return Payment Entry docs with sub-bills!
    conditions = [
        "pe.company IN %(companies)s",
        "pe.docstatus = 1",
        "pe.payment_type = 'Pay'",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pe.party LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("owner"):
        conditions.append("pe.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)

    sql = f"""
        SELECT
            pe.name AS pe_name,
            pe.company,
            pe.party AS supplier,
            pe.party_type,
            pe.posting_date,
            pe.paid_amount,
            pe.received_amount,
            pe.paid_from,
            pe.paid_to,
            pe.mode_of_payment,
            pe.reference_no,
            pe.remarks,
            pe.owner
        FROM `tabPayment Entry` pe
        WHERE {where_clause}
        ORDER BY pe.posting_date DESC, pe.name DESC
        LIMIT 500
    """

    pes = frappe.db.sql(sql, params, as_dict=True)
    pes = filter_rows_by_doctype_permission(pes, "Payment Entry", "pe_name")
    if not pes:
        return {"companies": companies, "count": 0, "rows": []}

    pe_names = [p.pe_name for p in pes]

    # Fetch all allocated references for these Payment Entries
    ref_sql = """
        SELECT
            per.parent AS pe_name,
            per.reference_doctype,
            per.reference_name,
            per.total_amount,
            per.outstanding_amount,
            per.allocated_amount,
            pi.bill_no,
            pi.bill_date,
            pi.posting_date AS invoice_date,
            pi.supplier
        FROM `tabPayment Entry Reference` per
        LEFT JOIN `tabPurchase Invoice` pi ON pi.name = per.reference_name
        WHERE per.parent IN %s
        ORDER BY per.idx ASC
    """
    refs = frappe.db.sql(ref_sql, (pe_names,), as_dict=True)
    refs_by_pe = defaultdict(list)
    for r in refs:
        refs_by_pe[r.pe_name].append({
            "doctype": r.reference_doctype,
            "name": r.reference_name,
            "bill_no": r.bill_no or "",
            "bill_date": str(r.bill_date or ""),
            "invoice_date": str(r.invoice_date or ""),
            "supplier": r.supplier or "",
            "grand_total": flt(r.total_amount, 2),
            "allocated_amount": flt(r.allocated_amount, 2),
            "outstanding_amount": flt(r.outstanding_amount, 2),
        })

    rows = []
    total_paid = 0.0
    for p in pes:
        sub_invoices = refs_by_pe.get(p.pe_name, [])
        p_amt = flt(p.paid_amount, 2)
        total_paid += p_amt

        rows.append({
            "pe_name": p.pe_name,
            "company": p.company,
            "supplier": p.supplier,
            "posting_date": str(p.posting_date) if p.posting_date else "",
            "paid_amount": p_amt,
            "paid_from": p.paid_from or "",
            "paid_to": p.paid_to or "",
            "mode_of_payment": p.mode_of_payment or "电汇",
            "reference_no": p.reference_no or "",
            "remarks": p.remarks or "",
            "owner": p.owner or "",
            "sub_invoices": sub_invoices,
            "sub_invoices_count": len(sub_invoices),
            "payment_status": "已付款",
        })

    return {
        "companies": companies,
        "count": len(rows),
        "total_paid": total_paid,
        "rows": rows,
    }


@frappe.whitelist()
def get_company_payment_accounts(company: str) -> list[dict]:
    """Return available bank and cash payment accounts for the specified company."""
    assert_company_access(company)
    accounts = frappe.get_list(
        "Account",
        filters={
            "company": company,
            "account_type": ["in", ["Bank", "Cash"]],
            "is_group": 0,
        },
        fields=["name", "account_name", "account_type", "account_currency"],
        order_by="account_type ASC, name ASC",
    )
    return accounts


@frappe.whitelist()
def get_supplier_bank_details(supplier: str, company: str | None = None) -> dict:
    """Return bank account details for the specified supplier."""
    _assert_stage_access("pi_to_pay", "read")
    if company:
        assert_company_access(company)
    assert_doctype_permission("Supplier", "read")
    assert_doctype_permission("Bank Account", "read")
    if not supplier:
        return {}
    bank_acc = frappe.db.get_value(
        "Bank Account",
        {"party_type": "Supplier", "party": supplier, "is_default": 1},
        ["name", "bank", "bank_account_no", "branch_code"],
        as_dict=True,
    )
    if not bank_acc:
        bank_acc = frappe.db.get_value(
            "Bank Account",
            {"party_type": "Supplier", "party": supplier},
            ["name", "bank", "bank_account_no", "branch_code"],
            as_dict=True,
        )
    return bank_acc or {}


def _sync_reimbursements_for_payment_entry(pe_doc) -> list[str]:
    """Recompute paid_amount, outstanding_amount, and payment_status on Reimbursement Requests linked to a Payment Entry."""
    from ashan_cn_procurement.reimbursement.service import sync_reimbursements_for_payment_entry

    return sync_reimbursements_for_payment_entry(pe_doc)


@frappe.whitelist(methods=["POST"])
def make_wire_transfer_payment_from_invoices(
    company: str = "",
    selected_invoices: list[str] | str = "",
    paid_from_account: str = "",
    posting_date: str | None = None,
    remarks: str | None = None,
    invoices_payload: dict | str | None = None,
    amend_from_pe: str | None = None,
    reference_no: str | None = None,
    mode_of_payment: str | None = None,
    paid_amount: float | None = None,
) -> dict:
    """Create and submit Payment Entry to pay selected Purchase Invoices, or amend an existing Payment Entry."""
    if amend_from_pe and str(amend_from_pe).strip():
        old_pe_name = str(amend_from_pe).strip()
        if not frappe.db.exists("Payment Entry", old_pe_name):
            frappe.throw(_("原付款凭证【{0}】不存在。").format(old_pe_name))
        old_pe = frappe.get_doc("Payment Entry", old_pe_name)
        assert_company_access(old_pe.company)
        assert_invoice_sources_readable(ref.reference_name for ref in old_pe.references
                                        if ref.reference_doctype == "Purchase Invoice")
        assert_doctype_permission("Payment Entry", "create")
        assert_doctype_permission("Payment Entry", "submit")
        if int(old_pe.docstatus or 0) == 1:
            if not frappe.has_permission("Payment Entry", "cancel", old_pe):
                frappe.throw(_("缺少作废原付款凭证【{0}】的权限。").format(old_pe_name), frappe.PermissionError)
            old_pe.flags.ignore_permissions = False
            old_pe.cancel()
            _sync_reimbursements_for_payment_entry(old_pe)
            old_pe.reload()
        elif int(old_pe.docstatus or 0) != 2:
            frappe.throw(_("仅支持修改已过账或已作废的付款凭证。"))

        target_acc = (paid_from_account or "").strip() or old_pe.paid_from
        acc_row = frappe.db.get_value(
            "Account",
            {"name": target_acc, "company": old_pe.company, "is_group": 0, "disabled": 0},
            ["name", "account_name", "account_type", "account_currency"],
            as_dict=True,
        )
        if not acc_row or acc_row.account_type not in ("Cash", "Bank"):
            frappe.throw(_("出账账单科目【{0}】不属于公司【{1}】或不是有效的现金/银行科目。").format(target_acc, old_pe.company))

        resolved_mop = (mode_of_payment or "").strip()
        if not resolved_mop or not frappe.db.exists("Mode of Payment", {"name": resolved_mop, "enabled": 1}):
            if acc_row.account_name and frappe.db.exists("Mode of Payment", {"name": acc_row.account_name, "enabled": 1}):
                resolved_mop = acc_row.account_name
            else:
                resolved_mop = frappe.db.get_value(
                    "Mode of Payment Account",
                    {"company": old_pe.company, "default_account": acc_row.name},
                    "parent",
                ) or ("银行" if acc_row.account_type == "Bank" else "现金-孟祥山")

        new_pe = frappe.copy_doc(old_pe)
        new_pe.amended_from = old_pe.name
        new_pe.docstatus = 0
        eff_date = str(posting_date or old_pe.posting_date or nowdate())[:10]
        new_pe.posting_date = eff_date
        new_pe.reference_date = eff_date
        new_pe.paid_from = acc_row.name
        new_pe.paid_from_account_currency = acc_row.account_currency or "CNY"
        if resolved_mop and frappe.db.exists("Mode of Payment", resolved_mop):
            new_pe.mode_of_payment = resolved_mop
        if reference_no is not None:
            new_pe.reference_no = str(reference_no).strip()
        if remarks is not None:
            new_pe.remarks = str(remarks).strip()

        req_amt = flt(paid_amount, 2) if (paid_amount is not None and flt(paid_amount) > 0) else flt(old_pe.paid_amount, 2)
        if req_amt <= 0:
            frappe.throw(_("付款金额必须大于 0。"))

        if getattr(new_pe, "references", None):
            remaining_alloc = req_amt
            total_avail = 0.0
            for ref in new_pe.references:
                ref_dt = ref.get("reference_doctype")
                ref_nm = ref.get("reference_name")
                if ref_dt == "Purchase Invoice" and frappe.db.exists("Purchase Invoice", ref_nm):
                    cur_out = flt(frappe.db.get_value("Purchase Invoice", ref_nm, "outstanding_amount"), 2)
                    ref.outstanding_amount = cur_out
                    total_avail += cur_out
                else:
                    total_avail += flt(ref.get("outstanding_amount") or ref.get("allocated_amount") or 0.0, 2)

            if total_avail > 0 and req_amt > total_avail + 0.01:
                frappe.throw(_("本次付款金额 (¥ {0:,.2f}) 不能大于关联单据当前待付余额 (¥ {1:,.2f})。").format(req_amt, total_avail))

            for ref in new_pe.references:
                cap = flt(ref.get("outstanding_amount") or req_amt, 2)
                alloc = min(remaining_alloc, cap) if cap > 0 else remaining_alloc
                ref.allocated_amount = flt(alloc, 2)
                remaining_alloc = max(0.0, flt(remaining_alloc - alloc, 2))

        new_pe.paid_amount = req_amt
        new_pe.received_amount = req_amt
        new_pe.flags.ignore_permissions = False
        new_pe.insert()
        new_pe.submit()
        synced_rrs = _sync_reimbursements_for_payment_entry(new_pe)

        old_pe.add_comment("Comment", _("【审计追踪】原凭证已作废冲销并修订为新凭证：{0}").format(new_pe.name))
        new_pe.add_comment("Comment", _("【审计追踪】修订自原凭证 {0}（付款日期：{1}，出账账单：{2}，实付：¥ {3:,.2f}）").format(
            old_pe.name, eff_date, acc_row.account_name, req_amt
        ))

        return {
            "success": True,
            "payment_entry_name": new_pe.name,
            "amended_from": old_pe.name,
            "synced_reimbursements": synced_rrs,
            "company": new_pe.company,
            "total_amount": flt(new_pe.paid_amount, 2),
            "message": _("付款凭证已修改并重新过账：{0}（修订自 {1}）").format(new_pe.name, old_pe.name),
        }

    _assert_stage_access("pi_to_pay", "create")
    assert_company_access(company)

    invoice_names = normalize_names(selected_invoices)
    if not invoice_names:
        frappe.throw(_("请选择至少一张待付款发票。"))

    assert_invoice_sources_readable(invoice_names)
    if isinstance(invoices_payload, str):
        invoices_payload = frappe.parse_json(invoices_payload) or {}
    invoices_payload = dict(invoices_payload or {})

    invoices = frappe.get_all(
        "Purchase Invoice",
        filters={"name": ["in", invoice_names], "docstatus": 1, "company": company},
        fields=["name", "company", "supplier", "grand_total", "outstanding_amount", "credit_to", "bill_no"],
    )
    if not invoices:
        frappe.throw(_("未找到符合条件的已过账采购发票。"))

    distinct_suppliers = list({inv.supplier for inv in invoices})
    if len(distinct_suppliers) > 1:
        frappe.throw(_("对公电汇付款单仅支持同一供应商的发票合并结算。所选发票跨越了多个供应商：{0}").format(", ".join(distinct_suppliers)))

    # 先加锁并取权威快照，再算任何付款金额：对公电汇同样是整算入口，必须与
    # 报销/现金走同一套资金轨、权威发票类型与额度判定，且读取必须是最新已提交值。
    source_snapshot = run_with_deadlock_retry(
        lambda: prepare_settlement_sources(company, [inv.name for inv in invoices], "电汇申请")
    ) or {}
    for inv in invoices:
        snap = source_snapshot.get(inv.name) or {}
        if snap.get("is_overclaimed"):
            frappe.throw(_build_quota_conflict_message(snap))

    target_supplier = distinct_suppliers[0]

    # Resolve payable account
    payable_account = invoices[0].credit_to
    if not payable_account:
        from erpnext.accounts.party import get_party_account
        payable_account = get_party_account("Supplier", target_supplier, company)

    if not payable_account:
        frappe.throw(_("无法确定供应商 {0} 在公司 {1} 的应付账款科目。").format(target_supplier, company))

    # Calculate payment allocations from the locked snapshot (not from the
    # pre-lock row reads above, which could already be stale).
    total_payment = 0.0
    allocated_refs = []
    for inv in invoices:
        snap = source_snapshot.get(inv.name) or {}
        avail_outstanding = flt(snap.get("outstanding_amount"), 2)
        if avail_outstanding <= 0.0001:
            continue
        req_amt = flt(invoices_payload.get(inv.name)) if inv.name in invoices_payload else avail_outstanding
        amt_to_pay = min(req_amt, avail_outstanding)
        if amt_to_pay > 0.0001:
            total_payment += amt_to_pay
            allocated_refs.append({
                "reference_doctype": "Purchase Invoice",
                "reference_name": inv.name,
                "total_amount": flt(snap.get("grand_total") or inv.grand_total),
                "outstanding_amount": avail_outstanding,
                "allocated_amount": flt(amt_to_pay, 2),
            })

    if not allocated_refs or total_payment <= 0.0001:
        frappe.throw(_("所选采购发票无可付款金额（可能已全部结清）。"))

    eff_posting_date = str(get_effective_work_date(posting_date))[:10]
    from ashan_cn_procurement.reimbursement.service import (
        ensure_reimbursement_request_for_purchase_invoices,
    )

    rr_name = ensure_reimbursement_request_for_purchase_invoices(
        company=company,
        pi_amounts={ref["reference_name"]: ref["allocated_amount"] for ref in allocated_refs},
        posting_date=eff_posting_date,
        biz_mode="电汇申请",
        allow_permission_bridge=True,
    )

    pe = frappe.new_doc("Payment Entry")
    pe.payment_type = "Pay"
    pe.party_type = "Supplier"
    pe.party = target_supplier
    pe.company = company
    pe.posting_date = eff_posting_date
    pe.paid_from = paid_from_account
    pe.paid_to = payable_account
    pe.paid_amount = flt(total_payment, 2)
    pe.received_amount = flt(total_payment, 2)
    pe.reference_no = rr_name or (remarks or "").strip() or f"对公电汇_{nowdate()}"
    pe.reference_date = eff_posting_date
    pe.remarks = (remarks or "").strip() or f"采购发票对公电汇结算 ({len(allocated_refs)}张发票)"
    pe.mode_of_payment = "电汇" if frappe.db.exists("Mode of Payment", "电汇") else ("Bank" if frappe.db.exists("Mode of Payment", "Bank") else None)

    for ref in allocated_refs:
        pe.append("references", ref)

    pe.flags.ignore_permissions = False
    pe.insert()
    pe.submit()

    return {
        "success": True,
        "payment_entry_name": pe.name,
        "rr_name": rr_name or "",
        "company": company,
        "supplier": target_supplier,
        "total_amount": flt(pe.paid_amount, 2),
        "invoices_count": len(allocated_refs),
        "message": _("成功生成并提交对公电汇付款单：{0}，核销金额：¥ {1:,.2f}").format(pe.name, pe.paid_amount),
    }


@frappe.whitelist()
def get_payment_entry_sub_invoices(payment_entry_name: str) -> dict:
    """Return the list of underlying purchase invoices allocated by the specified Payment Entry."""
    if not payment_entry_name or not frappe.db.exists("Payment Entry", payment_entry_name):
        frappe.throw(_("付款单不存在：{0}").format(payment_entry_name))

    pe = frappe.get_doc("Payment Entry", payment_entry_name)
    assert_company_access(pe.company)
    if not frappe.has_permission("Payment Entry", "read", pe):
        frappe.throw(_("权限不足：无权查看该付款凭证。"), frappe.PermissionError)

    ref_sql = """
        SELECT
            per.reference_doctype,
            per.reference_name,
            per.total_amount,
            per.outstanding_amount,
            per.allocated_amount,
            pi.bill_no,
            pi.bill_date,
            pi.posting_date AS invoice_date,
            pi.supplier,
            pi.grand_total
        FROM `tabPayment Entry Reference` per
        LEFT JOIN `tabPurchase Invoice` pi
            ON pi.name = per.reference_name AND per.reference_doctype = 'Purchase Invoice'
        WHERE per.parent = %s
        ORDER BY per.idx ASC
    """
    refs = frappe.db.sql(ref_sql, (payment_entry_name,), as_dict=True)
    invoices = []
    for r in refs:
        ref_doctype = r.reference_doctype or "Purchase Invoice"
        if ref_doctype == "Purchase Invoice" and r.reference_name:
            if not frappe.has_permission("Purchase Invoice", "read", r.reference_name):
                continue
        elif ref_doctype in ALLOWED_PROCUREMENT_DOCTYPES and r.reference_name:
            if not frappe.has_permission(ref_doctype, "read", r.reference_name):
                continue
        invoices.append({
            "doctype": ref_doctype,
            "name": r.reference_name,
            "bill_no": r.bill_no or "",
            "bill_date": str(r.bill_date or ""),
            "invoice_date": str(r.invoice_date or ""),
            "supplier": r.supplier or "",
            "grand_total": flt(r.grand_total or r.total_amount, 2),
            "allocated_amount": flt(r.allocated_amount, 2),
            "outstanding_amount": flt(r.outstanding_amount, 2),
        })

    return {
        "payment_entry_name": payment_entry_name,
        "company": pe.company,
        "party": pe.party,
        "paid_amount": flt(pe.paid_amount, 2),
        "posting_date": str(pe.posting_date),
        "invoices": invoices,
        "count": len(invoices),
    }


# =========================================================================
# Overall Summary KPI Endpoint (5-Step Flow)
# =========================================================================

def _restricted_sql_clause(alias: str, doctype: str) -> str:
    """Return static SQL filter hiding restricted docs for users without restricted access."""
    if can_view_confidential_expenses() or not _meta_has(doctype, "custom_is_restricted_doc"):
        return ""
    return " AND COALESCE(" + alias + ".custom_is_restricted_doc, 0) = 0 "


@frappe.whitelist()
def get_procurement_picker_overview_kpis(
    company: str | None = None,
    workbench: str = "overview",
) -> dict:
    """Return only the KPI counts needed by the current role workbench."""
    context = get_procurement_workbench_context(workbench)
    allowed_stages = set(context["allowed_stages"])
    companies = _resolve_companies(company)
    kpis: dict[str, dict] = {}
    mr_rest = _restricted_sql_clause("mr", "Material Request")
    po_rest = _restricted_sql_clause("po", "Purchase Order")
    pr_rest = _restricted_sql_clause("pr", "Purchase Receipt")

    if "item_to_mr" in allowed_stages:
        count = frappe.db.sql(
            "SELECT COUNT(DISTINCT mr.name) FROM `tabMaterial Request` mr "
            "WHERE mr.docstatus = 0 AND mr.material_request_type = 'Purchase' AND mr.company IN %s" + mr_rest,
            (companies,),
        )[0][0] or 0
        kpis["item_to_mr"] = {"count": count, "label": "草稿"}

    if "mr_to_po" in allowed_stages:
        if _meta_has("Material Request", "custom_pending_item_count"):
            count = frappe.db.sql(
                "SELECT COUNT(mr.name) FROM `tabMaterial Request` mr "
                "WHERE mr.docstatus = 1 AND mr.material_request_type = 'Purchase' "
                "AND mr.company IN %s AND mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed') "
                "AND mr.custom_pending_item_count > 0" + mr_rest,
                (companies,),
            )[0][0] or 0
        else:
            count = frappe.db.sql(
                "SELECT COUNT(DISTINCT mr.name) FROM `tabMaterial Request Item` mri "
                "INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent "
                "WHERE mr.docstatus = 1 AND mr.material_request_type = 'Purchase' "
                "AND mr.company IN %s AND mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed') "
                "AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001" + mr_rest,
                (companies,),
            )[0][0] or 0
        kpis["mr_to_po"] = {"count": count, "label": "待采购"}

    if "po_to_pr" in allowed_stages:
        count = frappe.db.sql(
            "SELECT COUNT(DISTINCT po.name) FROM `tabPurchase Order Item` poi "
            "INNER JOIN `tabPurchase Order` po ON po.name = poi.parent "
            "WHERE po.docstatus = 1 AND po.company IN %s "
            "AND po.status NOT IN ('Closed', 'Cancelled', 'Delivered') "
            "AND (poi.qty - COALESCE(poi.received_qty, 0)) > 0.0001" + po_rest,
            (companies,),
        )[0][0] or 0
        kpis["po_to_pr"] = {"count": count, "label": "待入库"}

    if "pr_to_pi" in allowed_stages:
        if not monthly_purchase_access()["can_invoice"]:
            pr_rest += " AND COALESCE(pr.custom_biz_mode, '') != '月结补录'"
            po_rest += " AND COALESCE(po.custom_biz_mode, '') != '月结补录'"
        pr_count = frappe.db.sql(
            "SELECT COUNT(DISTINCT pr.name) FROM `tabPurchase Receipt Item` pri "
            "INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent "
            "WHERE pr.docstatus = 1 AND pr.company IN %s "
            "AND pr.status NOT IN ('Closed', 'Cancelled', 'Return Issued') "
            "AND (pri.amount - COALESCE(pri.billed_amt, 0)) > 0.01" + pr_rest,
            (companies,),
        )[0][0] or 0
        po_count = 0
        if frappe.has_permission("Purchase Order", "read"):
            avail_expr = _unreceived_po_available_qty_expr()
            po_sql = (
                "SELECT COUNT(DISTINCT po.name) FROM `tabPurchase Order Item` poi "
                "INNER JOIN `tabPurchase Order` po ON po.name = poi.parent "
                "WHERE po.docstatus = 1 AND po.company IN %(companies)s "
                "AND po.status NOT IN ('Closed', 'Cancelled', 'Delivered', 'Completed') "
                "AND po.supplier != %(no_invoice_supplier)s "
                "AND COALESCE(poi.is_free_item, 0) = 0 AND " + avail_expr + " > 0.0001" + po_rest
            )
            po_count = frappe.db.sql(po_sql, {"companies": companies, "no_invoice_supplier": NO_INVOICE_SUPPLIER})[0][0] or 0
        kpis["pr_to_pi"] = {"count": int(pr_count) + int(po_count), "label": "待开票"}

    if allowed_stages & {"pi_to_rr", "pi_to_pay"}:
        raw_invoices = frappe.get_list(
            "Purchase Invoice",
            filters={"docstatus": 1, "company": ["in", companies], "outstanding_amount": [">", 0.0001]},
            fields=["name", "outstanding_amount"], order_by="name asc", limit_page_length=0,
        )

    if "pi_to_rr" in allowed_stages:
        reserved_by_pi = defaultdict(float)
        if frappe.db.exists("DocType", "Reimbursement Source Reservation"):
            active_reservations = frappe.get_all(
                "Reimbursement Source Reservation",
                filters={"status": ["in", ["Draft", "Submitted"]]},
                fields=["source_purchase_invoice", "reserved_amount"],
            )
            for reservation in active_reservations:
                reserved_by_pi[reservation.source_purchase_invoice] += flt(reservation.reserved_amount)

        count = 0
        amount = 0.0
        for invoice in raw_invoices:
            available = max(
                0.0,
                flt(invoice.outstanding_amount) - reserved_by_pi.get(invoice.name, 0.0),
            )
            if available > 0.0001:
                count += 1
                amount += available
        kpis["pi_to_rr"] = {"count": count, "amount": amount, "label": "待整算"}

    if "pi_to_pay" in allowed_stages:
        count = len(raw_invoices)
        amount = sum((Decimal(str(invoice.outstanding_amount)) for invoice in raw_invoices), Decimal(0))
        kpis["pi_to_pay"] = {"count": count, "amount": amount, "label": "待付款"}

    return {"companies": companies, "kpis": kpis}


@frappe.whitelist()
def get_sidebar_notification_kpis(company: str | None = None) -> dict:
    """Return dynamic pending task counts for left sidebar navigation items.

    Scoped by the user's permission and active company selection:
    - material-receipt-workbench: approved POs awaiting receipt
    - procurement-execution-workbench: submitted purchase MRs awaiting PO
    - material-request-workbench: draft purchase MRs
    - stock-issue-workbench: draft stock issue/transfer entries
    - environmental-management: active overdue/due-soon environmental items
    - special-equipment-center: in-use overdue/due-soon special equipment
    - monthly-closing-center: earliest unsettled monthly closing tasks
    - reimbursement-picker: submitted unpaid reimbursements for payers, or own draft count for preparers
    """
    from ashan_cn_procurement.services.authorization_service import can_module_access
    from ashan_cn_procurement.services.reimbursement_picker_service import get_reimbursement_reminder_summary

    companies = tuple(_resolve_companies(company))
    current_user = str(getattr(getattr(frappe, "session", None), "user", "") or "").strip()
    mr_rest = _restricted_sql_clause("mr", "Material Request")
    po_rest = _restricted_sql_clause("po", "Purchase Order")
    pi_rest = _restricted_sql_clause("pi", "Purchase Invoice")
    se_rest = _restricted_sql_clause("se", "Stock Entry")

    mr_owner_clause = ""
    mr_params: tuple[Any, ...] = (companies,)
    if not can_view_all_mr(current_user):
        mr_owner_clause = " AND mr.owner = %s "
        mr_params = (companies, current_user)

    po_owner_clause = ""
    po_params: tuple[Any, ...] = (companies,)
    if is_p2p_owner_only("Purchase Order", current_user):
        po_owner_clause = " AND po.owner = %s "
        po_params = (companies, current_user)

    po_to_pr_count = 0
    if frappe.has_permission("Purchase Order", "read"):
        po_to_pr_count = frappe.db.sql(
            "SELECT COUNT(DISTINCT po.name) FROM `tabPurchase Order Item` poi "
            "INNER JOIN `tabPurchase Order` po ON po.name = poi.parent "
            "WHERE po.docstatus = 1 AND po.company IN %s "
            "AND po.status NOT IN ('Closed', 'Cancelled', 'Delivered', 'Completed') "
            "AND (poi.qty - COALESCE(poi.received_qty, 0)) > 0.0001" + po_rest + po_owner_clause,
            po_params,
        )[0][0] or 0

    mr_to_po_count = 0
    item_to_mr_count = 0
    if frappe.has_permission("Material Request", "read"):
        if frappe.has_permission("Purchase Order", "read"):
            if _meta_has("Material Request", "custom_pending_item_count"):
                mr_to_po_count = frappe.db.sql(
                    "SELECT COUNT(mr.name) FROM `tabMaterial Request` mr "
                    "WHERE mr.docstatus = 1 AND mr.material_request_type = 'Purchase' "
                    "AND mr.company IN %s AND mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed') "
                    "AND mr.custom_pending_item_count > 0" + mr_rest + mr_owner_clause,
                    mr_params,
                )[0][0] or 0
            else:
                mr_to_po_count = frappe.db.sql(
                    "SELECT COUNT(DISTINCT mr.name) FROM `tabMaterial Request Item` mri "
                    "INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent "
                    "WHERE mr.docstatus = 1 AND mr.material_request_type = 'Purchase' "
                    "AND mr.company IN %s AND mr.status NOT IN ('Stopped', 'Cancelled', 'Transfer', 'Completed') "
                    "AND (mri.stock_qty - COALESCE(mri.ordered_qty, 0) - COALESCE(mri.custom_invoice_covered_qty, 0)) > 0.0001" + mr_rest + mr_owner_clause,
                    mr_params,
                )[0][0] or 0

        item_to_mr_count = frappe.db.sql(
            "SELECT COUNT(DISTINCT mr.name) FROM `tabMaterial Request` mr "
            "WHERE mr.docstatus = 0 AND mr.material_request_type = 'Purchase' AND mr.company IN %s" + mr_rest + mr_owner_clause,
            mr_params,
        )[0][0] or 0

    stock_issue_draft_count = 0
    if frappe.has_permission("Stock Entry", "read"):
        stock_issue_draft_count = frappe.db.sql(
            "SELECT COUNT(DISTINCT se.name) FROM `tabStock Entry` se "
            "WHERE se.docstatus = 0 AND se.purpose IN ('Material Issue', 'Manufacture', 'Material Transfer') "
            "AND se.company IN %s" + se_rest,
            (companies,),
        )[0][0] or 0

    env_alert_count = 0
    if frappe.db.exists("DocType", "Environmental Compliance Item") and (
        can_module_access("compliance", "read") or frappe.has_permission("Environmental Compliance Item", "read")
    ):
        env_alert_count = frappe.db.sql("""
            SELECT COUNT(eci.name)
            FROM `tabEnvironmental Compliance Item` eci
            WHERE eci.is_active = 1
              AND eci.company IN %s
              AND eci.status IN ('已逾期', '今日到期', '即将到期')
        """, (companies,))[0][0] or 0

    equip_alert_count = 0
    if frappe.db.exists("DocType", "Special Equipment") and (
        can_module_access("compliance", "read") or frappe.has_permission("Special Equipment", "read")
    ):
        equip_alert_count = frappe.db.sql("""
            SELECT COUNT(se.name)
            FROM `tabSpecial Equipment` se
            WHERE se.equipment_status = '在用'
              AND se.company IN %s
              AND (
                  se.inspection_status IN ('已逾期', '今日到期', '即将到期')
                  OR se.annual_check_status IN ('已逾期', '今日到期', '即将到期')
              )
        """, (companies,))[0][0] or 0

    monthly_closing_pending = 0
    if (
        any(can_module_access(mod, "read") for mod in ("payroll", "oil_card", "property", "tax_invoice"))
        or frappe.has_permission("Purchase Invoice", "read")
    ):
        try:
            from ashan_cn_procurement.services.monthly_closing_service import get_monthly_closing_dashboard

            closing = get_monthly_closing_dashboard()
            company_set = set(companies)
            monthly_closing_pending = sum(
                1
                for task in (closing.get("tasks") or [])
                if not task.get("is_settled") and task.get("company") in company_set
            )
        except Exception:
            monthly_closing_pending = 0

    reim_badge_count = int(get_reimbursement_reminder_summary(companies).get("sidebar_badge_count") or 0)

    pay_badge_count = 0
    if frappe.has_permission("Payment Entry", "read") and frappe.has_permission("Purchase Invoice", "read"):
        pi_owner_clause = ""
        pi_params: tuple[Any, ...] = (companies,)
        if is_p2p_owner_only("Purchase Invoice", current_user):
            pi_owner_clause = " AND pi.owner = %s "
            pi_params = (companies, current_user)
        pay_badge_count = frappe.db.sql(
            "SELECT COUNT(pi.name) FROM `tabPurchase Invoice` pi "
            "WHERE pi.docstatus = 1 AND pi.company IN %s AND pi.outstanding_amount > 0.0001" + pi_rest + pi_owner_clause,
            pi_params,
        )[0][0] or 0

    return {
        "material-receipt-workbench": int(po_to_pr_count),
        "procurement-execution-workbench": int(mr_to_po_count),
        "material-request-workbench": int(item_to_mr_count),
        "stock-issue-workbench": int(stock_issue_draft_count),
        "environmental-management": int(env_alert_count),
        "special-equipment-center": int(equip_alert_count),
        "monthly-closing-center": int(monthly_closing_pending),
        "reimbursement-picker": reim_badge_count,
        "payment-entry-pay": int(pay_badge_count),
        "payment-entry-workbench": int(pay_badge_count),
    }


# =========================================================================
# Target Documents Query Helpers (for "全部 [目标单据]" Status Views)
# =========================================================================

@frappe.whitelist()
def get_all_purchase_order_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Order Line Items for '全部采购单' detail view."""
    _assert_stage_access("mr_to_po", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "po.company IN %(companies)s",
        "po.docstatus < 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("po.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("po_name"):
        conditions.append("po.name LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"

    if filters.get("po_names"):
        po_names = filters["po_names"]
        if isinstance(po_names, str):
            po_names = [x.strip() for x in po_names.split(",") if x.strip()]
        if po_names:
            conditions.append("po.name IN %(po_names)s")
            params["po_names"] = tuple(po_names)
    if filters.get("linked_doc"):
        conditions.append("""(
            po.name LIKE %(linked_doc)s 
            OR poi.material_request LIKE %(linked_doc)s
            OR EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri WHERE pri.purchase_order_item = poi.name AND pri.parent LIKE %(linked_doc)s)
        )""")
        params["linked_doc"] = f"%{filters['linked_doc']}%"
    if filters.get("item_code"):
        conditions.append("(poi.item_code LIKE %(item_code)s OR poi.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"
    if filters.get("from_date"):
        conditions.append("po.transaction_date >= %(from_date)s")
        params["from_date"] = filters["from_date"]
    if filters.get("to_date"):
        conditions.append("po.transaction_date <= %(to_date)s")
        params["to_date"] = filters["to_date"]

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            poi.name AS poi_name,
            po.name AS po_name,
            po.company,
            po.supplier,
            po.transaction_date,
            po.owner,
            poi.item_code,
            poi.item_name,
            {_line_spec_sql('poi', 'i')} AS spec,
            COALESCE(poi.custom_line_remark, '') AS remarks,
            COALESCE(poi.uom, poi.stock_uom, '') AS uom,
            COALESCE(poi.qty, 0) AS qty,
            COALESCE(poi.received_qty, 0) AS received_qty,
            COALESCE(poi.billed_amt, 0) AS billed_amt,
            COALESCE(poi.rate, 0) AS rate,
            COALESCE(poi.amount, 0) AS amount,
            COALESCE(NULLIF(poi.custom_gross_rate, 0), poi.rate, 0) AS gross_rate,
            COALESCE(NULLIF(poi.custom_gross_amount, 0), poi.amount, 0) AS gross_amount,
            COALESCE(poi.warehouse, '') AS warehouse,
            COALESCE(poi.is_free_item, 0) AS is_free_item,
            COALESCE(poi.material_request, '') AS material_request,
            COALESCE(poi.material_request_item, '') AS material_request_item,
            po.status,
            po.docstatus,
            COALESCE(poi.material_request, '') AS linked_mr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
                WHERE pri.purchase_order_item = poi.name AND pr.docstatus < 2
            ) AS linked_pr_names
        FROM `tabPurchase Order Item` poi
        INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
        LEFT JOIN `tabItem` i ON i.name = poi.item_code
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN po.docstatus = 0 THEN 0
                WHEN po.status IN ('Completed', 'Closed', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, po.transaction_date DESC, po.name DESC, poi.idx ASC
        LIMIT 1000
    """
    items = frappe.db.sql(sql, params, as_dict=True)
    items = filter_rows_by_doctype_permission(items, "Purchase Order", "po_name")
    return {"companies": companies, "count": len(items), "rows": items}


@frappe.whitelist()
def get_all_purchase_order_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Order Documents for '全部采购单' doc view."""
    _assert_stage_access("mr_to_po", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    has_custom_doc_details = _meta_has("Purchase Order", "custom_doc_details")
    doc_details_col = "COALESCE(po.custom_doc_details, '')" if has_custom_doc_details else "''"

    conditions = [
        "po.company IN %(companies)s",
        "po.docstatus < 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("po.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("po_name"):
        conditions.append("po.name LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"

    if filters.get("po_names"):
        po_names = filters["po_names"]
        if isinstance(po_names, str):
            po_names = [x.strip() for x in po_names.split(",") if x.strip()]
        if po_names:
            conditions.append("po.name IN %(po_names)s")
            params["po_names"] = tuple(po_names)
    if filters.get("linked_doc"):
        conditions.append("""(
            po.name LIKE %(linked_doc)s 
            OR EXISTS (SELECT 1 FROM `tabPurchase Receipt Item` pri WHERE pri.purchase_order = po.name AND pri.parent LIKE %(linked_doc)s)
            OR EXISTS (SELECT 1 FROM `tabPurchase Order Item` poi_sub WHERE poi_sub.parent = po.name AND poi_sub.material_request LIKE %(linked_doc)s)
        )""")
        params["linked_doc"] = f"%{filters['linked_doc']}%"
    if filters.get("owner"):
        conditions.append("po.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"
    if filters.get("from_date"):
        conditions.append("po.transaction_date >= %(from_date)s")
        params["from_date"] = filters["from_date"]
    if filters.get("to_date"):
        conditions.append("po.transaction_date <= %(to_date)s")
        params["to_date"] = filters["to_date"]

    _filter_fulfilment_document("order", dict(filters, match_status="all"), conditions, params)
    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            po.name AS po_name,
            po.company,
            po.supplier,
            po.transaction_date,
            po.schedule_date,
            {doc_details_col} AS custom_doc_details,
            po.grand_total,
            po.status,
            po.docstatus,
            po.owner,
            COUNT(DISTINCT poi.name) AS items_count,
            COALESCE(SUM(poi.qty), 0) AS total_qty,
            (
                SELECT GROUP_CONCAT(DISTINCT pri.parent ORDER BY pri.parent DESC SEPARATOR '、')
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
                WHERE pri.purchase_order = po.name AND pr.docstatus < 2
            ) AS linked_pr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT poi2.material_request ORDER BY poi2.material_request DESC SEPARATOR '、')
                FROM `tabPurchase Order Item` poi2
                WHERE poi2.parent = po.name AND poi2.material_request IS NOT NULL AND poi2.material_request != ''
            ) AS linked_mr_names
        FROM `tabPurchase Order` po
        LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
        WHERE {where_clause}
        GROUP BY po.name
        ORDER BY (
            CASE 
                WHEN po.docstatus = 0 THEN 0
                WHEN po.status IN ('Completed', 'Closed', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, po.transaction_date DESC, po.name DESC
        LIMIT 500
    """
    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Order", "po_name")
    attach_full_doc_details(docs, "po_name", "Purchase Order Item")
    return {"companies": companies, "count": len(docs), "rows": docs}


@frappe.whitelist()
def get_all_purchase_receipt_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Receipt Line Items for '全部入库单' detail view."""
    _assert_stage_access("po_to_pr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "pr.company IN %(companies)s",
        "pr.docstatus < 2",
    ]
    if not monthly_purchase_access()["can_invoice"]:
        conditions.append("COALESCE(pr.custom_biz_mode, '') != '月结补录'")
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pr.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("pr_name"):
        conditions.append("pr.name LIKE %(pr_name)s")
        params["pr_name"] = f"%{filters['pr_name']}%"

    if filters.get("pr_names"):
        pr_names = filters["pr_names"]
        if isinstance(pr_names, str):
            pr_names = [x.strip() for x in pr_names.split(",") if x.strip()]
        if pr_names:
            conditions.append("pr.name IN %(pr_names)s")
            params["pr_names"] = tuple(pr_names)
    if filters.get("item_code"):
        conditions.append("(pri.item_code LIKE %(item_code)s OR pri.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("po_name"):
        conditions.append("pri.purchase_order LIKE %(po_name)s")
        params["po_name"] = f"%{filters['po_name']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            pri.name AS pri_name,
            pr.name AS pr_name,
            pr.company,
            pr.supplier,
            pr.posting_date,
            pri.item_code,
            pri.item_name,
            {_line_spec_sql('pri', 'item')} AS spec,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            {_line_spec_sql('pri', 'item')} AS custom_spec_model,
            COALESCE(pri.custom_line_remark, '') AS remarks,
            COALESCE(pri.uom, pri.stock_uom, '') AS uom,
            COALESCE(pri.qty, 0) AS qty,
            COALESCE(pri.billed_amt, 0) AS billed_amt,
            COALESCE(pri.rate, 0) AS rate,
            COALESCE(pri.amount, 0) AS amount,
            COALESCE(pri.warehouse, '') AS warehouse,
            COALESCE(pri.purchase_order, '') AS purchase_order,
            pr.status,
            pr.docstatus,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.pr_detail = pri.name AND pi.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Receipt Item` pri
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        LEFT JOIN `tabItem` item ON item.name = pri.item_code
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN pr.docstatus = 0 THEN 0
                WHEN pr.status IN ('Completed', 'Closed', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, pr.posting_date DESC, pr.name DESC, pri.idx ASC
        LIMIT 1000
    """
    items = frappe.db.sql(sql, params, as_dict=True)
    items = filter_rows_by_doctype_permission(items, "Purchase Receipt", "pr_name")
    return {"companies": companies, "count": len(items), "rows": items}


@frappe.whitelist()
def get_all_purchase_receipt_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Receipt Documents for '全部入库单' doc view."""
    _assert_stage_access("po_to_pr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    has_custom_doc_details = _meta_has("Purchase Receipt", "custom_doc_details")
    doc_details_col = "COALESCE(pr.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_no_inv_flag = _meta_has("Purchase Receipt", "custom_no_invoice_supplier")
    no_inv_col = "COALESCE(pr.custom_no_invoice_supplier, 0)" if has_no_inv_flag else "0"

    conditions = [
        "pr.company IN %(companies)s",
        "pr.docstatus < 2",
    ]
    if not monthly_purchase_access()["can_invoice"]:
        conditions.append("COALESCE(pr.custom_biz_mode, '') != '月结补录'")
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pr.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("pr_name"):
        conditions.append("pr.name LIKE %(pr_name)s")
        params["pr_name"] = f"%{filters['pr_name']}%"

    if filters.get("pr_names"):
        pr_names = filters["pr_names"]
        if isinstance(pr_names, str):
            pr_names = [x.strip() for x in pr_names.split(",") if x.strip()]
        if pr_names:
            conditions.append("pr.name IN %(pr_names)s")
            params["pr_names"] = tuple(pr_names)
    if filters.get("owner"):
        conditions.append("pr.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"
    if filters.get("from_date"):
        conditions.append("pr.posting_date >= %(from_date)s")
        params["from_date"] = filters["from_date"]
    if filters.get("to_date"):
        conditions.append("pr.posting_date <= %(to_date)s")
        params["to_date"] = filters["to_date"]

    _filter_fulfilment_document("receipt", dict(filters, match_status="all"), conditions, params)
    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            pr.name AS pr_name,
            pr.company,
            pr.supplier,
            pr.posting_date,
            COALESCE(pr.set_warehouse, '') AS warehouse,
            {doc_details_col} AS custom_doc_details,
            pr.grand_total,
            pr.status,
            pr.docstatus,
            pr.owner,
            COUNT(DISTINCT pri.name) AS items_count,
            COALESCE(SUM(pri.qty), 0) AS total_qty,
            GROUP_CONCAT(DISTINCT pri.purchase_order SEPARATOR '、') AS purchase_order,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.parent ORDER BY pii.parent DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_receipt = pr.name AND pi.docstatus < 2
            ) AS linked_pi_names
        FROM `tabPurchase Receipt` pr
        LEFT JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
        WHERE {where_clause}
        GROUP BY pr.name
        ORDER BY (
            CASE 
                WHEN pr.docstatus = 0 THEN 0
                WHEN pr.status IN ('Completed', 'Closed', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, pr.posting_date DESC, pr.name DESC
        LIMIT 500
    """
    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Receipt", "pr_name")
    attach_full_doc_details(docs, "pr_name", "Purchase Receipt Item")
    return {"companies": companies, "count": len(docs), "rows": docs}


@frappe.whitelist()
def get_all_purchase_invoice_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Invoice Line Items for '全部发票' detail view."""
    _assert_stage_access("pr_to_pi", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "pi.company IN %(companies)s",
        "pi.docstatus < 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"
    if filters.get("item_code"):
        conditions.append("(pii.item_code LIKE %(item_code)s OR pii.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            pii.name AS pii_name,
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pii.item_code,
            pii.item_name,
            {_line_spec_sql('pii', 'item')} AS spec,
            COALESCE(item.custom_guige_xinghao, '') AS custom_guige_xinghao,
            {_line_spec_sql('pii', 'item')} AS custom_spec_model,
            COALESCE(pii.custom_line_remark, '') AS remarks,
            COALESCE(pii.uom, pii.stock_uom, '') AS uom,
            COALESCE(pii.qty, 0) AS qty,
            COALESCE(pii.rate, 0) AS rate,
            COALESCE(pii.amount, 0) AS amount,
            COALESCE(pii.net_amount, pii.amount, 0) AS net_amount,
            COALESCE(pii.purchase_receipt, '') AS purchase_receipt,
            COALESCE(pii.purchase_order, '') AS purchase_order,
            pi.grand_total,
            pi.outstanding_amount,
            pi.status,
            pi.docstatus
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        LEFT JOIN `tabItem` item ON item.name = pii.item_code
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN pi.docstatus = 0 THEN 0
                WHEN pi.status IN ('Paid', 'Cancelled') OR (pi.outstanding_amount <= 0.0001 AND pi.docstatus = 1) THEN 2
                ELSE 1
            END
        ) ASC, pi.posting_date DESC, pi.name DESC, pii.idx ASC
        LIMIT 1000
    """
    items = frappe.db.sql(sql, params, as_dict=True)
    items = filter_rows_by_doctype_permission(items, "Purchase Invoice", "pi_name")
    return {"companies": companies, "count": len(items), "rows": items}


@frappe.whitelist()
def get_all_purchase_invoice_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Purchase Invoice Documents for '全部发票' doc view."""
    _assert_stage_access("pr_to_pi", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    has_custom_doc_details = _meta_has("Purchase Invoice", "custom_doc_details")
    doc_details_col = "COALESCE(pi.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_invoice_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    type_col = "COALESCE(pi.custom_invoice_type, '普通发票')" if has_invoice_type else "'普通发票'"

    conditions = [
        "pi.company IN %(companies)s",
        "pi.docstatus < 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"
    if filters.get("owner"):
        conditions.append("pi.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            {doc_details_col} AS custom_doc_details,
            {type_col} AS invoice_type,
            pi.grand_total,
            pi.outstanding_amount,
            (pi.grand_total - pi.outstanding_amount) AS paid_amount,
            pi.status,
            pi.docstatus,
            pi.owner,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.purchase_receipt SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                WHERE pii.parent = pi.name AND pii.purchase_receipt IS NOT NULL AND pii.purchase_receipt != ''
            ) AS linked_pr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT pii.purchase_order ORDER BY pii.purchase_order DESC SEPARATOR '、')
                FROM `tabPurchase Invoice Item` pii
                WHERE pii.parent = pi.name AND pii.purchase_order IS NOT NULL AND pii.purchase_order != ''
            ) AS linked_po_names,
            (
                SELECT GROUP_CONCAT(DISTINCT per.parent ORDER BY per.parent DESC SEPARATOR '、')
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_name = pi.name AND pe.docstatus < 2
            ) AS paid_via_pe_names,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
                WHERE rii.source_pi = pi.name AND rr.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice` pi
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN pi.docstatus = 0 THEN 0
                WHEN pi.status IN ('Paid', 'Cancelled') OR (pi.outstanding_amount <= 0.0001 AND pi.docstatus = 1) THEN 2
                ELSE 1
            END
        ) ASC, pi.posting_date DESC, pi.name DESC
        LIMIT 500
    """
    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Purchase Invoice", "pi_name")
    attach_full_doc_details(docs, "pi_name", "Purchase Invoice Item")
    return {"companies": companies, "count": len(docs), "rows": docs}


@frappe.whitelist()
def get_all_reimbursement_request_items(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Reimbursement Request Items for '全部整算单' detail view."""
    _assert_stage_access("pi_to_rr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "rr.company IN %(companies)s",
        # 作废（docstatus=2）的整算单也要出现在「全部整算」里，便于追溯
        "rr.docstatus <= 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("rii.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("bill_no"):
        conditions.append("rii.invoice_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            rii.name AS rii_name,
            rr.name AS rr_name,
            rr.company,
            COALESCE(rr.employee_name, rr.employee, rr.owner) AS applicant,
            rr.posting_date,
            rii.source_pi,
            COALESCE(rii.invoice_no, '') AS bill_no,
            COALESCE(rii.supplier, '') AS supplier,
            COALESCE(pi.bill_date, pi.posting_date, rr.posting_date) AS bill_date,
            COALESCE(rii.amount, 0) AS invoice_amount,
            COALESCE(rii.amount, 0) AS claim_amount,
            CASE WHEN rr.docstatus = 2 THEN '已取消' ELSE COALESCE(rr.payment_status, 'Submitted') END AS status,
            rr.docstatus
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
        LEFT JOIN `tabPurchase Invoice` pi ON pi.name = rii.source_pi
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN rr.docstatus = 2 THEN 3
                WHEN rr.docstatus = 0 THEN 0
                WHEN rr.payment_status IN ('Paid', '已付款', '已结清', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, rr.posting_date DESC, rr.name DESC, rii.idx ASC
        LIMIT 1000
    """
    items = frappe.db.sql(sql, params, as_dict=True)
    items = filter_rows_by_doctype_permission(items, "Reimbursement Request", "rr_name")
    return {"companies": companies, "count": len(items), "rows": items}


@frappe.whitelist()
def get_all_reimbursement_request_docs(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Reimbursement Request Documents for '全部整算单' doc view."""
    _assert_stage_access("pi_to_rr", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "rr.company IN %(companies)s",
        # 作废（docstatus=2）的整算单也要出现在「全部整算」里，便于追溯
        "rr.docstatus <= 2",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii WHERE rii.parent = rr.name AND rii.supplier LIKE %(supplier)s)")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("bill_no"):
        conditions.append("EXISTS (SELECT 1 FROM `tabReimbursement Invoice Item` rii WHERE rii.parent = rr.name AND rii.invoice_no LIKE %(bill_no)s)")
        params["bill_no"] = f"%{filters['bill_no']}%"
    if filters.get("owner"):
        conditions.append("rr.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)
    sql = f"""
        SELECT
            rr.name AS rr_name,
            rr.company,
            COALESCE(rr.employee_name, rr.employee, rr.owner) AS applicant,
            rr.posting_date,
            COALESCE(rr.title, '') AS purpose,
            COALESCE(rr.total_amount, 0) AS total_claim_amount,
            CASE WHEN rr.docstatus = 2 THEN '已取消' ELSE COALESCE(rr.payment_status, 'Submitted') END AS status,
            rr.docstatus,
            rr.owner,
            (
                SELECT COUNT(DISTINCT rii.name)
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name
            ) AS invoices_count,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.source_pi SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name
            ) AS source_pi_names
        FROM `tabReimbursement Request` rr
        WHERE {where_clause}
        ORDER BY (
            CASE 
                WHEN rr.docstatus = 2 THEN 3
                WHEN rr.docstatus = 0 THEN 0
                WHEN rr.payment_status IN ('Paid', '已付款', '已结清', 'Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, rr.posting_date DESC, rr.name DESC
        LIMIT 500
    """
    docs = frappe.db.sql(sql, params, as_dict=True)
    docs = filter_rows_by_doctype_permission(docs, "Reimbursement Request", "rr_name")
    return {"companies": companies, "count": len(docs), "rows": docs}


@frappe.whitelist()
def get_all_payment_entry_references(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query all Payment Entry References for '全部付款单' detail view."""
    _assert_stage_access("pi_to_pay", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "pe.company IN %(companies)s",
        "pe.docstatus = 1",
        "pe.payment_type = 'Pay'",
    ]
    params: dict[str, Any] = {"companies": companies}

    if filters.get("supplier"):
        conditions.append("pe.party LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"
    if filters.get("owner"):
        conditions.append("pe.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)
    pe_rest = _restricted_sql_clause("pe", "Payment Entry")
    pi_rest = _restricted_sql_clause("pi", "Purchase Invoice")
    sql = f"""
        SELECT
            per.name AS per_name,
            pe.name AS pe_name,
            pe.company,
            pe.party AS supplier,
            pe.posting_date,
            pe.paid_from,
            per.reference_doctype,
            per.reference_name,
            COALESCE(pi.bill_no, '') AS bill_no,
            COALESCE(per.total_amount, 0) AS total_amount,
            COALESCE(per.allocated_amount, 0) AS allocated_amount,
            COALESCE(per.outstanding_amount, 0) AS outstanding_amount,
            pe.status,
            pe.docstatus,
            pe.owner
        FROM `tabPayment Entry Reference` per
        INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
        LEFT JOIN `tabPurchase Invoice` pi
            ON pi.name = per.reference_name AND per.reference_doctype = 'Purchase Invoice'
        WHERE {where_clause}{pe_rest}{pi_rest}
        ORDER BY (
            CASE 
                WHEN pe.docstatus = 0 THEN 0
                WHEN pe.status IN ('Cancelled') THEN 2
                ELSE 1
            END
        ) ASC, pe.posting_date DESC, pe.name DESC, per.idx ASC
        LIMIT 1000
    """
    items = frappe.db.sql(sql, params, as_dict=True)
    items = filter_rows_by_doctype_permission(items, "Payment Entry", "pe_name")
    pi_rows = [
        row for row in items
        if row.get("reference_name")
        and (not row.get("reference_doctype") or row.get("reference_doctype") == "Purchase Invoice")
    ]
    if pi_rows:
        allowed_pi_names = {
            row.get("reference_name")
            for row in filter_rows_by_doctype_permission(pi_rows, "Purchase Invoice", "reference_name")
            if row.get("reference_name")
        }
        items = [
            row for row in items
            if not (
                row.get("reference_name")
                and (not row.get("reference_doctype") or row.get("reference_doctype") == "Purchase Invoice")
            )
            or (
                row.get("reference_name") in allowed_pi_names
                and frappe.has_permission("Purchase Invoice", "read", row.get("reference_name"))
            )
        ]
    rr_rows = [
        row for row in items
        if row.get("reference_name") and row.get("reference_doctype") == "Reimbursement Request"
    ]
    if rr_rows:
        allowed_rr_names = {
            row.get("reference_name")
            for row in filter_rows_by_doctype_permission(rr_rows, "Reimbursement Request", "reference_name")
            if row.get("reference_name")
        }
        items = [
            row for row in items
            if not (row.get("reference_name") and row.get("reference_doctype") == "Reimbursement Request")
            or (
                row.get("reference_name") in allowed_rr_names
                and frappe.has_permission("Reimbursement Request", "read", row.get("reference_name"))
            )
        ]
    return {"companies": companies, "count": len(items), "rows": items}


# =========================================================================
# Document Details, Preview Cascade Deletion & Safe Deletion APIs
# =========================================================================

ALLOWED_PROCUREMENT_DOCTYPES = [
    "Material Request",
    "Purchase Order",
    "Purchase Receipt",
    "Stock Entry",
    "Tax Invoice",
    "Purchase Invoice",
    "Reimbursement Request",
    "Payment Entry",
    "Journal Entry",
]

_TRACE_STAGE_CONFIG = {
    "Material Request": {"order": 10, "label": "采购申请单"},
    "Purchase Order": {"order": 20, "label": "采购订单"},
    "Purchase Receipt": {"order": 30, "label": "采购入库单"},
    "Stock Entry": {"order": 35, "label": "领料出库单"},
    "Tax Invoice": {"order": 38, "label": "税局发票"},
    "Purchase Invoice": {"order": 40, "label": "采购发票"},
    "Reimbursement Request": {"order": 50, "label": "报销整算单"},
    "Payment Entry": {"order": 60, "label": "付款凭证"},
    "Journal Entry": {"order": 65, "label": "日记账凭证"},
}


def _resolve_trace_status_label(doctype: str, docstatus: int, status_str: str | None, outstanding: float = 0.0, paid: float = 0.0) -> str:
    if doctype == "Tax Invoice":
        return str(status_str or "待录入").strip()
    ds = int(docstatus or 0)
    if ds == 0:
        return "草稿"
    if ds == 2:
        return "已作废"
    if doctype in ("Purchase Invoice", "Reimbursement Request"):
        if outstanding <= 0.01:
            return "已结清"
        if paid > 0.01:
            return "部分付款"
        return "待付款"
    if doctype in ("Payment Entry", "Journal Entry"):
        return "已过账"
    if doctype == "Material Request":
        progress = {
            "Partially Received": "部分收货",
            "Received": "已收货",
            "Stopped": "已停止",
        }
        if status_str in progress:
            return progress[status_str]
    mapping = {
        "Submitted": "已提交",
        "Pending": "待处理",
        "Partially Ordered": "部分下单",
        "Ordered": "已下单",
        "To Receive and Bill": "待入库开票",
        "To Bill": "待开票",
        "To Receive": "待入库",
        "Completed": "已完成",
        "Closed": "已关闭",
        "Paid": "已结清",
        "Unpaid": "待付款",
        "Partly Paid": "部分付款",
    }
    return mapping.get(str(status_str or "").strip(), "已提交")


def _fetch_trace_node_meta(doctype: str, name: str, company: str | None = None) -> dict | None:
    if not frappe.db.exists(doctype, name):
        return None
    if not frappe.has_permission(doctype, "read", name):
        return None

    stage_cfg = _TRACE_STAGE_CONFIG.get(doctype, {"order": 99, "label": doctype})
    docstatus = 0
    status_str = ""
    posting_date = ""
    creation_str = ""
    owner = ""
    amount = 0.0
    outstanding = 0.0
    paid = 0.0
    account_name = ""
    biz_mode = ""
    role_hint = ""
    dt_label = stage_cfg["label"]

    if doctype == "Material Request":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "status", "transaction_date", "creation", "owner", "material_request_type"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = row.status or ""
        posting_date = str(row.transaction_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        if _meta_has(doctype, "custom_biz_mode"):
            biz_mode = frappe.db.get_value(doctype, name, "custom_biz_mode") or ""
        role_hint = row.material_request_type or "物料采购申请"

    elif doctype == "Purchase Order":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "status", "transaction_date", "creation", "owner", "grand_total", "supplier"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = row.status or ""
        posting_date = str(row.transaction_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.grand_total, 2)
        if _meta_has(doctype, "custom_biz_mode"):
            biz_mode = frappe.db.get_value(doctype, name, "custom_biz_mode") or ""
        role_hint = row.supplier or ""

    elif doctype == "Purchase Receipt":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "status", "posting_date", "creation", "owner", "grand_total", "supplier"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = row.status or ""
        posting_date = str(row.posting_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.grand_total, 2)
        if _meta_has(doctype, "custom_biz_mode"):
            biz_mode = frappe.db.get_value(doctype, name, "custom_biz_mode") or ""
        role_hint = row.supplier or ""

    elif doctype == "Stock Entry":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "purpose", "posting_date", "creation", "owner", "total_outgoing_value", "total_amount"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = "Submitted" if docstatus == 1 else ("Cancelled" if docstatus == 2 else "Draft")
        posting_date = str(row.posting_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.total_outgoing_value or row.total_amount, 2)
        if _meta_has(doctype, "custom_biz_mode"):
            biz_mode = frappe.db.get_value(doctype, name, "custom_biz_mode") or ""
        role_hint = "自动领料出库" if row.purpose == "Material Issue" else (row.purpose or "")

    elif doctype == "Purchase Invoice":
        fields = ["company", "docstatus", "status", "posting_date", "bill_date", "bill_no", "creation", "owner", "grand_total", "outstanding_amount", "supplier"]
        if _meta_has(doctype, "custom_biz_mode"):
            fields.append("custom_biz_mode")
        if _meta_has(doctype, "custom_invoice_type"):
            fields.append("custom_invoice_type")
        row = frappe.db.get_value(doctype, name, fields, as_dict=True)
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = row.status or ""
        posting_date = str(row.posting_date or row.bill_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.grand_total, 2)
        outstanding = flt(row.outstanding_amount, 2)
        paid = max(0.0, flt(amount - outstanding, 2))
        biz_mode = row.get("custom_biz_mode") or ""
        inv_type = row.get("custom_invoice_type") or ""
        bill_no = (row.bill_no or "").strip()
        hints = [p for p in (inv_type, f"发票号 {bill_no}" if bill_no else "", row.supplier or "") if p]
        role_hint = " · ".join(hints[:2])

    elif doctype == "Reimbursement Request":
        fields = ["company", "docstatus", "posting_date", "creation", "owner", "title", "total_amount", "paid_amount", "outstanding_amount", "payment_status"]
        if _meta_has(doctype, "custom_biz_mode"):
            fields.append("custom_biz_mode")
        row = frappe.db.get_value(doctype, name, fields, as_dict=True)
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        posting_date = str(row.posting_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.total_amount, 2)
        outstanding = flt(row.outstanding_amount, 2)
        paid = max(0.0, flt(amount - outstanding, 2))
        status_str = row.payment_status or ("Submitted" if docstatus == 1 else "Draft")
        biz_mode = row.get("custom_biz_mode") or ""
        if biz_mode == "自办电汇" or "电汇" in (row.title or ""):
            dt_label = "电汇整算单"
        role_hint = row.title or ""

    elif doctype == "Payment Entry":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "status", "posting_date", "creation", "owner", "payment_type", "paid_from", "paid_to", "paid_amount", "mode_of_payment", "party"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = row.status or ""
        posting_date = str(row.posting_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.paid_amount, 2)
        paid = amount
        if _meta_has(doctype, "custom_biz_mode"):
            biz_mode = frappe.db.get_value(doctype, name, "custom_biz_mode") or ""
        target_acc = row.paid_to if row.payment_type == "Receive" else row.paid_from
        if target_acc:
            account_name = frappe.db.get_value("Account", target_acc, "account_name") or target_acc
        role_hint = " · ".join([p for p in (f"出账: {account_name}" if account_name else "", row.party or "") if p])

    elif doctype == "Journal Entry":
        row = frappe.db.get_value(
            doctype, name,
            ["company", "docstatus", "posting_date", "creation", "owner", "total_debit", "title", "user_remark"],
            as_dict=True,
        )
        if not row or (company and row.company != company):
            return None
        docstatus = int(row.docstatus or 0)
        status_str = "Submitted" if docstatus == 1 else ("Cancelled" if docstatus == 2 else "Draft")
        posting_date = str(row.posting_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.owner or ""
        amount = flt(row.total_debit, 2)
        paid = amount
        je_accs = frappe.db.sql(
            """
            SELECT a.account_name, a.account_type
            FROM `tabJournal Entry Account` jea
            INNER JOIN `tabAccount` a ON a.name = jea.account
            WHERE jea.parent = %s AND a.account_type IN ('Cash', 'Bank')
            ORDER BY jea.idx ASC LIMIT 1
            """,
            (name,),
            as_dict=True,
        )
        if je_accs:
            account_name = je_accs[0].account_name or ""
        role_hint = f"出账: {account_name}" if account_name else (row.title or row.user_remark or "")

    elif doctype == "Tax Invoice":
        row = frappe.db.get_value(
            doctype, name,
            [
                "company", "invoice_no", "issue_date", "creation", "imported_by", "owner",
                "payable_total", "invoice_grand_total", "seller_name", "display_summary",
                "business_status", "match_status", "invoice_type",
            ],
            as_dict=True,
        )
        if not row or (company and row.company and row.company != company):
            return None
        b_status = (row.business_status or "待录入").strip()
        m_status = (row.match_status or "").strip()
        docstatus = 2 if b_status == "已废弃" else (1 if b_status in ("已录入", "已对冲") else 0)
        status_str = "金额不符" if m_status == "金额不符" else b_status
        posting_date = str(row.issue_date or "")[:10]
        creation_str = str(row.creation or "")[:16]
        owner = row.imported_by or row.owner or ""
        amount = flt(row.payable_total if row.payable_total is not None else row.invoice_grand_total, 2)
        paid = amount if b_status == "已录入" else 0.0
        outstanding = 0.0 if b_status in ("已录入", "已对冲", "已废弃") else amount
        hints = [p for p in (f"销售方: {row.seller_name}" if row.seller_name else "", row.display_summary or "") if p]
        role_hint = " · ".join(hints)
    else:
        return None

    if (biz_mode == "月结补录" and doctype in ("Purchase Order", "Purchase Receipt")
            and status_str in ("To Bill", "Completed", "To Receive and Bill")
            and not monthly_purchase_access()["can_invoice"]):
        status_str = "Submitted"
    return {
        "doctype": doctype,
        "doctype_label": dt_label,
        "name": name,
        "stage_order": stage_cfg["order"],
        "docstatus": docstatus,
        "status": status_str or ("Draft" if docstatus == 0 else ("Cancelled" if docstatus == 2 else "Submitted")),
        "status_label": _resolve_trace_status_label(doctype, docstatus, status_str, outstanding, paid),
        "posting_date": posting_date,
        "date": posting_date,
        "creation": creation_str,
        "owner": owner,
        "owner_fullname": owner,
        "grand_total": amount,
        "amount": amount,
        "outstanding_amount": outstanding,
        "paid_amount": paid,
        "account_name": account_name,
        "biz_mode": biz_mode,
        "role_hint": role_hint,
    }


def build_document_traceability(doctype: str, name: str, root_doc=None) -> dict:
    """Build full upstream/downstream business lifecycle timeline and payment summary for any procurement/billing document."""
    if not root_doc and frappe.db.exists(doctype, name):
        root_doc = frappe.get_doc(doctype, name)
    company = getattr(root_doc, "company", None) if root_doc else None
    include_cancelled = bool(root_doc and int(getattr(root_doc, "docstatus", 0) or 0) == 2)
    can_read_tax_invoice = bool(
        frappe.db.table_exists("Tax Invoice") and frappe.has_permission("Tax Invoice", "read")
    )
    expand_rr_siblings = (doctype == "Reimbursement Request")

    from collections import deque

    visited: set[tuple[str, str]] = set()
    nodes_map: dict[tuple[str, str], dict] = {}
    cancelled_map: dict[tuple[str, str], dict] = {}
    linked_rr_names: list[str] = []
    queue = deque([(doctype, name)])
    max_nodes = 200 if expand_rr_siblings else 80

    def _enqueue(dt: str, nm: str | None):
        clean_nm = str(nm or "").strip()
        if not clean_nm or (dt, clean_nm) in visited or len(visited) >= max_nodes:
            return
        queue.append((dt, clean_nm))

    while queue and (len(nodes_map) + len(cancelled_map)) < max_nodes:
        cur_dt, cur_nm = queue.popleft()
        if (cur_dt, cur_nm) in visited:
            continue
        visited.add((cur_dt, cur_nm))

        meta = _fetch_trace_node_meta(cur_dt, cur_nm, company=company)
        if not meta:
            continue

        meta["is_current"] = (cur_dt == doctype and cur_nm == name)
        is_cancelled_other = meta["docstatus"] == 2 and not meta["is_current"] and not include_cancelled
        if is_cancelled_other:
            if cur_dt in ("Payment Entry", "Reimbursement Request", "Journal Entry"):
                cancelled_map[(cur_dt, cur_nm)] = meta
            else:
                continue
        else:
            nodes_map[(cur_dt, cur_nm)] = meta

        # Traverse linked neighbors across all procurement, tax invoice & payment stages
        if cur_dt == "Material Request":
            for po_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Order Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Order", po_n)
            for pr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Receipt Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Receipt", pr_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Order":
            for mr_n in frappe.db.sql_list("SELECT DISTINCT material_request FROM `tabPurchase Order Item` WHERE parent = %s AND material_request IS NOT NULL AND material_request != ''", (cur_nm,)):
                _enqueue("Material Request", mr_n)
            for pr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Receipt Item` WHERE purchase_order = %s", (cur_nm,)):
                _enqueue("Purchase Receipt", pr_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE purchase_order = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Receipt":
            for po_n in frappe.db.sql_list("SELECT DISTINCT purchase_order FROM `tabPurchase Receipt Item` WHERE parent = %s AND purchase_order IS NOT NULL AND purchase_order != ''", (cur_nm,)):
                _enqueue("Purchase Order", po_n)
            for mr_n in frappe.db.sql_list("SELECT DISTINCT material_request FROM `tabPurchase Receipt Item` WHERE parent = %s AND material_request IS NOT NULL AND material_request != ''", (cur_nm,)):
                _enqueue("Material Request", mr_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE purchase_receipt = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)
            for se_n in frappe.db.sql_list("SELECT name FROM `tabStock Entry` WHERE purchase_receipt_no = %s", (cur_nm,)):
                _enqueue("Stock Entry", se_n)

        elif cur_dt == "Stock Entry":
            pr_no = frappe.db.get_value("Stock Entry", cur_nm, "purchase_receipt_no")
            if pr_no:
                _enqueue("Purchase Receipt", pr_no)

        elif cur_dt == "Tax Invoice":
            ti_links = frappe.db.get_value(
                "Tax Invoice",
                cur_nm,
                ["matched_purchase_invoice", "offset_invoice"],
                as_dict=True,
            )
            if ti_links:
                if ti_links.matched_purchase_invoice:
                    _enqueue("Purchase Invoice", ti_links.matched_purchase_invoice)
                if ti_links.offset_invoice:
                    _enqueue("Tax Invoice", ti_links.offset_invoice)

        elif cur_dt == "Purchase Invoice":
            if can_read_tax_invoice:
                ti_names = frappe.db.sql_list(
                    """
                    SELECT name FROM `tabTax Invoice`
                    WHERE matched_purchase_invoice = %s
                      AND COALESCE(parse_warning, '') NOT LIKE '%%【购买方错误】%%'
                    ORDER BY issue_date DESC, creation DESC
                    """,
                    (cur_nm,),
                )
                if not ti_names:
                    pi_bill_no = frappe.db.get_value("Purchase Invoice", cur_nm, "bill_no")
                    clean_bill_no = str(pi_bill_no or "").strip()
                    if clean_bill_no and frappe.db.exists("Tax Invoice", clean_bill_no):
                        warn_val = frappe.db.get_value("Tax Invoice", clean_bill_no, "parse_warning") or ""
                        if "【购买方错误】" not in warn_val:
                            ti_names = [clean_bill_no]
                for ti_n in ti_names:
                    _enqueue("Tax Invoice", ti_n)
            for pr_n in frappe.db.sql_list("SELECT DISTINCT purchase_receipt FROM `tabPurchase Invoice Item` WHERE parent = %s AND purchase_receipt IS NOT NULL AND purchase_receipt != ''", (cur_nm,)):
                _enqueue("Purchase Receipt", pr_n)
            for po_n in frappe.db.sql_list("SELECT DISTINCT purchase_order FROM `tabPurchase Invoice Item` WHERE parent = %s AND purchase_order IS NOT NULL AND purchase_order != ''", (cur_nm,)):
                _enqueue("Purchase Order", po_n)
            for mr_n in frappe.db.sql_list("SELECT DISTINCT material_request FROM `tabPurchase Invoice Item` WHERE parent = %s AND material_request IS NOT NULL AND material_request != ''", (cur_nm,)):
                _enqueue("Material Request", mr_n)
            for rr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabReimbursement Invoice Item` WHERE source_pi = %s", (cur_nm,)):
                _enqueue("Reimbursement Request", rr_n)
            for pe_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPayment Entry Reference` WHERE reference_doctype = 'Purchase Invoice' AND reference_name = %s", (cur_nm,)):
                _enqueue("Payment Entry", pe_n)
            for je_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabJournal Entry Account` WHERE reference_type = 'Purchase Invoice' AND reference_name = %s", (cur_nm,)):
                _enqueue("Journal Entry", je_n)

        elif cur_dt == "Reimbursement Request":
            if expand_rr_siblings:
                for pi_n in frappe.db.sql_list("SELECT DISTINCT source_pi FROM `tabReimbursement Invoice Item` WHERE parent = %s AND source_pi IS NOT NULL AND source_pi != ''", (cur_nm,)):
                    _enqueue("Purchase Invoice", pi_n)
                for pe_n in frappe.db.sql_list("SELECT name FROM `tabPayment Entry` WHERE reference_no = %s", (cur_nm,)):
                    _enqueue("Payment Entry", pe_n)
            else:
                if cur_nm not in linked_rr_names:
                    linked_rr_names.append(cur_nm)
                for pe_n in frappe.db.sql_list(
                    """
                    SELECT pe.name FROM `tabPayment Entry` pe
                    WHERE pe.reference_no = %s
                      AND NOT EXISTS (
                          SELECT 1 FROM `tabPayment Entry Reference` per
                          WHERE per.parent = pe.name AND per.reference_doctype = 'Purchase Invoice'
                      )
                    """,
                    (cur_nm,),
                ):
                    _enqueue("Payment Entry", pe_n)
            for pe_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPayment Entry Reference` WHERE reference_doctype = 'Reimbursement Request' AND reference_name = %s", (cur_nm,)):
                _enqueue("Payment Entry", pe_n)
            for je_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabJournal Entry Account` WHERE reference_type = 'Reimbursement Request' AND reference_name = %s", (cur_nm,)):
                _enqueue("Journal Entry", je_n)
            for je_n in frappe.db.sql_list("SELECT name FROM `tabJournal Entry` WHERE cheque_no = %s", (cur_nm,)):
                _enqueue("Journal Entry", je_n)
            rr_amended = frappe.db.get_value("Reimbursement Request", cur_nm, "amended_from") if _meta_has("Reimbursement Request", "amended_from") else None
            if rr_amended:
                _enqueue("Reimbursement Request", rr_amended)
            if _meta_has("Reimbursement Request", "amended_from"):
                for next_rr in frappe.db.sql_list("SELECT name FROM `tabReimbursement Request` WHERE amended_from = %s", (cur_nm,)):
                    _enqueue("Reimbursement Request", next_rr)

        elif cur_dt == "Payment Entry":
            for ref in frappe.db.sql(
                "SELECT DISTINCT reference_doctype, reference_name FROM `tabPayment Entry Reference` WHERE parent = %s AND reference_doctype IN ('Purchase Invoice', 'Reimbursement Request')",
                (cur_nm,),
                as_dict=True,
            ):
                _enqueue(ref.reference_doctype, ref.reference_name)
            pe_links = frappe.db.get_value("Payment Entry", cur_nm, ["reference_no", "amended_from"], as_dict=True)
            if pe_links:
                ref_no = (pe_links.reference_no or "").strip()
                if ref_no and frappe.db.exists("Reimbursement Request", ref_no):
                    _enqueue("Reimbursement Request", ref_no)
                if pe_links.amended_from:
                    _enqueue("Payment Entry", pe_links.amended_from)
            for next_pe in frappe.db.sql_list("SELECT name FROM `tabPayment Entry` WHERE amended_from = %s", (cur_nm,)):
                _enqueue("Payment Entry", next_pe)

        elif cur_dt == "Journal Entry":
            for ref in frappe.db.sql(
                "SELECT DISTINCT reference_type, reference_name FROM `tabJournal Entry Account` WHERE parent = %s AND reference_type IN ('Purchase Invoice', 'Reimbursement Request')",
                (cur_nm,),
                as_dict=True,
            ):
                _enqueue(ref.reference_type, ref.reference_name)
            chk_no = (frappe.db.get_value("Journal Entry", cur_nm, "cheque_no") or "").strip()
            if chk_no and frappe.db.exists("Reimbursement Request", chk_no):
                _enqueue("Reimbursement Request", chk_no)

    all_nodes = list(nodes_map.values())
    cancelled_nodes = list(cancelled_map.values())
    owners = sorted({n["owner"] for n in (all_nodes + cancelled_nodes) if n.get("owner")})
    if owners:
        user_map = {}
        for u in frappe.get_all("User", filters={"name": ["in", owners]}, fields=["name", "full_name"]):
            user_map[u.name] = u.full_name or u.name
        for n in (all_nodes + cancelled_nodes):
            if n.get("owner"):
                n["owner_fullname"] = user_map.get(n["owner"], n["owner"])

    # Link cancelled nodes to their replacing amended document if one exists
    for cn in cancelled_nodes:
        if cn["doctype"] == "Payment Entry":
            rep = frappe.db.get_value("Payment Entry", {"amended_from": cn["name"], "docstatus": ["<", 2]}, "name")
            if rep:
                cn["replaced_by"] = rep
        elif cn["doctype"] == "Reimbursement Request" and _meta_has("Reimbursement Request", "amended_from"):
            rep = frappe.db.get_value("Reimbursement Request", {"amended_from": cn["name"], "docstatus": ["<", 2]}, "name")
            if rep:
                cn["replaced_by"] = rep

    all_nodes.sort(key=lambda n: (n["stage_order"], n["posting_date"] or "", n["creation"] or "", n["name"]))
    cancelled_nodes.sort(key=lambda n: (n["stage_order"], n["posting_date"] or "", n["creation"] or "", n["name"]))

    # Determine origin label
    has_mr = any(n["doctype"] == "Material Request" for n in all_nodes)
    has_po = any(n["doctype"] == "Purchase Order" for n in all_nodes)
    has_pr = any(n["doctype"] == "Purchase Receipt" for n in all_nodes)
    has_pi = any(n["doctype"] == "Purchase Invoice" for n in all_nodes)
    has_je = any(n["doctype"] == "Journal Entry" for n in all_nodes)
    biz_modes = {n.get("biz_mode") for n in all_nodes if n.get("biz_mode")}

    if has_mr:
        origin_label = "采购申请转采"
    elif "月结补录" in biz_modes:
        origin_label = "月结补录"
    elif "自办电汇" in biz_modes or "电汇申请" in biz_modes:
        origin_label = "自办电汇"
    elif has_po:
        origin_label = "直接采购订单"
    elif has_pr and "现金报销" in biz_modes:
        origin_label = "现金报销直采（含入库）"
    elif has_pr:
        origin_label = "直接采购入库"
    elif has_je and not has_pi:
        origin_label = "快捷记账 / 固定支出"
    elif "现金报销" in biz_modes:
        origin_label = "现金报销直采"
    else:
        origin_label = "独立单据"

    origin_node = all_nodes[0] if all_nodes else None
    current_stage = (_TRACE_STAGE_CONFIG.get(doctype) or {}).get("order", 50)
    linked_upstream = [n for n in all_nodes if not n["is_current"] and n["stage_order"] <= current_stage]
    linked_downstream = [n for n in all_nodes if not n["is_current"] and n["stage_order"] > current_stage]

    # Payment progress summary anchored to current document (or downstream invoices)
    cur_node = nodes_map.get((doctype, name))
    pe_je_nodes = [n for n in all_nodes if n["doctype"] in ("Payment Entry", "Journal Entry") and n["docstatus"] == 1]
    accounts_used = list(dict.fromkeys([n["account_name"] for n in pe_je_nodes if n.get("account_name")]))

    pay_total = 0.0
    pay_paid = 0.0
    pay_outstanding = 0.0
    pay_applicable = True

    if cur_node and doctype in ("Reimbursement Request", "Purchase Invoice"):
        pay_total = flt(cur_node["amount"], 2)
        pay_outstanding = flt(cur_node["outstanding_amount"], 2)
        pay_paid = max(0.0, flt(pay_total - pay_outstanding, 2))
    elif doctype in ("Payment Entry", "Journal Entry") and cur_node:
        pay_total = flt(cur_node["amount"], 2)
        pay_paid = pay_total if cur_node["docstatus"] == 1 else 0.0
        pay_outstanding = max(0.0, flt(pay_total - pay_paid, 2))
    else:
        pi_nodes = [n for n in all_nodes if n["doctype"] == "Purchase Invoice" and n["docstatus"] < 2]
        if pi_nodes:
            pay_total = flt(sum(n["amount"] for n in pi_nodes), 2)
            pay_outstanding = flt(sum(n["outstanding_amount"] for n in pi_nodes), 2)
            pay_paid = max(0.0, flt(pay_total - pay_outstanding, 2))
        elif cur_node and cur_node["amount"] > 0:
            pay_total = flt(cur_node["amount"], 2)
            pay_outstanding = pay_total
            pay_paid = 0.0
        else:
            pay_applicable = False

    if cur_node and cur_node["docstatus"] == 0:
        pay_status_label = "草稿未生效"
    elif cur_node and cur_node["docstatus"] == 2:
        pay_status_label = "已作废"
    elif not pay_applicable:
        pay_status_label = "待核算"
    elif pay_outstanding <= 0.01 and (pay_paid > 0 or pe_je_nodes):
        pay_status_label = "已结清"
    elif pay_paid > 0.01:
        pay_status_label = "部分付款"
    else:
        pay_status_label = "未付款"

    # Build sibling_bundles (for single-invoice / single-PE views) and rr_bundle_rows (for multi-invoice RR views)
    sibling_bundles: list[dict] = []
    if linked_rr_names:
        for rr_name in linked_rr_names:
            rr_pi_names = frappe.db.sql_list(
                """
                SELECT DISTINCT source_pi
                FROM `tabReimbursement Invoice Item`
                WHERE parent = %s AND source_pi IS NOT NULL AND source_pi != ''
                ORDER BY idx ASC
                """,
                (rr_name,),
            )
            visible = (permitted_document_names("Purchase Invoice", rr_pi_names)
                       if frappe.has_permission("Purchase Invoice", "read") else set())
            rr_pi_names = [name for name in rr_pi_names if name in visible]
            total_inv_cnt = len(rr_pi_names)
            rr_node = nodes_map.get(("Reimbursement Request", rr_name))
            if rr_node and total_inv_cnt > 1:
                rr_node["bundle_invoice_count"] = total_inv_cnt
                base_hint = rr_node.get("role_hint") or ""
                rr_node["role_hint"] = f"{base_hint} · 共 {total_inv_cnt} 张发票" if base_hint else f"共 {total_inv_cnt} 张发票"

            sibling_pis = [p for p in rr_pi_names if ("Purchase Invoice", p) not in nodes_map]
            if not sibling_pis:
                continue

            pi_rows = frappe.get_all(
                "Purchase Invoice",
                filters={"name": ["in", sibling_pis]},
                fields=["name", "bill_no", "supplier", "posting_date", "grand_total", "outstanding_amount", "docstatus", "status"],
            )
            pi_by_name = {r.name: r for r in pi_rows}
            ti_by_pi: dict[str, dict] = {}
            if can_read_tax_invoice:
                for tr in frappe.get_all(
                    "Tax Invoice",
                    filters={"matched_purchase_invoice": ["in", sibling_pis]},
                    fields=["name", "invoice_no", "matched_purchase_invoice", "seller_name", "display_summary", "payable_total", "business_status"],
                    order_by="issue_date desc",
                ):
                    if tr.matched_purchase_invoice and tr.matched_purchase_invoice not in ti_by_pi:
                        ti_by_pi[tr.matched_purchase_invoice] = tr

            sibling_items = []
            sibling_total = 0.0
            for sp_name in sibling_pis:
                pr_doc = pi_by_name.get(sp_name)
                if not pr_doc or int(pr_doc.docstatus or 0) == 2:
                    continue
                ti_doc = ti_by_pi.get(sp_name)
                amt = flt(pr_doc.grand_total, 2)
                sibling_total = flt(sibling_total + amt, 2)
                out_amt = flt(pr_doc.outstanding_amount, 2)
                paid_amt = max(0.0, flt(amt - out_amt, 2))
                sibling_items.append({
                    "doctype": "Purchase Invoice",
                    "name": sp_name,
                    "bill_no": (pr_doc.bill_no or "").strip(),
                    "supplier": pr_doc.supplier or "",
                    "posting_date": str(pr_doc.posting_date or "")[:10],
                    "amount": amt,
                    "docstatus": int(pr_doc.docstatus or 0),
                    "status_label": _resolve_trace_status_label("Purchase Invoice", int(pr_doc.docstatus or 0), pr_doc.status, out_amt, paid_amt),
                    "tax_invoice_no": ti_doc.name if ti_doc else "",
                    "seller_name": (ti_doc.seller_name or "") if ti_doc else "",
                    "display_summary": (ti_doc.display_summary or "") if ti_doc else "",
                })

            if sibling_items:
                sibling_bundles.append({
                    "rr_name": rr_name,
                    "rr_title": (rr_node or {}).get("role_hint") or rr_name,
                    "rr_total_amount": flt((rr_node or {}).get("amount"), 2),
                    "total_invoice_count": total_inv_cnt,
                    "sibling_count": len(sibling_items),
                    "sibling_total_amount": sibling_total,
                    "items": sibling_items,
                })

    rr_bundle_rows: list[dict] = []
    compact_multi_invoice = False
    if expand_rr_siblings:
        rr_pi_nodes = [n for n in all_nodes if n["doctype"] == "Purchase Invoice" and n["docstatus"] < 2]
        if len(rr_pi_nodes) > 4:
            compact_multi_invoice = True
            pi_order = frappe.db.sql_list(
                """
                SELECT DISTINCT source_pi
                FROM `tabReimbursement Invoice Item`
                WHERE parent = %s AND source_pi IS NOT NULL AND source_pi != ''
                ORDER BY idx ASC
                """,
                (name,),
            )
            pi_node_map = {n["name"]: n for n in rr_pi_nodes}
            ti_node_by_pi: dict[str, dict] = {}
            if can_read_tax_invoice:
                ti_nodes = {n["name"]: n for n in all_nodes if n["doctype"] == "Tax Invoice"}
                if ti_nodes:
                    for tr in frappe.get_all(
                        "Tax Invoice",
                        filters={"name": ["in", list(ti_nodes.keys())]},
                        fields=["name", "matched_purchase_invoice", "seller_name", "display_summary"],
                    ):
                        if tr.matched_purchase_invoice and tr.matched_purchase_invoice not in ti_node_by_pi:
                            n_copy = dict(ti_nodes[tr.name])
                            n_copy["seller_name"] = tr.seller_name or ""
                            n_copy["display_summary"] = tr.display_summary or ""
                            ti_node_by_pi[tr.matched_purchase_invoice] = n_copy

            pe_by_pi: dict[str, list[dict]] = {}
            pe_node_map = {n["name"]: n for n in all_nodes if n["doctype"] == "Payment Entry" and n["docstatus"] < 2}
            if pi_order and pe_node_map:
                for ref in frappe.get_all(
                    "Payment Entry Reference",
                    filters={
                        "reference_doctype": "Purchase Invoice",
                        "reference_name": ["in", pi_order],
                        "parent": ["in", list(pe_node_map.keys())],
                    },
                    fields=["parent", "reference_name", "allocated_amount"],
                ):
                    pe_n = pe_node_map.get(ref.parent)
                    if pe_n:
                        pe_by_pi.setdefault(ref.reference_name, []).append({
                            "doctype": "Payment Entry",
                            "name": pe_n["name"],
                            "amount": flt(ref.allocated_amount or pe_n["amount"], 2),
                            "status_label": pe_n["status_label"],
                        })

            for pi_nm in pi_order:
                pi_n = pi_node_map.get(pi_nm)
                if not pi_n:
                    continue
                ti_n = ti_node_by_pi.get(pi_nm)
                rr_bundle_rows.append({
                    "pi_name": pi_nm,
                    "pi_status_label": pi_n["status_label"],
                    "pi_docstatus": pi_n["docstatus"],
                    "amount": pi_n["amount"],
                    "role_hint": pi_n.get("role_hint") or "",
                    "tax_invoice_no": ti_n["name"] if ti_n else "",
                    "ti_status_label": ti_n["status_label"] if ti_n else "",
                    "seller_name": ti_n.get("seller_name", "") if ti_n else "",
                    "display_summary": ti_n.get("display_summary", "") if ti_n else "",
                    "payment_entries": pe_by_pi.get(pi_nm, []),
                })

            # Keep non-per-PI-bundle nodes in main timeline (RR itself + direct RR-level payments + upstream MR/PO/PR)
            bundled_pi_set = {r["pi_name"] for r in rr_bundle_rows}
            bundled_ti_set = {r["tax_invoice_no"] for r in rr_bundle_rows if r.get("tax_invoice_no")}
            bundled_pe_set = {pe["name"] for r in rr_bundle_rows for pe in (r.get("payment_entries") or [])}
            all_nodes = [
                n for n in all_nodes
                if not (
                    (n["doctype"] == "Purchase Invoice" and n["name"] in bundled_pi_set)
                    or (n["doctype"] == "Tax Invoice" and n["name"] in bundled_ti_set)
                    or (n["doctype"] == "Payment Entry" and n["name"] in bundled_pe_set)
                )
            ]

    return {
        "linked_upstream": linked_upstream,
        "linked_downstream": linked_downstream,
        "flow_trace": {
            "origin_label": origin_label,
            "origin_doc": {
                "doctype": origin_node["doctype"],
                "doctype_label": origin_node["doctype_label"],
                "name": origin_node["name"],
                "posting_date": origin_node["posting_date"],
                "creation": origin_node["creation"],
                "owner_fullname": origin_node["owner_fullname"],
            } if origin_node else None,
            "payment_summary": {
                "applicable": pay_applicable,
                "total_amount": pay_total,
                "paid_amount": pay_paid,
                "outstanding_amount": pay_outstanding,
                "payment_status_label": pay_status_label,
                "payment_count": len(pe_je_nodes),
                "accounts_used": accounts_used,
            },
            "nodes": all_nodes,
            "cancelled_history": cancelled_nodes,
            "sibling_bundles": sibling_bundles,
            "compact_multi_invoice": compact_multi_invoice,
            "rr_bundle_rows": rr_bundle_rows,
        },
    }


@frappe.whitelist()
def get_document_details(doctype: str, name: str) -> dict:
    """Retrieve full structured document metadata, line items, and upstream/downstream flow for quick view dialog."""
    if doctype not in ALLOWED_PROCUREMENT_DOCTYPES:
        frappe.throw(_("不支持的单据类型：{0}").format(doctype))

    if not frappe.db.exists(doctype, name):
        frappe.throw(_("单据不存在：{0} {1}").format(doctype, name))

    doc = frappe.get_doc(doctype, name)
    if doctype == "Tax Invoice":
        assert_module_access("tax_invoice", "read", doc.company)
        assert_doctype_permission("Tax Invoice", "read", doc)
        trace = build_document_traceability("Tax Invoice", doc.name, root_doc=doc)
        items_out = []
        for idx, it in enumerate(getattr(doc, "items", []) or [], 1):
            items_out.append({
                "idx": idx,
                "line_type": it.get("line_type") or "商品",
                "item_name": it.get("item_name") or "-",
                "specification": it.get("specification") or "-",
                "uom": it.get("uom") or "-",
                "qty": flt(it.get("qty")) if it.get("qty") is not None else None,
                "unit_price": flt(it.get("unit_price"), 2) if it.get("unit_price") else 0.0,
                "amount_without_tax": flt(it.get("amount_without_tax"), 2),
                "tax_rate": flt(it.get("tax_rate"), 2),
                "tax_rate_label": it.get("tax_rate_label") or "",
                "tax_amount": flt(it.get("tax_amount"), 2),
                "line_total": flt(it.get("line_total"), 2),
                "plate_number": it.get("plate_number") or "",
                "pass_start_date": str(it.get("pass_start_date") or ""),
                "pass_end_date": str(it.get("pass_end_date") or ""),
            })
        owner_fullname = frappe.db.get_value("User", doc.owner, "full_name") or doc.owner or ""
        modified_by = doc.get("modified_by") or doc.owner or ""
        modified_by_fullname = frappe.db.get_value("User", modified_by, "full_name") or modified_by or ""
        return {
            "doctype": "Tax Invoice",
            "name": doc.name,
            "company": doc.company or "",
            "docstatus": 2 if doc.business_status == "已废弃" else (1 if doc.business_status in ("已录入", "已对冲") else 0),
            "status": doc.business_status or "待录入",
            "date": str(doc.issue_date or "")[:10],
            "invoice_no": doc.invoice_no or doc.name,
            "issue_date": str(doc.issue_date or "")[:10],
            "invoice_type": doc.invoice_type or "",
            "seller_name": doc.seller_name or "",
            "seller_tax_id": doc.seller_tax_id or "",
            "buyer_name": doc.buyer_name or "",
            "buyer_tax_id": doc.buyer_tax_id or "",
            "drawer": doc.drawer or "",
            "amount_without_tax": flt(doc.amount_without_tax, 2),
            "tax_amount": flt(doc.tax_amount, 2),
            "invoice_grand_total": flt(doc.invoice_grand_total, 2),
            "remark_total": flt(doc.remark_total, 2),
            "payable_total": flt(doc.payable_total if doc.payable_total is not None else doc.invoice_grand_total, 2),
            "grand_total": flt(doc.payable_total if doc.payable_total is not None else doc.invoice_grand_total, 2),
            "business_status": doc.business_status or "待录入",
            "match_status": doc.match_status or "未匹配",
            "matched_purchase_invoice": doc.matched_purchase_invoice or "",
            "offset_invoice": doc.offset_invoice or "",
            "offset_note": doc.offset_note or "",
            "abandoned_reason": doc.abandoned_reason or "",
            "abandoned_note": doc.abandoned_note or "",
            "parse_status": doc.parse_status or "",
            "parse_warning": doc.parse_warning or "",
            "remark": doc.remark or "",
            "invoice_pdf": "" if doc.pdf_removed else (doc.invoice_pdf or ""),
            "pdf_removed": int(doc.pdf_removed or 0),
            "creation": str(doc.creation or "")[:16],
            "modified": str(doc.modified or "")[:16],
            "owner": doc.owner,
            "owner_fullname": owner_fullname,
            "modified_by": modified_by,
            "modified_by_fullname": modified_by_fullname,
            "items": items_out,
            "linked_upstream": trace["linked_upstream"],
            "linked_downstream": trace["linked_downstream"],
            "flow_trace": trace["flow_trace"],
            "can_write": False,
            "can_delete": False,
            "can_cancel": False,
            "can_quick_edit": False,
        }

    assert_company_access(doc.company)
    if not frappe.has_permission(doctype, "read", doc):
        frappe.throw(_("您没有查看该单据的权限。"), frappe.PermissionError)

    status_str = doc.get("status") or ("Draft" if doc.docstatus == 0 else ("Submitted" if doc.docstatus == 1 else "Cancelled"))
    date_str = str(doc.get("transaction_date") or doc.get("posting_date") or doc.get("bill_date") or doc.creation)[:10]

    # Extract items
    items = []
    total_qty = 0.0
    total_amount = 0.0

    child_field = "items" if hasattr(doc, "items") else ("invoice_items" if hasattr(doc, "invoice_items") else "")
    raw_children = getattr(doc, child_field, []) if child_field else []

    item_codes = list({it.get("item_code") for it in raw_children if it.get("item_code")})
    item_spec_map = {}
    item_uom_map = {}

    # 整算单明细本身不存物料代码（Reimbursement Invoice Item 没有 item_code 字段），
    # 物料代码/规格必须回到来源采购发票明细行去取，否则详情抽屉里「物料代码」永远是空的。
    rr_source_item_map: dict[str, dict] = {}
    if doctype == "Reimbursement Request":
        src_item_names = list({
            it.get("source_pi_item") for it in raw_children if it.get("source_pi_item")
        })
        if src_item_names:
            for src in frappe.get_all(
                "Purchase Invoice Item",
                filters={"name": ["in", src_item_names]},
                fields=["name", "item_code", "item_name", "custom_spec_model"],
            ):
                rr_source_item_map[src.name] = src
        item_codes = list(
            {it.get("item_code") for it in raw_children if it.get("item_code")}
            | {v.get("item_code") for v in rr_source_item_map.values() if v.get("item_code")}
        )
    if item_codes:
        item_rows = frappe.get_all(
            "Item",
            filters={"name": ["in", item_codes]},
            fields=["name", "custom_guige_xinghao", "stock_uom"],
        )
        for ir in item_rows:
            if ir.get("custom_guige_xinghao"):
                clean_spec = frappe.utils.strip_html(ir.custom_guige_xinghao).strip()
                if clean_spec:
                    item_spec_map[ir.name] = clean_spec
            if ir.get("stock_uom"):
                item_uom_map[ir.name] = ir.stock_uom

    is_pi_zero_tax_inclusive = (
        doctype == "Purchase Invoice"
        and flt(doc.get("total_taxes_and_charges")) <= 0.0001
        and flt(doc.get("grand_total")) <= flt(doc.get("total")) + 0.01
    )
    is_pi_tax_excluded = (
        doctype == "Purchase Invoice"
        and flt(doc.get("total_taxes_and_charges")) > 0.0001
    )

    for idx, it in enumerate(raw_children, 1):
        q = flt(it.get("qty") or 1.0, 4)
        r = flt(it.get("rate") or 0.0, 9)
        amt = flt(it.get("amount"), 2) if (it.get("amount") is not None and it.get("amount") != "") else flt(q * r, 2)
        raw_tr = it.get("custom_tax_rate") if it.get("custom_tax_rate") is not None else it.get("tax_rate")
        tax_rate = flt(raw_tr, 2) if (raw_tr is not None and raw_tr != "") else 0.0
        raw_ta = it.get("custom_tax_amount") if it.get("custom_tax_amount") is not None else it.get("tax_amount")
        tax_amt = flt(raw_ta, 2) if (raw_ta is not None and raw_ta != "") else 0.0
        raw_tot = it.get("custom_total_amount") if it.get("custom_total_amount") is not None else it.get("total_amount")
        raw_gross = it.get("custom_gross_amount")

        if is_pi_zero_tax_inclusive:
            tot = amt
            gross_amount = amt
            gross_rate = r
        elif is_pi_tax_excluded:
            tot = flt(raw_tot, 2) if flt(raw_tot) > 0 else flt(amt + tax_amt, 2)
            gross_amount = (
                flt(raw_gross, 2)
                if (flt(raw_gross) > 0 and flt(raw_gross) >= amt + tax_amt - 0.02)
                else tot
            )
            raw_gr = flt(it.get("custom_gross_rate"), 9)
            gross_rate = (
                raw_gr
                if (raw_gr > 0 and abs(flt(q * raw_gr, 2) - gross_amount) <= 0.05)
                else (flt(gross_amount / q, 9) if q > 0 else r)
            )
        else:
            tot = flt(raw_tot, 2) if (raw_tot is not None and raw_tot != "" and flt(raw_tot) > 0) else flt(amt + tax_amt, 2)
            gross_amount = flt(raw_gross, 2) if (raw_gross is not None and raw_gross != "" and flt(raw_gross) > 0) else tot
            raw_gr = flt(it.get("custom_gross_rate"), 9)
            gross_rate = raw_gr if raw_gr > 0 else (flt(gross_amount / q, 9) if q > 0 and gross_amount > 0 else r)

        total_qty += q
        total_amount += (tot if tot > 0 else amt)

        custom_spec, remarks = extract_spec_and_remarks(it)
        src_item = rr_source_item_map.get(it.get("source_pi_item") or "") or {}
        line_item_code = it.get("item_code") or src_item.get("item_code") or ""
        if not custom_spec and src_item.get("custom_spec_model"):
            custom_spec = frappe.utils.strip_html(src_item.get("custom_spec_model")).strip()
        if not custom_spec and line_item_code in item_spec_map:
            custom_spec = item_spec_map[line_item_code]

        ordered_q = 0.0
        pending_q = q
        if doctype == "Material Request":
            cf = flt(it.get("conversion_factor")) or 1.0
            ordered_q = flt(it.get("ordered_qty") or 0.0) / cf
            stock_q = flt(it.get("stock_qty") or 0.0)
            pending_stock_q = max(stock_q - flt(it.get("ordered_qty") or 0.0), 0.0)
            pending_q = pending_stock_q / cf

        items.append({
            "idx": idx,
            "name": it.get("name") or "",
            "item_code": line_item_code,
            "item_name": it.get("item_name") or src_item.get("item_name") or line_item_code or "",
            "spec": custom_spec,
            "custom_spec_model": custom_spec,
            "custom_guige_xinghao": custom_spec,
            "custom_line_remark": remarks,
            "remarks": remarks,
            "description": remarks,
            "material_request": it.get("material_request") or "",
            "material_request_item": it.get("material_request_item") or "",
            "purchase_order": it.get("purchase_order") or "",
            "purchase_order_item": it.get("purchase_order_item") or it.get("po_detail") or "",
            "purchase_receipt": it.get("purchase_receipt") or "",
            "pr_detail": it.get("pr_detail") or "",
            "item_group": it.get("item_group") or "",
            "uom": it.get("uom") or it.get("stock_uom") or item_uom_map.get(it.get("item_code")) or "个",
            "qty": q,
            "ordered_qty": flt(ordered_q, 2),
            "pending_qty": flt(pending_q, 2),
            "rate": r,
            "amount": amt,
            "tax_rate": tax_rate,
            "tax_amount": tax_amt,
            "total_amount": tot,
            "gross_rate": gross_rate,
            "gross_amount": gross_amount,
            "warehouse": it.get("warehouse") or "",
            "schedule_date": str(it.get("schedule_date") or "") if it.get("schedule_date") else "",
        })

    if doctype == "Payment Entry" and not items:
        for ref in getattr(doc, "references", []) or []:
            amt = flt(ref.get("allocated_amount") or ref.get("total_amount") or 0.0, 2)
            items.append({
                "idx": ref.get("idx") or len(items) + 1,
                "item_code": ref.get("reference_doctype") or "",
                "item_name": f"{ref.get('reference_doctype') or ''}: {ref.get('reference_name') or ''}",
                "spec": f"出账科目: {frappe.db.get_value('Account', doc.get('paid_from'), 'account_name') or doc.get('paid_from') or '-'}",
                "uom": "笔",
                "qty": 1.0,
                "rate": amt,
                "amount": amt,
                "tax_rate": 0.0,
                "tax_amount": 0.0,
                "total_amount": amt,
                "description": doc.get("remarks") or "",
            })
        total_qty = float(len(items) or 1)
        total_amount = flt(doc.get("paid_amount") or total_amount, 2)
    elif doctype == "Journal Entry" and not items:
        for acc_row in getattr(doc, "accounts", []) or []:
            dr = flt(acc_row.get("debit_in_account_currency") or 0.0, 2)
            cr = flt(acc_row.get("credit_in_account_currency") or 0.0, 2)
            amt = dr if dr > 0 else cr
            acc_label = frappe.db.get_value("Account", acc_row.get("account"), "account_name") or acc_row.get("account") or ""
            items.append({
                "idx": acc_row.get("idx") or len(items) + 1,
                "item_code": "借方" if dr > 0 else "贷方",
                "item_name": acc_label,
                "spec": acc_row.get("reference_name") or "-",
                "uom": "笔",
                "qty": 1.0,
                "rate": amt,
                "amount": amt,
                "tax_rate": 0.0,
                "tax_amount": 0.0,
                "total_amount": amt,
                "description": acc_row.get("user_remark") or doc.get("user_remark") or "",
            })
        total_qty = float(len(items) or 1)
        total_amount = flt(doc.get("total_debit") or total_amount, 2)

    # Flow traceability links (full recursive chain + origin + payment progress)
    trace = build_document_traceability(doctype, name, root_doc=doc)
    linked_upstream = trace["linked_upstream"]
    linked_downstream = trace["linked_downstream"]

    is_draft = cint(doc.docstatus) == 0
    can_write = frappe.has_permission(doctype, "write", doc)
    can_cancel = frappe.has_permission(doctype, "cancel", doc) if doc.docstatus == 1 else True
    has_del_perm = bool(frappe.has_permission(doctype, "delete", doc))
    can_delete = bool(has_del_perm and not linked_downstream)
    can_quick_edit = False
    if doctype in ("Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice") and not linked_downstream and can_write:
        if is_draft or (doc.docstatus == 1 and can_cancel and flt(doc.get("paid_amount") or 0.0) <= 0.0001):
            can_quick_edit = True

    owner_fullname = frappe.db.get_value("User", doc.owner, "full_name") or doc.owner or ""
    modified_by = doc.get("modified_by") or doc.owner or ""
    modified_by_fullname = frappe.db.get_value("User", modified_by, "full_name") or modified_by or ""
    creation_str = str(doc.creation or "")[:16]
    modified_str = str(doc.modified or "")[:16]

    pe_extra = {}
    if doctype == "Payment Entry":
        paid_from_name = frappe.db.get_value("Account", doc.get("paid_from"), "account_name") if doc.get("paid_from") else ""
        pe_refs = []
        for ref in getattr(doc, "references", []) or []:
            ref_dt = ref.get("reference_doctype") or ""
            ref_nm = ref.get("reference_name") or ""
            ref_dt_label = (_TRACE_STAGE_CONFIG.get(ref_dt) or {}).get("label", ref_dt)
            bill_no = frappe.db.get_value("Purchase Invoice", ref_nm, "bill_no") if ref_dt == "Purchase Invoice" and ref_nm else ""
            pe_refs.append({
                "idx": ref.get("idx") or (len(pe_refs) + 1),
                "reference_doctype": ref_dt,
                "reference_doctype_label": ref_dt_label,
                "reference_name": ref_nm,
                "bill_no": bill_no or "",
                "total_amount": flt(ref.get("total_amount"), 2),
                "outstanding_amount": flt(ref.get("outstanding_amount"), 2),
                "allocated_amount": flt(ref.get("allocated_amount"), 2),
            })
        has_pe_create = frappe.has_permission("Payment Entry", "create")
        has_pe_submit = frappe.has_permission("Payment Entry", "submit")
        has_pe_cancel = frappe.has_permission("Payment Entry", "cancel", doc)
        already_amended = bool(
            doc.docstatus == 2
            and frappe.db.exists("Payment Entry", {"amended_from": doc.name, "docstatus": ["<", 2]})
        )
        pe_extra = {
            "paid_from": doc.get("paid_from") or "",
            "paid_from_name": paid_from_name or doc.get("paid_from") or "",
            "mode_of_payment": doc.get("mode_of_payment") or "",
            "reference_no": doc.get("reference_no") or "",
            "reference_date": str(doc.get("reference_date") or ""),
            "remarks": doc.get("remarks") or "",
            "paid_amount": flt(doc.get("paid_amount"), 2),
            "amended_from": doc.get("amended_from") or "",
            "can_cancel_pe": bool(doc.docstatus == 1 and has_pe_cancel),
            "can_amend_pe": bool(
                has_pe_create
                and has_pe_submit
                and ((doc.docstatus == 1 and has_pe_cancel) or (doc.docstatus == 2 and not already_amended))
            ),
            "pe_references": pe_refs,
        }

    company_abbr = (frappe.db.get_value("Company", doc.company, "abbr") or "").strip() if doc.get("company") else ""
    monthly_source = doctype in ("Purchase Order", "Purchase Receipt") and doc.get("custom_biz_mode") == "月结补录"
    can_invoice = bool(doctype in ("Purchase Order", "Purchase Receipt") and (
        monthly_purchase_access()["can_invoice"] if monthly_source else
        all(frappe.has_permission("Purchase Invoice", op) for op in ("create", "submit"))
    ))
    payload = {
        "doctype": doctype,
        "name": name,
        "company": doc.company,
        "company_abbr": company_abbr,
        "docstatus": doc.docstatus,
        "status": status_str,
        "date": date_str,
        "creation": creation_str,
        "modified": modified_str,
        "schedule_date": str(doc.get("schedule_date") or ""),
        "owner": doc.owner,
        "owner_fullname": owner_fullname,
        "modified_by": modified_by,
        "modified_by_fullname": modified_by_fullname,
        "supplier": doc.get("supplier") or doc.get("party_name") or doc.get("party") or "",
        "department": doc.get("department") or "",
        "bill_no": doc.get("bill_no") or "",
        "bill_date": str(doc.get("bill_date") or ""),
        "posting_date": str(doc.get("posting_date") or doc.get("transaction_date") or ""),
        "custom_no_invoice_supplier": cint(doc.get("custom_no_invoice_supplier") or 0),
        "custom_invoice_type": doc.get("custom_invoice_type") or "",
        "per_received": flt(doc.get("per_received") or 0.0, 2),
        "per_billed": flt(doc.get("per_billed") or 0.0, 2),
        "total": flt(doc.get("total") or 0.0, 2),
        "net_total": flt(doc.get("net_total") or doc.get("total") or 0.0, 2),
        "total_taxes_and_charges": flt(doc.get("total_taxes_and_charges") or 0.0, 2),
        "rounded_total": flt(doc.get("rounded_total") or doc.get("grand_total") or 0.0, 2),
        "grand_total": flt(doc.get("grand_total") or doc.get("paid_amount") or doc.get("total_debit") or total_amount, 2),
        "total_qty": flt(total_qty, 2),
        "currency": doc.get("currency") or "CNY",
        "custom_doc_details": doc.get("custom_doc_details") or "",
        "print_count": cint(doc.get("print_count") or 0),
        "last_printed_by": doc.get("last_printed_by") or "",
        "last_printed_by_fullname": (
            frappe.db.get_value("User", doc.get("last_printed_by"), "full_name") or doc.get("last_printed_by") or ""
        ) if doc.get("last_printed_by") else "",
        "last_printed_at": str(doc.get("last_printed_at") or "")[:16],
        "can_print": bool(frappe.has_permission(doctype, "print", doc)),
        "items": items,
        "linked_upstream": linked_upstream,
        "linked_downstream": linked_downstream,
        "flow_trace": trace["flow_trace"],
        "can_write": can_write,
        "can_invoice_source": can_invoice,
        "can_quick_no_invoice": bool(doctype == "Purchase Receipt" and can_write and can_invoice),
        "can_delete": can_delete,
        "can_cancel": can_cancel,
        "can_quick_edit": can_quick_edit,
        **pe_extra,
    }
    if monthly_source and not can_invoice:
        for field in ("per_billed", "custom_no_invoice_supplier", "custom_invoice_type", "bill_no", "bill_date"):
            payload.pop(field, None)
        if payload["docstatus"] == 1 and payload["status"] in ("To Bill", "Completed", "To Receive and Bill"):
            payload["status"] = "Submitted"
    return payload


@frappe.whitelist()
def get_document_audit_timeline(doctype: str, name: str) -> dict:
    """Return chronological lifecycle milestones and change audit logs for a given document."""
    if not frappe.db.exists(doctype, name):
        frappe.throw(_("单据 {0} 不存在").format(name))

    doc = frappe.get_doc(doctype, name)
    assert_company_access(doc.company)
    if not frappe.has_permission(doctype, "read", doc):
        frappe.throw(_("您没有查看该单据操作履历的权限。"), frappe.PermissionError)

    owner_name = frappe.db.get_value("User", doc.owner, "full_name") or doc.owner or "-"
    modifier_name = frappe.db.get_value("User", doc.modified_by, "full_name") or doc.modified_by or "-"

    timeline = []

    # 1. 节点一：创建草稿 (Creation)
    timeline.append({
        "node_type": "create",
        "action": "创建草稿",
        "user": doc.owner,
        "user_fullname": owner_name,
        "timestamp": str(doc.creation or "")[:16],
        "summary": _("初始化建立单据草稿"),
        "docstatus": 0,
    })

    # 2. 从 tabComment 中提取原生生命周期与就地修改记录
    comments = frappe.db.sql("""
        SELECT name, comment_type, content, owner, creation
        FROM `tabComment`
        WHERE reference_doctype = %s AND reference_name = %s
          AND comment_type IN ('Created', 'Submitted', 'Cancelled', 'Edit', 'Comment', 'Workflow')
        ORDER BY creation ASC
    """, (doctype, name), as_dict=True)

    has_submitted_comment = False
    redact_commercial_edits = not bool(can_view_procurement_commercial_info())
    for c in comments:
        c_user = frappe.db.get_value("User", c.owner, "full_name") or c.owner or "-"
        c_time = str(c.creation or "")[:16]
        c_type = c.comment_type
        c_content = (c.content or "").strip()

        if c_type == "Submitted":
            has_submitted_comment = True
            timeline.append({
                "node_type": "submit",
                "action": "审核生效",
                "user": c.owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": _("单据已正式过账并生效"),
                "docstatus": 1,
            })
        elif c_type == "Cancelled":
            summary = (
                _("单据已被冲销作废")
                if (redact_commercial_edits and _is_commercial_timeline_text(c_content))
                else (c_content or _("单据已被冲销作废"))
            )
            timeline.append({
                "node_type": "cancel",
                "action": "冲销撤单",
                "user": c.owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": summary,
                "docstatus": 2,
            })
        elif c_type == "Edit" or "就地修改" in c_content:
            if redact_commercial_edits and _is_commercial_timeline_text(c_content):
                continue
            timeline.append({
                "node_type": "edit",
                "action": "单据修改",
                "user": c.owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": c_content or _("单据明细与参数已更新"),
                "docstatus": doc.docstatus,
            })
        elif c_type in ("Comment", "Workflow") and c_content:
            if redact_commercial_edits and _is_commercial_timeline_text(c_content):
                continue
            if not c_content.startswith("<div"):
                timeline.append({
                    "node_type": "comment",
                    "action": "操作备注",
                    "user": c.owner,
                    "user_fullname": c_user,
                    "timestamp": c_time,
                    "summary": c_content,
                    "docstatus": doc.docstatus,
                })

    # 3. 兜底补全：若已过账但无原生 Submitted comment
    if doc.docstatus >= 1 and not has_submitted_comment:
        timeline.append({
            "node_type": "submit",
            "action": "审核生效",
            "user": doc.modified_by,
            "user_fullname": modifier_name,
            "timestamp": str(doc.modified or "")[:16],
            "summary": _("单据已正式过账生效"),
            "docstatus": 1,
        })

    # 4. 兜底补全：若单据有修改且 timeline 尚无 edit 节点
    creation_ts = str(doc.creation or "")[:16]
    modified_ts = str(doc.modified or "")[:16]
    has_edit_node = any(node["node_type"] == "edit" for node in timeline)
    if creation_ts != modified_ts and not has_edit_node:
        timeline.append({
            "node_type": "edit",
            "action": "最后维护",
            "user": doc.modified_by,
            "user_fullname": modifier_name,
            "timestamp": modified_ts,
            "summary": _("单据数据内容经确认更新"),
            "docstatus": doc.docstatus,
        })

    timeline.sort(key=lambda x: str(x.get("timestamp") or ""))

    return {
        "success": True,
        "doctype": doctype,
        "name": name,
        "company": doc.company,
        "docstatus": doc.docstatus,
        "owner": doc.owner,
        "owner_fullname": owner_name,
        "creation": str(doc.creation or "")[:16],
        "modified_by": doc.modified_by,
        "modified_by_fullname": modifier_name,
        "modified": str(doc.modified or "")[:16],
        "timeline": timeline,
    }


@frappe.whitelist()
def preview_document_cascade_deletion(doctype: str, name: str) -> dict:
    """Analyze downstream dependency tree and verify delete permissions for a procurement document."""
    if doctype not in ALLOWED_PROCUREMENT_DOCTYPES:
        frappe.throw(_("不支持的单据类型：{0}").format(doctype))

    if not frappe.db.exists(doctype, name):
        frappe.throw(_("单据不存在：{0} {1}").format(doctype, name))

    root_doc = frappe.get_doc(doctype, name)
    assert_company_access(root_doc.company)
    if not frappe.has_permission(doctype, "read", root_doc):
        frappe.throw(_("您没有查看单据【{0}】的权限。").format(name), frappe.PermissionError)

    # Collect all downstream documents
    tree_docs: list[tuple[str, str]] = []  # List of (doctype, name) in forward order
    visited = set()

    def trace_downstream(cur_dt: str, cur_nm: str):
        key = (cur_dt, cur_nm)
        if key in visited:
            return
        visited.add(key)
        tree_docs.append(key)

        if cur_dt == "Material Request":
            pos = frappe.db.sql_list("""
                SELECT DISTINCT poi.parent
                FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
                WHERE poi.material_request = %s AND po.docstatus < 2
            """, (cur_nm,))
            for po_n in pos:
                trace_downstream("Purchase Order", po_n)

        elif cur_dt == "Purchase Order":
            prs = frappe.db.sql_list("""
                SELECT DISTINCT pri.parent
                FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
                WHERE pri.purchase_order = %s AND pr.docstatus < 2
            """, (cur_nm,))
            for pr_n in prs:
                trace_downstream("Purchase Receipt", pr_n)

            pis = frappe.db.sql_list("""
                SELECT DISTINCT pii.parent
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_order = %s AND pi.docstatus < 2
            """, (cur_nm,))
            for pi_n in pis:
                trace_downstream("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Receipt":
            pis = frappe.db.sql_list("""
                SELECT DISTINCT pii.parent
                FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_receipt = %s AND pi.docstatus < 2
            """, (cur_nm,))
            for pi_n in pis:
                trace_downstream("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Invoice":
            # 1. Reimbursement Request
            rrs = frappe.db.sql_list("""
                SELECT DISTINCT rii.parent
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
                WHERE rii.source_pi = %s AND rr.docstatus < 2
            """, (cur_nm,))
            for rr_n in rrs:
                trace_downstream("Reimbursement Request", rr_n)

            # 2. Payment Entry
            pes = frappe.db.sql_list("""
                SELECT DISTINCT per.parent
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Purchase Invoice'
                  AND per.reference_name = %s
                  AND pe.docstatus < 2
            """, (cur_nm,))
            for pe_n in pes:
                trace_downstream("Payment Entry", pe_n)

        elif cur_dt == "Reimbursement Request":
            pes = frappe.db.sql_list("""
                SELECT DISTINCT per.parent
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Reimbursement Request'
                  AND per.reference_name = %s
                  AND pe.docstatus < 2
            """, (cur_nm,))
            for pe_n in pes:
                trace_downstream("Payment Entry", pe_n)

    trace_downstream(doctype, name)

    # Reverse order for safe deletion: PE -> RR -> PI -> PR -> PO -> MR
    reverse_order_keys = list(reversed(tree_docs))

    doctype_labels = {
        "Material Request": "采购申请单",
        "Purchase Order": "采购订单",
        "Purchase Receipt": "采购入库单",
        "Purchase Invoice": "采购发票",
        "Reimbursement Request": "报销申请单",
        "Payment Entry": "付款凭单",
    }

    cascade_list = []
    missing_permissions = []

    for dt, nm in reverse_order_keys:
        d = frappe.get_doc(dt, nm)
        has_del = frappe.has_permission(dt, "delete", d)
        is_target = dt == doctype and nm == name
        has_cancel = True if is_target else (frappe.has_permission(dt, "cancel", d) if d.docstatus == 1 else True)

        dt_label = doctype_labels.get(dt, dt)
        status_text = "草稿 (待删除)" if d.docstatus == 0 else ("已提交 (撤单后物理删除)" if d.docstatus == 1 else "已取消 (待删除)")

        if not has_del:
            missing_permissions.append(f"【{dt_label}】{nm} (缺少删除权限)")
        if not has_cancel:
            missing_permissions.append(f"【{dt_label}】{nm} (缺少撤单权限)")

        cascade_list.append({
            "doctype": dt,
            "doctype_label": dt_label,
            "name": nm,
            "company": d.company,
            "docstatus": d.docstatus,
            "status_text": status_text,
            "grand_total": flt(d.get("grand_total") or d.get("total_amount") or d.get("total") or 0.0, 2),
            "supplier": d.get("supplier") or d.get("department") or "",
            "has_permission": bool(has_del and has_cancel),
        })

    has_downstream = len(cascade_list) > 1

    return {
        "target_doc": {
            "doctype": doctype,
            "doctype_label": doctype_labels.get(doctype, doctype),
            "name": name,
            "docstatus": root_doc.docstatus,
        },
        "has_downstream": has_downstream,
        "cascade_count": len(cascade_list),
        "cascade_list": cascade_list,
        "can_delete": len(missing_permissions) == 0,
        "missing_permissions": missing_permissions,
    }


@frappe.whitelist(methods=["POST"])
def delete_procurement_document(doctype: str, name: str, cascade: bool | int | str = False, cancel_only: bool | int | str = False) -> dict:
    """Execute safe cancellation (preserving audit trail) or permission-checked physical deletion (only when no downstream docs exist)."""
    if frappe.utils.cint(cancel_only) == 1:
        if doctype not in ALLOWED_PROCUREMENT_DOCTYPES:
            frappe.throw(_("不支持的单据类型：{0}").format(doctype))
        if not frappe.db.exists(doctype, name):
            frappe.throw(_("单据不存在：{0} {1}").format(doctype, name))
        target_doc = frappe.get_doc(doctype, name)
        assert_company_access(target_doc.company)
        if not frappe.has_permission(doctype, "cancel", target_doc):
            frappe.throw(_("缺少作废【{0}】的权限。").format(name), frappe.PermissionError)
        if int(target_doc.docstatus or 0) != 1:
            frappe.throw(_("只有已提交单据才能执行作废操作。"))

        target_doc.flags.ignore_permissions = False
        target_doc.cancel()
        synced_rrs = _sync_reimbursements_for_payment_entry(target_doc) if doctype == "Payment Entry" else []
        target_doc.add_comment("Comment", _("【审计追踪】凭证已作废冲销，单据保留作为审计底稿。"))
        return {
            "success": True,
            "cancelled": True,
            "doctype": doctype,
            "name": name,
            "synced_reimbursements": synced_rrs,
            "message": _("单据【{0}】已作废并红字冲销分录，审计底稿已保留。").format(name),
        }

    preview = preview_document_cascade_deletion(doctype, name)
    if preview["has_downstream"]:
        downstream_items = [
            f"【{item['doctype_label']}】{item['name']}"
            for item in preview["cascade_list"]
            if not (item["doctype"] == doctype and item["name"] == name)
        ]
        frappe.throw(
            _("单据【{0}】存在下级关联单据（{1}），请先处理或删除下级单据后再删除。").format(
                name, "；".join(downstream_items)
            )
        )

    if not preview["can_delete"]:
        frappe.throw(
            _("权限不足，无法执行删除操作。缺少以下删除权限：<br>{0}").format("<br>".join(preview["missing_permissions"])),
            frappe.PermissionError,
        )

    doc_to_del = frappe.get_doc(doctype, name)
    if doc_to_del.docstatus == 1:
        if doctype == "Purchase Invoice":
            release_reservations_for_purchase_invoices([name])
        if frappe.has_permission(doctype, "cancel", doc_to_del):
            doc_to_del.flags.ignore_permissions = False
            doc_to_del.cancel()
        else:
            # AI-GOVERNANCE-EXCEPTION: ignore_permissions Cancel required by Frappe prior to physical delete after verified delete permission and zero downstream links
            doc_to_del.flags.ignore_permissions = True
            doc_to_del.cancel()

    frappe.delete_doc(doctype, name, ignore_permissions=False)
    label = preview["target_doc"]["doctype_label"]
    deleted_docs = [f"{label} {name}"]

    return {
        "success": True,
        "deleted_count": 1,
        "deleted_docs": deleted_docs,
        "message": _("已物理删除单据【{0} {1}】并记录删除追踪日志。").format(label, name),
    }


@frappe.whitelist(methods=["POST"])
def batch_delete_procurement_documents(doctype: str, names: list[str] | str, cascade: bool | int | str = True) -> dict:
    """Safely delete multiple procurement documents (each must have delete permission and zero downstream docs)."""
    if doctype not in ALLOWED_PROCUREMENT_DOCTYPES:
        frappe.throw(_("不支持的单据类型：{0}").format(doctype))
    if not frappe.has_permission(doctype, "delete"):
        frappe.throw(_("您缺少批量删除【{0}】的权限。").format(doctype), frappe.PermissionError)

    if isinstance(names, str):
        names = frappe.parse_json(names) or []

    if not names:
        frappe.throw(_("请指定需要删除的单据列表。"))

    docnames = list(dict.fromkeys(names))
    success_docs = []
    fail_docs = []

    for nm in docnames:
        if not frappe.db.exists(doctype, nm):
            continue
        try:
            delete_procurement_document(doctype, nm, cascade=False)
            success_docs.append(nm)
        except Exception as e:
            frappe.db.rollback()
            err_msg = str(getattr(e, "message", "") or e)
            fail_docs.append({"name": nm, "error": err_msg})

    return {
        "success": len(fail_docs) == 0,
        "total_count": len(docnames),
        "success_count": len(success_docs),
        "success_names": success_docs,
        "fail_count": len(fail_docs),
        "failures": fail_docs,
    }


def create_material_issue_from_receipt_items(
    *,
    company: str,
    posting_date: str,
    purchase_receipt_name: str,
    stock_items: list[dict],
    biz_mode: str,
    remarks: str,
    default_warehouse: str | None = None,
) -> str | None:
    """Create and submit a Material Issue Stock Entry for received stock items."""
    if not purchase_receipt_name or not stock_items:
        return None

    assert_doctype_permission("Stock Entry", "create")
    assert_doctype_permission("Stock Entry", "submit")

    first_warehouse = (
        (stock_items[0].get("warehouse") or "").strip()
        or (default_warehouse or "").strip()
        or _get_default_company_warehouse(company)
    )

    pr_rows_by_name = {}
    pr_rows_by_code = defaultdict(list)
    if frappe.db.exists("Purchase Receipt", purchase_receipt_name):
        pr_fields = [
            "name",
            "item_code",
            "material_request",
            "material_request_item",
            "purchase_order_item",
            "description",
        ]
        if _meta_has("Purchase Receipt Item", "custom_line_remark"):
            pr_fields.append("custom_line_remark")
        for pr_it in frappe.get_all(
            "Purchase Receipt Item",
            filters={"parent": purchase_receipt_name},
            fields=pr_fields,
            order_by="idx asc",
        ) or []:
            pr_rows_by_name[pr_it.name] = pr_it
            if pr_it.item_code:
                pr_rows_by_code[pr_it.item_code].append(pr_it)

    has_se_line_remark = _meta_has("Stock Entry Detail", "custom_line_remark")
    remark_cache = {}

    se = frappe.new_doc("Stock Entry")
    se.company = company
    se.purpose = "Material Issue"
    se.stock_entry_type = "Material Issue"
    se.posting_date = posting_date
    if first_warehouse:
        se.from_warehouse = first_warehouse
    se.purchase_receipt_no = purchase_receipt_name
    se.remarks = remarks
    if _meta_has("Stock Entry", "custom_biz_mode") and biz_mode:
        se.custom_biz_mode = biz_mode

    for item in stock_items:
        item_wh = (item.get("warehouse") or "").strip() or first_warehouse
        qty = flt(item.get("qty") or 0.0)
        if not item.get("item_code") or qty <= 0 or not item_wh:
            continue
        uom = (item.get("uom") or item.get("stock_uom") or "Nos").strip()
        pr_detail_key = (item.get("purchase_receipt_item") or item.get("pr_detail") or "").strip()
        matched_pr = pr_rows_by_name.get(pr_detail_key)
        if matched_pr is None and pr_rows_by_code.get(item["item_code"]):
            matched_pr = pr_rows_by_code[item["item_code"]].pop(0)
        matched_pr = matched_pr or {}

        mr_name = (item.get("material_request") or matched_pr.get("material_request") or "").strip() or None
        mri_name = (item.get("material_request_item") or matched_pr.get("material_request_item") or "").strip() or None
        po_detail = (item.get("po_detail") or item.get("purchase_order_item") or matched_pr.get("purchase_order_item") or "").strip() or None
        spec_desc = (
            item.get("spec")
            or item.get("description")
            or matched_pr.get("description")
            or item.get("remarks")
            or item.get("item_name")
            or item["item_code"]
        )
        line_remark = (
            matched_pr.get("custom_line_remark")
            or item.get("custom_line_remark")
            or item.get("remarks")
            or spec_desc
            or item.get("item_name")
            or item["item_code"]
        )
        if mri_name:
            _, _, expected_mr_remark = resolve_mr_origin_remark(
                {
                    "material_request": mr_name,
                    "material_request_item": mri_name,
                    "po_detail": po_detail,
                    "pr_detail": matched_pr.get("name"),
                },
                cache=remark_cache,
            )
            if expected_mr_remark:
                line_remark = expected_mr_remark

        se_row = {
            "item_code": item["item_code"],
            "item_name": item.get("item_name") or item["item_code"],
            "qty": qty,
            "uom": uom,
            "stock_uom": uom,
            "conversion_factor": 1.0,
            "s_warehouse": item_wh,
            "description": spec_desc,
        }
        if mr_name:
            se_row["material_request"] = mr_name
        if mri_name:
            se_row["material_request_item"] = mri_name
        if po_detail:
            se_row["po_detail"] = po_detail
        if has_se_line_remark:
            se_row["custom_line_remark"] = line_remark

        se.append("items", se_row)

    if not se.items:
        return None

    se.set_stock_entry_type()
    se.flags.ignore_permissions = False
    se.insert()
    se.submit()
    return se.name


# =========================================================================
# v2.2.0 Native Document P2P Timeline & List Stats APIs
# =========================================================================

P2P_TIMELINE_DOCTYPES: tuple[str, ...] = (
    "Material Request",
    "Purchase Order",
    "Purchase Receipt",
    "Purchase Invoice",
    "Reimbursement Request",
    "Payment Entry",
)

P2P_STAGE_ORDER: tuple[tuple[str, str, str], ...] = (
    ("mr", "物料申请", "Material Request"),
    ("po", "采购订单", "Purchase Order"),
    ("pr", "采购入库", "Purchase Receipt"),
    ("pi", "采购发票", "Purchase Invoice"),
    ("rr", "整算", "Reimbursement Request"),
    ("pe", "付款", "Payment Entry"),
)

P2P_STAGE_KEY_BY_DOCTYPE: dict[str, str] = {
    dt: key for key, _label, dt in P2P_STAGE_ORDER
}

P2P_REDACTED_FIELDS: set[str] = {
    "rate",
    "net_rate",
    "custom_gross_rate",
    "amount",
    "net_amount",
    "grand_total",
    "outstanding_amount",
    "paid_amount",
    "supplier",
    "supplier_name",
    "party",
    "party_name",
    "seller_name",
    "account_name",
}

_COMMERCIAL_TEXT_MARKERS: tuple[str, ...] = (
    "rate",
    "net_rate",
    "custom_gross_rate",
    "amount",
    "net_amount",
    "grand_total",
    "outstanding_amount",
    "paid_amount",
    "supplier",
    "supplier_name",
    "party",
    "party_name",
    "seller_name",
    "account_name",
    "bill_no",
    "invoice_no",
    "bill_date",
    "price",
    "单价",
    "含税",
    "未税",
    "金额",
    "总价",
    "价税",
    "价格",
    "供应商",
    "销方",
    "卖方",
    "发票号",
    "税票号",
    "¥",
    "￥",
)


def _is_commercial_timeline_text(text: str | None) -> bool:
    """Return True when an audit/comment log string references commercial fields."""
    raw = str(text or "").strip().lower()
    if not raw:
        return False
    return any(marker in raw for marker in _COMMERCIAL_TEXT_MARKERS)


def _format_timeline_qty(val: float) -> str:
    num = flt(val or 0.0, 2)
    if abs(num - round(num)) < 0.001:
        return str(int(round(num)))
    return f"{num:.2f}".rstrip("0").rstrip(".")


def _scrub_redacted_payload(obj: Any) -> Any:
    """Recursively remove all commercial keys when commercial redaction is active."""
    if isinstance(obj, dict):
        return {
            k: _scrub_redacted_payload(v)
            for k, v in obj.items()
            if k not in P2P_REDACTED_FIELDS
        }
    if isinstance(obj, list):
        return [_scrub_redacted_payload(item) for item in obj]
    return obj


def _is_p2p_doc_restricted(doctype: str, name: str) -> bool:
    """Return True when a linked P2P doc must be hidden from non-confidential users."""
    if not name or can_view_confidential_expenses():
        return False
    if _meta_has(doctype, "custom_is_restricted_doc"):
        if cint(frappe.db.get_value(doctype, name, "custom_is_restricted_doc") or 0) == 1:
            return True
    if doctype == "Payment Entry":
        if _meta_has("Purchase Invoice", "custom_is_restricted_doc"):
            restricted_pi = frappe.db.sql(
                """
                SELECT 1
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = per.reference_name
                WHERE per.parent = %s
                  AND per.reference_doctype = 'Purchase Invoice'
                  AND COALESCE(pi.custom_is_restricted_doc, 0) = 1
                LIMIT 1
                """,
                (name,),
            )
            if restricted_pi:
                return True
        if _meta_has("Reimbursement Request", "custom_is_restricted_doc"):
            ref_no = str(frappe.db.get_value("Payment Entry", name, "reference_no") or "").strip()
            if ref_no and frappe.db.exists("Reimbursement Request", ref_no):
                if cint(frappe.db.get_value("Reimbursement Request", ref_no, "custom_is_restricted_doc") or 0) == 1:
                    return True
    return False


def _discover_p2p_linked_docs(doctype: str, name: str, company: str | None) -> dict[str, list[str]]:
    """Traverse linked MR/PO/PR/PI/RR/PE documents within one company scope."""
    discovered: dict[str, list[str]] = {dt: [] for dt in P2P_TIMELINE_DOCTYPES}
    visited: set[tuple[str, str]] = set()
    queue: deque[tuple[str, str]] = deque([(doctype, name)])
    expand_rr_siblings = doctype == "Reimbursement Request"
    include_cancelled = cint(frappe.db.get_value(doctype, name, "docstatus") or 0) == 2
    max_nodes = 120

    def _enqueue(next_dt: str, next_nm: str | None) -> None:
        clean_nm = str(next_nm or "").strip()
        if not clean_nm or next_dt not in discovered:
            return
        if (next_dt, clean_nm) in visited or len(visited) >= max_nodes:
            return
        queue.append((next_dt, clean_nm))

    while queue and len(visited) < max_nodes:
        cur_dt, cur_nm = queue.popleft()
        if (cur_dt, cur_nm) in visited:
            continue
        visited.add((cur_dt, cur_nm))

        row_meta = frappe.db.get_value(cur_dt, cur_nm, ["company", "docstatus"], as_dict=True)
        if not row_meta:
            continue
        if company and row_meta.get("company") and row_meta.get("company") != company:
            continue
        is_current = cur_dt == doctype and cur_nm == name
        if not is_current and cint(row_meta.get("docstatus") or 0) == 2 and not include_cancelled:
            continue
        if not is_current and _is_p2p_doc_restricted(cur_dt, cur_nm):
            continue

        if cur_nm not in discovered[cur_dt]:
            discovered[cur_dt].append(cur_nm)

        if cur_dt == "Material Request":
            for po_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Order Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Order", po_n)
            for pr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Receipt Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Receipt", pr_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE material_request = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Order":
            for mr_n in frappe.db.sql_list(
                "SELECT DISTINCT material_request FROM `tabPurchase Order Item` WHERE parent = %s AND COALESCE(material_request, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Material Request", mr_n)
            for pr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Receipt Item` WHERE purchase_order = %s", (cur_nm,)):
                _enqueue("Purchase Receipt", pr_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE purchase_order = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Receipt":
            for mr_n in frappe.db.sql_list(
                "SELECT DISTINCT material_request FROM `tabPurchase Receipt Item` WHERE parent = %s AND COALESCE(material_request, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Material Request", mr_n)
            for po_n in frappe.db.sql_list(
                "SELECT DISTINCT purchase_order FROM `tabPurchase Receipt Item` WHERE parent = %s AND COALESCE(purchase_order, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Purchase Order", po_n)
            for pi_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabPurchase Invoice Item` WHERE purchase_receipt = %s", (cur_nm,)):
                _enqueue("Purchase Invoice", pi_n)

        elif cur_dt == "Purchase Invoice":
            for mr_n in frappe.db.sql_list(
                "SELECT DISTINCT material_request FROM `tabPurchase Invoice Item` WHERE parent = %s AND COALESCE(material_request, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Material Request", mr_n)
            for po_n in frappe.db.sql_list(
                "SELECT DISTINCT purchase_order FROM `tabPurchase Invoice Item` WHERE parent = %s AND COALESCE(purchase_order, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Purchase Order", po_n)
            for pr_n in frappe.db.sql_list(
                "SELECT DISTINCT purchase_receipt FROM `tabPurchase Invoice Item` WHERE parent = %s AND COALESCE(purchase_receipt, '') != ''",
                (cur_nm,),
            ):
                _enqueue("Purchase Receipt", pr_n)
            for rr_n in frappe.db.sql_list("SELECT DISTINCT parent FROM `tabReimbursement Invoice Item` WHERE source_pi = %s", (cur_nm,)):
                _enqueue("Reimbursement Request", rr_n)
            for pe_n in frappe.db.sql_list(
                "SELECT DISTINCT parent FROM `tabPayment Entry Reference` WHERE reference_doctype = 'Purchase Invoice' AND reference_name = %s",
                (cur_nm,),
            ):
                _enqueue("Payment Entry", pe_n)

        elif cur_dt == "Reimbursement Request":
            if expand_rr_siblings:
                for pi_n in frappe.db.sql_list(
                    "SELECT DISTINCT source_pi FROM `tabReimbursement Invoice Item` WHERE parent = %s AND COALESCE(source_pi, '') != ''",
                    (cur_nm,),
                ):
                    _enqueue("Purchase Invoice", pi_n)
            for pe_n in frappe.db.sql_list(
                "SELECT DISTINCT parent FROM `tabPayment Entry Reference` WHERE reference_doctype = 'Reimbursement Request' AND reference_name = %s",
                (cur_nm,),
            ):
                _enqueue("Payment Entry", pe_n)
            for pe_n in frappe.db.sql_list("SELECT name FROM `tabPayment Entry` WHERE reference_no = %s", (cur_nm,)):
                _enqueue("Payment Entry", pe_n)

        elif cur_dt == "Payment Entry":
            for ref in frappe.db.sql(
                """
                SELECT DISTINCT reference_doctype, reference_name
                FROM `tabPayment Entry Reference`
                WHERE parent = %s AND reference_doctype IN ('Purchase Invoice', 'Reimbursement Request')
                """,
                (cur_nm,),
                as_dict=True,
            ):
                _enqueue(ref.reference_doctype, ref.reference_name)
            ref_no = str(frappe.db.get_value("Payment Entry", cur_nm, "reference_no") or "").strip()
            if ref_no and frappe.db.exists("Reimbursement Request", ref_no):
                _enqueue("Reimbursement Request", ref_no)

    return discovered


def _fetch_p2p_stage_docs(
    stage_dt: str,
    names: list[str],
    *,
    redacted: bool,
) -> list[dict[str, Any]]:
    """Fetch per-doc timeline summaries using strictly non-commercial SQL when redacted."""
    if not names:
        return []
    params = {"names": tuple(names)}
    docs: list[dict[str, Any]] = []

    if stage_dt == "Material Request":
        if redacted:
            sql = """
                SELECT
                    mr.name,
                    mr.docstatus,
                    mr.status,
                    mr.transaction_date AS doc_date,
                    mr.creation,
                    mr.modified,
                    COALESCE(SUM(mri.qty), 0) AS total_qty,
                    COALESCE(SUM(mri.stock_qty), 0) AS total_stock_qty,
                    COALESCE(SUM(LEAST(COALESCE(mri.stock_qty, 0), COALESCE(mri.ordered_qty, 0))), 0) AS ordered_qty,
                    COALESCE(SUM(LEAST(COALESCE(mri.stock_qty, 0), COALESCE(mri.received_qty, 0))), 0) AS received_qty,
                    MIN(COALESCE(mri.uom, mri.stock_uom, '')) AS uom
                FROM `tabMaterial Request` mr
                LEFT JOIN `tabMaterial Request Item` mri ON mri.parent = mr.name
                WHERE mr.name IN %(names)s
                GROUP BY mr.name, mr.docstatus, mr.status, mr.transaction_date, mr.creation, mr.modified
                ORDER BY mr.transaction_date DESC, mr.name DESC
            """
        else:
            sql = """
                SELECT
                    mr.name,
                    mr.docstatus,
                    mr.status,
                    mr.transaction_date AS doc_date,
                    mr.creation,
                    mr.modified,
                    COALESCE(SUM(mri.qty), 0) AS total_qty,
                    COALESCE(SUM(mri.stock_qty), 0) AS total_stock_qty,
                    COALESCE(SUM(LEAST(COALESCE(mri.stock_qty, 0), COALESCE(mri.ordered_qty, 0))), 0) AS ordered_qty,
                    COALESCE(SUM(LEAST(COALESCE(mri.stock_qty, 0), COALESCE(mri.received_qty, 0))), 0) AS received_qty,
                    MIN(COALESCE(mri.uom, mri.stock_uom, '')) AS uom,
                    COALESCE(SUM(mri.amount), 0) AS doc_amount
                FROM `tabMaterial Request` mr
                LEFT JOIN `tabMaterial Request Item` mri ON mri.parent = mr.name
                WHERE mr.name IN %(names)s
                GROUP BY mr.name, mr.docstatus, mr.status, mr.transaction_date, mr.creation, mr.modified
                ORDER BY mr.transaction_date DESC, mr.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            total_qty = flt(r.get("total_qty") or r.get("total_stock_qty") or 0.0)
            ordered_qty = flt(r.get("ordered_qty") or 0.0)
            uom = str(r.get("uom") or "").strip()
            qty_txt = f"申请 {_format_timeline_qty(total_qty)}{uom}" if total_qty > 0 else ""
            if ordered_qty > 0.0001:
                qty_txt = f"{qty_txt} · 已订 {_format_timeline_qty(ordered_qty)}".strip(" ·")
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            elif r.get("status") in ("Ordered", "Issued", "Transferred", "Completed") or (
                total_qty > 0 and ordered_qty >= flt(r.get("total_stock_qty") or total_qty) - 0.0001
            ):
                state, status_lbl = "done", "已转采购"
            elif ordered_qty > 0.0001:
                state, status_lbl = "active", "部分下单"
            else:
                state, status_lbl = "active", "待下单"
            entry: dict[str, Any] = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": flt(total_qty, 4),
                "qty_summary": qty_txt,
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["amount"] = flt(r.get("doc_amount"), 2)
            docs.append(entry)

    elif stage_dt == "Purchase Order":
        if redacted:
            sql = """
                SELECT
                    po.name,
                    po.docstatus,
                    po.status,
                    po.transaction_date AS doc_date,
                    po.schedule_date,
                    po.creation,
                    po.modified,
                    COALESCE(po.per_received, 0) AS per_received,
                    COALESCE(po.per_billed, 0) AS per_billed,
                    COALESCE(SUM(poi.qty), 0) AS total_qty,
                    COALESCE(SUM(poi.received_qty), 0) AS received_qty,
                    MIN(COALESCE(poi.uom, poi.stock_uom, '')) AS uom
                FROM `tabPurchase Order` po
                LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
                WHERE po.name IN %(names)s
                GROUP BY po.name, po.docstatus, po.status, po.transaction_date, po.schedule_date, po.creation, po.modified, po.per_received, po.per_billed
                ORDER BY po.transaction_date DESC, po.name DESC
            """
        else:
            sql = """
                SELECT
                    po.name,
                    po.docstatus,
                    po.status,
                    po.transaction_date AS doc_date,
                    po.schedule_date,
                    po.creation,
                    po.modified,
                    COALESCE(po.per_received, 0) AS per_received,
                    COALESCE(po.per_billed, 0) AS per_billed,
                    po.supplier,
                    COALESCE(po.supplier_name, po.supplier, '') AS supplier_name,
                    COALESCE(po.grand_total, 0) AS grand_total,
                    COALESCE(SUM(poi.qty), 0) AS total_qty,
                    COALESCE(SUM(poi.received_qty), 0) AS received_qty,
                    MIN(COALESCE(poi.uom, poi.stock_uom, '')) AS uom
                FROM `tabPurchase Order` po
                LEFT JOIN `tabPurchase Order Item` poi ON poi.parent = po.name
                WHERE po.name IN %(names)s
                GROUP BY po.name, po.docstatus, po.status, po.transaction_date, po.schedule_date, po.creation, po.modified, po.per_received, po.per_billed, po.supplier, po.supplier_name, po.grand_total
                ORDER BY po.transaction_date DESC, po.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            total_qty = flt(r.get("total_qty") or 0.0)
            rec_qty = flt(r.get("received_qty") or 0.0)
            per_rec = flt(r.get("per_received") or 0.0)
            uom = str(r.get("uom") or "").strip()
            qty_txt = f"订购 {_format_timeline_qty(total_qty)}{uom}" if total_qty > 0 else ""
            if rec_qty > 0.0001:
                qty_txt = f"{qty_txt} · 已到 {_format_timeline_qty(rec_qty)}".strip(" ·")
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            elif per_rec >= 99.9 or r.get("status") in ("Completed", "Delivered", "Closed"):
                state, status_lbl = "done", "已到货"
            elif rec_qty > 0.0001:
                state, status_lbl = "active", "部分到货"
            else:
                state, status_lbl = "active", "已下单"
            entry = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": flt(total_qty, 4),
                "qty_summary": qty_txt,
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["supplier"] = r.get("supplier") or ""
                entry["supplier_name"] = r.get("supplier_name") or r.get("supplier") or ""
                entry["grand_total"] = flt(r.get("grand_total"), 2)
                entry["amount"] = flt(r.get("grand_total"), 2)
            docs.append(entry)

    elif stage_dt == "Purchase Receipt":
        if redacted:
            sql = """
                SELECT
                    pr.name,
                    pr.docstatus,
                    pr.status,
                    pr.posting_date AS doc_date,
                    pr.creation,
                    pr.modified,
                    COALESCE(pr.per_billed, 0) AS per_billed,
                    COALESCE(SUM(pri.qty), 0) AS total_qty,
                    SUM(CASE WHEN COALESCE(pri.billed_amt, 0) > 0.01 THEN 1 ELSE 0 END) AS billed_line_count,
                    MIN(COALESCE(pri.uom, pri.stock_uom, '')) AS uom
                FROM `tabPurchase Receipt` pr
                LEFT JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
                WHERE pr.name IN %(names)s
                GROUP BY pr.name, pr.docstatus, pr.status, pr.posting_date, pr.creation, pr.modified, pr.per_billed
                ORDER BY pr.posting_date DESC, pr.name DESC
            """
        else:
            sql = """
                SELECT
                    pr.name,
                    pr.docstatus,
                    pr.status,
                    pr.posting_date AS doc_date,
                    pr.creation,
                    pr.modified,
                    COALESCE(pr.per_billed, 0) AS per_billed,
                    pr.supplier,
                    COALESCE(pr.supplier_name, pr.supplier, '') AS supplier_name,
                    COALESCE(pr.grand_total, 0) AS grand_total,
                    COALESCE(SUM(pri.qty), 0) AS total_qty,
                    SUM(CASE WHEN COALESCE(pri.billed_amt, 0) > 0.01 THEN 1 ELSE 0 END) AS billed_line_count,
                    MIN(COALESCE(pri.uom, pri.stock_uom, '')) AS uom
                FROM `tabPurchase Receipt` pr
                LEFT JOIN `tabPurchase Receipt Item` pri ON pri.parent = pr.name
                WHERE pr.name IN %(names)s
                GROUP BY pr.name, pr.docstatus, pr.status, pr.posting_date, pr.creation, pr.modified, pr.per_billed, pr.supplier, pr.supplier_name, pr.grand_total
                ORDER BY pr.posting_date DESC, pr.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            total_qty = flt(r.get("total_qty") or 0.0)
            uom = str(r.get("uom") or "").strip()
            has_billed = cint(r.get("billed_line_count") or 0) > 0 or flt(r.get("per_billed") or 0.0) > 0.01
            qty_txt = f"入库 {_format_timeline_qty(total_qty)}{uom}" if total_qty > 0 else ""
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            elif flt(r.get("per_billed") or 0.0) >= 99.9 or r.get("status") == "Completed":
                state, status_lbl = "done", "已入库开票"
            elif has_billed:
                state, status_lbl = "done", "已入库 · 部分开票"
            else:
                state, status_lbl = "done", "已入库"
            entry = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": flt(total_qty, 4),
                "qty_summary": qty_txt,
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["supplier"] = r.get("supplier") or ""
                entry["supplier_name"] = r.get("supplier_name") or r.get("supplier") or ""
                entry["grand_total"] = flt(r.get("grand_total"), 2)
                entry["amount"] = flt(r.get("grand_total"), 2)
            docs.append(entry)

    elif stage_dt == "Purchase Invoice":
        if redacted:
            sql = """
                SELECT
                    pi.name,
                    pi.docstatus,
                    pi.status,
                    pi.posting_date AS doc_date,
                    pi.creation,
                    pi.modified,
                    CASE WHEN COALESCE(pi.outstanding_amount, 0) <= 0.01 THEN 1 ELSE 0 END AS is_settled,
                    CASE WHEN COALESCE(pi.outstanding_amount, 0) < COALESCE(pi.grand_total, 0) - 0.01 THEN 1 ELSE 0 END AS is_partly_paid,
                    COALESCE(SUM(pii.qty), 0) AS total_qty,
                    MIN(COALESCE(pii.uom, pii.stock_uom, '')) AS uom
                FROM `tabPurchase Invoice` pi
                LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
                WHERE pi.name IN %(names)s
                GROUP BY pi.name, pi.docstatus, pi.status, pi.posting_date, pi.creation, pi.modified
                ORDER BY pi.posting_date DESC, pi.name DESC
            """
        else:
            sql = """
                SELECT
                    pi.name,
                    pi.docstatus,
                    pi.status,
                    pi.posting_date AS doc_date,
                    pi.creation,
                    pi.modified,
                    pi.supplier,
                    COALESCE(pi.supplier_name, pi.supplier, '') AS supplier_name,
                    COALESCE(pi.grand_total, 0) AS grand_total,
                    COALESCE(pi.outstanding_amount, 0) AS outstanding_amount,
                    CASE WHEN COALESCE(pi.outstanding_amount, 0) <= 0.01 THEN 1 ELSE 0 END AS is_settled,
                    CASE WHEN COALESCE(pi.outstanding_amount, 0) < COALESCE(pi.grand_total, 0) - 0.01 THEN 1 ELSE 0 END AS is_partly_paid,
                    COALESCE(SUM(pii.qty), 0) AS total_qty,
                    MIN(COALESCE(pii.uom, pii.stock_uom, '')) AS uom
                FROM `tabPurchase Invoice` pi
                LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
                WHERE pi.name IN %(names)s
                GROUP BY pi.name, pi.docstatus, pi.status, pi.posting_date, pi.creation, pi.modified, pi.supplier, pi.supplier_name, pi.grand_total, pi.outstanding_amount
                ORDER BY pi.posting_date DESC, pi.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            total_qty = flt(r.get("total_qty") or 0.0)
            uom = str(r.get("uom") or "").strip()
            qty_txt = f"开票 {_format_timeline_qty(total_qty)}{uom}" if total_qty > 0 else ""
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            elif cint(r.get("is_settled") or 0) == 1:
                state, status_lbl = "done", "已结清"
            elif cint(r.get("is_partly_paid") or 0) == 1:
                state, status_lbl = "active", "部分付款"
            else:
                state, status_lbl = "done", "已开票"
            entry = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": flt(total_qty, 4),
                "qty_summary": qty_txt,
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["supplier"] = r.get("supplier") or ""
                entry["supplier_name"] = r.get("supplier_name") or r.get("supplier") or ""
                entry["grand_total"] = flt(r.get("grand_total"), 2)
                entry["amount"] = flt(r.get("grand_total"), 2)
                entry["outstanding_amount"] = flt(r.get("outstanding_amount"), 2)
            docs.append(entry)

    elif stage_dt == "Reimbursement Request":
        if redacted:
            sql = """
                SELECT
                    rr.name,
                    rr.docstatus,
                    rr.posting_date AS doc_date,
                    rr.creation,
                    rr.modified,
                    rr.payment_status,
                    CASE WHEN COALESCE(rr.outstanding_amount, 0) <= 0.01 THEN 1 ELSE 0 END AS is_settled,
                    CASE WHEN COALESCE(rr.paid_amount, 0) > 0.01 THEN 1 ELSE 0 END AS is_partly_paid
                FROM `tabReimbursement Request` rr
                WHERE rr.name IN %(names)s
                ORDER BY rr.posting_date DESC, rr.name DESC
            """
        else:
            sql = """
                SELECT
                    rr.name,
                    rr.docstatus,
                    rr.posting_date AS doc_date,
                    rr.creation,
                    rr.modified,
                    rr.payment_status,
                    COALESCE(rr.total_amount, 0) AS total_amount,
                    COALESCE(rr.outstanding_amount, 0) AS outstanding_amount,
                    COALESCE(rr.paid_amount, 0) AS paid_amount,
                    CASE WHEN COALESCE(rr.outstanding_amount, 0) <= 0.01 THEN 1 ELSE 0 END AS is_settled,
                    CASE WHEN COALESCE(rr.paid_amount, 0) > 0.01 THEN 1 ELSE 0 END AS is_partly_paid
                FROM `tabReimbursement Request` rr
                WHERE rr.name IN %(names)s
                ORDER BY rr.posting_date DESC, rr.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            elif cint(r.get("is_settled") or 0) == 1:
                state, status_lbl = "done", "已结清"
            elif cint(r.get("is_partly_paid") or 0) == 1:
                state, status_lbl = "active", "部分付款"
            else:
                state, status_lbl = "active", "待付款"
            entry = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": 1.0,
                "qty_summary": "整算 1 笔",
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["grand_total"] = flt(r.get("total_amount"), 2)
                entry["amount"] = flt(r.get("total_amount"), 2)
                entry["outstanding_amount"] = flt(r.get("outstanding_amount"), 2)
                entry["paid_amount"] = flt(r.get("paid_amount"), 2)
            docs.append(entry)

    elif stage_dt == "Payment Entry":
        if redacted:
            sql = """
                SELECT
                    pe.name,
                    pe.docstatus,
                    pe.status,
                    pe.posting_date AS doc_date,
                    pe.creation,
                    pe.modified
                FROM `tabPayment Entry` pe
                WHERE pe.name IN %(names)s
                ORDER BY pe.posting_date DESC, pe.name DESC
            """
        else:
            sql = """
                SELECT
                    pe.name,
                    pe.docstatus,
                    pe.status,
                    pe.posting_date AS doc_date,
                    pe.creation,
                    pe.modified,
                    pe.party,
                    COALESCE(pe.party_name, pe.party, '') AS party_name,
                    COALESCE(pe.paid_amount, 0) AS paid_amount
                FROM `tabPayment Entry` pe
                WHERE pe.name IN %(names)s
                ORDER BY pe.posting_date DESC, pe.name DESC
            """
        rows = frappe.db.sql(sql, params, as_dict=True)
        for r in rows:
            ds = cint(r.get("docstatus") or 0)
            if ds == 0:
                state, status_lbl = "draft", "草稿"
            elif ds == 2:
                state, status_lbl = "cancelled", "已作废"
            else:
                state, status_lbl = "done", "已付款"
            entry = {
                "doctype": stage_dt,
                "name": r["name"],
                "docstatus": ds,
                "status_label": status_lbl,
                "state": state,
                "qty": 1.0,
                "qty_summary": "付款 1 笔" if ds == 1 else "草稿 1 笔",
                "timestamp": str(r.get("doc_date") or r.get("modified") or "")[:16],
                "clickable": bool(frappe.has_permission(stage_dt, "read", r["name"])),
            }
            if not redacted:
                entry["party"] = r.get("party") or ""
                entry["party_name"] = r.get("party_name") or r.get("party") or ""
                entry["supplier"] = r.get("party") or ""
                entry["supplier_name"] = r.get("party_name") or r.get("party") or ""
                entry["paid_amount"] = flt(r.get("paid_amount"), 2)
                entry["amount"] = flt(r.get("paid_amount"), 2)
            docs.append(entry)

    return docs


def _build_doc_lifecycle_nodes(doc: Any, *, redacted: bool) -> list[dict[str, Any]]:
    """Build single-document lifecycle trail stripping commercial edits when redacted."""
    dt = doc.doctype
    dn = doc.name
    owner_name = frappe.db.get_value("User", doc.owner, "full_name") or doc.owner or "-"
    modifier_name = frappe.db.get_value("User", doc.modified_by, "full_name") or doc.modified_by or "-"

    nodes: list[dict[str, Any]] = [
        {
            "node_type": "create",
            "action": "发起创建",
            "label": "发起创建",
            "user": doc.owner,
            "user_fullname": owner_name,
            "timestamp": str(doc.creation or "")[:16],
            "summary": "发起建立单据",
            "state": "done" if cint(doc.docstatus) >= 1 else "draft",
        }
    ]

    comments = frappe.db.sql(
        """
        SELECT comment_type, content, owner, creation
        FROM `tabComment`
        WHERE reference_doctype = %s AND reference_name = %s
          AND comment_type IN ('Created', 'Submitted', 'Cancelled', 'Edit', 'Comment', 'Workflow')
        ORDER BY creation ASC
        """,
        (dt, dn),
        as_dict=True,
    )

    has_submitted = False
    has_cancelled = False
    has_edit = False
    for c in comments:
        c_type = str(c.get("comment_type") or "")
        c_content = str(c.get("content") or "").strip()
        c_owner = c.get("owner") or ""
        c_user = frappe.db.get_value("User", c_owner, "full_name") or c_owner or "-"
        c_time = str(c.get("creation") or "")[:16]

        if c_type == "Submitted":
            has_submitted = True
            nodes.append({
                "node_type": "submit",
                "action": "审批提交",
                "label": "审批提交",
                "user": c_owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": "单据已审批并过账生效",
                "state": "done",
            })
        elif c_type == "Cancelled":
            has_cancelled = True
            nodes.append({
                "node_type": "cancel",
                "action": "冲销作废",
                "label": "冲销作废",
                "user": c_owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": "单据已冲销作废" if (redacted and _is_commercial_timeline_text(c_content)) else (c_content or "单据已冲销作废"),
                "state": "cancelled",
            })
        elif c_type == "Edit" or "就地修改" in c_content:
            if redacted and _is_commercial_timeline_text(c_content):
                continue
            has_edit = True
            nodes.append({
                "node_type": "edit",
                "action": "单据变更",
                "label": "单据变更",
                "user": c_owner,
                "user_fullname": c_user,
                "timestamp": c_time,
                "summary": c_content or "单据信息已更新",
                "state": "active",
            })
        elif c_type in ("Comment", "Workflow") and c_content:
            if redacted and _is_commercial_timeline_text(c_content):
                continue
            if not c_content.startswith("<div"):
                nodes.append({
                    "node_type": "comment",
                    "action": "审批备注",
                    "label": "审批备注",
                    "user": c_owner,
                    "user_fullname": c_user,
                    "timestamp": c_time,
                    "summary": c_content,
                    "state": "active",
                })

    if cint(doc.docstatus) >= 1 and not has_submitted:
        nodes.append({
            "node_type": "submit",
            "action": "审批提交",
            "label": "审批提交",
            "user": doc.modified_by,
            "user_fullname": modifier_name,
            "timestamp": str(doc.modified or "")[:16],
            "summary": "单据已审批并过账生效",
            "state": "done",
        })

    if cint(doc.docstatus) == 2 and not has_cancelled:
        nodes.append({
            "node_type": "cancel",
            "action": "冲销作废",
            "label": "冲销作废",
            "user": doc.modified_by,
            "user_fullname": modifier_name,
            "timestamp": str(doc.modified or "")[:16],
            "summary": "单据已冲销作废",
            "state": "cancelled",
        })

    amended_from = str(doc.get("amended_from") or "").strip()
    if amended_from:
        nodes.append({
            "node_type": "amend",
            "action": "修订重开",
            "label": "修订自",
            "user": doc.owner,
            "user_fullname": owner_name,
            "timestamp": str(doc.creation or "")[:16],
            "summary": f"修订自 {amended_from}",
            "state": "active",
        })

    creation_ts = str(doc.creation or "")[:16]
    modified_ts = str(doc.modified or "")[:16]
    if creation_ts != modified_ts and not has_edit and cint(doc.docstatus) == 0:
        nodes.append({
            "node_type": "edit",
            "action": "最近保存",
            "label": "最近保存",
            "user": doc.modified_by,
            "user_fullname": modifier_name,
            "timestamp": modified_ts,
            "summary": "草稿信息已更新",
            "state": "draft",
        })

    nodes.sort(key=lambda x: str(x.get("timestamp") or ""))
    return nodes


@frappe.whitelist(methods=["GET", "POST"])
def get_document_p2p_timeline(doctype: str, name: str) -> dict[str, Any]:
    """Return single-document lifecycle and 6-stage P2P progress with strict commercial redaction."""
    dt = str(doctype or "").strip()
    dn = str(name or "").strip()
    if dt not in P2P_TIMELINE_DOCTYPES:
        frappe.throw(_("不支持的时间线单据类型：{0}").format(dt or "(空)"), frappe.ValidationError)
    if not dn or not frappe.db.exists(dt, dn):
        frappe.throw(_("单据 {0} 不存在").format(dn or "(空)"), frappe.DoesNotExistError)

    doc = frappe.get_doc(dt, dn)
    assert_company_access(doc.company)
    if not frappe.has_permission(dt, "read", doc):
        frappe.throw(_("您没有查看该单据时间线的权限。"), frappe.PermissionError)

    can_view_commercial = bool(can_view_procurement_commercial_info())
    redacted = not can_view_commercial

    doc_lifecycle = _build_doc_lifecycle_nodes(doc, redacted=redacted)
    discovered = _discover_p2p_linked_docs(dt, dn, getattr(doc, "company", None))

    p2p_stages: list[dict[str, Any]] = []
    for stage_key, stage_label, stage_dt in P2P_STAGE_ORDER:
        stage_docs = _fetch_p2p_stage_docs(
            stage_dt,
            discovered.get(stage_dt, []),
            redacted=redacted,
        )
        if not stage_docs:
            p2p_stages.append({
                "stage_key": stage_key,
                "label": stage_label,
                "doctype": stage_dt,
                "is_current": stage_dt == dt,
                "status_label": "未开始",
                "state": "pending",
                "qty_summary": "",
                "timestamp": "",
                "docs": [],
            })
            continue

        states = [d["state"] for d in stage_docs]
        if all(s == "cancelled" for s in states):
            stage_state = "cancelled"
            stage_status = "已作废"
        elif all(s == "draft" for s in states):
            stage_state = "draft"
            stage_status = "草稿"
        elif all(s == "done" for s in states):
            stage_state = "done"
            stage_status = stage_docs[0]["status_label"]
        else:
            stage_state = "active"
            stage_status = stage_docs[0]["status_label"]

        if stage_dt in ("Reimbursement Request", "Payment Entry"):
            qty_summary = f"{len(stage_docs)} 笔"
        else:
            total_stage_qty = sum(flt(d.get("qty") or 0.0) for d in stage_docs)
            qty_summary = f"共 {len(stage_docs)} 单 · {_format_timeline_qty(total_stage_qty)}"

        timestamps = sorted(str(d.get("timestamp") or "") for d in stage_docs if d.get("timestamp"))
        latest_ts = timestamps[-1] if timestamps else ""

        clean_docs = []
        for d in stage_docs:
            d_copy = {k: v for k, v in d.items() if k != "qty"}
            clean_docs.append(d_copy)

        p2p_stages.append({
            "stage_key": stage_key,
            "label": stage_label,
            "doctype": stage_dt,
            "is_current": stage_dt == dt,
            "status_label": stage_status,
            "state": stage_state,
            "qty_summary": qty_summary,
            "timestamp": latest_ts,
            "docs": clean_docs,
        })

    payload: dict[str, Any] = {
        "doctype": dt,
        "name": dn,
        "company": getattr(doc, "company", "") or "",
        "can_view_commercial": can_view_commercial,
        "redacted": redacted,
        "doc_lifecycle": doc_lifecycle,
        "p2p_stages": p2p_stages,
    }
    if redacted:
        payload = _scrub_redacted_payload(payload)
    return payload


@frappe.whitelist(methods=["GET", "POST"])
def get_p2p_doctype_list_stats(doctype: str, company: str | None = None) -> dict[str, Any]:
    """Return permission-consistent summary counts (via frappe.get_list) for native P2P list views."""
    dt = str(doctype or "").strip()
    if dt not in P2P_TIMELINE_DOCTYPES:
        frappe.throw(_("不支持的列表统计单据类型：{0}").format(dt or "(空)"), frappe.ValidationError)
    if not frappe.has_permission(dt, "read"):
        frappe.throw(_("权限不足：无法读取 {0} 列表统计。").format(dt), frappe.PermissionError)

    req_company = str(company or "").strip()
    filters: dict[str, Any] = {"docstatus": ["<", 2]}
    if req_company and req_company not in ("All", "全部公司"):
        assert_company_access(req_company)
        filters["company"] = req_company
        company_label = req_company
    else:
        allowed = get_allowed_companies()
        if allowed is not None:
            if not allowed:
                can_view_commercial = bool(can_view_procurement_commercial_info())
                empty_res: dict[str, Any] = {
                    "doctype": dt,
                    "company": "",
                    "company_label": "全部公司",
                    "total_count": 0,
                    "draft_count": 0,
                    "pending_count": 0,
                    "can_view_commercial": can_view_commercial,
                    "redacted": not can_view_commercial,
                }
                if can_view_commercial:
                    empty_res["total_amount"] = 0.0
                return empty_res
            filters["company"] = ["in", sorted(allowed)]
        company_label = "全部公司"

    if dt == "Material Request":
        filters["material_request_type"] = "Purchase"
    elif dt == "Payment Entry":
        filters["payment_type"] = "Pay"

    can_view_commercial = bool(can_view_procurement_commercial_info())
    fields = ["name", "docstatus", "status"]
    if dt == "Purchase Receipt":
        fields.append("per_billed")
    elif dt in ("Purchase Invoice", "Reimbursement Request"):
        fields.append("outstanding_amount")

    if can_view_commercial:
        if dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
            fields.append("grand_total")
        elif dt == "Reimbursement Request":
            fields.append("total_amount")
        elif dt == "Payment Entry":
            fields.append("paid_amount")

    rows = frappe.get_list(dt, filters=filters, fields=fields, limit_page_length=0)

    total_count = len(rows)
    draft_count = sum(1 for r in rows if cint(r.get("docstatus") or 0) == 0)

    pending_count = 0
    for r in rows:
        ds = cint(r.get("docstatus") or 0)
        if ds != 1:
            continue
        status_str = str(r.get("status") or "").strip()
        if dt == "Material Request" and status_str not in ("Stopped", "Cancelled", "Transfer", "Completed"):
            pending_count += 1
        elif dt == "Purchase Order" and status_str not in ("Closed", "Cancelled", "Delivered", "Completed"):
            pending_count += 1
        elif dt == "Purchase Receipt" and status_str not in ("Closed", "Cancelled", "Return Issued") and flt(r.get("per_billed") or 0.0) < 99.9:
            pending_count += 1
        elif dt in ("Purchase Invoice", "Reimbursement Request") and flt(r.get("outstanding_amount") or 0.0) > 0.01:
            pending_count += 1

    result: dict[str, Any] = {
        "doctype": dt,
        "company": req_company if (req_company and req_company not in ("All", "全部公司")) else "",
        "company_label": company_label,
        "total_count": total_count,
        "draft_count": draft_count,
        "pending_count": pending_count,
        "can_view_commercial": can_view_commercial,
        "redacted": not can_view_commercial,
    }

    if can_view_commercial:
        if dt == "Material Request":
            names = [r["name"] for r in rows if r.get("name")]
            if names:
                amt_row = frappe.db.sql(
                    "SELECT COALESCE(SUM(amount), 0) FROM `tabMaterial Request Item` WHERE parent IN %s",
                    (tuple(names),),
                )
                result["total_amount"] = flt(amt_row[0][0] if amt_row else 0.0, 2)
            else:
                result["total_amount"] = 0.0
        elif dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
            result["total_amount"] = flt(sum(flt(r.get("grand_total") or 0.0) for r in rows), 2)
        elif dt == "Reimbursement Request":
            result["total_amount"] = flt(sum(flt(r.get("total_amount") or 0.0) for r in rows), 2)
        elif dt == "Payment Entry":
            result["total_amount"] = flt(sum(flt(r.get("paid_amount") or 0.0) for r in rows), 2)

    return result

