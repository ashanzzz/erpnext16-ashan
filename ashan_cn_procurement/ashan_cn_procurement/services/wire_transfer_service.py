# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import json
from collections import defaultdict
from typing import Any

import frappe
from frappe import _
from frappe.utils import flt, nowdate

from ashan_cn_procurement.services.authorization_service import (
    apply_bill_folding_if_requested,
    assert_company_access,
    assert_module_access,
    assert_page_access,
)
from ashan_cn_procurement.services.procurement_picker_service import (
    get_user_procurement_companies,
)
from ashan_cn_procurement.services.work_context_service import get_effective_work_date
from ashan_cn_procurement.overrides.document_details import attach_full_doc_details
from ashan_cn_procurement.overrides.purchase_invoice_tax import (
    NO_INVOICE_SUPPLIER,
    ensure_no_invoice_supplier,
)
from ashan_cn_procurement.services.permission_query_service import (
    assert_doctype_permission,
    assert_standard_lifecycle_permissions,
    filter_rows_by_doctype_permission,
)
from ashan_cn_procurement.reimbursement.service import (
    _build_quota_conflict_message,
    get_purchase_invoice_item_candidates,
    get_purchase_invoice_quota_snapshot,
    get_purchase_invoices_quota_map,
    prepare_settlement_sources,
    run_with_deadlock_retry,
)


def _resolve_companies(company: str | None = None) -> list[str]:
    """Resolve accessible companies list with server-side permission checks."""
    user_comps = get_user_procurement_companies()["companies"]
    if not user_comps:
        frappe.throw(_("当前账号未获得任何公司的访问权限。"))

    if not company or company == "All" or company == "全部公司":
        return user_comps

    assert_company_access(company)
    return [company]


def _meta_has(doctype: str, fieldname: str) -> bool:
    """Safely check if DocType has a field."""
    try:
        return frappe.get_meta(doctype).has_field(fieldname)
    except Exception:
        return False


def _append_wire_stock_entry_items(se: Any, stock_items: list[Any], fallback_wh: str | None) -> None:
    """Append Material Issue Stock Entry rows while preserving MR provenance and line remarks."""
    has_se_remark = _meta_has("Stock Entry Detail", "custom_line_remark")
    for sit in stock_items:
        is_dict = isinstance(sit, dict)
        if is_dict and not sit.get("is_stock_item", True):
            continue
        item_code = sit.get("item_code") if is_dict else sit.item_code
        item_name = (sit.get("item_name") if is_dict else sit.item_name) or item_code
        qty = sit.get("qty") if is_dict else sit.qty
        uom = (sit.get("uom") or sit.get("stock_uom")) if is_dict else (sit.uom or sit.stock_uom)
        stock_uom = (sit.get("stock_uom") or uom) if is_dict else (sit.stock_uom or uom)
        wh = (sit.get("warehouse") if is_dict else sit.warehouse) or fallback_wh
        spec_desc = (
            (sit.get("spec") or sit.get("description") or sit.get("remarks") or item_name)
            if is_dict
            else (sit.description or item_name)
        )
        line_remark = (
            (sit.get("custom_line_remark") or sit.get("remarks") or spec_desc)
            if is_dict
            else (getattr(sit, "custom_line_remark", None) or spec_desc)
        )
        mr_name = (sit.get("material_request") if is_dict else getattr(sit, "material_request", None)) or None
        mri_name = (sit.get("material_request_item") if is_dict else getattr(sit, "material_request_item", None)) or None
        po_detail = (
            (sit.get("po_detail") or sit.get("purchase_order_item"))
            if is_dict
            else (getattr(sit, "po_detail", None) or getattr(sit, "purchase_order_item", None))
        ) or None

        se_row = {
            "item_code": item_code,
            "item_name": item_name,
            "qty": qty,
            "uom": uom,
            "stock_uom": stock_uom,
            "s_warehouse": wh,
            "description": spec_desc,
        }
        if mr_name:
            se_row["material_request"] = mr_name
        if mri_name:
            se_row["material_request_item"] = mri_name
        if po_detail:
            se_row["po_detail"] = po_detail
        if has_se_remark and line_remark:
            se_row["custom_line_remark"] = line_remark
        se.append("items", se_row)


# =========================================================================
# 0. Lifecycle Computation Engine
# =========================================================================

def compute_wire_lifecycle_info(
    pi_name: str,
    bill_no: str | None,
    invoice_type: str | None,
    outstanding_amount: float,
    linked_pr_names: str | None,
    linked_se_names: str | None,
    linked_rr_names: str | None,
    has_stock_items: bool = True,
    docstatus: int = 1,
) -> dict:
    """
    Compute fine-grained wire transfer lifecycle status:
    1. paid_pending_receipt (🔵 款付货未到): Money paid, goods in transit/pending receipt
    2. received_pending_invoice (🟡 货到票未到): Goods received in warehouse, invoice is temporary estimate/pending
    3. completed_closed (🟢 全部完成): Paid + Received + Official Invoice in place
    4. pending_payment (🟠 待电汇付款): Invoiced + Received, but Payment outstanding
    """
    has_pr = bool(linked_pr_names and str(linked_pr_names).strip() and str(linked_pr_names).strip() != "-")
    has_se = bool(linked_se_names and str(linked_se_names).strip() and str(linked_se_names).strip() != "-")
    bill_no_clean = str(bill_no or "").strip()
    inv_type_clean = str(invoice_type or "").strip()

    is_temp_est = bool(
        not bill_no_clean
        or bill_no_clean.startswith("暂估")
        or bill_no_clean.startswith("ZG-")
        or "暂估" in bill_no_clean
        or "待补票" in bill_no_clean
        or inv_type_clean in ("暂估发票", "暂估待补票", "暂估入库", "暂估")
    )
    is_paid = bool(flt(outstanding_amount) <= 0.0001 or (linked_rr_names and str(linked_rr_names).strip()))

    if int(docstatus or 0) == 0:
        status = "draft"
        label = "草稿"
        badge_class = "ashan-status-amber"
        desc = "草稿单据，尚未过账"
    else:
        status = "completed"
        label = "已完成"
        badge_class = "ashan-status-green"
        desc = "已电汇入库提交"
    return {
        "status": status,
        "label": label,
        "badge_class": badge_class,
        "desc": desc,
        "is_temporary_estimate": is_temp_est,
        "is_paid": is_paid,
        "has_pr": has_pr,
        "has_se": has_se,
    }


# =========================================================================
# 1. KPI Aggregation for 自办电汇
# =========================================================================

@frappe.whitelist()
def get_wire_transfer_overview_kpis(company: str | None = None) -> dict:
    """Aggregate KPIs for 自办电汇 (All, Draft, Completed)."""
    assert_page_access("wire-transfer-picker", "read")
    assert_doctype_permission("Purchase Invoice", "read")
    companies = _resolve_companies(company)

    invoices = frappe.db.sql("""
        SELECT
            pi.name AS pi_name,
            pi.docstatus,
            COALESCE(pi.bill_no, '') AS bill_no,
            COALESCE(pi.custom_invoice_type, '专用发票') AS invoice_type,
            pi.grand_total,
            pi.outstanding_amount,
            MAX(COALESCE(item.is_stock_item, 0)) AS has_stock_items,
            GROUP_CONCAT(DISTINCT pii.purchase_receipt SEPARATOR '、') AS linked_pr_names,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_inner ON rr_inner.name = rii.parent
                WHERE rii.source_pi = pi.name AND rr_inner.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice` pi
        LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
        LEFT JOIN `tabItem` item ON item.name = pii.item_code
        WHERE pi.docstatus < 2
          AND pi.company IN %s
          AND (pi.custom_biz_mode = '自办电汇' OR pi.custom_biz_mode = '电汇申请')
        GROUP BY pi.name
    """, (companies,), as_dict=True)

    total_count = len(invoices)
    total_amount = sum(flt(inv.grand_total) for inv in invoices)

    draft_count = 0
    draft_amt = 0.0
    completed_count = 0
    completed_amt = 0.0

    for inv in invoices:
        g_total = flt(inv.grand_total)
        if int(inv.docstatus or 0) == 0:
            draft_count += 1
            draft_amt += g_total
        else:
            completed_count += 1
            completed_amt += g_total

    return {
        "companies": companies,
        "kpis": {
            "total": {
                "count": total_count,
                "amount": flt(total_amount, 2),
                "label": "全部自办电汇",
                "desc": "自办电汇总业务量",
            },
            "draft": {
                "count": draft_count,
                "amount": flt(draft_amt, 2),
                "label": "草稿",
                "desc": "草稿单据",
            },
            "completed": {
                "count": completed_count,
                "amount": flt(completed_amt, 2),
                "label": "已完成",
                "desc": "已电汇入库提交",
            },
        },
    }
