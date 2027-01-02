# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import calendar
import datetime as dt
import io
import json
import re
from typing import Any

import frappe
from frappe import _
from frappe.utils import cint, flt, nowdate
from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from ashan_cn_procurement.business_center.reports.purchase_invoice_export import (
    _infer_tax_rate,
    _invoice_type as _export_invoice_type,
    _is_reimbursement_bill_no,
    _normalize_payment_mode,
    _payment_mode_from_entry,
    _summarize_items,
)
from ashan_cn_procurement.reimbursement.service import (
    get_purchase_invoices_quota_map,
    is_real_invoice_no,
    resolve_rr_expense_mode,
)
from ashan_cn_procurement.services.authorization_service import (
    assert_company_access,
    assert_page_access,
    get_allowed_companies,
)
from ashan_cn_procurement.services.permission_query_service import (
    assert_doctype_permission,
    filter_rows_by_doctype_permission,
)


def _meta_has(doctype: str, fieldname: str) -> bool:
    try:
        return frappe.get_meta(doctype).has_field(fieldname)
    except Exception:
        return False


def _resolve_target_companies(company: str | None = None) -> list[str]:
    all_companies = [c.name for c in frappe.get_all("Company", fields=["name"], order_by="name ASC")]
    allowed = get_allowed_companies()
    accessible = all_companies if allowed is None else [c for c in all_companies if c in allowed]
    comp = str(company or "").strip()
    if comp and comp != "All":
        assert_company_access(comp)
        return [comp]
    return accessible


def _resolve_month_bounds(period_month: str | None = None, end_month: str | None = None) -> tuple[str, str, str, str, bool]:
    today_str = nowdate()
    default_ym = today_str[:7]
    start_ym = str(period_month or "").strip() or default_ym
    if not re.fullmatch(r"\d{4}-\d{2}", start_ym):
        frappe.throw(_("月份格式无效，请使用 YYYY-MM 格式。"))
    end_ym = str(end_month or "").strip() or start_ym
    if not re.fullmatch(r"\d{4}-\d{2}", end_ym):
        end_ym = start_ym
    if end_ym < start_ym:
        start_ym, end_ym = end_ym, start_ym

    sy, sm = map(int, start_ym.split("-"))
    ey, em = map(int, end_ym.split("-"))
    last_day = calendar.monthrange(ey, em)[1]
    start_date = f"{sy:04d}-{sm:02d}-01"
    end_date = f"{ey:04d}-{em:02d}-{last_day:02d}"
    return start_ym, end_ym, start_date, end_date, start_ym != end_ym


def _resolve_pi_invoice_type(
    pi_doc: dict[str, Any],
    tax_inv: dict[str, Any] | None = None,
    rii_inv_type: str = "",
) -> str:
    """Resolve authoritative normalized invoice type across Tax Invoice, Purchase Invoice, and RR Item."""
    bill_no = str(pi_doc.get("bill_no") or "").strip()
    return _export_invoice_type({
        "tax_invoice_type": tax_inv.get("invoice_type") if tax_inv else "",
        "custom_invoice_type": pi_doc.get("invoice_type") or pi_doc.get("custom_invoice_type") or "",
        "rii_invoice_type": rii_inv_type,
        "bill_no": bill_no,
        "supplier": pi_doc.get("supplier"),
        "supplier_name": pi_doc.get("supplier_name"),
    })


def _resolve_invoice_no_display(bill_no: Any, inv_type: str, has_tax_inv: bool = False) -> str:
    """Separate real invoice numbers / 无发票 from ERP Purchase Invoice docnames."""
    clean = str(bill_no or "").strip()
    if inv_type in ("无发票", "无票", "未开票") or _is_reimbursement_bill_no(clean) or clean in ("无票", "无发票", "暂无"):
        return "无发票"
    if clean:
        return clean
    return "-" if (has_tax_inv or inv_type in ("专用发票", "普通发票")) else "无发票"