# =========================================================================
# 2. Query Detail & Doc Summary Rows for 自办电汇
# =========================================================================

@frappe.whitelist()
def get_wire_transfer_picker_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query item detail rows for 自办电汇."""
    assert_page_access("wire-transfer-picker", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or ""
    lifecycle_status = filters.get("lifecycle_status") or "all"

    conditions = [
        "pi.docstatus < 2",
        "pi.company IN %(companies)s",
        "(pi.custom_biz_mode = '自办电汇' OR pi.custom_biz_mode = '电汇申请')",
    ]
    if lifecycle_status == "draft":
        conditions.append("pi.docstatus = 0")
    elif lifecycle_status == "completed":
        conditions.append("pi.docstatus = 1")
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("pi.outstanding_amount > 0")
    elif match_status == "completed":
        conditions.append("pi.outstanding_amount <= 0.0001")

    if filters.get("supplier"):
        conditions.append("pi.supplier LIKE %(supplier)s")
        params["supplier"] = f"%{filters['supplier']}%"

    if filters.get("bill_no"):
        conditions.append("pi.bill_no LIKE %(bill_no)s")
        params["bill_no"] = f"%{filters['bill_no']}%"

    if filters.get("item_code"):
        conditions.append("(pii.item_code LIKE %(item_code)s OR pii.item_name LIKE %(item_code)s)")
        params["item_code"] = f"%{filters['item_code']}%"

    if filters.get("owner"):
        conditions.append("pi.owner LIKE %(owner)s")
        params["owner"] = f"%{filters['owner']}%"

    where_clause = " AND ".join(conditions)

    has_inv_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    type_col = "COALESCE(pi.custom_invoice_type, '专用发票')" if has_inv_type else "'专用发票'"
    has_spec = _meta_has("Purchase Invoice Item", "custom_spec_model")
    spec_col = "COALESCE(pii.custom_spec_model, '')" if has_spec else "''"
    has_remark = _meta_has("Purchase Invoice Item", "custom_line_remark")
    remark_col = "COALESCE(pii.custom_line_remark, '')" if has_remark else "''"
    has_tax_rate = _meta_has("Purchase Invoice Item", "custom_tax_rate")
    tax_rate_col = "COALESCE(pii.custom_tax_rate, 13.0)" if has_tax_rate else "13.0"
    has_tax_amount = _meta_has("Purchase Invoice Item", "custom_tax_amount")
    tax_amount_col = "COALESCE(pii.custom_tax_amount, 0)" if has_tax_amount else "0"
    has_total_amount = _meta_has("Purchase Invoice Item", "custom_total_amount")
    total_amount_col = "COALESCE(pii.custom_total_amount, pii.amount, 0)" if has_total_amount else "COALESCE(pii.amount, 0)"

    sql = f"""
        SELECT
            pii.name AS pii_name,
            pi.name AS pi_name,
            pi.docstatus,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            {type_col} AS invoice_type,
            pi.bill_date,
            pi.posting_date,
            pi.owner,
            pi.outstanding_amount,
            pi.grand_total,
            pii.item_code,
            pii.item_name,
            pii.description,
            COALESCE(item.is_stock_item, 0) AS is_stock_item,
            {spec_col} AS spec,
            {remark_col} AS remarks,
            COALESCE(pii.uom, pii.stock_uom, '') AS uom,
            COALESCE(pii.qty, 1) AS qty,
            COALESCE(pii.rate, 0) AS rate,
            COALESCE(pii.amount, 0) AS amount,
            {tax_rate_col} AS tax_rate,
            {tax_amount_col} AS tax_amount,
            {total_amount_col} AS total_amount,
            COALESCE(pii.warehouse, '') AS warehouse,
            COALESCE(pii.purchase_order, '') AS purchase_order,
            COALESCE(pii.purchase_receipt, '') AS purchase_receipt,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_inner ON rr_inner.name = rii.parent
                WHERE rii.source_pi = pi.name AND rr_inner.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        LEFT JOIN `tabItem` item ON item.name = pii.item_code
        WHERE {where_clause}
        ORDER BY pi.posting_date DESC, pi.name DESC, pii.idx ASC
        LIMIT 1000
    """

    raw_items = frappe.db.sql(sql, params, as_dict=True)
    quota_map = get_purchase_invoices_quota_map([it.pi_name for it in raw_items if it.get("pi_name")])

    # 预载关联的 Payment Entry (付款单)
    pe_by_pi = defaultdict(list)
    if raw_items:
        pi_names = list(dict.fromkeys([it.pi_name for it in raw_items if it.get("pi_name")]))
        if pi_names:
            pe_records = frappe.db.sql("""
                SELECT per.reference_name, per.parent
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Purchase Invoice'
                  AND per.reference_name IN %s
                  AND pe.docstatus = 1
                ORDER BY pe.posting_date DESC, pe.name DESC
            """, (pi_names,), as_dict=True)
            for pe in pe_records:
                if pe.parent not in pe_by_pi[pe.reference_name]:
                    pe_by_pi[pe.reference_name].append(pe.parent)

    # 预载关联的 Stock Entry (领料出库单)
    se_by_pr = defaultdict(list)
    se_by_pi = defaultdict(list)
    if raw_items:
        se_records = frappe.db.sql("""
            SELECT name, purchase_receipt_no, remarks
            FROM `tabStock Entry`
            WHERE docstatus = 1
              AND company IN %s
              AND purpose = 'Material Issue'
        """, (companies,), as_dict=True)
        for se in se_records:
            if se.purchase_receipt_no:
                se_by_pr[se.purchase_receipt_no].append(se.name)
            if se.remarks:
                for it_row in raw_items:
                    if it_row.pi_name in se.remarks and se.name not in se_by_pi[it_row.pi_name]:
                        se_by_pi[it_row.pi_name].append(se.name)

    rows = []
    for it in raw_items:
        snap = quota_map.get(it.pi_name) or {}
        is_overclaimed = bool(snap.get("is_overclaimed"))
        net_outstanding = 0.0 if is_overclaimed else flt(snap.get("available_amount", it.outstanding_amount), 2)
        if match_status == "pending" and net_outstanding <= 0.0001 and not is_overclaimed:
            continue

        linked_ses = list(dict.fromkeys(se_by_pr.get(it.purchase_receipt, []) + se_by_pi.get(it.pi_name, [])))
        linked_se_str = "、".join(linked_ses)

        life = compute_wire_lifecycle_info(
            pi_name=it.pi_name,
            bill_no=it.bill_no,
            invoice_type=it.invoice_type,
            outstanding_amount=net_outstanding,
            linked_pr_names=it.purchase_receipt,
            linked_se_names=linked_se_str,
            linked_rr_names=it.linked_rr_names,
            has_stock_items=bool(it.is_stock_item),
            docstatus=it.docstatus,
        )

        if lifecycle_status and lifecycle_status != "all" and life["status"] != lifecycle_status:
            continue

        rows.append({
            "pii_name": it.pii_name,
            "pi_name": it.pi_name,
            "docstatus": int(it.docstatus or 0),
            "company": it.company,
            "supplier": it.supplier,
            "bill_no": it.bill_no,
            "invoice_type": it.invoice_type,
            "bill_date": str(it.bill_date) if it.bill_date else "",
            "posting_date": str(it.posting_date) if it.posting_date else "",
            "item_code": it.item_code,
            "item_name": it.item_name or it.item_code,
            "spec": it.spec or (it.description if it.description and it.description != it.item_name else "") or "",
            "remarks": it.remarks or "",
            "uom": it.uom,
            "qty": flt(it.qty, 2),
            "rate": flt(it.rate, 2),
            "amount": flt(it.amount, 2),
            "tax_rate": flt(it.tax_rate, 2),
            "tax_amount": flt(it.tax_amount, 2),
            "total_amount": flt(it.total_amount, 2),
            "warehouse": it.warehouse,
            "purchase_receipt": it.purchase_receipt,
            "is_stock_item": int(it.is_stock_item or 0),
            "has_stock_items": bool(it.is_stock_item),
            "linked_pr_names": it.purchase_receipt or "",
            "linked_se_names": linked_se_str,
            "linked_rr_names": it.linked_rr_names or "、".join(o["rr_name"] for o in (snap.get("occupancies") or [])),
            "linked_pe_names": "、".join(pe_by_pi.get(it.pi_name, [])),
            "occupied_amount": flt(snap.get("occupied_amount", 0.0), 2),
            "is_overclaimed": is_overclaimed,
            "overclaimed_amount": flt(snap.get("overclaimed_amount", 0.0), 2),
            "occupancies": snap.get("occupancies") or [],
            "net_available_amount": flt(net_outstanding, 2),
            "owner": it.owner or "",
            "wire_lifecycle_status": life["status"],
            "wire_lifecycle_label": life["label"],
            "wire_lifecycle_badge": life["badge_class"],
            "wire_lifecycle_desc": life["desc"],
            "is_temporary_estimate": life["is_temporary_estimate"],
        })

    attach_full_doc_details(rows, "pi_name", "Purchase Invoice Item")
    return {
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


@frappe.whitelist()
def get_wire_transfer_doc_summary_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query doc-level summary rows for 自办电汇."""
    assert_page_access("wire-transfer-picker", "read")
    companies = _resolve_companies(company)
    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    match_status = filters.get("match_status") or ""
    lifecycle_status = filters.get("lifecycle_status") or "all"

    conditions = [
        "pi.company IN %(companies)s",
        "pi.docstatus < 2",
        "(pi.custom_biz_mode = '自办电汇' OR pi.custom_biz_mode = '电汇申请')",
    ]
    if lifecycle_status == "draft":
        conditions.append("pi.docstatus = 0")
    elif lifecycle_status == "completed":
        conditions.append("pi.docstatus = 1")
    params: dict[str, Any] = {"companies": companies}

    if match_status == "pending":
        conditions.append("pi.outstanding_amount > 0")
    elif match_status == "completed":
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

    has_custom_doc_details = _meta_has("Purchase Invoice", "custom_doc_details")
    doc_details_col = "COALESCE(pi.custom_doc_details, '')" if has_custom_doc_details else "''"
    has_invoice_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    type_col = "COALESCE(pi.custom_invoice_type, '专用发票')" if has_invoice_type else "'专用发票'"

    sql = f"""
        SELECT
            pi.name AS pi_name,
            pi.docstatus,
            pi.company,
            pi.supplier,
            COALESCE(pi.bill_no, '') AS bill_no,
            {type_col} AS invoice_type,
            pi.bill_date,
            pi.posting_date,
            pi.grand_total,
            pi.outstanding_amount,
            pi.owner,
            {doc_details_col} AS custom_doc_details,
            MAX(COALESCE(item.is_stock_item, 0)) AS has_stock_items,
            GROUP_CONCAT(DISTINCT pii.purchase_receipt SEPARATOR '、') AS linked_pr_names,
            GROUP_CONCAT(DISTINCT CONCAT(pii.item_name, ' (', ROUND(pii.qty, 2), ' ', COALESCE(pii.uom, pii.stock_uom, ''), ')') SEPARATOR '、') AS synthesized_details,
            COUNT(pii.name) AS item_count,
            SUM(pii.qty) AS total_qty,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.parent ORDER BY rii.parent DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_inner ON rr_inner.name = rii.parent
                WHERE rii.source_pi = pi.name AND rr_inner.docstatus < 2
            ) AS linked_rr_names
        FROM `tabPurchase Invoice` pi
        LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
        LEFT JOIN `tabItem` item ON item.name = pii.item_code
        WHERE {where_clause}
        GROUP BY pi.name
        ORDER BY (
            CASE 
                WHEN pi.bill_no LIKE '暂估%%' OR pi.bill_no = '' THEN 0
                WHEN pi.outstanding_amount > 0.0001 THEN 1
                ELSE 2
            END
        ) ASC, pi.posting_date DESC, pi.name DESC
        LIMIT 1000
    """

    invoices = frappe.db.sql(sql, params, as_dict=True)
    quota_map = get_purchase_invoices_quota_map([inv.pi_name for inv in invoices if inv.get("pi_name")])

    # 预载关联的 Payment Entry (付款单)
    pe_by_pi = defaultdict(list)
    if invoices:
        pi_names = [inv.pi_name for inv in invoices]
        if pi_names:
            pe_records = frappe.db.sql("""
                SELECT per.reference_name, per.parent
                FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Purchase Invoice'
                  AND per.reference_name IN %s
                  AND pe.docstatus = 1
                ORDER BY pe.posting_date DESC, pe.name DESC
            """, (pi_names,), as_dict=True)
            for pe in pe_records:
                if pe.parent not in pe_by_pi[pe.reference_name]:
                    pe_by_pi[pe.reference_name].append(pe.parent)

    # 预载关联的 Stock Entry (领料出库单)
    se_by_pr = defaultdict(list)
    se_by_pi = defaultdict(list)
    if invoices:
        se_records = frappe.db.sql("""
            SELECT name, purchase_receipt_no, remarks
            FROM `tabStock Entry`
            WHERE docstatus = 1
              AND company IN %s
              AND purpose = 'Material Issue'
        """, (companies,), as_dict=True)
        for se in se_records:
            if se.purchase_receipt_no:
                se_by_pr[se.purchase_receipt_no].append(se.name)
            if se.remarks:
                for inv in invoices:
                    if inv.pi_name in se.remarks and se.name not in se_by_pi[inv.pi_name]:
                        se_by_pi[inv.pi_name].append(se.name)

    rows = []
    for inv in invoices:
        snap = quota_map.get(inv.pi_name) or {}
        is_overclaimed = bool(snap.get("is_overclaimed"))
        net_outstanding = 0.0 if is_overclaimed else flt(snap.get("available_amount", inv.outstanding_amount), 2)
        if match_status == "pending" and net_outstanding <= 0.0001 and not is_overclaimed:
            continue

        prs = [p.strip() for p in (inv.linked_pr_names or "").split("、") if p.strip()]
        matched_ses = []
        for pr_name in prs:
            matched_ses.extend(se_by_pr.get(pr_name, []))
        matched_ses.extend(se_by_pi.get(inv.pi_name, []))
        linked_se_names = "、".join(list(dict.fromkeys(matched_ses)))

        life = compute_wire_lifecycle_info(
            pi_name=inv.pi_name,
            bill_no=inv.bill_no,
            invoice_type=inv.invoice_type,
            outstanding_amount=net_outstanding,
            linked_pr_names=inv.linked_pr_names,
            linked_se_names=linked_se_names,
            linked_rr_names=inv.linked_rr_names,
            has_stock_items=bool(inv.has_stock_items),
            docstatus=inv.docstatus,
        )

        if lifecycle_status and lifecycle_status != "all" and life["status"] != lifecycle_status:
            continue

        rows.append({
            "pi_name": inv.pi_name,
            "docstatus": int(inv.docstatus or 0),
            "company": inv.company,
            "supplier": inv.supplier,
            "bill_no": inv.bill_no,
            "invoice_type": inv.invoice_type,
            "bill_date": str(inv.bill_date) if inv.bill_date else "",
            "posting_date": str(inv.posting_date) if inv.posting_date else "",
            "grand_total": flt(inv.grand_total, 2),
            "outstanding_amount": flt(inv.outstanding_amount, 2),
            "occupied_amount": flt(snap.get("occupied_amount", 0.0), 2),
            "is_overclaimed": is_overclaimed,
            "overclaimed_amount": flt(snap.get("overclaimed_amount", 0.0), 2),
            "occupancies": snap.get("occupancies") or [],
            "net_available_amount": flt(net_outstanding, 2),
            "custom_doc_details": inv.custom_doc_details or inv.synthesized_details or "",
            "item_count": inv.item_count or 0,
            "total_qty": flt(inv.total_qty or 0, 2),
            "has_stock_items": bool(inv.has_stock_items),
            "linked_pr_names": inv.linked_pr_names or "",
            "linked_se_names": linked_se_names,
            "linked_rr_names": inv.linked_rr_names or "、".join(o["rr_name"] for o in (snap.get("occupancies") or [])),
            "linked_pe_names": "、".join(pe_by_pi.get(inv.pi_name, [])),
            "owner": inv.owner or "",
            "wire_lifecycle_status": life["status"],
            "wire_lifecycle_label": life["label"],
            "wire_lifecycle_badge": life["badge_class"],
            "wire_lifecycle_desc": life["desc"],
            "is_temporary_estimate": life["is_temporary_estimate"],
        })

    attach_full_doc_details(rows, "pi_name", "Purchase Invoice Item")
    return {
        "companies": companies,
        "count": len(rows),
        "rows": rows,
    }


# =========================================================================
# 3. Create Self-Service Wire Transfer Bundle (无 PO 架构 · 支持暂估与在途)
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


def _prepare_wl_wire_transfer_item(new_item, raw_item_code: str, row: dict, uom_str: str) -> None:
    """Configure auto-generated WL-.##### Item fields for self-service wire transfer bundle."""
    clean_code = (raw_item_code or "").strip()
    resolved_name = (row.get("item_name") or "").strip()
    if not resolved_name and clean_code != "WL-######":
        resolved_name = clean_code
    if not resolved_name:
        frappe.throw(_("物料名称不能为空。"))

    is_service = any(
        k in resolved_name or k in uom_str
        for k in ("服务", "费", "维保", "保养", "运费", "维修", "咨询", "租赁", "检测", "试验", "加工", "次", "项")
    )
    new_item.item_name = resolved_name
    _sync_wl_item_series_if_needed()
    if frappe.db.get_default("item_naming_by") == "Naming Series":
        new_item.naming_series = "WL-.#####"
        new_item.item_code = ""
    else:
        from frappe.model.naming import make_autoname

        new_item.item_code = make_autoname("WL-.#####", "Item", new_item)

    new_item.item_group = "All Item Groups"
    new_item.stock_uom = uom_str
    new_item.is_stock_item = 0 if is_service else 1
    new_item.description = (row.get("spec") or row.get("remarks") or resolved_name).strip()