def _resolve_invoice_amounts(
    pi_doc: dict[str, Any],
    items: list[dict[str, Any]],
    tax_inv: dict[str, Any] | None,
    resolved_inv_type: str = "",
) -> tuple[float, float, float]:
    """Resolve net amount, tax amount, and grand total cleanly from authoritative records."""
    bill_no = str(pi_doc.get("bill_no") or "").strip()
    inv_type = resolved_inv_type or _resolve_pi_invoice_type(pi_doc, tax_inv)
    grand_total = round(flt(pi_doc.get("grand_total") if pi_doc.get("grand_total") is not None else pi_doc.get("net_total")), 2)

    if _is_reimbursement_bill_no(bill_no) or inv_type in ("无发票", "无票", "未开票") or (not bill_no and not tax_inv):
        return grand_total, 0.0, grand_total

    if tax_inv and (flt(tax_inv.get("amount_without_tax")) > 0 or flt(tax_inv.get("tax_amount")) > 0):
        net_amt = round(flt(tax_inv.get("amount_without_tax")), 2)
        tax_amt = round(flt(tax_inv.get("tax_amount")), 2)
        source_total = tax_inv.get("payable_total")
        if source_total is None:
            source_total = tax_inv.get("invoice_grand_total")
        payable = round(flt(source_total), 2) if source_total is not None else grand_total
        return net_amt, tax_amt, payable

    doc_tax = round(flt(pi_doc.get("total_taxes_and_charges")), 2)
    doc_net = round(flt(pi_doc.get("net_total")), 2)
    if doc_tax > 0.0001 and abs((doc_net + doc_tax) - grand_total) < 0.05:
        return doc_net, doc_tax, grand_total

    # Check line-level custom_tax_amount / custom_total_amount captured on Purchase Invoice Item
    item_tax_sum = round(sum(flt(it.get("custom_tax_amount") or 0) for it in items), 2)
    if item_tax_sum > 0.0001 and grand_total > item_tax_sum:
        return round(grand_total - item_tax_sum, 2), item_tax_sum, grand_total

    rate = _infer_tax_rate({
        "custom_invoice_type": inv_type,
        "items": items,
        "remarks": pi_doc.get("remarks") or "",
        "supplier_name": pi_doc.get("supplier_name") or pi_doc.get("supplier") or "",
        "supplier": pi_doc.get("supplier") or "",
    })
    net_amt = round(grand_total / (1.0 + rate), 2) if rate else grand_total
    tax_amt = round(grand_total - net_amt, 2)
    return net_amt, tax_amt, grand_total