@frappe.whitelist(methods=["POST"])
def create_self_service_wire_transfer_bundle(
    company: str,
    supplier: str,
    bill_no: str | None = None,
    bill_date: str | None = None,
    invoice_type: str = "专用发票",
    warehouse: str | None = None,
    is_temporary_estimate: int | bool = 0,
    auto_receive_stock: int | bool = 1,
    auto_issue_stock: int | bool = 1,
    create_reimbursement_request: int | bool = 1,
    applicant: str | None = None,
    items: str | list | None = None,
    submit_doc: int | bool = 1,
    collapse_in_bill: int | bool = 0,
    fold_remark: str | None = None,
) -> dict:
    """
    One-click generation of 自办电汇 bundle:
    - If is_temporary_estimate: auto generate 暂估-WT-... placeholder
    - If auto_receive_stock: creates and submits PR (for stock items)
    - Creates and submits PI
    - If auto_issue_stock: creates and submits Stock Entry (Material Issue)
    - If create_reimbursement_request: creates and submits Reimbursement Request
    """
    assert_page_access("wire-transfer-picker", "write")
    assert_company_access(company)

    if invoice_type == "无发票":
        supplier = ensure_no_invoice_supplier()
    else:
        if not supplier or not supplier.strip():
            frappe.throw(_("请提供有效的供应商名称。"))
        supplier = supplier.strip()

        # Resolve Supplier or create on the fly
        if not frappe.db.exists("Supplier", supplier):
            sup_by_name = frappe.db.get_value("Supplier", {"supplier_name": supplier}, "name")
            if sup_by_name:
                supplier = sup_by_name
            else:
                assert_doctype_permission("Supplier", "create")
                new_sup = frappe.new_doc("Supplier")
                new_sup.supplier_name = supplier
                new_sup.supplier_group = "All Supplier Groups"
                new_sup.supplier_type = "Company"
                new_sup.insert()
                supplier = new_sup.name

    is_temporary_estimate = bool(int(is_temporary_estimate or 0))
    bill_date_str = get_effective_work_date(bill_date)

    if invoice_type == "无发票":
        bill_no = ""
    elif is_temporary_estimate or not bill_no or not bill_no.strip():
        # Auto-generate temporary estimate bill number
        unique_hash = frappe.generate_hash(length=4).upper()
        bill_no = f"暂估-WT-{bill_date_str.replace('-', '')}-{unique_hash}"
        if invoice_type not in ("专用发票", "普通发票", "无发票"): invoice_type = "专用发票"
    else:
        bill_no = bill_no.strip()
        # Check duplicate
        existing_pi = frappe.db.get_value(
            "Purchase Invoice",
            {"supplier": supplier, "bill_no": bill_no, "docstatus": ["!=", 2]},
            ["name", "posting_date"],
            as_dict=True,
        )
        if existing_pi:
            frappe.throw(
                _("发票号【{0}】已在采购发票【{1}】（供应商：{2}，记账日期：{3}）中录入，禁止重复使用！").format(
                    bill_no, existing_pi.name, supplier, existing_pi.posting_date
                )
            )

    if isinstance(items, str):
        items = frappe.parse_json(items) or []
    items = list(items or [])

    if not items:
        frappe.throw(_("请录入至少一行有效的发票物料明细。"))

    auto_receive_stock = bool(int(auto_receive_stock))
    auto_issue_stock = bool(int(auto_issue_stock))
    create_reimbursement_request = bool(int(create_reimbursement_request))
    submit_doc = bool(int(submit_doc))

    # Resolve Default Warehouse if not provided
    if not warehouse:
        if frappe.db.exists("Warehouse", f"Goods In Transit - {company}"):
            warehouse = f"Goods In Transit - {company}"
        elif frappe.db.exists("Warehouse", f"Stores - {company}"):
            warehouse = f"Stores - {company}"
        else:
            wh_list = frappe.get_all("Warehouse", filters={"company": company, "is_group": 0}, limit=1)
            warehouse = wh_list[0].name if wh_list else ""

    # Validate items and enrich stock metadata
    validated_items = []
    has_stock_items = False

    for idx, row in enumerate(items, 1):
        item_code = (row.get("item_code") or "").strip()
        if not item_code:
            continue

        item_meta = frappe.db.get_value(
            "Item",
            item_code,
            ["item_name", "stock_uom", "is_stock_item", "item_group", "description"],
            as_dict=True
        )
        uom_str = (row.get("uom") or "Nos").strip()
        if uom_str and not frappe.db.exists("UOM", uom_str):
            try:
                new_uom = frappe.new_doc("UOM")
                new_uom.uom_name = uom_str
                new_uom.flags.ignore_permissions = True
                new_uom.insert()
            except Exception:
                uom_str = "Nos"

        if not item_meta:
            # Auto create Item if not existing with smart service / non-stock detection
            new_item = frappe.new_doc("Item")
            _prepare_wl_wire_transfer_item(new_item, item_code, row, uom_str)
            new_item.flags.ignore_permissions = True
            new_item.insert()
            item_code = new_item.name
            row["item_code"] = new_item.name
            row["item_name"] = new_item.item_name
            item_meta = frappe._dict({
                "item_name": new_item.item_name,
                "stock_uom": new_item.stock_uom,
                "is_stock_item": new_item.is_stock_item,
                "item_group": "All Item Groups",
                "description": new_item.description,
            })

        qty = flt(row.get("qty") or 0)
        if qty <= 0:
            frappe.throw(_("第 {0} 行物料 [{1}] 数量必须大于 0。").format(idx, item_code))

        rate = flt(row.get("rate") if row.get("rate") is not None else 0)
        if rate <= 0:
            frappe.throw(_("第 {0} 行物料 [{1}] 单价不能为 0！请输入有效单价。").format(idx, item_code))

        amount = flt(row.get("amount") or (qty * rate), 2)
        if amount <= 0:
            frappe.throw(_("第 {0} 行物料 [{1}] 金额不能为 0！").format(idx, item_code))

        default_wt_rate = 0.0 if is_temporary_estimate else 13.0
        raw_wt_rate = row.get("tax_rate")
        tax_rate = (
            0.0
            if invoice_type == "无发票"
            else flt(raw_wt_rate if (raw_wt_rate is not None and raw_wt_rate != "") else default_wt_rate, 2)
        )
        raw_wt_tax = row.get("tax_amount")
        tax_amount = (
            0.0
            if invoice_type == "无发票"
            else flt(raw_wt_tax if (raw_wt_tax is not None and raw_wt_tax != "") else (amount * (tax_rate / 100.0)), 2)
        )
        raw_wt_total = row.get("total_amount")
        total_amount = (
            amount
            if invoice_type == "无发票"
            else flt(raw_wt_total if (raw_wt_total is not None and raw_wt_total != "") else (amount + tax_amount), 2)
        )

        is_stock = bool(item_meta.is_stock_item)
        if is_stock:
            has_stock_items = True

        row_warehouse = (row.get("warehouse") or warehouse).strip()
        if is_stock and not row_warehouse:
            frappe.throw(_("物料 [{0}] 为库存品，必须指定有效的入库仓库。").format(item_code))

        validated_items.append({
            "item_code": item_code,
            "item_name": (row.get("item_name") or item_meta.item_name or item_code).strip(),
            "uom": (row.get("uom") or item_meta.stock_uom or "Nos").strip(),
            "stock_uom": item_meta.stock_uom or "Nos",
            "is_stock_item": is_stock,
            "item_group": item_meta.item_group,
            "qty": qty,
            "rate": rate,
            "amount": amount,
            "tax_rate": tax_rate,
            "tax_amount": tax_amount,
            "total_amount": total_amount,
            "warehouse": row_warehouse,
            "spec": (row.get("spec") or "").strip(),
            "remarks": (row.get("remarks") or row.get("description") or "").strip(),
        })

    if not validated_items:
        frappe.throw(_("请录入至少一行有效的物料明细。"))

    # 1. 如果包含库存品且勾选了自动入库，直接生成并提交采购入库单 (Purchase Receipt)，无需 PO
    created_pr_name = None
    pr_item_map = {}
    if auto_receive_stock and has_stock_items:
        pr = frappe.new_doc("Purchase Receipt")
        pr.company = company
        pr.supplier = supplier
        pr.posting_date = bill_date_str
        if _meta_has("Purchase Receipt", "custom_biz_mode"):
            pr.custom_biz_mode = "自办电汇"

        for it in validated_items:
            if not it["is_stock_item"]:
                continue
            pr_row = {
                "item_code": it["item_code"],
                "item_name": it["item_name"],
                "description": it["remarks"] or it["spec"] or it["item_name"],
                "item_group": it["item_group"],
                "uom": it["uom"],
                "stock_uom": it["stock_uom"],
                "qty": it["qty"],
                "rate": it["rate"],
                "amount": it["amount"],
                "warehouse": it["warehouse"],
            }
            if _meta_has("Purchase Receipt Item", "custom_spec_model"):
                pr_row["custom_spec_model"] = it["spec"]
            if _meta_has("Purchase Receipt Item", "custom_line_remark"):
                pr_row["custom_line_remark"] = it["remarks"]
            if _meta_has("Purchase Receipt Item", "custom_tax_rate"):
                pr_row["custom_tax_rate"] = it["tax_rate"]
            if _meta_has("Purchase Receipt Item", "custom_tax_amount"):
                pr_row["custom_tax_amount"] = it["tax_amount"]
            if _meta_has("Purchase Receipt Item", "custom_gross_amount"):
                pr_row["custom_gross_amount"] = it["total_amount"]
            if _meta_has("Purchase Receipt Item", "custom_total_amount"):
                pr_row["custom_total_amount"] = it["total_amount"]
            pr.append("items", pr_row)

        if pr.items:
            pr.flags.ignore_permissions = True
            pr.insert()
            if submit_doc:
                pr.submit()
            created_pr_name = pr.name
            pr_item_map = {item.item_code: item.name for item in pr.items}

    # 2. 自动生成并提交采购发票 (Purchase Invoice)
    pi = frappe.new_doc("Purchase Invoice")
    pi.company = company
    pi.supplier = supplier
    pi.bill_no = bill_no
    pi.bill_date = bill_date_str
    pi.posting_date = bill_date_str
    if _meta_has("Purchase Invoice", "custom_biz_mode"):
        pi.custom_biz_mode = "自办电汇"
    if _meta_has("Purchase Invoice", "custom_invoice_type"):
        pi.custom_invoice_type = invoice_type or "专用发票"

    for it in validated_items:
        pi_row = {
            "item_code": it["item_code"],
            "item_name": it["item_name"],
            "description": it["remarks"] or it["spec"] or it["item_name"],
            "item_group": it["item_group"],
            "uom": it["uom"],
            "stock_uom": it["stock_uom"],
            "qty": it["qty"],
            "rate": it["rate"],
            "amount": it["amount"],
            "warehouse": it["warehouse"],
            "purchase_receipt": created_pr_name if (it["is_stock_item"] and created_pr_name) else "",
            "pr_detail": pr_item_map.get(it["item_code"]) if (it["is_stock_item"] and created_pr_name) else "",
        }
        if _meta_has("Purchase Invoice Item", "custom_spec_model"):
            pi_row["custom_spec_model"] = it["spec"]
        if _meta_has("Purchase Invoice Item", "custom_line_remark"):
            pi_row["custom_line_remark"] = it["remarks"]
        if _meta_has("Purchase Invoice Item", "custom_tax_rate"):
            pi_row["custom_tax_rate"] = it["tax_rate"]
        if _meta_has("Purchase Invoice Item", "custom_tax_amount"):
            pi_row["custom_tax_amount"] = it["tax_amount"]
        if _meta_has("Purchase Invoice Item", "custom_gross_amount"):
            pi_row["custom_gross_amount"] = it["total_amount"]
        if _meta_has("Purchase Invoice Item", "custom_total_amount"):
            pi_row["custom_total_amount"] = it["total_amount"]
        pi.append("items", pi_row)

    pi.flags.ignore_permissions = True
    pi.insert()
    if submit_doc:
        pi.submit()

    # 3. 自动生成并提交领料出库单 (Stock Entry - Material Issue)，实现即入即出
    created_se_name = None
    if submit_doc and auto_issue_stock and has_stock_items and created_pr_name:
        se = frappe.new_doc("Stock Entry")
        se.company = company
        se.stock_entry_type = "Material Issue"
        se.purpose = "Material Issue"
        se.posting_date = bill_date_str
        se.from_warehouse = warehouse
        se.purchase_receipt_no = created_pr_name
        se.remarks = f"自办电汇领料出库 · 发票: {pi.name} · 入库单: {created_pr_name}"
        if _meta_has("Stock Entry", "custom_biz_mode"):
            se.custom_biz_mode = "自办电汇"

        _append_wire_stock_entry_items(se, validated_items, warehouse)

        if se.items:
            se.flags.ignore_permissions = True
            se.insert()
            se.submit()
            created_se_name = se.name

    # 4. 自动创建报销/电汇整算单 (Reimbursement Request)
    created_rr_name = None
    if create_reimbursement_request and frappe.db.exists("DocType", "Reimbursement Request"):
        rr = frappe.new_doc("Reimbursement Request")
        rr.company = company
        rr.title = f"自办电汇整算_{supplier}_{bill_no}"
        rr.applicant = applicant or frappe.session.user
        rr.posting_date = bill_date_str
        rr.supplier = supplier
        if _meta_has("Reimbursement Request", "custom_biz_mode"):
            rr.custom_biz_mode = "自办电汇"
        if _meta_has("Reimbursement Request", "reimbursement_payee"):
            rr.reimbursement_payee = ""
        if _meta_has("Reimbursement Request", "custom_payment_method"):
            rr.custom_payment_method = "电汇"
        apply_bill_folding_if_requested(
            rr,
            collapse_in_bill,
            fold_remark=fold_remark,
            require_fold_remark=bool(submit_doc),
        )

        for pii in pi.items:
            rr_row = {
                "source_pi": pi.name,
                "source_pi_item": pii.name,
                "item_name": pii.item_name or pii.item_code,
                "description": pii.description or pii.item_name,
                "qty": pii.qty,
                "rate": pii.rate,
                "amount": flt(pii.get("custom_gross_amount") or pii.amount or (pii.qty * pii.rate), 2),
                "claimed_amount": flt(pii.get("custom_gross_amount") or pii.amount or (pii.qty * pii.rate), 2),
                "supplier": supplier,
                "invoice_no": bill_no,
            }
            if _meta_has("Reimbursement Invoice Item", "custom_line_remark"):
                rr_row["custom_line_remark"] = pii.get("custom_line_remark") or ""
            if _meta_has("Reimbursement Invoice Item", "tax_rate"):
                rr_row["tax_rate"] = pii.get("custom_tax_rate") or pii.get("tax_rate") or (0 if is_temporary_estimate else 13)
            if _meta_has("Reimbursement Invoice Item", "tax_amount"):
                rr_row["tax_amount"] = pii.get("custom_tax_amount") or 0
            rr.append("invoice_items", rr_row)

        rr.flags.ignore_permissions = True
        rr.insert()
        rr.submit()
        created_rr_name = rr.name

    return {
        "success": True,
        "pr_name": created_pr_name,
        "pi_name": pi.name,
        "se_name": created_se_name,
        "rr_name": created_rr_name,
        "grand_total": flt(pi.grand_total or pi.total),
        "is_temporary_estimate": is_temporary_estimate,
        "message": _("自办电汇单据生成成功！发票：{0}，入库单：{1}，出库单：{2}，整算单：{3}").format(
            pi.name,
            created_pr_name or "在途待到货确认",
            created_se_name or "未出库",
            created_rr_name or "未生成整算单",
        ),
    }


# =========================================================================
# 4. One-Click Actions: 确认入库 & 补录发票
# =========================================================================

@frappe.whitelist(methods=["POST"])
def receive_wire_transfer_stock(
    pi_names: list | str,
    warehouse: str | None = None,
    auto_issue: int | bool = 1,
) -> dict:
    """One-click receive stock (PR + optional SE) for in-transit (paid_pending_receipt) wire transfer invoices."""
    assert_page_access("wire-transfer-picker", "write")
    if isinstance(pi_names, str):
        pi_names = frappe.parse_json(pi_names) or []
    pi_names = list(dict.fromkeys(pi_names or []))

    if not pi_names:
        frappe.throw(_("请选择需要确认入库的自办电汇发票。"))

    auto_issue = bool(int(auto_issue))
    results = []

    for pi_name in pi_names:
        pi = frappe.get_doc("Purchase Invoice", pi_name)
        assert_company_access(pi.company)

        # Check existing PR
        existing_prs = [item.purchase_receipt for item in pi.items if item.purchase_receipt]
        if existing_prs:
            continue

        # Filter stock items
        stock_items = []
        for pii in pi.items:
            is_stock = frappe.db.get_value("Item", pii.item_code, "is_stock_item")
            if is_stock:
                stock_items.append(pii)

        if not stock_items:
            continue

        target_wh = warehouse or stock_items[0].warehouse or f"Goods In Transit - {pi.company}"

        # 1. Create and submit Purchase Receipt
        pr = frappe.new_doc("Purchase Receipt")
        pr.company = pi.company
        pr.supplier = pi.supplier
        pr.posting_date = nowdate()
        if _meta_has("Purchase Receipt", "custom_biz_mode"):
            pr.custom_biz_mode = "自办电汇"

        for sit in stock_items:
            line_remark = (getattr(sit, "custom_line_remark", None) or getattr(sit, "description", None) or sit.item_name or "").strip()
            pr_row = {
                "item_code": sit.item_code,
                "item_name": sit.item_name,
                "description": sit.description or sit.item_name,
                "uom": sit.uom or sit.stock_uom,
                "stock_uom": sit.stock_uom or sit.uom,
                "qty": sit.qty,
                "rate": sit.rate,
                "amount": sit.amount,
                "warehouse": sit.warehouse or target_wh,
            }
            if getattr(sit, "material_request", None):
                pr_row["material_request"] = sit.material_request
            if getattr(sit, "material_request_item", None):
                pr_row["material_request_item"] = sit.material_request_item
            if getattr(sit, "purchase_order", None):
                pr_row["purchase_order"] = sit.purchase_order
            if getattr(sit, "po_detail", None):
                pr_row["purchase_order_item"] = sit.po_detail
            if _meta_has("Purchase Receipt Item", "custom_spec_model") and getattr(sit, "custom_spec_model", None):
                pr_row["custom_spec_model"] = sit.custom_spec_model
            if _meta_has("Purchase Receipt Item", "custom_line_remark") and line_remark:
                pr_row["custom_line_remark"] = line_remark
            if _meta_has("Purchase Receipt Item", "custom_tax_rate"):
                pr_row["custom_tax_rate"] = flt(getattr(sit, "custom_tax_rate", 0))
            if _meta_has("Purchase Receipt Item", "custom_tax_amount"):
                pr_row["custom_tax_amount"] = flt(getattr(sit, "custom_tax_amount", 0))
            if _meta_has("Purchase Receipt Item", "custom_gross_amount") and hasattr(sit, "custom_gross_amount"):
                pr_row["custom_gross_amount"] = flt(getattr(sit, "custom_gross_amount", 0))
            if _meta_has("Purchase Receipt Item", "custom_total_amount") and hasattr(sit, "custom_total_amount"):
                pr_row["custom_total_amount"] = flt(getattr(sit, "custom_total_amount", 0))
            pr.append("items", pr_row)

        pr.flags.ignore_permissions = True
        pr.insert()
        pr.submit()

        # Update PI items with PR reference
        for pii in pi.items:
            if pii.item_code in [s.item_code for s in stock_items]:
                pii.db_set("purchase_receipt", pr.name)

        # 2. Optional Stock Entry (Material Issue)
        se_name = None
        if auto_issue:
            se = frappe.new_doc("Stock Entry")
            se.company = pi.company
            se.stock_entry_type = "Material Issue"
            se.purpose = "Material Issue"
            se.posting_date = nowdate()
            se.from_warehouse = target_wh
            se.purchase_receipt_no = pr.name
            se.remarks = f"自办电汇到货确认出库 · 发票: {pi.name} · 入库单: {pr.name}"
            if _meta_has("Stock Entry", "custom_biz_mode"):
                se.custom_biz_mode = "自办电汇"

            _append_wire_stock_entry_items(se, stock_items, target_wh)

            if se.items:
                se.flags.ignore_permissions = True
                se.insert()
                se.submit()
                se_name = se.name

        pi.add_comment("Comment", text=f"【自办电汇】到货确认入库完成：入库单 {pr.name}" + (f"，出库单 {se_name}" if se_name else ""))
        results.append({
            "pi_name": pi.name,
            "pr_name": pr.name,
            "se_name": se_name,
        })

    return {
        "success": True,
        "count": len(results),
        "results": results,
        "message": _("到货确认入库完成！共处理 {0} 笔发票的实物入库。").format(len(results)),
    }