@frappe.whitelist(methods=["GET", "POST"])
def get_monthly_purchase_invoices(
    company: str | None = None,
    period_month: str | None = None,
    end_month: str | None = None,
    settlement_scope: str = "settled",
    purchase_mode: str = "all",
    payment_mode: str = "all",
    supplier: str | None = None,
    invoice_no: str | None = None,
    search_text: str | None = None,
) -> dict:
    """Query submitted monthly Purchase Invoices with settlement links, payment modes, and tax breakdown."""
    assert_page_access("purchase-invoice-center", "read")
    assert_doctype_permission("Purchase Invoice", "read")
    target_companies = _resolve_target_companies(company)
    start_ym, end_ym, start_date, end_date, is_range = _resolve_month_bounds(period_month, end_month)

    empty_res = {
        "period_month": start_ym,
        "end_month": end_ym,
        "is_range": is_range,
        "start_date": start_date,
        "end_date": end_date,
        "companies": target_companies,
        "kpis": {
            "settled_count": 0,
            "unsettled_count": 0,
            "all_count": 0,
            "settled_total": 0.0,
            "unsettled_total": 0.0,
            "all_total": 0.0,
        },
        "totals": {
            "count": 0,
            "amount": 0.0,
            "tax_amount": 0.0,
            "grand_total": 0.0,
            "unsettled_available": 0.0,
        },
        "rows": [],
        "supplier_options": [],
    }
    if not target_companies:
        return empty_res

    has_inv_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    has_biz_mode = _meta_has("Purchase Invoice", "custom_biz_mode")
    inv_type_col = "COALESCE(pi.custom_invoice_type, '')" if has_inv_type else "''"
    biz_mode_col = "COALESCE(pi.custom_biz_mode, '')" if has_biz_mode else "''"

    pi_rows = frappe.db.sql(
        f"""
        SELECT
            pi.name AS pi_name,
            pi.company,
            pi.currency,
            pi.supplier,
            COALESCE(pi.supplier_name, pi.supplier) AS supplier_name,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pi.net_total,
            pi.total_taxes_and_charges,
            pi.grand_total,
            pi.outstanding_amount,
            pi.status,
            pi.owner,
            COALESCE(pi.remarks, '') AS remarks,
            {inv_type_col} AS invoice_type,
            {biz_mode_col} AS custom_biz_mode
        FROM `tabPurchase Invoice` pi
        WHERE pi.company IN %(companies)s
          AND pi.docstatus = 1
          AND pi.posting_date BETWEEN %(start_date)s AND %(end_date)s
        ORDER BY pi.posting_date ASC, pi.name ASC
        """,
        {"companies": target_companies, "start_date": start_date, "end_date": end_date},
        as_dict=True,
    )
    pi_rows = filter_rows_by_doctype_permission(pi_rows, "Purchase Invoice", "pi_name")
    if not pi_rows:
        return empty_res

    pi_names = [r["pi_name"] for r in pi_rows]
    companies_by_pi = {row["pi_name"]: row["company"] for row in pi_rows}
    occupied = set()
    can_create_rr = bool(frappe.has_permission("Reimbursement Request", "create"))

    # Batch load Purchase Invoice Items
    has_spec_col = _meta_has("Purchase Invoice Item", "custom_spec_model")
    has_line_remark = _meta_has("Purchase Invoice Item", "custom_line_remark")
    has_item_tax_amt = _meta_has("Purchase Invoice Item", "custom_tax_amount")
    item_fields = ["parent", "item_code", "item_name", "description", "qty", "uom", "amount"]
    if has_spec_col:
        item_fields.append("custom_spec_model AS custom_guige_xinghao")
    if has_line_remark:
        item_fields.append("custom_line_remark")
    if has_item_tax_amt:
        item_fields.append("custom_tax_amount")
    item_rows = frappe.get_all(
        "Purchase Invoice Item",
        filters={"parent": ["in", pi_names]},
        fields=item_fields,
        order_by="parent asc, idx asc",
    )
    items_by_pi: dict[str, list[dict[str, Any]]] = {}
    for it in item_rows:
        items_by_pi.setdefault(it["parent"], []).append(it)

    # Batch load Quota Map & Linked Reimbursement Requests
    quota_map = get_purchase_invoices_quota_map(pi_names)
    rr_map: dict[str, list[dict[str, Any]]] = {}
    if frappe.db.table_exists("Reimbursement Request"):
        has_payee = _meta_has("Reimbursement Request", "reimbursement_payee")
        has_rii_inv_type = _meta_has("Reimbursement Invoice Item", "invoice_type")
        payee_col = "COALESCE(rr.reimbursement_payee, '') AS reimbursement_payee" if has_payee else "'' AS reimbursement_payee"
        rii_type_col = "COALESCE(rii.invoice_type, '') AS rii_invoice_type" if has_rii_inv_type else "'' AS rii_invoice_type"
        linked_rr_rows = frappe.db.sql(
            f"""
            SELECT DISTINCT
                rii.source_pi,
                rr.name AS rr_name,
                rr.company,
                rr.docstatus,
                rr.title,
                rr.posting_date AS rr_posting_date,
                COALESCE(rr.custom_biz_mode, '') AS custom_biz_mode,
                {payee_col},
                {rii_type_col}
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rr.docstatus < 2
              AND rii.source_pi IN %(pi_names)s
            ORDER BY rr.docstatus DESC, rr.posting_date DESC, rr.name DESC
            """,
            {"pi_names": pi_names},
            as_dict=True,
        )
        # An unreadable link must still prevent a second settlement, without exposing its details.
        occupied = {row["source_pi"] for row in linked_rr_rows}
        if frappe.has_permission("Reimbursement Request", "read"):
            visible = filter_rows_by_doctype_permission(linked_rr_rows, "Reimbursement Request", "rr_name")
            for rr_r in visible:
                if rr_r["company"] == companies_by_pi.get(rr_r["source_pi"]):
                    rr_map.setdefault(rr_r["source_pi"], []).append(rr_r)

    # Batch load Payment Entries linked via Payment Entry Reference (real accounts & modes)
    payment_map: dict[str, dict[str, Any]] = {}
    pe_refs = frappe.db.sql(
        """
        SELECT
            per.reference_name AS pi_name,
            pe.name AS pe_name,
            pe.company,
            pe.docstatus,
            pe.mode_of_payment,
            pe.paid_from
        FROM `tabPayment Entry Reference` per
        INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
        WHERE per.reference_doctype = 'Purchase Invoice'
          AND per.reference_name IN %(pi_names)s
          AND pe.docstatus = 1
        ORDER BY pe.posting_date ASC, pe.name ASC
        """,
        {"pi_names": pi_names},
        as_dict=True,
    )
    if frappe.has_permission("Payment Entry", "read"):
        pe_refs = filter_rows_by_doctype_permission(pe_refs, "Payment Entry", "pe_name")
    else:
        pe_refs = []
    for pref in pe_refs:
        if pref["company"] != companies_by_pi.get(pref["pi_name"]):
            continue
        info = payment_map.setdefault(pref["pi_name"], {"modes": [], "payment_entries": [], "missing_mode_entries": []})
        if pref["pe_name"] and pref["pe_name"] not in info["payment_entries"]:
            info["payment_entries"].append(pref["pe_name"])
        mode = _payment_mode_from_entry(pref)
        if mode:
            if mode not in info["modes"]:
                info["modes"].append(mode)
        elif pref["pe_name"] and pref["pe_name"] not in info["missing_mode_entries"]:
            info["missing_mode_entries"].append(pref["pe_name"])

    # Batch load matching Tax Invoices (matched_purchase_invoice first, then exact invoice_no + company)
    bill_nos = list({str(r.get("bill_no") or "").strip() for r in pi_rows if is_real_invoice_no(r.get("bill_no"))})
    ti_map: dict[tuple[str, str], dict[str, Any]] = {}
    ti_by_pi: dict[str, dict[str, Any]] = {}
    if (bill_nos or pi_names) and frappe.db.table_exists("Tax Invoice") and frappe.has_permission("Tax Invoice", "read"):
        ti_or_filters = []
        if bill_nos:
            ti_or_filters.append(["invoice_no", "in", bill_nos])
        if pi_names:
            ti_or_filters.append(["matched_purchase_invoice", "in", pi_names])
        for ti in frappe.get_list(
            "Tax Invoice",
            filters={"company": ["in", target_companies]},
            or_filters=ti_or_filters,
            order_by="name asc", limit_page_length=0,
            fields=[
                "name", "company", "invoice_no", "matched_purchase_invoice", "invoice_type", "issue_date",
                "amount_without_tax", "tax_amount", "invoice_grand_total", "payable_total",
                "display_summary", "invoice_pdf",
            ],
        ):
            linked = ti.get("matched_purchase_invoice")
            if linked:
                if companies_by_pi.get(linked) == ti.company:
                    ti_by_pi[linked] = ti if linked not in ti_by_pi else None
            elif ti.get("invoice_no"):
                key = (ti.company, str(ti.invoice_no or "").strip())
                ti_map[key] = ti if key not in ti_map else None

    # Assemble enriched records
    scope_val = str(settlement_scope or "settled").strip().lower()
    if scope_val not in ("settled", "unsettled", "all"):
        scope_val = "settled"
    pur_filter = str(purchase_mode or "all").strip()
    pay_filter = str(payment_mode or "all").strip()
    supp_filter = str(supplier or "").strip().lower()
    invno_filter = str(invoice_no or "").strip().lower()
    kw_filter = str(search_text or "").strip().lower()

    enriched_all: list[dict[str, Any]] = []
    supplier_set: set[str] = set()
    kpi_settled_count = 0
    kpi_unsettled_count = 0
    kpi_settled_total = 0.0
    kpi_unsettled_total = 0.0

    for pi in pi_rows:
        pi_name = pi["pi_name"]
        bill_no = str(pi.get("bill_no") or "").strip()
        pi_items = items_by_pi.get(pi_name) or []
        ti = ti_by_pi.get(pi_name, ti_map.get((pi["company"], bill_no)) if bill_no else None)
        linked_rrs = rr_map.get(pi_name) or []
        snap = quota_map.get(pi_name) or {}

        review = bool(snap.get("requires_finance_review"))
        if review and ti and ti.get("name") != snap.get("tax_invoice"):
            ti = None
        is_settled = pi_name in occupied or bool(snap.get("occupancies"))
        has_submitted_rr = any(cint(x.get("docstatus")) == 1 for x in linked_rrs)
        rii_inv_type = next(
            (str(r.get("rii_invoice_type") or "").strip() for r in linked_rrs if str(r.get("rii_invoice_type") or "").strip()),
            "",
        )
        inv_type_raw = _resolve_pi_invoice_type(pi, ti, rii_inv_type)
        display_bill_no = _resolve_invoice_no_display(bill_no, inv_type_raw, bool(ti))
        net_amt, tax_amt, grand_total = _resolve_invoice_amounts(pi, pi_items, ti, inv_type_raw)
        available_amt = flt(snap.get("available_amount", pi.get("outstanding_amount")), 2) if not snap.get("is_overclaimed") else 0.0
        item_summary = _summarize_items(pi_items) or (ti.get("display_summary") if ti else "") or "-"

        # Derive authoritative 购买方式 (Reimbursement / Cash / Wire from RR -> fallback PI mode)
        if linked_rrs:
            primary_rr = linked_rrs[0]
            pur_mode = resolve_rr_expense_mode(primary_rr.get("custom_biz_mode"), primary_rr.get("title"))
        elif is_settled:
            pur_mode = "—"
        elif pi.get("custom_biz_mode"):
            pur_mode = resolve_rr_expense_mode(pi.get("custom_biz_mode"))
        else:
            pur_mode = "未整算"

        # Derive authoritative 支付方式 from real submitted Payment Entry
        pe_info = payment_map.get(pi_name) or {}
        pe_modes = [m for m in (pe_info.get("modes") or []) if m]
        if pe_modes:
            pay_mode = " / ".join(dict.fromkeys(pe_modes))
        elif pe_info.get("payment_entries"):
            pay_mode = "付款方式缺失"
        else:
            pay_mode = "—"

        supp_display = str(pi.get("supplier_name") or pi.get("supplier") or "").strip()
        if supp_display:
            supplier_set.add(supp_display)

        if is_settled:
            kpi_settled_count += 1
            kpi_settled_total += grand_total
        else:
            kpi_unsettled_count += 1
            kpi_unsettled_total += grand_total

        enriched_all.append({
            "pi_name": pi_name,
            "company": pi["company"],
            "currency": pi.get("currency"),
            "posting_date": str(pi["posting_date"] or ""),
            "bill_date": str(pi.get("bill_date") or (ti.get("issue_date") if ti else "") or pi["posting_date"] or ""),
            "bill_no": display_bill_no,
            "invoice_type": inv_type_raw,
            "supplier": pi["supplier"],
            "supplier_name": supp_display,
            "item_summary": item_summary,
            "amount": flt(net_amt, 2),
            "tax_amount": flt(tax_amt, 2),
            "grand_total": flt(grand_total, 2),
            "outstanding_amount": flt(pi.get("outstanding_amount"), 2),
            "available_amount": flt(available_amt, 2),
            "purchase_mode": pur_mode,
            "payment_mode": pay_mode,
            "is_settled": is_settled,
            "has_submitted_rr": has_submitted_rr,
            "requires_finance_review": review,
            "settlement_status_label": "待财务核对" if review else "已整算" if has_submitted_rr else (
                "整算草稿" if linked_rrs else ("已关联" if is_settled else "待整算")
            ),
            "linked_rr_names": [r["rr_name"] for r in linked_rrs],
            "primary_rr_name": linked_rrs[0]["rr_name"] if linked_rrs else "",
            "payee_names": "、".join(dict.fromkeys(r.get("reimbursement_payee") or "" for r in linked_rrs if r.get("reimbursement_payee"))),
            "linked_pe_names": pe_info.get("payment_entries") or [],
            "linked_tax_invoice": ti.get("name") if ti else "",
            "invoice_pdf": (ti.get("invoice_pdf") or "") if ti else "",
            "can_settle": bool(can_create_rr and not review and not is_settled and flt(pi.get("outstanding_amount")) > 0.0001 and available_amt > 0.01),
        })

    # Apply requested UI filters
    filtered: list[dict[str, Any]] = []
    for row in enriched_all:
        if scope_val == "settled" and not row["is_settled"]:
            continue
        if scope_val == "unsettled" and row["is_settled"]:
            continue
        if pur_filter != "all" and row["purchase_mode"] != pur_filter:
            continue
        if pay_filter != "all":
            if pay_filter == "有未付余额":
                if row["outstanding_amount"] <= 0.0001:
                    continue
            elif pay_filter == "未支付":
                if row["linked_pe_names"] or row["outstanding_amount"] <= 0.0001:
                    continue
            elif pay_filter not in row["payment_mode"]:
                continue
        if supp_filter and supp_filter not in row["supplier_name"].lower() and supp_filter not in str(row["supplier"] or "").lower():
            continue
        if invno_filter and invno_filter not in str(row["bill_no"] or "").lower() and invno_filter not in str(row["pi_name"] or "").lower():
            continue
        if kw_filter:
            haystack = " ".join([
                str(row["pi_name"] or ""),
                str(row["bill_no"] or ""),
                str(row["invoice_type"] or ""),
                row["settlement_status_label"],
                str(row["supplier_name"] or ""),
                str(row["item_summary"] or ""),
                " ".join(row["linked_rr_names"] or []),
                " ".join(row["linked_pe_names"] or []),
                str(row["payee_names"] or ""),
            ]).lower()
            if kw_filter not in haystack:
                continue
        filtered.append(row)

    for idx, row in enumerate(filtered, 1):
        row["seq"] = idx

    return {
        "period_month": start_ym,
        "end_month": end_ym,
        "is_range": is_range,
        "start_date": start_date,
        "end_date": end_date,
        "companies": target_companies,
        "kpis": {
            "settled_count": kpi_settled_count,
            "unsettled_count": kpi_unsettled_count,
            "all_count": len(enriched_all),
            "settled_total": round(kpi_settled_total, 2),
            "unsettled_total": round(kpi_unsettled_total, 2),
            "all_total": round(kpi_settled_total + kpi_unsettled_total, 2),
        },
        "totals": {
            "count": len(filtered),
            "amount": round(sum(flt(r["amount"]) for r in filtered), 2),
            "tax_amount": round(sum(flt(r["tax_amount"]) for r in filtered), 2),
            "grand_total": round(sum(flt(r["grand_total"]) for r in filtered), 2),
            "unsettled_available": round(sum(flt(r["available_amount"]) for r in filtered if r["can_settle"]), 2),
        },
        "rows": filtered,
        "supplier_options": sorted(supplier_set),
    }