@frappe.whitelist(methods=["POST"])
def complete_wire_transfer_invoice(
    pi_name: str,
    bill_no: str,
    bill_date: str | None = None,
    invoice_type: str = "专用发票",
) -> dict:
    """One-click complete official tax invoice for temporary estimate (received_pending_invoice) records."""
    assert_page_access("wire-transfer-picker", "write")
    if not pi_name:
        frappe.throw(_("请提供需要补录发票的采购发票编号。"))

    is_no_invoice = (invoice_type or "").strip() == "无发票"
    if not is_no_invoice and (not bill_no or not bill_no.strip()):
        frappe.throw(_("正式发票号码不能为空，请输入有效的税局发票号码。"))

    bill_no = "" if is_no_invoice else bill_no.strip()
    bill_date_str = get_effective_work_date(bill_date)

    pi = frappe.get_doc("Purchase Invoice", pi_name)
    assert_company_access(pi.company)

    # Check duplicate
    if not is_no_invoice:
        dup = frappe.db.get_value(
            "Purchase Invoice",
            {"supplier": pi.supplier, "bill_no": bill_no, "name": ["!=", pi_name], "docstatus": ["!=", 2]},
            ["name", "posting_date"],
            as_dict=True,
        )
        if dup:
            frappe.throw(
                _("发票号【{0}】已存在于发票【{1}】中，禁止重复登记！").format(bill_no, dup.name)
            )

    # Update Purchase Invoice
    if is_no_invoice:
        no_inv_sup = ensure_no_invoice_supplier()
        pi.db_set("supplier", no_inv_sup)
        pi.db_set("supplier_name", NO_INVOICE_SUPPLIER)
    pi.db_set("bill_no", bill_no)
    pi.db_set("bill_date", bill_date_str)
    if _meta_has("Purchase Invoice", "custom_invoice_type"):
        pi.db_set("custom_invoice_type", invoice_type or "专用发票")

    # Update linked Reimbursement Request items
    if frappe.db.exists("DocType", "Reimbursement Invoice Item"):
        if is_no_invoice:
            frappe.db.sql("""
                UPDATE `tabReimbursement Invoice Item`
                SET invoice_no = '无票', supplier = %s
                WHERE source_pi = %s
            """, (NO_INVOICE_SUPPLIER, pi_name))
        else:
            frappe.db.sql("""
                UPDATE `tabReimbursement Invoice Item`
                SET invoice_no = %s
                WHERE source_pi = %s
            """, (bill_no, pi_name))

    pi.add_comment("Comment", text=f"【自办电汇】已补录税局正式发票：{bill_no}（开票日期：{bill_date_str}，类型：{invoice_type}）")

    return {
        "success": True,
        "pi_name": pi.name,
        "bill_no": bill_no,
        "message": _("正式发票补录成功！发票号：{0}").format(bill_no),
    }


# =========================================================================
# 5. Batch Issue All Stock ("全部出库") & Link Reimbursement Request
# =========================================================================

@frappe.whitelist(methods=["POST"])
def issue_all_wire_transfer_stock(pi_names: list | str) -> dict:
    """Batch create Stock Entry (Material Issue) for selected wire transfer Purchase Invoices."""
    assert_page_access("wire-transfer-picker", "write")
    if isinstance(pi_names, str):
        pi_names = frappe.parse_json(pi_names) or []
    pi_names = list(dict.fromkeys(pi_names or []))

    if not pi_names:
        frappe.throw(_("请选择需要出库的自办电汇发票记录。"))

    created_ses = []
    created_rrs = []

    for pi_name in pi_names:
        pi = frappe.get_doc("Purchase Invoice", pi_name)
        assert_company_access(pi.company)

        # 检查是否已有出库单
        existing_se = frappe.db.sql("""
            SELECT name FROM `tabStock Entry`
            WHERE docstatus = 1
              AND purpose = 'Material Issue'
              AND (
                  remarks LIKE %s
                  OR (purchase_receipt_no IS NOT NULL AND purchase_receipt_no != '' AND purchase_receipt_no IN (
                      SELECT DISTINCT purchase_receipt FROM `tabPurchase Invoice Item`
                      WHERE parent = %s AND purchase_receipt IS NOT NULL AND purchase_receipt != ''
                  ))
              )
            LIMIT 1
        """, (f"%{pi_name}%", pi_name))

        pr_name = None
        for item in pi.items:
            if item.purchase_receipt:
                pr_name = item.purchase_receipt
                break

        if not existing_se:
            # 查找库存品并生成出库单
            stock_items = []
            for item in pi.items:
                is_stock = frappe.db.get_value("Item", item.item_code, "is_stock_item")
                if is_stock:
                    stock_items.append(item)

            if stock_items:
                se = frappe.new_doc("Stock Entry")
                se.company = pi.company
                se.stock_entry_type = "Material Issue"
                se.purpose = "Material Issue"
                se.posting_date = pi.posting_date or get_effective_work_date()
                se.from_warehouse = stock_items[0].warehouse or f"Goods In Transit - {pi.company}"
                if pr_name:
                    se.purchase_receipt_no = pr_name
                se.remarks = f"自办电汇领料出库 · 发票: {pi.name}" + (f" · 入库单: {pr_name}" if pr_name else "")
                if _meta_has("Stock Entry", "custom_biz_mode"):
                    se.custom_biz_mode = "自办电汇"

                _append_wire_stock_entry_items(se, stock_items, se.from_warehouse)

                if se.items:
                    se.flags.ignore_permissions = True
                    se.insert()
                    se.submit()
                    created_ses.append({"pi_name": pi.name, "se_name": se.name})

        # 检查是否已有关联整算单 (Reimbursement Request)
        existing_rr = frappe.db.sql("""
            SELECT parent FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rii.source_pi = %s AND rr.docstatus < 2
            LIMIT 1
        """, (pi_name,))

        if not existing_rr and frappe.db.exists("DocType", "Reimbursement Request"):
            rr = frappe.new_doc("Reimbursement Request")
            rr.company = pi.company
            rr.title = f"自办电汇整算_{pi.supplier}_{pi.bill_no or pi.name}"
            rr.applicant = pi.owner or frappe.session.user
            rr.posting_date = pi.posting_date or get_effective_work_date()
            rr.supplier = pi.supplier
            if _meta_has("Reimbursement Request", "custom_biz_mode"):
                rr.custom_biz_mode = "自办电汇"
            if _meta_has("Reimbursement Request", "reimbursement_payee"):
                rr.reimbursement_payee = ""
            if _meta_has("Reimbursement Request", "custom_payment_method"):
                rr.custom_payment_method = "电汇"

            for pii in pi.items:
                rr_row = {
                    "source_pi": pi.name,
                    "source_pi_item": pii.name,
                    "item_name": pii.item_name or pii.item_code,
                    "description": pii.description or pii.item_name,
                    "qty": pii.qty,
                    "rate": pii.rate,
                    "amount": flt(pii.amount or (pii.qty * pii.rate), 2),
                    "claimed_amount": flt(pii.amount or (pii.qty * pii.rate), 2),
                    "supplier": pi.supplier,
                    "invoice_no": pi.bill_no or "",
                }
                if _meta_has("Reimbursement Invoice Item", "custom_line_remark"):
                    rr_row["custom_line_remark"] = pii.get("custom_line_remark") or ""
                if _meta_has("Reimbursement Invoice Item", "tax_rate"):
                    rr_row["tax_rate"] = pii.get("custom_tax_rate") or pii.get("tax_rate") or 13
                if _meta_has("Reimbursement Invoice Item", "tax_amount"):
                    rr_row["tax_amount"] = pii.get("custom_tax_amount") or 0
                rr.append("invoice_items", rr_row)

            rr.flags.ignore_permissions = True
            rr.insert()
            rr.submit()
            created_rrs.append({"pi_name": pi.name, "rr_name": rr.name})

    msg = _("全部出库与整算关联处理完成！共生成 {0} 张领料出库单，{1} 张整算单。").format(
        len(created_ses), len(created_rrs)
    )

    return {
        "success": True,
        "issued_count": len(created_ses),
        "created_ses": created_ses,
        "created_rrs": created_rrs,
        "message": msg,
    }


# =========================================================================
# 6. Single Document Quick Creation RPCs (PR, SE, RR)
# =========================================================================

@frappe.whitelist(methods=["POST"])
def create_wire_transfer_stock_entry(pi_name: str, warehouse: str | None = None) -> dict:
    """Create a single Stock Entry (Material Issue) for a wire transfer Purchase Invoice."""
    assert_page_access("wire-transfer-picker", "write")
    if not pi_name or not pi_name.strip():
        frappe.throw(_("请指定自办发票号。"))
    pi = frappe.get_doc("Purchase Invoice", pi_name.strip())
    assert_company_access(pi.company)

    # 查找库存品
    stock_items = []
    for item in pi.items:
        is_stock = frappe.db.get_value("Item", item.item_code, "is_stock_item")
        if is_stock:
            stock_items.append(item)

    if not stock_items:
        frappe.throw(_("发票【{0}】中无库存物料，无需生成出库单。").format(pi.name))

    pr_name = None
    for item in pi.items:
        if item.purchase_receipt:
            pr_name = item.purchase_receipt
            break

    target_wh = (warehouse or "").strip()
    if not target_wh:
        for item in stock_items:
            if item.warehouse:
                target_wh = item.warehouse
                break
    if not target_wh and pr_name:
        pr_wh = frappe.db.get_value("Purchase Receipt Item", {"parent": pr_name}, "warehouse")
        if pr_wh:
            target_wh = pr_wh
    if not target_wh:
        target_wh = f"Goods In Transit - {pi.company}"
        if not frappe.db.exists("Warehouse", target_wh):
            target_wh = frappe.db.get_value("Warehouse", {"company": pi.company, "is_group": 0}, "name")

    se = frappe.new_doc("Stock Entry")
    se.company = pi.company
    se.stock_entry_type = "Material Issue"
    se.purpose = "Material Issue"
    se.posting_date = pi.posting_date or get_effective_work_date()
    se.from_warehouse = target_wh
    if pr_name:
        se.purchase_receipt_no = pr_name
    se.remarks = f"自办电汇领料出库 · 发票: {pi.name}" + (f" · 入库单: {pr_name}" if pr_name else "")
    if _meta_has("Stock Entry", "custom_biz_mode"):
        se.custom_biz_mode = "自办电汇"

    _append_wire_stock_entry_items(se, stock_items, target_wh)

    se.flags.ignore_permissions = True
    se.insert()
    se.submit()

    pi.add_comment("Comment", text=f"【自办电汇】已补建领料出库单：{se.name}")

    return {
        "success": True,
        "se_name": se.name,
        "message": _("领料出库单创建成功！单号：{0}").format(se.name),
    }