_THIN = Side("thin", color="CBD5E1")
_BORDER = Border(left=_THIN, right=_THIN, top=_THIN, bottom=_THIN)
_FILL_TITLE = PatternFill("solid", fgColor="17365D")
_FILL_HEADER = PatternFill("solid", fgColor="E2E8F0")
_FILL_TOTAL = PatternFill("solid", fgColor="F1F5F9")
_FONT_TITLE = Font(name="Microsoft YaHei", size=13, bold=True, color="FFFFFF")
_FONT_HEADER = Font(name="Microsoft YaHei", size=10, bold=True, color="1E293B")
_FONT_BODY = Font(name="Microsoft YaHei", size=10, color="0F172A")
_FONT_TOTAL = Font(name="Microsoft YaHei", size=10, bold=True, color="0F172A")
_ALIGN_CENTER = Alignment(horizontal="center", vertical="center", shrink_to_fit=True)
_ALIGN_LEFT = Alignment(horizontal="left", vertical="center", shrink_to_fit=True)
_ALIGN_RIGHT = Alignment(horizontal="right", vertical="center", shrink_to_fit=True)

EXPORT_HEADERS = [
    "序号", "发票号码", "发票日期", "发票类型", "发票项目",
    "金额", "税额", "合计", "购买方式", "支付方式",
    "所属公司", "单据日期", "供应商", "关联整算单号", "采购发票号",
]