@frappe.whitelist(methods=["POST"])
def create_wire_transfer_reimbursement_request(pi_name: str, requested_amount: float | None = None) -> dict:
    """Create a Reimbursement Request for a wire transfer Purchase Invoice respecting remaining quota."""
    assert_page_access("wire-transfer-picker", "write")
    if not pi_name or not pi_name.strip():
        frappe.throw(_("请指定自办发票号。"))
    pi = frappe.get_doc("Purchase Invoice", pi_name.strip())
    assert_company_access(pi.company)

    if not frappe.db.exists("DocType", "Reimbursement Request"):
        frappe.throw(_("未安装或未启用整算报销模块 (Reimbursement Request)。"))

    snapshot = get_purchase_invoice_quota_snapshot(pi.name) or {}
    if snapshot.get("is_overclaimed"):
        frappe.throw(_build_quota_conflict_message(snapshot))

    available = flt(snapshot.get("available_amount", 0.0), 2)
    req_amt = flt(requested_amount, 2) if requested_amount is not None and flt(requested_amount) > 0 else available
    if available <= 0.0001:
        frappe.throw(_build_quota_conflict_message(snapshot, req_amt))
    if req_amt > available + 0.01:
        frappe.throw(_build_quota_conflict_message(snapshot, req_amt))

    candidates = get_purchase_invoice_item_candidates(
        company=pi.company,
        purchase_invoice_names=[pi.name],
        requested_amounts={pi.name: req_amt},
    )

    rr = frappe.new_doc("Reimbursement Request")
    rr.company = pi.company
    rr.title = f"自办电汇整算_{pi.supplier}_{pi.bill_no or pi.name}"
    rr.applicant = pi.owner or frappe.session.user
    rr.posting_date = pi.posting_date or get_effective_work_date()
    rr.supplier = pi.supplier
    if _meta_has("Reimbursement Request", "custom_biz_mode"):
        rr.custom_biz_mode = "自办电汇"
    if _meta_has("Reimbursement Request", "reimbursement_payee"):
        rr.reimbursement_payee = ""
    if _meta_has("Reimbursement Request", "custom_payment_method"):
        rr.custom_payment_method = "电汇"

    pii_map = {it.name: it for it in pi.items}
    for cand in candidates:
        row_data = dict(cand["row"])
        pii = pii_map.get(cand["source_pi_item"])
        if pii:
            if _meta_has("Reimbursement Invoice Item", "custom_line_remark"):
                row_data["custom_line_remark"] = pii.get("custom_line_remark") or ""
            if _meta_has("Reimbursement Invoice Item", "tax_rate"):
                row_data["tax_rate"] = pii.get("custom_tax_rate") or pii.get("tax_rate") or 13
            if _meta_has("Reimbursement Invoice Item", "tax_amount"):
                row_data["tax_amount"] = pii.get("custom_tax_amount") or 0
        rr.append("invoice_items", row_data)

    # AI-GOVERNANCE-EXCEPTION: wire transfer quick-settlement creates RR after explicit company and quota checks
    rr.flags.ignore_permissions = True
    rr.insert()
    rr.submit()

    pi.add_comment("Comment", text=f"【自办电汇】已生成关联整算单：{rr.name}（金额 ¥{req_amt:,.2f}）")

    return {
        "success": True,
        "rr_name": rr.name,
        "message": _("整算单创建成功！单号：{0}").format(rr.name),
    }


@frappe.whitelist(methods=["POST"])
def create_wire_transfer_payment_entry(
    pi_name: str,
    paid_amount: float | None = None,
    mode_of_payment: str | None = None,
    posting_date: str | None = None,
    reference_no: str | None = None,
    remarks: str | None = None,
    paid_from_account: str | None = None,
) -> dict:
    """Create and submit a Payment Entry (Pay) for a wire transfer Purchase Invoice."""
    assert_page_access("wire-transfer-picker", "write")
    if not pi_name or not pi_name.strip():
        frappe.throw(_("请指定采购发票号。"))
    pi = frappe.get_doc("Purchase Invoice", pi_name.strip())
    assert_company_access(pi.company)

    # 自办电汇也是整算入口：先按稳定顺序加行锁并取权威快照（最新已提交的
    # outstanding / 占用 / 资金轨 / 权威发票类型），再算付款金额与建单。
    source_snapshot = run_with_deadlock_retry(
        lambda: prepare_settlement_sources(pi.company, [pi.name], "自办电汇")
    ) or {}
    locked_snapshot = source_snapshot.get(pi.name) or {}
    locked_outstanding = flt(locked_snapshot.get("outstanding_amount"), 2)

    if locked_outstanding <= 0.0001:
        frappe.throw(_("发票【{0}】待付款余额为 0，无需重复生成付款单。").format(pi.name))

    if locked_snapshot.get("is_overclaimed"):
        frappe.throw(_build_quota_conflict_message(locked_snapshot))

    # 解析所属公司唯一的银行账单科目
    bank_acc = None
    if paid_from_account and frappe.db.exists(
        "Account",
        {"name": paid_from_account.strip(), "company": pi.company, "account_type": "Bank", "is_group": 0, "disabled": 0},
    ):
        bank_acc = paid_from_account.strip()
    if not bank_acc:
        default_bank = frappe.db.get_value("Company", pi.company, "default_bank_account")
        if default_bank and frappe.db.exists(
            "Account",
            {"name": default_bank, "company": pi.company, "account_type": "Bank", "is_group": 0, "disabled": 0},
        ):
            bank_acc = default_bank
    if not bank_acc:
        bank_acc = frappe.db.get_value(
            "Account",
            {"company": pi.company, "account_type": "Bank", "is_group": 0, "disabled": 0},
            "name",
            order_by="name asc",
        )
    if not bank_acc:
        frappe.throw(_("公司【{0}】下未配置可用的银行账单科目。").format(pi.company))

    bank_acc_currency = frappe.db.get_value("Account", bank_acc, "account_currency") or "CNY"

    # 确保结算方式存在
    mop = mode_of_payment
    if not mop or not frappe.db.exists("Mode of Payment", mop):
        for candidate in ["电汇", "银行", "银行转账", "Wire Transfer", "Bank Draft"]:
            if frappe.db.exists("Mode of Payment", candidate):
                mop = candidate
                break
    if not mop or not frappe.db.exists("Mode of Payment", mop):
        new_mop = frappe.new_doc("Mode of Payment")
        new_mop.mode_of_payment = "电汇"
        new_mop.type = "Bank"
        new_mop.append("accounts", {"company": pi.company, "default_account": bank_acc})
        new_mop.flags.ignore_permissions = True
        new_mop.insert()
        mop = new_mop.name

    from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry
    from ashan_cn_procurement.reimbursement.service import (
        ensure_reimbursement_request_for_purchase_invoices,
    )

    pay_amt = flt(paid_amount) if (paid_amount and flt(paid_amount) > 0) else locked_outstanding
    pe_posting_date = str(posting_date or pi.posting_date or get_effective_work_date())[:10]

    rr_name = ensure_reimbursement_request_for_purchase_invoices(
        company=pi.company,
        pi_amounts={pi.name: pay_amt},
        posting_date=pe_posting_date,
        biz_mode="自办电汇",
        title=f"自办电汇整算_{pi.supplier}_{pi.bill_no or pi.name}",
        allow_permission_bridge=True,
    )

    pe = get_payment_entry(
        "Purchase Invoice",
        pi.name,
        party_amount=pay_amt,
    )

    pe.posting_date = pe_posting_date
    pe.paid_from = bank_acc
    pe.paid_from_account_currency = bank_acc_currency
    pe.mode_of_payment = mop

    if reference_no:
        pe.reference_no = reference_no
    elif rr_name:
        pe.reference_no = rr_name
    elif not pe.reference_no:
        pe.reference_no = pi.bill_no or pi.name
    pe.reference_date = pe.posting_date

    if remarks:
        pe.remarks = remarks
    else:
        pe.remarks = f"自办电汇付款 · 发票: {pi.name} · 供应商: {pi.supplier}"

    if _meta_has("Payment Entry", "custom_biz_mode"):
        pe.custom_biz_mode = "自办电汇"

    # AI-GOVERNANCE-EXCEPTION: wire transfer payment entry creates Payment Entry after explicit company access and quota checks
    pe.flags.ignore_permissions = True
    pe.insert()
    pe.submit()

    pi.add_comment("Comment", text=f"【自办电汇】已完成电汇付款：付款单 {pe.name}" + (f"，关联整算单 {rr_name}" if rr_name else "") + f"，金额 ¥ {pay_amt:,.2f}")

    return {
        "success": True,
        "pe_name": pe.name,
        "rr_name": rr_name or "",
        "paid_amount": pay_amt,
        "message": _("电汇付款单生成成功！单号：{0}，金额：¥ {1:,.2f}").format(pe.name, pay_amt),
    }


@frappe.whitelist(methods=["POST"])
def submit_draft_wire_transfer(pi_name: str) -> dict:
    """Submit a draft wire transfer purchase invoice and linked purchase receipt."""
    assert_page_access("wire-transfer-picker", "write")
    assert_doctype_permission("Purchase Invoice", "submit")
    pi = frappe.get_doc("Purchase Invoice", pi_name)
    assert_company_access(pi.company)
    if pi.docstatus == 1:
        return {"success": True, "name": pi.name, "docstatus": 1}
    if pi.docstatus == 2:
        frappe.throw(_("该单据已作废，无法提交。"))

    # Also submit linked PR if in draft status
    linked_prs = list(dict.fromkeys([item.purchase_receipt for item in pi.items if item.purchase_receipt]))
    for pr_name in linked_prs:
        if frappe.db.exists("Purchase Receipt", pr_name):
            pr_doc = frappe.get_doc("Purchase Receipt", pr_name)
            if pr_doc.docstatus == 0:
                assert_standard_lifecycle_permissions("Purchase Receipt", submit=True)
                pr_doc.submit()

    assert_standard_lifecycle_permissions("Purchase Invoice", submit=True)
    pi.submit()
    return {"success": True, "name": pi.name, "docstatus": 1}