def _parse_xlsx_date(val: Any):
    txt = str(val or "")[:10]
    try:
        return dt.datetime.strptime(txt, "%Y-%m-%d").date() if txt else None
    except ValueError:
        return txt


@frappe.whitelist(methods=["GET", "POST"])
def export_monthly_purchase_invoices_excel(
    company: str | None = None,
    period_month: str | None = None,
    end_month: str | None = None,
    settlement_scope: str = "settled",
    purchase_mode: str = "all",
    payment_mode: str = "all",
    supplier: str | None = None,
    invoice_no: str | None = None,
    search_text: str | None = None,
):
    """Export monthly Purchase Invoices to Excel including all Sheet1 columns plus reconciliation columns."""
    assert_page_access("purchase-invoice-center", "export")
    data = get_monthly_purchase_invoices(
        company=company,
        period_month=period_month,
        end_month=end_month,
        settlement_scope=settlement_scope,
        purchase_mode=purchase_mode,
        payment_mode=payment_mode,
        supplier=supplier,
        invoice_no=invoice_no,
        search_text=search_text,
    )
    rows = data.get("rows") or []
    if any(row.get("currency") != "CNY" for row in rows):
        frappe.throw(_("清单包含非人民币或币种不明的发票，请按原单币种核对。"))
    start_ym = data["period_month"]
    end_ym = data["end_month"]
    period_label = f"{start_ym}~{end_ym}" if data.get("is_range") else start_ym
    comp_label = company if (company and company != "All") else "授权范围内的公司"

    wb = Workbook()
    ws = wb.active
    ws.title = "采购发票台账"
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE
    ws.page_setup.paperSize = ws.PAPERSIZE_A4
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0

    max_col = len(EXPORT_HEADERS)
    ws.merge_cells(start_row=1, start_column=1, end_row=1, end_column=max_col)
    ws.row_dimensions[1].height = 30
    title_cell = ws.cell(row=1, column=1, value=f"{period_label} 采购发票台账 - {comp_label}")
    title_cell.font = _FONT_TITLE
    title_cell.fill = _FILL_TITLE
    title_cell.alignment = _ALIGN_CENTER

    ws.row_dimensions[2].height = 24
    for col_idx, header in enumerate(EXPORT_HEADERS, 1):
        cell = ws.cell(row=2, column=col_idx, value=header)
        cell.font = _FONT_HEADER
        cell.fill = _FILL_HEADER
        cell.border = _BORDER
        cell.alignment = _ALIGN_RIGHT if header in ("金额", "税额", "合计") else _ALIGN_CENTER

    for r_offset, item in enumerate(rows, 3):
        ws.row_dimensions[r_offset].height = 22
        vals = [
            item.get("seq"),
            item.get("bill_no"),
            _parse_xlsx_date(item.get("bill_date")),
            item.get("invoice_type"),
            item.get("item_summary"),
            flt(item.get("amount"), 2),
            flt(item.get("tax_amount"), 2),
            flt(item.get("grand_total"), 2),
            item.get("purchase_mode"),
            item.get("payment_mode"),
            item.get("company"),
            _parse_xlsx_date(item.get("posting_date")),
            item.get("supplier_name"),
            "、".join(item.get("linked_rr_names") or []) or "-",
            item.get("pi_name"),
        ]
        for c_idx, val in enumerate(vals, 1):
            c = ws.cell(row=r_offset, column=c_idx, value=val)
            if isinstance(val, str):
                c.data_type = "s"
            c.font = _FONT_BODY
            c.border = _BORDER
            if c_idx in (6, 7, 8):
                c.alignment = _ALIGN_RIGHT
                c.number_format = "¥#,##0.00"
            elif c_idx in (3, 12):
                c.alignment = _ALIGN_CENTER
                if isinstance(val, dt.date):
                    c.number_format = "yyyy-mm-dd"
            elif c_idx in (1, 4, 9, 10, 11, 15):
                c.alignment = _ALIGN_CENTER
                if c_idx == 15:
                    c.number_format = "@"
            elif c_idx == 2:
                c.alignment = _ALIGN_LEFT
                c.number_format = "@"
            else:
                c.alignment = _ALIGN_LEFT

    total_row_idx = max(3, len(rows) + 3)
    ws.row_dimensions[total_row_idx].height = 24
    for c_idx in range(1, max_col + 1):
        c = ws.cell(row=total_row_idx, column=c_idx)
        c.font = _FONT_TOTAL
        c.fill = _FILL_TOTAL
        c.border = _BORDER
        if c_idx == 1:
            c.value = "合计"
            c.alignment = _ALIGN_CENTER
        elif c_idx == 2:
            c.value = f"共 {len(rows)} 张"
            c.alignment = _ALIGN_LEFT
        elif c_idx in (6, 7, 8):
            col_ltr = get_column_letter(c_idx)
            c.value = f"=SUM({col_ltr}3:{col_ltr}{total_row_idx - 1})" if rows else 0.0
            c.alignment = _ALIGN_RIGHT
            c.number_format = "¥#,##0.00"

    col_widths = [7, 24, 12, 11, 28, 14, 12, 15, 10, 11, 24, 12, 26, 22, 16]
    for c_idx, w in enumerate(col_widths, 1):
        ws.column_dimensions[get_column_letter(c_idx)].width = w

    ws.print_title_rows = "1:2"
    ws.print_area = f"A1:{get_column_letter(max_col)}{total_row_idx}"
    ws.freeze_panes = "A3"
    ws.auto_filter.ref = f"A2:{get_column_letter(max_col)}{max(2, total_row_idx - 1)}"

    buf = io.BytesIO()
    wb.save(buf)
    buf.seek(0)

    scope_cn = {"settled": "已关联整算", "unsettled": "待整算", "all": "全部"}.get(
        str(settlement_scope or "settled").lower(), "台账"
    )
    safe_comp = comp_label.replace("天津祺富机械加工有限公司", "祺富").replace("天津吉众科技有限公司", "吉众")
    frappe.response["filename"] = f"{period_label}_{safe_comp}_采购发票_{scope_cn}.xlsx"
    frappe.response["filecontent"] = buf.getvalue()
    frappe.response["type"] = "binary"
