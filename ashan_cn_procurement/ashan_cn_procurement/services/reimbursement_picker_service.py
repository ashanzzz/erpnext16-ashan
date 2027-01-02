# ASHAN-UNIFIED-V2: standard lifecycle and permission boundaries
# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import base64
import io
import json
from datetime import date
from pathlib import Path
import frappe
from frappe import _
from frappe.core.doctype.access_log.access_log import make_access_log
from frappe.utils import cint, flt, now_datetime, nowdate
from ashan_cn_procurement.services.authorization_service import (
    apply_bill_folding_if_requested,
    assert_company_access,
    assert_page_access,
    can_manage_bill_folding,
    can_view_all_rr,
    get_allowed_companies,
)
from ashan_cn_procurement.services.permission_query_service import (
    assert_doctype_permission,
    assert_standard_lifecycle_permissions,
    filter_rows_by_doctype_permission,
)
from ashan_cn_procurement.services.work_context_service import get_effective_work_date
from ashan_cn_procurement.services.reimbursement_fuel_grade import (
    consolidate_fuel_invoice_items,
    consolidate_tax_invoice_items,
    normalize_fuel_line,
    strip_tax_category_prefix,
)
from ashan_cn_procurement.overrides.document_details import attach_full_doc_details
from ashan_cn_procurement.overrides.purchase_invoice_tax import (
    LEGACY_OTHER_SUPPLIER,
    NO_INVOICE_SUPPLIER,
    OTHER_SUPPLIER,
    ensure_no_invoice_supplier,
    ensure_other_supplier,
)
from ashan_cn_procurement.reimbursement.service import (
    VALID_INVOICE_TYPES,
    assert_declared_invoice_type_matches_authoritative,
    _build_quota_conflict_message,
    get_purchase_invoice_item_candidates,
    get_purchase_invoice_quota_snapshot,
    get_purchase_invoice_submitted_payments,
    get_purchase_invoices_quota_map,
    get_rr_expense_mode_profile,
    is_real_invoice_no,
    prepare_settlement_sources,
    recompute_reimbursement_payment_status,
    resolve_rr_expense_mode,
    resolve_valid_reimbursement_payee,
    run_with_deadlock_retry,
)


def _meta_has(doctype: str, fieldname: str) -> bool:
    """Safely check whether a DocType has a specific fieldname in schema."""
    try:
        meta = frappe.get_meta(doctype)
        return meta.has_field(fieldname)
    except Exception:
        return False


def _derive_authoritative_rate(raw_rate, qty, net_amount) -> float:
    """Preserve high-precision unit rate up to 9 decimals and recover from truncated rate=0/0.01."""
    q = flt(qty)
    amt = flt(net_amount, 2)
    cand = flt(raw_rate, 9)
    if q <= 0.0:
        return cand if cand > 0.0 else flt(amt, 9)
    if cand > 0.0 and (amt <= 0.0 or abs((q * cand) - amt) < 0.02):
        return cand
    if amt > 0.0:
        return flt(amt / q, 9)
    return max(cand, 0.0)


def _apply_subcent_rate_precision(doc) -> None:
    """Preserve sub-cent rate/price precision across Frappe/ERPNext round_floats_in."""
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


def _apply_wl_autonaming(item_doc) -> None:
    """Configure an unsaved Item doc to allocate its code from WL-.#####."""
    _sync_wl_item_series_if_needed()
    if frappe.db.get_default("item_naming_by") == "Naming Series":
        item_doc.naming_series = "WL-.#####"
        item_doc.item_code = ""
    else:
        from frappe.model.naming import make_autoname

        item_doc.item_code = make_autoname("WL-.#####", "Item", item_doc)


def _get_item_spec_column() -> str:
    """Return correct Item spec column based on schema."""
    return "custom_spec_model" if _meta_has("Item", "custom_spec_model") else "description"


def _get_target_companies(company: str | None = None) -> list[str]:
    """Get filtered companies according to user permissions and selection."""
    all_companies = [c.name for c in frappe.get_all("Company", fields=["name"], order_by="name ASC")]
    allowed = get_allowed_companies()
    accessible = all_companies if allowed is None else [c for c in all_companies if c in allowed]

    if company and company != "All":
        assert_company_access(company)
        return [company]
    return accessible


# =========================================================================
# 1. Overview KPIs
# =========================================================================

def _reimbursement_scope(request_scope: str | None) -> dict:
    """Only the session creator can narrow a query to their own requests."""
    if request_scope not in (None, "", "mine", "authorized"):
        frappe.throw(_("请选择有效的申请范围。"))
    others = bool(can_view_all_rr())
    return {"request_scope": "mine" if request_scope == "mine" or not others else "authorized",
            "can_view_others": others}


def _reimbursement_balance(rows: list[dict]) -> float:
    """Count each submitted parent once, including when only some lines match."""
    balances = {row["rr_name"]: row["outstanding_amount"] for row in rows if row["docstatus"] == 1}
    return flt(sum(flt(amount) for amount in balances.values()), 2)


def _filter_visible_claims(snapshots: dict) -> None:
    """Limit links, never the server's calculation of occupied amounts."""
    claims = [claim for snap in snapshots.values() for claim in snap.get("occupancies") or []
              if claim.get("company") == snap.get("company")]
    if not claims:
        for snap in snapshots.values():
            snap["occupancies"] = []
        return
    allowed = set()
    if frappe.has_permission("Reimbursement Request", "read"):
        allowed = {r["rr_name"] for r in filter_rows_by_doctype_permission(claims, "Reimbursement Request", "rr_name")}
    for snap in snapshots.values():
        snap["occupancies"] = [claim for claim in snap.get("occupancies") or []
                               if claim.get("company") == snap.get("company") and claim.get("rr_name") in allowed]


def _visible_reimbursement_invoices(rows: list, link_field: str, bill_field: str) -> tuple[dict, dict]:
    """Resolve list-only invoice links within each company and the reader's permissions."""
    if not rows:
        return {}, {}
    links = {value.strip() for row in rows for value in row[link_field].split("、") if value.strip() not in ("", "-")}
    bills = {value.strip() for row in rows for value in row[bill_field].split("、") if is_real_invoice_no(value)}
    companies = sorted({row["company"] for row in rows})
    candidates = []
    if (links or bills) and frappe.has_permission("Purchase Invoice", "read"):
        candidates = frappe.db.sql(
            """SELECT name, company, bill_no FROM `tabPurchase Invoice`
               WHERE company IN %(companies)s AND docstatus < 2
                 AND (name IN %(links)s OR bill_no IN %(bills)s)
               ORDER BY company, name""",
            {"companies": companies, "links": sorted(links) or [""], "bills": sorted(bills) or [""]},
            as_dict=True,
        )
    by_bill = {}
    for invoice in candidates:
        key = (invoice.company, (invoice.bill_no or "").strip())
        if key[1] in bills:
            by_bill[key] = invoice.name if key not in by_bill else None
    visible = filter_rows_by_doctype_permission(candidates, "Purchase Invoice", "name")
    authorized = {(doc.company, doc.name) for doc in visible}
    by_bill = {key: name for key, name in by_bill.items() if (key[0], name) in authorized}
    relevant = set()
    for row in rows:
        company = row["company"]
        names = [v.strip() for v in row[link_field].split("、") if (company, v.strip()) in authorized]
        row[link_field] = "、".join(names) or "-"
        relevant.update(names)
        relevant.update(by_bill[(company, b.strip())] for b in row[bill_field].split("、") if (company, b.strip()) in by_bill)
    snapshots = get_purchase_invoices_quota_map(sorted(relevant)) if relevant else {}
    _filter_visible_claims(snapshots)
    return by_bill, snapshots


def get_reimbursement_reminder_summary(companies: list[str] | tuple[str, ...] | None) -> dict:
    """Compute permission-scoped unpaid and draft reminder counts for Reimbursement Request."""
    can_read_rr = bool(frappe.has_permission("Reimbursement Request", "read"))
    can_pay = bool(
        frappe.has_permission("Payment Entry", "create")
        and frappe.has_permission("Payment Entry", "submit")
    )
    comp_list = [str(c).strip() for c in (companies or []) if str(c).strip()]
    if not can_read_rr or not comp_list:
        return {
            "can_pay": can_pay,
            "unpaid_rr_count": 0,
            "draft_rr_count": 0,
            "own_draft_rr_count": 0,
            "sidebar_badge_count": 0,
            "rr_outstanding": 0.0,
        }

    unpaid_rows = frappe.db.sql(
        """
        SELECT name AS rr_name, outstanding_amount
        FROM `tabReimbursement Request`
        WHERE company IN %(comps)s
          AND docstatus = 1
          AND outstanding_amount > 0.0001
        ORDER BY posting_date DESC, name DESC
        """,
        {"comps": comp_list},
        as_dict=True,
    )
    unpaid_rows = filter_rows_by_doctype_permission(unpaid_rows, "Reimbursement Request", "rr_name")

    draft_rows = frappe.db.sql(
        """
        SELECT name AS rr_name, owner
        FROM `tabReimbursement Request`
        WHERE company IN %(comps)s
          AND docstatus = 0
        ORDER BY posting_date DESC, name DESC
        """,
        {"comps": comp_list},
        as_dict=True,
    )
    draft_rows = filter_rows_by_doctype_permission(draft_rows, "Reimbursement Request", "rr_name")

    unpaid_rr_count = len(unpaid_rows)
    rr_outstanding = flt(sum(flt(r.get("outstanding_amount")) for r in unpaid_rows), 2)
    draft_rr_count = len(draft_rows)
    current_user = frappe.session.user
    own_draft_rr_count = sum(1 for r in draft_rows if r.get("owner") == current_user)
    sidebar_badge_count = unpaid_rr_count if can_pay else own_draft_rr_count

    return {
        "can_pay": can_pay,
        "unpaid_rr_count": unpaid_rr_count,
        "draft_rr_count": draft_rr_count,
        "own_draft_rr_count": own_draft_rr_count,
        "sidebar_badge_count": sidebar_badge_count,
        "rr_outstanding": rr_outstanding,
    }


@frappe.whitelist()
def get_reimbursement_picker_overview_kpis(company: str | None = None) -> dict:
    """Get overview KPIs and permission-aware reminder counts for Reimbursement Picker."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Reimbursement Request", "read")
    target_companies = _get_target_companies(company)
    can_auto_issue_stock = bool(
        frappe.has_permission("Stock Entry", "create")
        and frappe.has_permission("Stock Entry", "submit")
    )
    if not target_companies:
        return {
            "pending_rr_count": 0,
            "unpaid_rr_count": 0,
            "draft_rr_count": 0,
            "own_draft_rr_count": 0,
            "sidebar_badge_count": 0,
            "can_pay": bool(
                frappe.has_permission("Payment Entry", "create")
                and frappe.has_permission("Payment Entry", "submit")
            ),
            "pi_count": 0,
            "pr_count": 0,
            "rr_outstanding": 0.0,
            "can_auto_issue_stock": can_auto_issue_stock,
        }

    comp_list = target_companies
    summary = get_reimbursement_reminder_summary(comp_list)

    def visible_count(doctype):
        if not frappe.has_permission(doctype, "read"):
            return 0
        filters = {"company": ["in", comp_list], "docstatus": 1, "custom_biz_mode": "现金报销"}
        counts = frappe.get_list(doctype, filters=filters, fields=[{"COUNT": "name", "as": "n"}], order_by="", limit_page_length=1)
        return cint(counts[0].n) if counts else 0

    pi_count = visible_count("Purchase Invoice")
    pr_count = visible_count("Purchase Receipt")

    return {
        "pending_rr_count": summary["unpaid_rr_count"],
        "unpaid_rr_count": summary["unpaid_rr_count"],
        "draft_rr_count": summary["draft_rr_count"],
        "own_draft_rr_count": summary["own_draft_rr_count"],
        "sidebar_badge_count": summary["sidebar_badge_count"],
        "can_pay": summary["can_pay"],
        "pi_count": pi_count,
        "pr_count": pr_count,
        "rr_outstanding": summary["rr_outstanding"],
        "can_auto_issue_stock": can_auto_issue_stock,
    }


# =========================================================================
# 2. Doc Summary Rows (Drafts on TOP + Amber Alert Badge)
# =========================================================================

def _format_compact_preview(items: list[str], max_items: int = 2) -> str:
    """Format compact string with ellipsis."""
    if not items:
        return "-"
    if len(items) <= max_items:
        return "、".join(items)
    return "、".join(items[:max_items]) + f" 等{len(items)}项"


def _resolve_expense_biz_mode(expense_mode: str | None = None) -> str:
    """Normalize UI expense_mode ('现金'/'cash', '报销'/'reimburse', '电汇'/'wire') to canonical custom_biz_mode."""
    raw = str(expense_mode or "").strip()
    if raw == "现金报销":
        return "现金报销"
    return get_rr_expense_mode_profile(raw)["canonical_biz_mode"]


def _format_expense_mode_label(biz_mode: str | None, title: str | None = None) -> str:
    """Return display label for 支出方式 column: strictly 现金, 报销, or 电汇."""
    return resolve_rr_expense_mode(biz_mode, title)


def _append_rr_mode_and_person_filters(
    where_clauses: list[str],
    params: dict,
    filters: dict,
    *,
    has_payee_field: bool,
) -> None:
    """Apply shared expense_mode and payee/owner search filters cleanly without duplication."""
    expense_mode = (filters.get("expense_mode") or "").strip().lower()
    if expense_mode in ("cash", "现金", "现金支付", "现金直付"):
        where_clauses.append("COALESCE(rr.custom_biz_mode, '') IN ('现金', '现金支付', '现金直付')")
    elif expense_mode in ("reimburse", "reimbursement", "报销", "报销申请"):
        where_clauses.append(
            "(COALESCE(rr.custom_biz_mode, '') NOT IN ('现金', '现金支付', '现金直付') "
            "AND COALESCE(rr.custom_biz_mode, '') NOT LIKE '%%电汇%%' "
            "AND NOT (COALESCE(rr.custom_biz_mode, '') = '' AND COALESCE(rr.title, '') LIKE '%%电汇%%'))"
        )
    elif expense_mode in ("wire", "电汇", "电汇申请", "自办电汇"):
        where_clauses.append(
            "(COALESCE(rr.custom_biz_mode, '') LIKE '%%电汇%%' "
            "OR (COALESCE(rr.custom_biz_mode, '') = '' AND COALESCE(rr.title, '') LIKE '%%电汇%%'))"
        )

    person_kw = (filters.get("payee_or_owner") or filters.get("owner") or "").strip()
    if person_kw:
        params["owner"] = f"%{person_kw}%"
        user_match = (
            "(rr.owner LIKE %(owner)s OR EXISTS ("
            "SELECT 1 FROM `tabUser` u WHERE u.name = rr.owner AND u.full_name LIKE %(owner)s"
            "))"
        )
        if has_payee_field:
            where_clauses.append(f"(COALESCE(rr.reimbursement_payee, '') LIKE %(owner)s OR {user_match})")
        else:
            where_clauses.append(user_match)


@frappe.whitelist()
def get_reimbursement_picker_doc_summary_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query doc-level summary rows for 整算申请 with Drafts pinned on TOP."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Reimbursement Request", "read")
    target_companies = _get_target_companies(company)
    if not target_companies:
        return {"rows": [], "total_count": 0, "total_amount": 0, "total_outstanding": 0}

    if isinstance(filters, str):
        try:
            filters = json.loads(filters)
        except Exception:
            filters = {}
    filters = filters or {}

    where_clauses = ["rr.company IN %(comps)s", "rr.docstatus IN (0, 1)"]
    params = {"comps": target_companies}
    scope = _reimbursement_scope(filters.get("request_scope"))
    if scope["request_scope"] == "mine":
        where_clauses.append("rr.owner = %(request_creator)s")
        params["request_creator"] = frappe.session.user
    if filters.get("rr_name"):
        where_clauses.append("rr.name LIKE %(request_number)s")
        params["request_number"] = f"%{str(filters['rr_name']).strip()}%"

    match_status = filters.get("match_status", "pending")
    if match_status == "pending":
        where_clauses.append("rr.docstatus = 1 AND rr.outstanding_amount > 0.0001")
    elif match_status == "completed":
        where_clauses.append("rr.outstanding_amount <= 0.0001 AND rr.docstatus = 1")
    elif match_status == "draft":
        where_clauses.append("rr.docstatus = 0")

    has_payee_field = _meta_has("Reimbursement Request", "reimbursement_payee")
    _append_rr_mode_and_person_filters(
        where_clauses,
        params,
        filters,
        has_payee_field=has_payee_field,
    )

    if filters.get("supplier"):
        where_clauses.append("""
            EXISTS (
                SELECT 1 FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.supplier LIKE %(supp)s
            )
        """)
        params["supp"] = f"%{filters['supplier'].strip()}%"

    if filters.get("invoice_no"):
        where_clauses.append("""
            EXISTS (
                SELECT 1 FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.invoice_no LIKE %(inv)s
            )
        """)
        params["inv"] = f"%{filters['invoice_no'].strip()}%"

    if filters.get("item_code"):
        where_clauses.append("""
            EXISTS (
                SELECT 1 FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND (rii.item_name LIKE %(item)s OR rii.description LIKE %(item)s)
            )
        """)
        params["item"] = f"%{filters['item_code'].strip()}%"

    where_clause = " AND ".join(where_clauses)

    has_print_count = _meta_has("Reimbursement Request", "print_count")
    print_count_col = "COALESCE(rr.print_count, 0) AS print_count" if has_print_count else "0 AS print_count"
    last_printed_at_col = "rr.last_printed_at" if _meta_has("Reimbursement Request", "last_printed_at") else "NULL AS last_printed_at"
    payee_col = "COALESCE(rr.reimbursement_payee, '') AS reimbursement_payee" if has_payee_field else "'' AS reimbursement_payee"

    # 核心：ORDER BY docstatus ASC 将草稿 (0) 永远置顶在最顶部！
    sql = f"""
        SELECT
            rr.name AS rr_name,
            rr.company,
            rr.docstatus,
            rr.posting_date,
            rr.owner,
            rr.total_amount,
            rr.outstanding_amount,
            {print_count_col},
            {last_printed_at_col},
            {payee_col},
            COALESCE(rr.title, '') AS title,
            COALESCE(rr.custom_biz_mode, '') AS custom_biz_mode,
            COALESCE(rr.custom_doc_details, '') AS doc_details,
            (
                SELECT COUNT(rii.name)
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name
            ) AS item_count,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.supplier ORDER BY rii.supplier DESC SEPARATOR '||')
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.supplier IS NOT NULL AND rii.supplier != ''
            ) AS raw_suppliers,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.invoice_no ORDER BY rii.invoice_no DESC SEPARATOR '||')
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.invoice_no IS NOT NULL AND rii.invoice_no != ''
            ) AS raw_invoice_nos,
            (
                SELECT GROUP_CONCAT(DISTINCT rii.source_pi ORDER BY rii.source_pi DESC SEPARATOR '、')
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.source_pi IS NOT NULL AND rii.source_pi != ''
            ) AS linked_pis,
            (
                SELECT GROUP_CONCAT(
                    CONCAT(
                        rii.item_name,
                        ' (',
                        IF(rii.qty = ROUND(rii.qty, 0), CAST(ROUND(rii.qty, 0) AS CHAR), CAST(ROUND(rii.qty, 2) AS CHAR)),
                        COALESCE(rii.uom, '个'),
                        ')'
                    )
                    SEPARATOR '、'
                )
                FROM `tabReimbursement Invoice Item` rii
                WHERE rii.parent = rr.name AND rii.item_name IS NOT NULL AND rii.item_name != ''
            ) AS auto_items_summary
        FROM `tabReimbursement Request` rr
        WHERE {where_clause}
        ORDER BY (CASE WHEN rr.docstatus = 0 THEN 0 ELSE 1 END) ASC, rr.posting_date DESC, rr.name DESC
        LIMIT 500
    """

    raw_docs = frappe.db.sql(sql, params, as_dict=True)
    raw_docs = filter_rows_by_doctype_permission(raw_docs, "Reimbursement Request", "rr_name")

    rr_names = [d.rr_name for d in raw_docs]
    supp_by_parent = {}
    if rr_names:
        supp_rows = frappe.db.sql("""
            SELECT parent, supplier, SUM(amount) AS supp_total
            FROM `tabReimbursement Invoice Item`
            WHERE parent IN %(names)s AND supplier IS NOT NULL AND supplier != ""
            GROUP BY parent, supplier
            ORDER BY parent, supp_total DESC
        """, {"names": rr_names}, as_dict=True)
        for s in supp_rows:
            supp_by_parent.setdefault(s.parent, []).append(s)

    rows = []
    can_write = frappe.has_permission("Reimbursement Request", "write")
    can_delete_perm = frappe.has_permission("Reimbursement Request", "delete")
    can_cancel_perm = frappe.has_permission("Reimbursement Request", "cancel")
    can_pay = bool(
        frappe.has_permission("Payment Entry", "create")
        and frappe.has_permission("Payment Entry", "submit")
    )
    for idx, d in enumerate(raw_docs, 1):
        outstanding = flt(d.outstanding_amount)
        is_draft = False
        if d.docstatus == 0:
            status_label = "待提交草稿"
            doc_status = "Draft"
            is_draft = True
        elif outstanding > 0.0001:
            status_label = "部分付款" if flt(d.total_amount) - outstanding > 0.0001 else "待结款"
            doc_status = "Submitted"
        else:
            status_label = "已结清"
            doc_status = "Completed"

        paid_amount = max(0.0, flt(d.total_amount) - outstanding)
        # Check delete permission: draft requires delete; submitted requires no payment + both delete and cancel
        if is_draft:
            row_can_delete = can_delete_perm
        elif d.docstatus == 1:
            row_can_delete = bool(can_delete_perm and can_cancel_perm and paid_amount <= 0.0001)
        elif d.docstatus == 2:
            row_can_delete = can_delete_perm
        else:
            row_can_delete = False

        doc_supp_rows = supp_by_parent.get(d.rr_name, [])
        if doc_supp_rows:
            primary_supplier = doc_supp_rows[0].supplier
            other_supp_count = len(doc_supp_rows) - 1
            supp_tooltip_lines = [
                f"{s.supplier} (¥{flt(s.supp_total):,.2f})"
                for s in doc_supp_rows
            ]
            supplier_tooltip = "\n".join(supp_tooltip_lines)
            suppliers_list = [s.supplier for s in doc_supp_rows]
        else:
            suppliers_list = [s for s in (d.raw_suppliers or "").split("||") if s.strip()]
            primary_supplier = suppliers_list[0] if suppliers_list else "-"
            other_supp_count = max(0, len(suppliers_list) - 1)
            supplier_tooltip = "、".join(suppliers_list) if suppliers_list else "-"

        raw_invoices = [i.strip() for i in (d.raw_invoice_nos or "").split("||") if i.strip()]
        real_invoices = [i for i in raw_invoices if i not in ("0", "无发票", "无票")]
        invoices_list = real_invoices if real_invoices else (["无发票"] if raw_invoices else [])
        is_no_invoice = bool(not real_invoices)
        primary_invoice = invoices_list[0] if invoices_list else "-"
        other_inv_count = max(0, len(invoices_list) - 1)
        invoice_tooltip = "\n".join(invoices_list) if invoices_list else "-"

        supp_count = len(suppliers_list)
        inv_count = len(invoices_list)

        details_text = d.doc_details or d.auto_items_summary or "-"
        exp_mode_label = _format_expense_mode_label(d.custom_biz_mode, d.title)
        payee_name = (d.reimbursement_payee or "").strip() if exp_mode_label == "报销" else ""

        rows.append({
            "idx": idx,
            "rr_name": d.rr_name,
            "company": d.company,
            "custom_biz_mode": d.custom_biz_mode or "报销",
            "expense_mode_label": exp_mode_label,
            "reimbursement_payee": payee_name,
            "docstatus": d.docstatus,
            "doc_status": doc_status,
            "is_draft": is_draft,
            "title": d.title or "-",
            "supplier_count": supp_count,
            "primary_supplier": primary_supplier,
            "other_supp_count": other_supp_count,
            "supplier_tooltip": supplier_tooltip,
            "invoice_count": inv_count,
            "primary_invoice": primary_invoice,
            "other_inv_count": other_inv_count,
            "invoice_tooltip": invoice_tooltip,
            "supplier_preview": _format_compact_preview(suppliers_list, 2),
            "invoice_preview": _format_compact_preview(invoices_list, 2),
            "suppliers": "、".join(suppliers_list) if suppliers_list else "-",
            "invoice_nos": "、".join(invoices_list) if invoices_list else "-",
            "status_label": status_label,
            "posting_date": str(d.posting_date or ""),
            "owner": d.owner,
            "item_count": int(d.item_count or 0),
            "total_amount": flt(d.total_amount, 2),
            "outstanding_amount": outstanding if not is_draft else 0,
            "paid_amount": paid_amount if not is_draft else 0,
            "print_count": cint(d.get("print_count") or 0),
            "last_printed_at": str(d.get("last_printed_at") or "")[:16],
            "doc_details": details_text,
            "linked_pis": d.linked_pis or "-",
            "is_no_invoice": is_no_invoice,
            "can_pay": can_pay,
            "can_write": can_write,
            "can_delete": row_can_delete,
        })

    attach_full_doc_details(rows, "rr_name", "Reimbursement Invoice Item")

    bill_to_pi, quota_map = _visible_reimbursement_invoices(rows, "linked_pis", "invoice_nos")
    for r in rows:
        pi_list = [p.strip() for p in str(r.get("linked_pis") or "").split("、") if p.strip() and p.strip() != "-"]
        for inv in str(r.get("invoice_nos") or "").split("、"):
            if is_real_invoice_no(inv) and (r["company"], inv.strip()) in bill_to_pi:
                mapped_pi = bill_to_pi[(r["company"], inv.strip())]
                if mapped_pi not in pi_list:
                    pi_list.append(mapped_pi)
        pi_inv_types = [
            quota_map[p].get("custom_invoice_type")
            for p in pi_list
            if p in quota_map and quota_map[p].get("custom_invoice_type")
        ]
        if pi_inv_types:
            r["is_no_invoice"] = all(t == "无发票" for t in pi_inv_types)
        overclaimed_pis = [quota_map[p] for p in pi_list if p in quota_map and quota_map[p].get("is_overclaimed")]
        r["is_overclaimed"] = bool(overclaimed_pis)
        if overclaimed_pis:
            first_snap = overclaimed_pis[0]
            r["overclaimed_pi"] = first_snap.get("pi_name")
            r["overclaimed_bill_no"] = first_snap.get("bill_no")
            r["overclaimed_amount"] = first_snap.get("overclaimed_amount")
            r["occupancies"] = first_snap.get("occupancies") or []
            r["quota_snapshot"] = {
                "pi_name": first_snap.get("pi_name"),
                "bill_no": first_snap.get("bill_no"),
                "grand_total": first_snap.get("grand_total"),
                "occupied_amount": first_snap.get("occupied_amount"),
                "available_amount": first_snap.get("available_amount"),
                "is_overclaimed": True,
                "occupancies": first_snap.get("occupancies") or [],
            }

    return {
        "rows": rows,
        "total_count": len(rows),
        "total_amount": sum(r["total_amount"] for r in rows),
        **scope,
        "total_outstanding": _reimbursement_balance(rows),
    }


# =========================================================================
# 3. Item Detail Rows Query (Drafts on TOP)
# =========================================================================

@frappe.whitelist()
def get_reimbursement_picker_rows(
    company: str | None = None,
    filters: dict | str | None = None,
) -> dict:
    """Query item detail rows for 整算申请 with Drafts pinned on TOP."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Reimbursement Request", "read")
    target_companies = _get_target_companies(company)
    if not target_companies:
        return {"rows": [], "total_count": 0, "total_amount": 0, "total_outstanding": 0}

    if isinstance(filters, str):
        try:
            filters = json.loads(filters)
        except Exception:
            filters = {}
    filters = filters or {}

    where_clauses = ["rr.company IN %(comps)s", "rr.docstatus IN (0, 1)"]
    params = {"comps": target_companies}
    scope = _reimbursement_scope(filters.get("request_scope"))
    if scope["request_scope"] == "mine":
        where_clauses.append("rr.owner = %(request_creator)s")
        params["request_creator"] = frappe.session.user
    if filters.get("rr_name"):
        where_clauses.append("rr.name LIKE %(request_number)s")
        params["request_number"] = f"%{str(filters['rr_name']).strip()}%"

    match_status = filters.get("match_status", "pending")
    if match_status == "pending":
        where_clauses.append("rr.docstatus = 1 AND rr.outstanding_amount > 0.0001")
    elif match_status == "completed":
        where_clauses.append("rr.outstanding_amount <= 0.0001 AND rr.docstatus = 1")
    elif match_status == "draft":
        where_clauses.append("rr.docstatus = 0")

    has_payee_field = _meta_has("Reimbursement Request", "reimbursement_payee")
    _append_rr_mode_and_person_filters(
        where_clauses,
        params,
        filters,
        has_payee_field=has_payee_field,
    )

    if filters.get("supplier"):
        where_clauses.append("rii.supplier LIKE %(supp)s")
        params["supp"] = f"%{filters['supplier'].strip()}%"

    if filters.get("invoice_no"):
        where_clauses.append("rii.invoice_no LIKE %(inv)s")
        params["inv"] = f"%{filters['invoice_no'].strip()}%"

    if filters.get("item_code"):
        where_clauses.append("(rii.item_name LIKE %(item)s OR rii.description LIKE %(item)s)")
        params["item"] = f"%{filters['item_code'].strip()}%"

    where_clause = " AND ".join(where_clauses)
    inv_type_col = "rii.invoice_type" if _meta_has("Reimbursement Invoice Item", "invoice_type") else "'专用发票'"
    inv_date_col = "rii.invoice_date" if _meta_has("Reimbursement Invoice Item", "invoice_date") else "rr.posting_date"
    tax_rate_col = "rii.tax_rate" if _meta_has("Reimbursement Invoice Item", "tax_rate") else "0"
    tax_amt_col = "rii.tax_amount" if _meta_has("Reimbursement Invoice Item", "tax_amount") else "0"
    payee_col = "COALESCE(rr.reimbursement_payee, '') AS reimbursement_payee" if has_payee_field else "'' AS reimbursement_payee"

    sql = f"""
        SELECT
            rii.name AS item_row_name,
            rr.name AS rr_name,
            rr.company,
            COALESCE(rr.custom_biz_mode, '') AS custom_biz_mode,
            COALESCE(rr.title, '') AS title,
            {payee_col},
            rr.docstatus,
            rr.posting_date,
            rr.owner,
            rr.total_amount,
            rr.outstanding_amount,
            rii.item_name,
            rii.description AS spec,
            rii.qty,
            rii.rate,
            rii.amount,
            rii.invoice_no,
            rii.supplier,
            rii.source_pi,
            {inv_type_col} AS invoice_type,
            {inv_date_col} AS invoice_date,
            {tax_rate_col} AS tax_rate,
            {tax_amt_col} AS tax_amount
        FROM `tabReimbursement Invoice Item` rii
        INNER JOIN `tabReimbursement Request` rr ON rii.parent = rr.name
        WHERE {where_clause}
        ORDER BY (CASE WHEN rr.docstatus = 0 THEN 0 ELSE 1 END) ASC, rr.posting_date DESC, rr.name DESC, rii.idx ASC
        LIMIT 500
    """

    raw_items = frappe.db.sql(sql, params, as_dict=True)
    raw_items = filter_rows_by_doctype_permission(raw_items, "Reimbursement Request", "rr_name")

    rows = []
    can_write = frappe.has_permission("Reimbursement Request", "write")
    can_delete_perm = frappe.has_permission("Reimbursement Request", "delete")
    can_cancel_perm = frappe.has_permission("Reimbursement Request", "cancel")
    for idx, it in enumerate(raw_items, 1):
        outstanding = flt(it.outstanding_amount)
        paid_amount = max(0.0, flt(it.total_amount) - outstanding)
        if it.docstatus == 0:
            status_label = "待提交草稿"
            row_can_delete = can_delete_perm
        elif outstanding > 0.0001:
            status_label = "部分付款" if paid_amount > 0.0001 else "待结款"
            row_can_delete = bool(can_delete_perm and can_cancel_perm and paid_amount <= 0.0001)
        else:
            status_label = "已结清"
            row_can_delete = False

        exp_mode_label = _format_expense_mode_label(it.custom_biz_mode, it.title)
        payee_name = (it.reimbursement_payee or "").strip() if exp_mode_label == "报销" else ""

        net_amt_row = max(flt(it.amount, 2) - flt(getattr(it, "tax_amount", 0), 2), 0.0)
        rows.append({
            "idx": idx,
            "item_row_name": it.item_row_name,
            "rr_name": it.rr_name,
            "company": it.company,
            "custom_biz_mode": it.custom_biz_mode or "报销",
            "expense_mode_label": exp_mode_label,
            "reimbursement_payee": payee_name,
            "docstatus": it.docstatus,
            "outstanding_amount": outstanding if it.docstatus == 1 else 0,
            "paid_amount": paid_amount if it.docstatus == 1 else 0,
            "posting_date": str(it.posting_date or ""),
            "owner": it.owner,
            "item_name": it.item_name or "-",
            "spec": it.spec or "-",
            "qty": flt(it.qty, 4),
            "rate": _derive_authoritative_rate(it.rate, it.qty, net_amt_row),
            "tax_rate": flt(getattr(it, "tax_rate", 0), 2),
            "tax_amount": flt(getattr(it, "tax_amount", 0), 2),
            "amount": flt(it.amount, 2),
            "invoice_no": "无发票" if str(it.invoice_no or "").strip() == "0" else (it.invoice_no or "-"),
            "supplier": it.supplier or "-",
            "source_pi": it.source_pi or "-",
            "invoice_type": it.invoice_type or "专用发票",
            "invoice_date": str(it.invoice_date or ""),
            "status_label": status_label,
            "can_write": can_write,
            "can_delete": row_can_delete,
        })

    item_bill_to_pi, quota_map = _visible_reimbursement_invoices(rows, "source_pi", "invoice_no")
    for r in rows:
        pi_key = r["source_pi"] if r["source_pi"] != "-" else item_bill_to_pi.get((r["company"], r["invoice_no"].strip()))
        snap = quota_map.get(pi_key)
        r["is_overclaimed"] = bool(snap and snap.get("is_overclaimed"))
        if snap and snap.get("is_overclaimed"):
            r["quota_snapshot"] = {
                "pi_name": snap.get("pi_name"),
                "bill_no": snap.get("bill_no"),
                "grand_total": snap.get("grand_total"),
                "occupied_amount": snap.get("occupied_amount"),
                "available_amount": snap.get("available_amount"),
                "is_overclaimed": True,
                "occupancies": snap.get("occupancies") or [],
            }

    return {
        "rows": rows,
        "total_count": len(rows),
        "total_amount": sum(r["amount"] for r in rows),
        **scope,
        "total_outstanding": _reimbursement_balance(rows),
    }


# =========================================================================
# 4. Search Master Data & Autocomplete APIs
# =========================================================================

@frappe.whitelist()
def search_items_for_reimbursement(txt: str = "", limit: int = 20) -> list[dict]:
    """Search items for reimbursement modal autocomplete."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Item", "read")
    txt = (txt or "").strip()
    has_legacy_guige = _meta_has("Item", "custom_guige_xinghao")
    has_spec_model = _meta_has("Item", "custom_spec_model")

    filters = [["disabled", "=", 0]]
    or_filters = [
        ["name", "like", f"%{txt}%"],
        ["item_name", "like", f"%{txt}%"],
        ["description", "like", f"%{txt}%"],
    ]
    fields = ["name AS item_code", "item_name", "description", "stock_uom AS uom", "is_stock_item"]
    if has_legacy_guige:
        or_filters.append(["custom_guige_xinghao", "like", f"%{txt}%"])
        fields.append("custom_guige_xinghao")
    if has_spec_model:
        or_filters.append(["custom_spec_model", "like", f"%{txt}%"])
        fields.append("custom_spec_model")

    items = frappe.get_list(
        "Item",
        filters=filters,
        or_filters=or_filters if txt else None,
        fields=fields,
        limit=int(limit or 20),
        order_by="name ASC",
    )
    for row in items:
        desc_val = frappe.utils.strip_html(row.pop("description", None) or "").strip()
        legacy_val = frappe.utils.strip_html(
            row.pop("custom_guige_xinghao", None) or row.pop("custom_spec_model", None) or ""
        ).strip()
        item_name_val = (row.get("item_name") or "").strip()
        row["spec"] = desc_val if (desc_val and desc_val != item_name_val) else (legacy_val or desc_val)
    return items


@frappe.whitelist()
def get_suppliers_for_reimbursement(txt: str = "", limit: int = 20) -> list[dict]:
    """Search suppliers for reimbursement dropdown (excluding deprecated alias)."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Supplier", "read")
    txt = (txt or "").strip()
    filters = [
        ["disabled", "=", 0],
        ["name", "!=", LEGACY_OTHER_SUPPLIER],
    ]
    or_filters = [
        ["name", "like", f"%{txt}%"],
        ["supplier_name", "like", f"%{txt}%"],
    ]
    suppliers = frappe.get_list(
        "Supplier",
        filters=filters,
        or_filters=or_filters if txt else None,
        fields=["name AS supplier", "supplier_name"],
        limit=int(limit or 20),
        order_by="name ASC",
    )
    if (not txt or txt in OTHER_SUPPLIER) and not any(
        s.get("supplier") == OTHER_SUPPLIER or s.get("supplier_name") == OTHER_SUPPLIER
        for s in suppliers
    ):
        other_row = frappe.db.get_value(
            "Supplier",
            {"name": OTHER_SUPPLIER, "disabled": 0},
            ["name AS supplier", "supplier_name"],
            as_dict=True,
        ) or {"supplier": OTHER_SUPPLIER, "supplier_name": OTHER_SUPPLIER}
        suppliers.insert(0, other_row)
    return suppliers


@frappe.whitelist(methods=["POST"])
def quick_create_reimbursement_item(
    item_code: str = "",
    item_name: str | None = None,
    stock_uom: str = "个",
    spec: str = "",
    is_stock_item: int | bool = 0,
) -> dict:
    """Quickly create a new Item in ERPNext with auto-generated WL- code."""
    assert_page_access("reimbursement-picker", "write")
    assert_doctype_permission("Item", "create")
    raw_code = (item_code or "").strip()
    resolved_name = (item_name or "").strip()
    if not resolved_name and raw_code and raw_code != "WL-######":
        resolved_name = raw_code
    if not resolved_name:
        frappe.throw(_("物料名称不能为空。"))
    stock_uom = _ensure_uom(stock_uom)
    clean_spec = (spec or "").strip()

    doc = frappe.new_doc("Item")
    doc.item_name = resolved_name
    _apply_wl_autonaming(doc)
    doc.item_group = "All Item Groups"
    doc.stock_uom = stock_uom
    doc.is_stock_item = 1 if int(is_stock_item) else 0
    if clean_spec:
        doc.description = clean_spec

    doc.insert()

    return {
        "success": True,
        "item_code": doc.name,
        "item_name": doc.item_name,
        "spec": clean_spec,
        "uom": doc.stock_uom,
        "is_stock_item": bool(doc.is_stock_item),
    }


@frappe.whitelist(methods=["POST"])
def quick_create_reimbursement_supplier(supplier_name: str, tax_id: str | None = None) -> dict:
    """Quickly create a new Supplier in ERPNext for picker autocomplete."""
    assert_page_access("reimbursement-picker", "write")
    assert_doctype_permission("Supplier", "create")
    supplier_name = (supplier_name or "").strip()
    if not supplier_name:
        frappe.throw(_("供应商名称不能为空。"))
    if supplier_name == LEGACY_OTHER_SUPPLIER:
        supplier_name = OTHER_SUPPLIER
    supp_code = _create_or_get_supplier(supplier_name, tax_id=tax_id)
    return {
        "success": True,
        "supplier": supp_code,
        "supplier_name": supplier_name,
    }


@frappe.whitelist()
def get_reimbursement_payees(txt: str = "", limit: int = 100) -> list[dict]:
    """List saved global Reimbursement Payee names ordered alphabetically."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Reimbursement Request", "read")
    if not frappe.db.table_exists("Reimbursement Payee"):
        return []
    assert_doctype_permission("Reimbursement Payee", "read")
    clean_txt = (txt or "").strip()
    filters = [["payee_name", "like", f"%{clean_txt}%"]] if clean_txt else None
    return frappe.get_list(
        "Reimbursement Payee",
        filters=filters,
        fields=["name", "payee_name"],
        limit=int(limit or 100),
        order_by="payee_name ASC",
    )


@frappe.whitelist(methods=["POST"])
def quick_create_reimbursement_payee(payee_name: str) -> dict:
    """Create a new entry in the global Reimbursement Payee directory."""
    assert_page_access("reimbursement-picker", "write")
    assert_doctype_permission("Reimbursement Payee", "create")
    clean_name = " ".join(str(payee_name or "").split()).strip()
    if not clean_name:
        frappe.throw(_("请输入报销人姓名。"))
    doc = frappe.new_doc("Reimbursement Payee")
    doc.payee_name = clean_name
    doc.insert()
    return {
        "success": True,
        "name": doc.name,
        "payee_name": doc.payee_name,
    }


@frappe.whitelist(methods=["POST"])
def delete_reimbursement_payee(payee_name: str) -> dict:
    """Remove an entry from the Reimbursement Payee directory without altering historical docs."""
    assert_page_access("reimbursement-picker", "delete")
    assert_doctype_permission("Reimbursement Payee", "delete")
    clean_name = " ".join(str(payee_name or "").split()).strip()
    if not clean_name:
        frappe.throw(_("请指定需要删除的报销人姓名。"))
    target = (
        frappe.db.get_value("Reimbursement Payee", clean_name, "name")
        or frappe.db.get_value("Reimbursement Payee", {"payee_name": clean_name}, "name")
    )
    if not target:
        frappe.throw(_("报销人【{0}】不存在或已被移除。").format(clean_name))
    frappe.delete_doc("Reimbursement Payee", target)
    return {
        "success": True,
        "payee_name": clean_name,
        "message": _("已从报销人名录移除【{0}】（历史已保存单据保留原报销人显示）。").format(clean_name),
    }


# =========================================================================
# 5. Pure 3-Doc Multi-Invoice Reimbursement Engine (NO Purchase Order)
# =========================================================================
# 发票类型取值集合由 reimbursement/service.py 统一提供（VALID_INVOICE_TYPES），
# 这里不再维护第二份，避免同一规则出现两套定义。


def _find_exact_supplier(supplier_name: str) -> dict | None:
    """Find an active Supplier by exact name or supplier_name."""
    clean = (supplier_name or "").strip()
    if not clean:
        return None
    if clean == LEGACY_OTHER_SUPPLIER:
        clean = OTHER_SUPPLIER
    return frappe.db.get_value(
        "Supplier",
        {"name": clean, "disabled": 0},
        ["name", "supplier_name", "tax_id"],
        as_dict=True,
    ) or frappe.db.get_value(
        "Supplier",
        {"supplier_name": clean, "disabled": 0},
        ["name", "supplier_name", "tax_id"],
        as_dict=True,
    )


def _create_or_get_supplier(supplier_name: str, tax_id: str | None = None) -> str:
    """Create a Supplier intentionally (or return existing exact match), syncing tax_id if provided."""
    clean = (supplier_name or "").strip()
    if not clean:
        frappe.throw(_("供应商名称不能为空。"))
    if clean in (OTHER_SUPPLIER, LEGACY_OTHER_SUPPLIER):
        return ensure_other_supplier()

    existing = _find_exact_supplier(clean)
    clean_tax_id = (tax_id or "").strip()
    if existing:
        if clean_tax_id and not (existing.get("tax_id") or "").strip():
            assert_doctype_permission("Supplier", "write")
            frappe.db.set_value("Supplier", existing["name"], "tax_id", clean_tax_id)
        return existing["name"]

    assert_doctype_permission("Supplier", "create")
    supp_doc = frappe.new_doc("Supplier")
    supp_doc.supplier_name = clean
    supp_doc.supplier_group = (
        "All Supplier Groups"
        if frappe.db.exists("Supplier Group", "All Supplier Groups")
        else (frappe.db.get_value("Supplier Group", {}, "name") or "All Supplier Groups")
    )
    supp_doc.supplier_type = "Company"
    if clean_tax_id:
        supp_doc.tax_id = clean_tax_id
    supp_doc.insert()
    return supp_doc.name


def _ensure_supplier(supplier_name: str) -> str:
    """Resolve an existing Supplier or canonical fallback without silent arbitrary creation."""
    supplier_name = (supplier_name or "").strip()
    if not supplier_name:
        return ensure_no_invoice_supplier()
    if supplier_name in (OTHER_SUPPLIER, LEGACY_OTHER_SUPPLIER):
        return ensure_other_supplier()
    existing = _find_exact_supplier(supplier_name)
    if existing:
        return existing["name"]
    frappe.throw(_("供应商【{0}】不在供应商目录中，请先在目录中选择或通过「新建供应商」建档。").format(supplier_name))


def _ensure_uom(uom_name: str) -> str:
    """Ensure UOM exists in ERPNext UOM table."""
    uom_name = (uom_name or "个").strip()
    if not frappe.db.exists("UOM", uom_name):
        try:
            assert_doctype_permission("UOM", "create")
            uom_doc = frappe.new_doc("UOM")
            uom_doc.uom_name = uom_name
            uom_doc.insert()
            return uom_doc.name
        except Exception:
            if frappe.db.exists("UOM", "Nos"):
                return "Nos"
            if frappe.db.exists("UOM", "Unit"):
                return "Unit"
    return uom_name


def _resolve_existing_item(
    item_code: str = "",
    item_name: str = "",
    inv_idx: int = 1,
    row_idx: int = 1,
) -> dict:
    """Resolve an active Item from ERPNext Item master without silent arbitrary creation."""
    clean_code = (item_code or "").strip()
    clean_name = (item_name or "").strip()
    fields = ["name", "item_name", "stock_uom", "is_stock_item"]

    matched = None
    if clean_code:
        matched = frappe.db.get_value(
            "Item", {"name": clean_code, "disabled": 0}, fields, as_dict=True
        )
    if not matched and clean_name:
        matched = frappe.db.get_value(
            "Item", {"name": clean_name, "disabled": 0}, fields, as_dict=True
        ) or frappe.db.get_value(
            "Item", {"item_name": clean_name, "disabled": 0}, fields, as_dict=True
        )

    if not matched:
        display = clean_name or clean_code or "-"
        frappe.throw(
            _(
                "发票 #{0} 第 {1} 行物料【{2}】不在物料库中，请从物料库下拉选择或点击「新建物料」建档后再保存。"
            ).format(inv_idx, row_idx, display)
        )

    return matched


def _ensure_item(item_name: str, uom: str = "个", spec: str = "") -> str:
    """Ensure item exists in ERPNext Item table (used by contract milestone settlement)."""
    item_name = (item_name or "").strip()
    if not item_name:
        return "通用零星报销费用"
    if frappe.db.exists("Item", item_name):
        return item_name

    existing_name = frappe.db.get_value("Item", {"item_name": item_name}, "name")
    if existing_name:
        return existing_name

    assert_doctype_permission("Item", "create")
    uom_val = _ensure_uom(uom)
    item_doc = frappe.new_doc("Item")
    item_doc.item_name = item_name
    _apply_wl_autonaming(item_doc)
    item_doc.item_group = "All Item Groups"
    item_doc.stock_uom = uom_val
    item_doc.is_stock_item = 0
    clean_spec = (spec or "").strip()
    if clean_spec:
        item_doc.description = clean_spec

    item_doc.insert()
    return item_doc.name


def _resolve_manual_row_invoice_type(
    inv: dict,
    inv_idx: int,
    linked_snapshot: dict[str, dict],
) -> tuple[str, str]:
    """Return ``(invoice_type_label, purity_group)`` for one manual settlement row.

    Rows that link an existing Purchase Invoice take the authoritative type of
    that invoice (税局发票 > custom_invoice_type > 发票号码); the client
    declaration is cross-checked, never trusted. Rows that create a brand-new
    Purchase Invoice must declare an explicit valid type: there is no default,
    because a silently defaulted 专用发票 would fabricate 有票.
    """
    explicit_source_pi = (inv.get("source_pi") or "").strip()
    declared = (inv.get("invoice_type") or "").strip()
    if explicit_source_pi:
        row = linked_snapshot.get(explicit_source_pi) or {}
        if not row:
            frappe.throw(
                _(
                    "关联的采购发票【{0}】不在本次整算的权威来源快照中，无法校验发票类型与资金轨，请刷新后重试。"
                ).format(explicit_source_pi)
            )
        assert_declared_invoice_type_matches_authoritative(explicit_source_pi, declared, row)
        return (row.get("invoice_type") or ""), (row.get("invoice_group") or "")
    if declared not in VALID_INVOICE_TYPES:
        frappe.throw(
            _(
                "发票 #{0} 的发票类型【{1}】无效。请明确选择「专用发票」「普通发票」或「无发票」，"
                "系统不会再用任何默认值代替你的选择。"
            ).format(inv_idx, declared or "空"),
            title=_("发票类型无效"),
        )
    return declared, ("有票" if declared in ("专用发票", "普通发票") else "无票")


REPLACEMENT_AUDIT_REPLACED_BY = "【替换审计】REPLACED_BY"
REPLACEMENT_AUDIT_REPLACED_FROM = "【替换审计】REPLACED_FROM"


def _retire_reimbursement_for_replacement(rr_name: str, company: str) -> str:
    """Cancel (submitted) or delete (draft) the settlement being replaced, in-transaction.

    Returns the retired name. Raises when the target is missing, belongs to
    another company, is already cancelled, or has been paid: silently ignoring a
    stale/invalid ``replace_rr_name`` would leave the old settlement alive next to
    a brand-new one, which is exactly the double-settlement we must never allow.
    The replacement link itself is recorded by
    :func:`_record_replacement_audit` once the new document exists.
    """
    clean_name = (rr_name or "").strip()
    if not clean_name:
        frappe.throw(_("替换整算单时必须指定被替换的单号。"))
    if not frappe.db.exists("Reimbursement Request", clean_name):
        frappe.throw(
            _(
                "要替换的整算单【{0}】不存在或已被删除，请刷新列表后重新编辑；"
                "系统不会静默忽略无效的替换目标。"
            ).format(clean_name)
        )

    existing = frappe.get_doc("Reimbursement Request", clean_name)
    if company and (existing.company or "") != company:
        frappe.throw(
            _("整算单【{0}】属于【{1}】，与本次整算所属公司【{2}】不一致，禁止跨公司替换。").format(
                clean_name, existing.company or "-", company
            )
        )
    if int(existing.docstatus or 0) == 2:
        frappe.throw(
            _("整算单【{0}】已作废，不能再作为替换目标。").format(clean_name)
        )
    paid_amount = max(
        0.0, flt(existing.total_amount) - flt(existing.outstanding_amount)
    )
    if flt(existing.paid_amount) > 0.0001 or paid_amount > 0.0001:
        frappe.throw(
            _(
                "整算单【{0}】已发生付款（已付 ¥{1:,.2f}），严禁被替换或作废。"
                "如需更正，请先在系统中作废关联付款单。"
            ).format(clean_name, flt(paid_amount or existing.paid_amount, 2))
        )

    delete_reimbursement_bundle(clean_name)
    return clean_name


def _add_audit_comment_safely(doctype: str, name: str, message: str) -> bool:
    """Add an audit comment without letting a comment failure break the settlement."""
    try:
        frappe.get_doc(doctype, name).add_comment("Info", message)
        return True
    except Exception:
        frappe.log_error(
            title=_("替换审计备注写入失败"),
            message=f"{doctype} {name}\n{frappe.get_traceback()}",
        )
        return False


def _record_replacement_audit(old_rr: str, new_rr: str) -> dict:
    """Record the 替换 relationship on both documents (audit trail without schema change).

    The old document is cancelled (kept) for submitted settlements and physically
    gone for drafts; the new document always carries the link, and the old one
    carries the back-reference whenever it still exists.
    """
    stamp = now_datetime().strftime("%Y-%m-%d %H:%M:%S")
    user = frappe.session.user
    written: dict[str, bool] = {}
    written["new"] = _add_audit_comment_safely(
        "Reimbursement Request",
        new_rr,
        _("{0} {1}（被替换单：{2}；经办：{3}；时间：{4}）").format(
            REPLACEMENT_AUDIT_REPLACED_FROM, new_rr, old_rr, user, stamp
        ),
    )
    if old_rr and frappe.db.exists("Reimbursement Request", old_rr):
        written["old"] = _add_audit_comment_safely(
            "Reimbursement Request",
            old_rr,
            _("{0} {1}（替换单：{2}；经办：{3}；时间：{4}）").format(
                REPLACEMENT_AUDIT_REPLACED_BY, old_rr, new_rr, user, stamp
            ),
        )
    else:
        written["old"] = False
    return written


def get_replacement_audit_chain(rr_name: str) -> dict:
    """Return the 替换 predecessors / successors recorded for a Reimbursement Request."""
    chain: dict = {"replaced_from": [], "replaced_by": []}
    if not rr_name or not frappe.db.exists("Reimbursement Request", rr_name):
        return chain
    comments = frappe.get_all(
        "Comment",
        filters={
            "reference_doctype": "Reimbursement Request",
            "reference_name": rr_name,
            "comment_type": "Info",
        },
        fields=["content", "creation"],
        order_by="creation ASC",
    ) or []
    for row in comments:
        content = str(row.get("content") or "")
        if REPLACEMENT_AUDIT_REPLACED_FROM in content:
            chain["replaced_from"].append(content)
        elif REPLACEMENT_AUDIT_REPLACED_BY in content:
            chain["replaced_by"].append(content)
    return chain


def _create_manual_multi_invoice_reimbursement_inner(
    company: str,
    posting_date: str | None = None,
    title: str | None = None,
    auto_receive_stock: int | bool = 1,
    auto_issue_stock: int | bool = 0,
    is_draft: int | bool = 0,
    invoices: str | list | None = None,
    collapse_in_bill: int | bool = 0,
    fold_remark: str | None = None,
    expense_mode: str | None = None,
    reimbursement_payee: str | None = None,
    replace_rr_name: str | None = None,
) -> dict:
    """Create Reimbursement Request and linked Purchase Invoices & Receipts (NO PO)."""
    assert_company_access(company)
    profile = get_rr_expense_mode_profile(expense_mode)
    biz_mode = _resolve_expense_biz_mode(expense_mode)
    # Keep PR/PI/SE procurement analytics backward-compatible while preserving exact 现金 / 报销 / 电汇申请 on RR
    doc_channel_biz_mode = profile["channel_biz_mode"]

    if isinstance(invoices, str):
        try:
            invoices = json.loads(invoices)
        except Exception as e:
            frappe.throw(_("发票数据格式错误：{0}").format(str(e)))

    if isinstance(invoices, dict):
        replace_rr_name = replace_rr_name or ((invoices.get("replace_rr_name") or "").strip() or None)
        invoices = invoices.get("items")

    if not is_draft and (not invoices or not isinstance(invoices, list)):
        frappe.throw(_("请至少录入一张有效的发票信息。"))

    if not invoices or not isinstance(invoices, list):
        invoices = []

    posting_date_str = get_effective_work_date(posting_date)
    auto_receive_stock = bool(int(auto_receive_stock))
    auto_issue_stock = bool(int(auto_issue_stock))
    is_draft = bool(int(is_draft))

    resolved_payee = (
        resolve_valid_reimbursement_payee(reimbursement_payee, required=not is_draft)
        if profile["requires_payee"]
        else ""
    )

    assert_standard_lifecycle_permissions(
        "Reimbursement Request", create=True, submit=not is_draft
    )
    assert_standard_lifecycle_permissions(
        "Purchase Invoice", create=True, submit=not is_draft
    )
    if auto_receive_stock:
        assert_standard_lifecycle_permissions(
            "Purchase Receipt", create=True, submit=not is_draft
        )
    if auto_issue_stock and not is_draft:
        if not auto_receive_stock:
            frappe.throw(_("开启【自动全部出库】时必须同时开启自动生成采购入库单。"))
        assert_standard_lifecycle_permissions("Stock Entry", create=True, submit=True)



    default_warehouse = frappe.db.get_value("Stock Settings", None, "default_warehouse")
    if not default_warehouse:
        default_warehouse = frappe.db.get_value("Warehouse", {"company": company, "is_group": 0}, "name")

    created_pi_names = []
    created_pr_names = []
    created_se_names = []
    all_rr_item_rows = []

    # 资金来源纯度与资金轨一律由后端权威来源判定：客户端传来的 invoice_type 只是
    # 「声明」，不得覆盖采购发票 / 税局发票的权威类型。凡是已经挂到既有采购发票的
    # 行，先在同一个锁定临界区里取权威快照（行锁 + 锁定读额度 + 类型 + 资金轨）。
    declared_source_types = {
        (inv.get("source_pi") or "").strip(): (inv.get("invoice_type") or "").strip()
        for inv in invoices
        if (inv.get("source_pi") or "").strip()
    }
    declared_groups: dict[str, str] = {}
    linked_snapshot: dict[str, dict] = {}
    if declared_source_types:
        linked_snapshot = (
            run_with_deadlock_retry(
                lambda: prepare_settlement_sources(
                    company,
                    list(declared_source_types),
                    biz_mode,
                    declared_types=declared_source_types,
                )
            )
            or {}
        )
    for source_pi, row in linked_snapshot.items():
        group = row.get("invoice_group") or ""
        if group:
            declared_groups[source_pi] = group

    for inv_idx, inv in enumerate(invoices, 1):
        inv_type, row_group = _resolve_manual_row_invoice_type(inv, inv_idx, linked_snapshot)
        if row_group:
            declared_groups[f"发票#{inv_idx}"] = row_group

    # 强校验：严禁同一整算单内同时混入【有发票】与【无发票】（以权威分组为准）
    if len(set(declared_groups.values())) > 1:
        with_invoice = sorted(
            key for key, group in declared_groups.items() if group == "有票"
        )
        without_invoice = sorted(
            key for key, group in declared_groups.items() if group == "无票"
        )
        frappe.throw(
            _(
                "整算单据违规：同一张整算申请单内严禁同时混入【有发票】与【无发票】明细！"
                "有发票：{0}；无发票：{1}。请拆分为两张独立单据分别提交。"
            ).format("、".join(with_invoice), "、".join(without_invoice))
        )

    # Pre-validate invoice payloads and linked Tax Invoice permissions BEFORE retiring/replacing old bundle
    if replace_rr_name:
        assert_doctype_permission("Reimbursement Request", "delete")
    for inv_idx, inv in enumerate(invoices, 1):
        inv_type, _row_group = _resolve_manual_row_invoice_type(inv, inv_idx, linked_snapshot)
        explicit_source_pi = (inv.get("source_pi") or "").strip()
        tax_invoice_no = (inv.get("tax_invoice_no") or "").strip()
        bill_no_raw = (inv.get("invoice_no") or "").strip()
        if inv_type in ("专用发票", "普通发票"):
            invalid_keywords = ("无发票", "无票", "暂无", "没有", "未开", "null", "none")
            if any(k in bill_no_raw for k in invalid_keywords) or bill_no_raw in ("0", "无"):
                frappe.throw(_("发票 #{0} ({1}) 发票号码【{2}】无效：有发票模式下严禁输入“无发票”或占位符！请填写真实有效发票号码。").format(inv_idx, inv_type, bill_no_raw))
            if not is_draft and not bill_no_raw:
                frappe.throw(_("发票 #{0} ({1}) 必须填写发票号码！").format(inv_idx, inv_type))
        items = inv.get("items") or []
        if not items and not is_draft:
            frappe.throw(_("发票 #{0} 没有任何物料明细。").format(inv_idx))
        if tax_invoice_no and not explicit_source_pi:
            if not frappe.db.exists("Tax Invoice", tax_invoice_no):
                frappe.throw(_("关联税局发票不存在：{0}").format(tax_invoice_no))
            tax_invoice_doc = frappe.get_doc("Tax Invoice", tax_invoice_no)
            tax_invoice_doc.check_permission("read")
            if tax_invoice_doc.company != company:
                frappe.throw(_("关联税局发票所属公司与整算单公司不一致。"))
            if not is_draft or items:
                _assert_tax_invoice_fuel_rows_immutable(tax_invoice_doc, items)

    # 编辑既有整算单 = 同事务替换（Savepoint 原子保护）：先退役旧单，再在同一事务内创建新单。
    # 任一步失败（非死锁）立即回滚至 Savepoint，死锁交由外层/DB 回滚（MariaDB 死锁会自动销毁 savepoint）。
    retired_rr_name = ""
    savepoint_name = "replace_reimbursement_bundle"
    if replace_rr_name:
        frappe.db.savepoint(savepoint_name)
    try:
        if replace_rr_name:
            retired_rr_name = _retire_reimbursement_for_replacement(replace_rr_name, company)

        for inv_idx, inv in enumerate(invoices, 1):
            inv_type, _row_group = _resolve_manual_row_invoice_type(inv, inv_idx, linked_snapshot)

            supplier_raw = (inv.get("supplier") or "").strip()
            add_as_new_supplier = bool(int(inv.get("add_as_new_supplier") or 0))
            explicit_source_pi = (inv.get("source_pi") or "").strip()
            tax_invoice_no = (inv.get("tax_invoice_no") or "").strip()

            bill_date_str = str(inv.get("invoice_date") or posting_date_str)
            bill_no_raw = (inv.get("invoice_no") or "").strip()

            # 校验：专用发票与普通发票的发票号码必填且严禁输入“无发票”等占位符
            if inv_type in ("专用发票", "普通发票"):
                invalid_keywords = ("无发票", "无票", "暂无", "没有", "未开", "null", "none")
                if any(k in bill_no_raw for k in invalid_keywords) or bill_no_raw in ("0", "无"):
                    frappe.throw(_("发票 #{0} ({1}) 发票号码【{2}】无效：有发票模式下严禁输入“无发票”或占位符！请填写真实有效发票号码。").format(inv_idx, inv_type, bill_no_raw))
                if not is_draft and not bill_no_raw:
                    frappe.throw(_("发票 #{0} ({1}) 必须填写发票号码！").format(inv_idx, inv_type))

            if inv_type == "无发票":
                bill_no_raw = ""
                rr_invoice_no = "无票"
            elif not bill_no_raw:
                if is_draft:
                    # 草稿阶段未填发票号：使用含时间戳的唯一占位号，杜绝重复触发采购发票唯一性校验
                    import time as _time
                    bill_no_raw = f"REIM-DRAFT-{posting_date_str.replace('-', '')}-{int(_time.time() * 1000) % 1000000:06d}-{inv_idx:02d}"
                else:
                    bill_no_raw = f"REIM-NOINV-{posting_date_str.replace('-', '')}-{inv_idx:02d}"
                rr_invoice_no = bill_no_raw
            else:
                rr_invoice_no = bill_no_raw

            items = inv.get("items") or []
            if tax_invoice_no and not explicit_source_pi:
                if not frappe.db.exists("Tax Invoice", tax_invoice_no):
                    frappe.throw(_("关联税局发票不存在：{0}").format(tax_invoice_no))
                tax_invoice_doc = frappe.get_doc("Tax Invoice", tax_invoice_no)
                tax_invoice_doc.check_permission("read")
                if tax_invoice_doc.company != company:
                    frappe.throw(_("关联税局发票所属公司与整算单公司不一致。"))
                if not is_draft or items:
                    _assert_tax_invoice_fuel_rows_immutable(tax_invoice_doc, items)
            if not items and not is_draft:
                frappe.throw(_("发票 #{0} 没有任何物料明细。").format(inv_idx))

            validated_items = []
            has_stock_items = False

            for row_idx, row in enumerate(items, 1):
                item_code_raw = (row.get("item_code") or "").strip()
                item_name_raw = (row.get("item_name") or item_code_raw).strip()
                qty = flt(row.get("qty") or 0.0)
                rate = flt(row.get("rate") or 0.0, 9)
                remarks_raw = (row.get("remarks") or "").strip()

                # 智能忽略空行：若没有填写物料且单价为 0 且无备注，直接跳过忽略
                if not item_name_raw and not item_code_raw and rate <= 0.0 and not remarks_raw:
                    continue

                if not item_name_raw and not item_code_raw:
                    frappe.throw(_("发票 #{0} 第 {1} 行物料名称不能为空。").format(inv_idx, row_idx))

                uom_raw = (row.get("uom") or "个").strip()
                spec_raw = (row.get("spec") or "").strip()
                is_free_item = bool(cint(row.get("is_free_item") or 0))

                if not is_free_item:
                    # 成品油行（汽油/柴油）：品名去掉税收分类前缀并按油号归一，
                    # 单位固定为「升」，数量取发票真实升数，单价按金额 ÷ 升数兜底。
                    fuel_line = normalize_fuel_line(
                        item_name=item_name_raw,
                        spec_model=spec_raw,
                        unit=uom_raw,
                        quantity=qty,
                        unit_price=rate,
                        amount=row.get("amount"),
                        tax_amount=row.get("tax_amount"),
                        line_total=row.get("line_total"),
                    )
                    if fuel_line:
                        item_name_raw = fuel_line["item_name"]
                        spec_raw = fuel_line["spec_model"] or spec_raw
                        uom_raw = fuel_line["uom"]
                        if qty <= 0.0 and fuel_line["quantity"] > 0:
                            qty = fuel_line["quantity"]
                        if rate <= 0.0 and fuel_line["unit_price"] > 0:
                            rate = fuel_line["unit_price"]

                resolved_item = _resolve_existing_item(
                    item_code=item_code_raw,
                    item_name=item_name_raw,
                    inv_idx=inv_idx,
                    row_idx=row_idx,
                )
                item_code_val = resolved_item["name"]
                item_name_val = (resolved_item.get("item_name") or item_name_raw or item_code_val).strip()

                remarks_val = (row.get("remarks") or "").strip()
                if is_free_item:
                    if not is_draft and qty <= 0.0:
                        frappe.throw(_("发票 #{0} 第 {1} 行赠品【{2}】数量必须大于 0！").format(inv_idx, row_idx, item_name_val))
                    rate = 0.0
                    tax_rate = 0.0
                    amount = 0.0
                    tax_amount = 0.0
                    line_total = 0.0
                    if not remarks_val:
                        remarks_val = "随单赠品（全额折让）"
                else:
                    tax_rate = flt(row.get("tax_rate") or 0.0)
                    if inv_type == "无发票":
                        tax_rate = 0.0

                    amount = flt(row.get("amount"), 2) if row.get("amount") not in (None, "") else flt(qty * rate, 2)
                    if qty > 0.0 and rate <= 0.0 and amount > 0.0:
                        rate = flt(amount / qty, 9)

                    if not is_draft and (qty <= 0.0 or (rate <= 0.0 and amount <= 0.0) or amount <= 0.0):
                        frappe.throw(_("发票 #{0} 第 {1} 行【{2}】数量、单价与金额必须大于 0！").format(inv_idx, row_idx, item_name_val))

                    tax_amount = flt(row.get("tax_amount"), 2) if row.get("tax_amount") not in (None, "") else flt(amount * tax_rate / 100.0, 2)
                    if inv_type != "无发票" and tax_rate <= 0.0 and tax_amount > 0.0 and amount > 0.0:
                        tax_rate = flt(tax_amount / amount * 100.0, 2)
                    line_total = flt(amount + tax_amount, 2)

                is_stock = bool(resolved_item.get("is_stock_item"))
                if is_stock:
                    has_stock_items = True

                validated_items.append({
                    "item_code": item_code_val,
                    "item_name": item_name_val,
                    "uom": _ensure_uom(uom_raw),
                    "spec": spec_raw,
                    "qty": qty,
                    "rate": rate,
                    "amount": amount,
                    "tax_rate": tax_rate,
                    "tax_amount": tax_amount,
                    "line_total": line_total,
                    "remarks": remarks_val,
                    "is_free_item": is_free_item,
                    "source_pi_item": (row.get("source_pi_item") or "").strip(),
                    "is_stock_item": is_stock,
                    "warehouse": default_warehouse if is_stock else None,
                })

            # 正式提交时不允许空明细；草稿则直接跳过该发票卡片（不生成 PI）
            if not validated_items:
                if not is_draft:
                    frappe.throw(_("发票 #{0} 没有任何有效的物料明细。").format(inv_idx))
                else:
                    continue  # 草稿空发票卡片：直接跳过，不创建 PI

            tax_inv = None
            if tax_invoice_no and frappe.db.table_exists("Tax Invoice"):
                if not frappe.db.exists("Tax Invoice", tax_invoice_no):
                    frappe.throw(_("关联的税局发票【{0}】不存在。").format(tax_invoice_no))
                tax_inv = frappe.get_doc("Tax Invoice", tax_invoice_no)
                tax_inv.check_permission("read")
                if is_real_invoice_no(bill_no_raw) and bill_no_raw != (tax_inv.invoice_no or "").strip():
                    frappe.throw(_("票面号码与所选税局发票不一致，请财务核对。"))
                if not tax_inv.company or tax_inv.company != company:
                    frappe.throw(_("税局发票【{0}】属于【{1}】，与当前报销所属公司【{2}】不一致。").format(
                        tax_inv.invoice_no, tax_inv.company, company
                    ))
                if int(tax_inv.is_red_invoice or 0) == 1:
                    frappe.throw(_("税局发票【{0}】为红字发票，禁止直接报销录入。").format(tax_inv.invoice_no))
                if tax_inv.business_status in ("已废弃", "已对冲"):
                    frappe.throw(_("税局发票【{0}】当前状态为【{1}】，禁止用于整算录入。").format(
                        tax_inv.invoice_no, tax_inv.business_status
                    ))
                if tax_inv.business_status not in ("待录入",):
                    from ashan_cn_procurement.services.tax_invoice_matcher import update_tax_invoice_match_state

                    update_tax_invoice_match_state(tax_inv.name)
                    tax_inv.reload()

                if explicit_source_pi:
                    linked_pi = (getattr(tax_inv, "matched_purchase_invoice", None) or "").strip()
                    if linked_pi and linked_pi != explicit_source_pi:
                        frappe.throw(_("税局发票【{0}】已关联其他采购发票【{1}】，与当前导入的采购发票【{2}】不一致。").format(
                            tax_inv.invoice_no, linked_pi, explicit_source_pi
                        ))
                else:
                    if tax_inv.business_status not in ("待录入",):
                        linked_pi = (getattr(tax_inv, "matched_purchase_invoice", None) or "").strip()
                        linked_rrs = []
                        if frappe.db.table_exists("Reimbursement Request"):
                            conds = ["TRIM(COALESCE(rii.invoice_no, '')) = %(inv_no)s"]
                            q_args = {"inv_no": tax_inv.invoice_no, "company": company}
                            if linked_pi:
                                conds.append("rii.source_pi = %(pi_name)s")
                                q_args["pi_name"] = linked_pi
                            linked_rrs = frappe.db.sql(
                                f"""
                                SELECT DISTINCT rr.name
                                FROM `tabReimbursement Invoice Item` rii
                                INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
                                WHERE rr.docstatus < 2 AND rr.company = %(company)s AND ({" OR ".join(conds)})
                                ORDER BY rr.docstatus DESC, rr.name DESC
                                """,
                                q_args,
                                pluck=True,
                            )
                        if linked_rrs:
                            frappe.throw(_("该税局发票已被整算单占用，请财务核对。"))
                        if linked_pi:
                            linked_pi_status = frappe.db.get_value(
                                "Purchase Invoice", {"name": linked_pi, "company": company}, "docstatus"
                            )
                            if linked_pi_status is None or not frappe.has_permission("Purchase Invoice", "read", linked_pi):
                                frappe.throw(_("无法确认关联采购发票，请财务核对。"))
                            if cint(linked_pi_status) == 1:
                                frappe.throw(_("税局发票【{0}】已关联待整算采购发票【{1}】（尚未占满整算额度），请在界面重新选择该税局发票以导入关联模式加入，或从「导入未整算采购发票」中选择【{1}】。").format(
                                    tax_inv.invoice_no, linked_pi
                                ))
                            if cint(linked_pi_status) == 0:
                                frappe.throw(_("税局发票【{0}】已关联未提交草稿采购发票【{1}】，请先在采购发票中提交【{1}】后再导入，或清理该草稿采购发票后重试。").format(
                                    tax_inv.invoice_no, linked_pi
                                ))
                            frappe.throw(_("税局发票【{0}】当前状态为【{1}】，已关联采购发票【{2}】，无法重复录入。").format(
                                tax_inv.invoice_no, tax_inv.business_status, linked_pi
                            ))
                        frappe.throw(_("税局发票【{0}】当前状态为【{1}】，无法重复录入。").format(
                            tax_inv.invoice_no, tax_inv.business_status
                        ))
                    if bill_no_raw != tax_inv.invoice_no:
                        frappe.throw(_("发票 #{0} 发票号码【{1}】与关联税局发票【{2}】不一致。").format(
                            inv_idx, bill_no_raw, tax_inv.invoice_no
                        ))

                    inv_total = flt(sum(it["line_total"] for it in validated_items), 2)
                    inv_tax = flt(sum(it["tax_amount"] for it in validated_items), 2)
                    tax_target = flt(
                        tax_inv.payable_total if tax_inv.payable_total is not None else tax_inv.invoice_grand_total,
                        2,
                    )
                    tax_amt_target = flt(getattr(tax_inv, "tax_amount", 0.0) or 0.0, 2)
                    has_entered_amounts = any(
                        abs(flt(it.get("amount"))) > 0.0001
                        or abs(flt(it.get("tax_amount"))) > 0.0001
                        or abs(flt(it.get("line_total"))) > 0.0001
                        for it in validated_items
                    )
                    # Strict 1:1 parity on BOTH submission and any non-empty draft save
                    if (not is_draft) or has_entered_amounts:
                        if abs(inv_tax - tax_amt_target) >= 0.01:
                            frappe.throw(_("发票 #{0} 税额合计（¥{1}）与税局发票【{2}】税额（¥{3}）不一致，请保持 1:1 一致后再保存。").format(
                                inv_idx, f"{inv_tax:,.2f}", tax_inv.invoice_no, f"{tax_amt_target:,.2f}"
                            ))
                        if abs(inv_total - tax_target) >= 0.01:
                            frappe.throw(_("发票 #{0} 价税合计（¥{1}）与税局发票【{2}】金额（¥{3}）不一致，请保持 1:1 一致后再保存。").format(
                                inv_idx, f"{inv_total:,.2f}", tax_inv.invoice_no, f"{tax_target:,.2f}"
                            ))

            if inv_type == "无发票":
                supplier_val = ensure_no_invoice_supplier()
            elif explicit_source_pi:
                supplier_val = supplier_raw
            elif add_as_new_supplier:
                if not tax_inv or not (tax_inv.seller_name or "").strip():
                    frappe.throw(_("发票 #{0} 勾选「添为新供应商」时必须关联有效的税局发票且销方名称不能为空。").format(inv_idx))
                supplier_val = _create_or_get_supplier(
                    tax_inv.seller_name,
                    tax_id=getattr(tax_inv, "seller_tax_id", None),
                )
            elif supplier_raw in (OTHER_SUPPLIER, LEGACY_OTHER_SUPPLIER):
                supplier_val = ensure_other_supplier()
            elif not supplier_raw and is_draft:
                supplier_val = ensure_other_supplier()
            else:
                matched_supp = _find_exact_supplier(supplier_raw)
                if not matched_supp:
                    frappe.throw(
                        _("发票 #{0} 供应商【{1}】不在供应商目录中。请选择目录中已有供应商或「{2}」，或通过「新建供应商」/勾选「添为新供应商」建档。").format(
                            inv_idx, supplier_raw, OTHER_SUPPLIER
                        )
                    )
                supplier_val = matched_supp["name"]

            tax_seller_note = ""
            if tax_inv and supplier_val == OTHER_SUPPLIER and (tax_inv.seller_name or "").strip():
                seller_name_clean = tax_inv.seller_name.strip()
                seller_tax_id_clean = (getattr(tax_inv, "seller_tax_id", None) or "").strip()
                tax_seller_note = (
                    f"原票销方：{seller_name_clean}（税号：{seller_tax_id_clean}）"
                    if seller_tax_id_clean
                    else f"原票销方：{seller_name_clean}"
                )

            if explicit_source_pi:
                if not frappe.db.exists("Purchase Invoice", explicit_source_pi):
                    frappe.throw(_("关联的采购发票【{0}】不存在。").format(explicit_source_pi))
                existing_pi = frappe.get_doc("Purchase Invoice", explicit_source_pi)
                existing_pi.check_permission("read")
                if existing_pi.company != company:
                    frappe.throw(_("关联采购发票【{0}】属于【{1}】，与当前公司【{2}】不一致。").format(
                        existing_pi.name, existing_pi.company, company
                    ))
                if int(existing_pi.docstatus or 0) != 1:
                    frappe.throw(_("关联采购发票【{0}】尚未提交生效，无法关联拆分报销。").format(existing_pi.name))

                req_total = flt(sum(it["line_total"] for it in validated_items), 2)
                # 额度必须取自同一个锁定临界区（prepare_settlement_sources 已加行锁）里的
                # 权威快照，普通查询会读到事务早先建立的 REPEATABLE READ 旧快照。
                snapshot = dict(linked_snapshot.get(existing_pi.name) or {})
                if snapshot.get("is_overclaimed") or req_total > flt(snapshot.get("available_amount"), 2) + 0.01:
                    frappe.throw(_build_quota_conflict_message(snapshot, req_total))

                from collections import defaultdict as _defaultdict

                from ashan_cn_procurement.services.line_remark_guard import resolve_mr_origin_remark

                # Allocate against existing PI items deterministically and enforce locked source remarks.
                pi_candidates = get_purchase_invoice_item_candidates(
                    company=company,
                    purchase_invoice_names=[existing_pi.name],
                    requested_amounts={existing_pi.name: req_total},
                    locked=True,
                )
                pii_by_row_name = {p_it.name: p_it for p_it in existing_pi.items}
                default_pii_name = (
                    pi_candidates[0]["source_pi_item"]
                    if pi_candidates
                    else (existing_pi.items[0].name if existing_pi.items else None)
                )
                default_pii_row = pii_by_row_name.get(default_pii_name)
                pii_queues_by_code = _defaultdict(list)
                pii_queues_by_name = _defaultdict(list)
                for p_it in existing_pi.items:
                    if p_it.item_code:
                        pii_queues_by_code[p_it.item_code].append(p_it)
                    if p_it.item_name:
                        pii_queues_by_name[p_it.item_name].append(p_it)

                mr_remark_cache = {}
                for r_pos, it in enumerate(validated_items, 1):
                    matched_pii_row = None
                    explicit_pii_name = (it.get("source_pi_item") or "").strip()
                    if explicit_pii_name and explicit_pii_name in pii_by_row_name:
                        matched_pii_row = pii_by_row_name[explicit_pii_name]
                    elif it.get("item_code") and pii_queues_by_code.get(it["item_code"]):
                        matched_pii_row = pii_queues_by_code[it["item_code"]].pop(0)
                    elif it.get("item_name") and pii_queues_by_name.get(it["item_name"]):
                        matched_pii_row = pii_queues_by_name[it["item_name"]].pop(0)
                    else:
                        matched_pii_row = default_pii_row

                    matched_pii = matched_pii_row.name if matched_pii_row else default_pii_name
                    locked_remark = ""
                    if matched_pii_row is not None:
                        _mr_ref, _mr_item, mr_locked_remark = resolve_mr_origin_remark(matched_pii_row, cache=mr_remark_cache)
                        pi_line_remark = (getattr(matched_pii_row, "custom_line_remark", None) or "").strip()
                        locked_remark = mr_locked_remark or pi_line_remark

                    if locked_remark:
                        incoming_remark = (it.get("remarks") or "").strip()
                        if incoming_remark and incoming_remark != locked_remark:
                            frappe.throw(
                                _("发票 #{0} 第 {1} 行【{2}】关联采购发票【{3}】，备注已锁定为「{4}」，禁止修改！").format(
                                    inv_idx, r_pos, it["item_name"], existing_pi.name, locked_remark
                                ),
                                title=_("来源备注不可修改"),
                            )
                        resolved_remark = locked_remark
                    else:
                        resolved_remark = it["remarks"]

                    all_rr_item_rows.append({
                        "item_name": it["item_name"],
                        "description": it["spec"],
                        "qty": it["qty"],
                        "rate": it["rate"],
                        "amount": it["line_total"],
                        "invoice_no": existing_pi.bill_no or bill_no_raw,
                        "supplier": existing_pi.supplier,
                        "source_pi": existing_pi.name,
                        "source_pi_item": matched_pii,
                        "custom_line_remark": resolved_remark,
                        "invoice_type": inv_type,
                        "invoice_date": str(existing_pi.bill_date or bill_date_str),
                        "tax_rate": it["tax_rate"],
                        "tax_amount": it["tax_amount"],
                        "is_free_item": 1 if it.get("is_free_item") else 0,
                    })
                continue

            if inv_type in ("专用发票", "普通发票") and is_real_invoice_no(bill_no_raw):
                existing = frappe.db.sql(
                    """SELECT name FROM `tabPurchase Invoice`
                       WHERE company = %(company)s AND bill_no = %(bill)s AND docstatus < 2
                       ORDER BY name LIMIT 1 FOR UPDATE""",
                    {"bill": bill_no_raw, "company": company},
                )
                if existing:
                    frappe.throw(_("本公司已登记该发票，请从已有采购发票中选择或交财务核对。"))

            # --- 生成发票对应的 PR (若包含库存品，直接建单，不依赖 PO) ---
            pr_name = None
            pr_item_by_idx = {}
            if auto_receive_stock and has_stock_items:
                pr = frappe.new_doc("Purchase Receipt")
                pr.company = company
                pr.supplier = supplier_val
                pr.set_posting_time = 1
                pr.posting_date = bill_date_str if inv_type == "无发票" else posting_date_str
                pr.custom_biz_mode = doc_channel_biz_mode
                if tax_seller_note:
                    pr.remarks = tax_seller_note
                if inv_type == "无发票" and _meta_has("Purchase Receipt", "custom_no_invoice_supplier"):
                    pr.custom_no_invoice_supplier = 1

                pr_validated_indices = []
                for idx_it, it in enumerate(validated_items):
                    if not it["is_stock_item"]:
                        continue
                    is_free = bool(it.get("is_free_item"))
                    pr_row_dict = {
                        "item_code": it["item_code"],
                        "item_name": it["item_name"],
                        "uom": it["uom"],
                        "stock_uom": it["uom"],
                        "qty": it["qty"],
                        "rate": 0.0 if is_free else it["rate"],
                        "amount": 0.0 if is_free else it["amount"],
                        "warehouse": it["warehouse"],
                        "description": it["remarks"] or it["item_name"],
                    }
                    if is_free:
                        pr_row_dict["price_list_rate"] = 0.0
                        pr_row_dict["discount_percentage"] = 0.0
                        pr_row_dict["discount_amount"] = 0.0
                        if _meta_has("Purchase Receipt Item", "is_free_item"):
                            pr_row_dict["is_free_item"] = 1
                        if _meta_has("Purchase Receipt Item", "allow_zero_valuation_rate"):
                            pr_row_dict["allow_zero_valuation_rate"] = 1
                    pr_row = pr.append("items", pr_row_dict)
                    if _meta_has("Purchase Receipt Item", "custom_spec_model"):
                        pr_row.custom_spec_model = it["spec"]
                    if _meta_has("Purchase Receipt Item", "custom_line_remark"):
                        pr_row.custom_line_remark = it["remarks"]
                    if _meta_has("Purchase Receipt Item", "custom_tax_rate"):
                        pr_row.custom_tax_rate = 0.0 if is_free else it["tax_rate"]
                    if _meta_has("Purchase Receipt Item", "custom_tax_amount"):
                        pr_row.custom_tax_amount = 0.0 if is_free else it["tax_amount"]
                    if _meta_has("Purchase Receipt Item", "custom_gross_amount"):
                        pr_row.custom_gross_amount = 0.0 if is_free else it["line_total"]
                    if _meta_has("Purchase Receipt Item", "custom_total_amount"):
                        pr_row.custom_total_amount = 0.0 if is_free else it["line_total"]
                    pr_validated_indices.append(idx_it)

                if pr.items:
                    pr.flags.ignore_permissions = False
                    _apply_subcent_rate_precision(pr)
                    pr.insert()
                    if not is_draft:
                        frappe.flags._in_no_invoice_pr_auto_pi = True
                        try:
                            pr.submit()
                        finally:
                            frappe.flags._in_no_invoice_pr_auto_pi = False
                    pr_name = pr.name
                    created_pr_names.append(pr.name)
                    for idx_it, p_item in zip(pr_validated_indices, pr.items):
                        pr_item_by_idx[idx_it] = p_item.name
                        validated_items[idx_it]["purchase_receipt_item"] = p_item.name

            # --- 生成发票对应的 PI (直接建单，不依赖 PO) ---
            pi = frappe.new_doc("Purchase Invoice")
            pi.company = company
            pi.supplier = supplier_val
            pi.bill_no = bill_no_raw
            pi.bill_date = bill_date_str
            pi.set_posting_time = 1
            pi.posting_date = bill_date_str if inv_type == "无发票" else posting_date_str
            pi.custom_biz_mode = doc_channel_biz_mode
            pi.ignore_pricing_rule = 1
            if tax_seller_note:
                pi.remarks = tax_seller_note
            if _meta_has("Purchase Invoice", "custom_invoice_type"):
                pi.custom_invoice_type = inv_type

            for idx_it, it in enumerate(validated_items):
                is_free = bool(it.get("is_free_item"))
                pi_row_dict = {
                    "item_code": it["item_code"],
                    "item_name": it["item_name"],
                    "uom": it["uom"],
                    "stock_uom": it["uom"],
                    "qty": it["qty"],
                    "rate": 0.0 if is_free else it["rate"],
                    "amount": 0.0 if is_free else it["amount"],
                    "purchase_receipt": pr_name if (it["is_stock_item"] and pr_name) else None,
                    "pr_detail": pr_item_by_idx.get(idx_it) if (it["is_stock_item"] and pr_name) else None,
                    "description": it["remarks"] or it["item_name"],
                }
                if is_free:
                    pi_row_dict["price_list_rate"] = 0.0
                    pi_row_dict["discount_percentage"] = 0.0
                    pi_row_dict["discount_amount"] = 0.0
                    if _meta_has("Purchase Invoice Item", "is_free_item"):
                        pi_row_dict["is_free_item"] = 1
                    if _meta_has("Purchase Invoice Item", "allow_zero_valuation_rate"):
                        pi_row_dict["allow_zero_valuation_rate"] = 1
                pi_row = pi.append("items", pi_row_dict)
                if _meta_has("Purchase Invoice Item", "custom_spec_model"):
                    pi_row.custom_spec_model = it["spec"]
                if _meta_has("Purchase Invoice Item", "custom_line_remark"):
                    pi_row.custom_line_remark = it["remarks"]
                if _meta_has("Purchase Invoice Item", "custom_tax_rate"):
                    pi_row.custom_tax_rate = 0.0 if is_free else it["tax_rate"]
                if _meta_has("Purchase Invoice Item", "custom_tax_amount"):
                    pi_row.custom_tax_amount = 0.0 if is_free else it["tax_amount"]
                if _meta_has("Purchase Invoice Item", "custom_gross_amount"):
                    pi_row.custom_gross_amount = 0.0 if is_free else it["line_total"]
                if _meta_has("Purchase Invoice Item", "custom_total_amount"):
                    pi_row.custom_total_amount = 0.0 if is_free else it["line_total"]

            pi.flags.ignore_permissions = False
            _apply_subcent_rate_precision(pi)
            pi.insert()
            if not is_draft:
                pi.submit()
            created_pi_names.append(pi.name)

            if not is_draft and auto_issue_stock and has_stock_items and pr_name:
                from ashan_cn_procurement.services.procurement_picker_service import (
                    create_material_issue_from_receipt_items,
                )

                stock_items = [it for it in validated_items if it.get("is_stock_item")]
                se_name = create_material_issue_from_receipt_items(
                    company=company,
                    posting_date=posting_date_str,
                    purchase_receipt_name=pr_name,
                    stock_items=stock_items,
                    biz_mode=doc_channel_biz_mode,
                    remarks=f"{biz_mode}自动全部出库 · 整算发票: {pi.name} · 入库单: {pr_name}",
                    default_warehouse=default_warehouse,
                )
                if se_name:
                    created_se_names.append(se_name)

            # 收集明细行进入 RR
            for idx, it in enumerate(validated_items):
                pi_item_row = pi.items[idx]
                all_rr_item_rows.append({
                    "item_name": it["item_name"],
                    "description": it["spec"],
                    "uom": it["uom"],
                    "qty": it["qty"],
                    "rate": it["rate"],
                    "amount": it["line_total"],
                    "invoice_no": rr_invoice_no,
                    "supplier": supplier_val,
                    "source_pi": pi.name,
                    "source_pi_item": pi_item_row.name,
                    "source_tax_invoice": tax_invoice_no,
                    "custom_line_remark": it["remarks"],
                    "invoice_type": inv_type,
                    "invoice_date": bill_date_str,
                    "tax_rate": it["tax_rate"],
                    "tax_amount": it["tax_amount"],
                    "is_free_item": 1 if it.get("is_free_item") else 0,
                })

        # 2. 创建 Reimbursement Request
        rr = frappe.new_doc("Reimbursement Request")
        rr.company = company
        rr.title = title or f"整算单-{posting_date_str} ({len(invoices)}张发票)"
        rr.posting_date = posting_date_str
        rr.custom_biz_mode = biz_mode
        if _meta_has("Reimbursement Request", "reimbursement_payee"):
            rr.reimbursement_payee = resolved_payee
        apply_bill_folding_if_requested(
            rr,
            collapse_in_bill,
            fold_remark=fold_remark,
            require_fold_remark=not is_draft,
        )

        for r_it in all_rr_item_rows:
            row_dict = {
                "item_name": r_it["item_name"],
                "description": r_it["description"],
                "qty": r_it["qty"],
                "rate": r_it["rate"],
                "amount": r_it["amount"],
                "invoice_no": r_it["invoice_no"],
                "supplier": r_it["supplier"],
                "source_pi": r_it["source_pi"],
                "source_pi_item": r_it["source_pi_item"],
            }
            if _meta_has("Reimbursement Invoice Item", "uom") and r_it.get("uom"):
                row_dict["uom"] = r_it["uom"]
            if _meta_has("Reimbursement Invoice Item", "source_tax_invoice") and r_it.get("source_tax_invoice"):
                row_dict["source_tax_invoice"] = r_it["source_tax_invoice"]
            if _meta_has("Reimbursement Invoice Item", "custom_line_remark"):
                row_dict["custom_line_remark"] = r_it["custom_line_remark"]
            if _meta_has("Reimbursement Invoice Item", "invoice_type"):
                row_dict["invoice_type"] = r_it["invoice_type"]
            if _meta_has("Reimbursement Invoice Item", "invoice_date"):
                row_dict["invoice_date"] = r_it["invoice_date"]
            if _meta_has("Reimbursement Invoice Item", "tax_rate"):
                row_dict["tax_rate"] = r_it["tax_rate"]
            if _meta_has("Reimbursement Invoice Item", "tax_amount"):
                row_dict["tax_amount"] = r_it["tax_amount"]
            if _meta_has("Reimbursement Invoice Item", "is_free_item"):
                row_dict["is_free_item"] = cint(r_it.get("is_free_item") or 0)

            rr.append("invoice_items", row_dict)

        rr.flags.ignore_permissions = False
        if is_draft:
            rr.flags.ignore_mandatory = True
        _apply_subcent_rate_precision(rr)
        rr.insert()
        if not is_draft:
            rr.submit()

        # 替换审计：新旧单互相留痕（旧单已作废则保留在新单上），保证替换关系可追溯。
        replacement_audit: dict = {}
        if retired_rr_name:
            replacement_audit = _record_replacement_audit(retired_rr_name, rr.name)

        # 3. 刷新 custom_doc_details
        try:
            from ashan_cn_procurement.overrides.document_details import update_doc_details
            update_doc_details(rr)
            if rr.get("custom_doc_details"):
                frappe.db.set_value("Reimbursement Request", rr.name, "custom_doc_details", rr.custom_doc_details, update_modified=False)
        except frappe.QueryDeadlockError:
            raise
        except Exception:
            pass

        return {
            "success": True,
            "rr_name": rr.name,
            "docstatus": rr.docstatus,
            "invoice_count": len(invoices),
            "grand_total": flt(rr.total_amount, 2),
            "created_pr_names": created_pr_names,
            "created_pi_names": created_pi_names,
            "created_se_names": created_se_names,
            "replaced_rr": retired_rr_name,
            "replacement_audit": replacement_audit,
        }
    except Exception as exc:
        if replace_rr_name and not isinstance(exc, frappe.QueryDeadlockError):
            frappe.db.rollback(save_point=savepoint_name)
        raise


@frappe.whitelist(methods=["POST"])
def create_manual_multi_invoice_reimbursement(
    company: str,
    posting_date: str | None = None,
    title: str | None = None,
    auto_receive_stock: int | bool = 1,
    auto_issue_stock: int | bool = 0,
    is_draft: int | bool = 0,
    invoices: str | list | None = None,
    collapse_in_bill: int | bool = 0,
    fold_remark: str | None = None,
    expense_mode: str | None = None,
    reimbursement_payee: str | None = None,
    replace_rr_name: str | None = None,
) -> dict:
    """Whitelisted wrapper for multi-invoice settlement with deadlock resilience.

    When ``replace_rr_name`` is set the call replaces an existing settlement:
    retirement of the old document and creation of the new one happen in ONE
    transaction, so a failure rolls back to the original instead of losing it.
    """
    assert_page_access("reimbursement-picker", "write")
    import time

    if replace_rr_name:
        # 替换场景禁止事务内重试：死锁会回滚整个事务，重试毫无意义且可能丢失原单。
        return _create_manual_multi_invoice_reimbursement_inner(
            company=company,
            posting_date=posting_date,
            title=title,
            auto_receive_stock=auto_receive_stock,
            auto_issue_stock=auto_issue_stock,
            is_draft=is_draft,
            invoices=invoices,
            collapse_in_bill=collapse_in_bill,
            fold_remark=fold_remark,
            expense_mode=expense_mode,
            reimbursement_payee=reimbursement_payee,
            replace_rr_name=replace_rr_name,
        )

    for attempt in range(3):
        try:
            return _create_manual_multi_invoice_reimbursement_inner(
                company=company,
                posting_date=posting_date,
                title=title,
                auto_receive_stock=auto_receive_stock,
                auto_issue_stock=auto_issue_stock,
                is_draft=is_draft,
                invoices=invoices,
                collapse_in_bill=collapse_in_bill,
                fold_remark=fold_remark,
                expense_mode=expense_mode,
                reimbursement_payee=reimbursement_payee,
            )
        except frappe.QueryDeadlockError:
            if attempt < 2:
                time.sleep(0.3)
                continue
            raise


# =========================================================================
# 6. Reimbursement Request Detail & Update / Delete Engine (Pure 3 Docs)
# =========================================================================

def _resolve_tax_invoice_pdf_path(file_url: str | None) -> Path | None:
    """Safely resolve a Frappe File URL under the current site's private/public files directory."""
    clean = str(file_url or "").split("#", 1)[0].split("?", 1)[0].strip()
    if not clean:
        return None
    site_root = Path(frappe.get_site_path()).resolve()
    if clean.startswith("/private/files/"):
        base_dir = (site_root / "private" / "files").resolve()
        rel = clean[len("/private/files/"):].lstrip("/")
    elif clean.startswith("/files/"):
        base_dir = (site_root / "public" / "files").resolve()
        rel = clean[len("/files/"):].lstrip("/")
    else:
        return None
    if not rel:
        return None
    candidate = (base_dir / rel).resolve()
    try:
        is_inside = candidate.is_relative_to(base_dir)
    except AttributeError:
        is_inside = str(candidate).startswith(str(base_dir))
    if not is_inside or not candidate.is_file():
        return None
    try:
        if candidate.stat().st_size <= 0:
            return None
    except OSError:
        return None
    return candidate


def _lookup_tax_invoice_for_rr_row(
    company: str,
    inv_no_str: str,
    source_ti_name: str | None = None,
    source_pi: str | None = None,
) -> dict | None:
    """Look up Tax Invoice metadata by explicit link first, then exact invoice_no + company."""
    if not frappe.db.table_exists("Tax Invoice") or not frappe.has_permission("Tax Invoice", "read"):
        return None
    fields = [
        "name",
        "company",
        "invoice_type",
        "tax_amount",
        "payable_total",
        "invoice_grand_total",
        "business_status",
        "invoice_pdf",
        "pdf_removed",
        "seller_name",
        "seller_tax_id",
    ]
    if not company:
        return None
    fields.extend(["invoice_no", "matched_purchase_invoice", "issue_date"])
    filters = {"company": company}
    if source_ti_name:
        filters["name"] = source_ti_name
    elif is_real_invoice_no(inv_no_str):
        filters["invoice_no"] = inv_no_str.strip()
    else:
        return None
    # Count before applying per-document visibility so hidden duplicates cannot select a PDF.
    matches = frappe.get_all("Tax Invoice", filters=filters, fields=fields,
                             order_by="name asc", limit_page_length=2)
    if len(matches) != 1:
        return None
    ti_row = matches[0]
    if is_real_invoice_no(inv_no_str) and (ti_row.get("invoice_no") or "").strip() != inv_no_str.strip():
        return None
    linked = ti_row.get("matched_purchase_invoice")
    if linked and linked != source_pi:
        if source_pi or not source_ti_name:
            return None
        if frappe.db.get_value("Purchase Invoice", linked, "company") != company:
            return None
    if not frappe.has_permission("Tax Invoice", "read", ti_row.get("name")):
        return {"_permission_denied": True}
    return ti_row


def _inspect_reimbursement_invoice_pdf_bundle(rr, invoices_list: list[dict]) -> tuple[dict, list[dict]]:
    """Inspect all invoice groups on a Reimbursement Request for print-with-invoices readiness.

    Rules:
    - Applies strictly to requests that contain at least one real invoice (仅限有发票的).
    - Every real invoice must resolve to an active Tax Invoice with an accessible, non-removed
      PDF file present on disk. If even one real invoice is missing its PDF, bundle printing is
      strictly forbidden.
    """
    from ashan_cn_procurement.business_center.reports.purchase_invoice_export import (
        _is_reimbursement_bill_no,
    )

    can_read_ti = bool(frappe.db.table_exists("Tax Invoice") and frappe.has_permission("Tax Invoice", "read"))
    real_count = 0
    no_inv_count = 0
    ready_count = 0
    permission_denied = False
    missing_invoices: list[dict] = []
    ready_pdfs: list[dict] = []
    seen_pdf_keys: set[tuple[str, str]] = set()

    for inv in invoices_list or []:
        inv_no = (inv.get("invoice_no") or "").strip()
        inv_type = (inv.get("invoice_type") or "").strip()
        is_no_inv = (
            inv_type == "无发票"
            or inv_no in ("", "0", "无发票", "无票")
            or _is_reimbursement_bill_no(inv_no)
            or not is_real_invoice_no(inv_no)
        )
        if is_no_inv:
            no_inv_count += 1
            inv["is_no_invoice"] = True
            inv["has_pdf"] = False
            inv["pdf_status"] = "no_invoice"
            inv["pdf_missing_reason"] = ""
            continue

        real_count += 1
        inv["is_no_invoice"] = False
        supp_label = inv.get("tax_seller_name") or inv.get("supplier") or "-"
        if not can_read_ti:
            permission_denied = True
            reason = "缺少税局发票查看权限"
            inv["has_pdf"] = False
            inv["pdf_status"] = "forbidden"
            inv["pdf_missing_reason"] = reason
            missing_invoices.append({"invoice_no": inv_no, "supplier": supp_label, "reason": reason})
            continue

        ti_row = _lookup_tax_invoice_for_rr_row(
            rr.company,
            inv_no,
            source_ti_name=(inv.get("tax_invoice_no") or "").strip() or None,
            source_pi=inv.get("source_pi"),
        ) if not inv.get("invoice_link_unresolved") else None
        reason = ""
        resolved_path: Path | None = None
        if not ti_row:
            reason = "未找到对应税局发票记录"
        elif ti_row.get("_permission_denied"):
            permission_denied = True
            reason = "缺少该税局发票的查看权限"
        elif ti_row.get("business_status") not in ("待录入", "已录入"):
            reason = f"税局发票状态为【{ti_row.get('business_status') or '未知'}】"
        elif cint(ti_row.get("pdf_removed") or 0) == 1:
            reason = "原票 PDF 附件已被清理"
        elif not (ti_row.get("invoice_pdf") or "").strip():
            reason = "税局发票未上传 PDF 原件"
        else:
            resolved_path = _resolve_tax_invoice_pdf_path(ti_row.get("invoice_pdf"))
            if not resolved_path:
                reason = "服务器缺少该发票 PDF 原件文件"

        if resolved_path is None:
            inv["has_pdf"] = False
            inv["pdf_status"] = "forbidden" if (ti_row and ti_row.get("_permission_denied")) else "missing"
            inv["pdf_missing_reason"] = reason
            inv["tax_invoice_pdf"] = ""
            missing_invoices.append({"invoice_no": inv_no, "supplier": supp_label, "reason": reason})
            continue

        ready_count += 1
        inv["has_pdf"] = True
        inv["pdf_status"] = "ready"
        inv["pdf_missing_reason"] = ""
        inv["tax_invoice_no"] = ti_row.get("name") or inv.get("tax_invoice_no") or ""
        inv["tax_invoice_pdf"] = ti_row.get("invoice_pdf") or ""
        dedup_key = (inv["tax_invoice_no"], str(resolved_path))
        if dedup_key not in seen_pdf_keys:
            seen_pdf_keys.add(dedup_key)
            ready_pdfs.append({
                "invoice_no": inv_no,
                "tax_invoice_no": inv["tax_invoice_no"],
                "supplier": supp_label,
                "pdf_path": resolved_path,
                "invoice_pdf": inv["tax_invoice_pdf"],
            })

    has_real_invoices = real_count > 0
    can_print_with_invoices = bool(has_real_invoices and not permission_denied and len(missing_invoices) == 0)
    if not has_real_invoices:
        blocked_reason = "该整算单无有效发票（无发票单据不支持连同发票打印）。"
    elif permission_denied:
        blocked_reason = "您没有查看关联税局发票原件的权限，禁止连同发票打印。"
    elif missing_invoices:
        preview_nos = "、".join(m["invoice_no"] for m in missing_invoices[:5])
        more_txt = f" 等共 {len(missing_invoices)} 张" if len(missing_invoices) > 5 else f"（共 {len(missing_invoices)} 张）"
        blocked_reason = f"缺少发票 PDF 原件：{preview_nos}{more_txt}，禁止连同发票打印。"
    else:
        blocked_reason = ""

    can_print_voucher = bool(frappe.has_permission("Reimbursement Request", "print", rr))
    summary = {
        "has_real_invoices": has_real_invoices,
        "can_print_voucher": can_print_voucher,
        "real_invoice_count": real_count,
        "no_invoice_count": no_inv_count,
        "ready_invoice_count": ready_count,
        "missing_invoice_count": len(missing_invoices),
        "unique_pdf_count": len(ready_pdfs),
        "can_print_with_invoices": can_print_with_invoices,
        "permission_denied": permission_denied,
        "missing_invoices": missing_invoices,
        "blocked_reason": blocked_reason,
    }
    return summary, ready_pdfs


def _parse_voucher_pages_b64(raw_pages: str | list | None) -> list[bytes]:
    """Decode validated browser-rendered voucher PNG pages for PDF assembly."""
    if isinstance(raw_pages, str):
        stripped = raw_pages.strip()
        if not stripped:
            return []
        try:
            parsed = json.loads(stripped)
        except Exception as exc:
            frappe.throw(_("整算单打印图像数据格式无效：{0}").format(exc))
    elif isinstance(raw_pages, list):
        parsed = raw_pages
    else:
        return []

    if not isinstance(parsed, list) or not parsed:
        return []
    if len(parsed) > 30:
        frappe.throw(_("单次连同发票打印的整算单页数超过上限（最多 30 页）。"))

    decoded_pages: list[bytes] = []
    max_page_bytes = 8 * 1024 * 1024
    for idx, entry in enumerate(parsed, start=1):
        txt = str(entry or "").strip()
        if "," in txt and txt.startswith("data:image/"):
            txt = txt.split(",", 1)[1]
        if not txt:
            frappe.throw(_("第 {0} 页整算单图像数据为空，无法生成合集 PDF。").format(idx))
        try:
            img_bytes = base64.b64decode(txt, validate=True)
        except Exception:
            frappe.throw(_("第 {0} 页整算单图像编码无效，无法生成合集 PDF。").format(idx))
        if not img_bytes or len(img_bytes) > max_page_bytes:
            frappe.throw(_("第 {0} 页整算单图像大小异常，无法生成合集 PDF。").format(idx))
        decoded_pages.append(img_bytes)
    return decoded_pages


def _build_merged_voucher_and_invoice_pdf(
    voucher_pages_bytes: list[bytes] | None,
    ready_pdfs: list[dict],
    *,
    paper_size: str = "A4",
    orientation: str = "landscape",
    require_voucher: bool = True,
    paper_width_mm: float | None = None,
    paper_height_mm: float | None = None,
    margins_mm: dict | None = None,
    expected_pages: int | None = None,
) -> tuple[bytes, int]:
    """Assemble optional voucher sheet PNG page(s) and original Tax Invoice PDFs into one merged PDF."""
    import pypdf
    from PIL import Image
    from ashan_cn_procurement.print_engine.schema_renderer import _resolve_paper_dims

    voucher_list = list(voucher_pages_bytes or [])
    if require_voucher and not voucher_list:
        frappe.throw(_("未收到整算单打印页面，无法生成合集 PDF。"))
    if require_voucher and expected_pages is not None and len(voucher_list) != expected_pages:
        frappe.throw(_("整算单页数与当前模板不一致，请重新预览后再打印。"))
    if not ready_pdfs:
        frappe.throw(_("未找到可合并的发票原件 PDF。"))

    if paper_size == "Custom" and (not paper_width_mm or not paper_height_mm):
        frappe.throw(_("缺少自定义纸张尺寸，请重新生成预览。"))
    _paper_label, _paper_orientation, pw_mm, ph_mm = _resolve_paper_dims(
        paper_size, orientation, paper_width_mm, paper_height_mm
    )
    dpi = 200.0
    margins = margins_mm or {}

    def pixels(mm: float) -> int:
        return int(round(mm / 25.4 * dpi))

    page_w_px, page_h_px = pixels(pw_mm), pixels(ph_mm)
    margin_left_px = pixels(margins.get("left", 7.6))
    margin_top_px = pixels(margins.get("top", 7.6))
    avail_w = page_w_px - margin_left_px - pixels(margins.get("right", 7.6))
    avail_h = page_h_px - margin_top_px - pixels(margins.get("bottom", 11.4))
    if avail_w <= 0 or avail_h <= 0:
        frappe.throw(_("页边距超出纸张范围，请调整打印模板。"))

    writer = pypdf.PdfWriter()

    for idx, img_bytes in enumerate(voucher_list, start=1):
        try:
            with Image.open(io.BytesIO(img_bytes)) as src_im:
                if src_im.mode in ("RGBA", "LA") or (src_im.mode == "P" and "transparency" in src_im.info):
                    rgba = src_im.convert("RGBA")
                    rgb = Image.new("RGB", rgba.size, (255, 255, 255))
                    rgb.paste(rgba, mask=rgba.split()[3])
                else:
                    rgb = src_im.convert("RGB")
        except Exception as exc:
            frappe.throw(_("解析第 {0} 页整算单图像失败：{1}").format(idx, exc))

        scale = min(avail_w / max(1, rgb.width), avail_h / max(1, rgb.height))
        new_w = max(1, int(round(rgb.width * scale)))
        new_h = max(1, int(round(rgb.height * scale)))
        resized = rgb.resize((new_w, new_h), Image.Resampling.LANCZOS)
        canvas = Image.new("RGB", (page_w_px, page_h_px), (255, 255, 255))
        canvas.paste(resized, (margin_left_px + (avail_w - new_w) // 2, margin_top_px))

        page_pdf_buf = io.BytesIO()
        canvas.save(page_pdf_buf, format="PDF", resolution=dpi)
        page_pdf_buf.seek(0)
        v_reader = pypdf.PdfReader(page_pdf_buf)
        for pg in v_reader.pages:
            writer.add_page(pg)

    for inv_entry in ready_pdfs:
        pdf_path: Path = inv_entry["pdf_path"]
        inv_no = inv_entry.get("invoice_no") or "-"
        suffix = pdf_path.suffix.lower()
        if suffix == ".pdf":
            try:
                inv_reader = pypdf.PdfReader(str(pdf_path))
                if inv_reader.is_encrypted:
                    try:
                        inv_reader.decrypt("")
                    except Exception:
                        frappe.throw(_("发票【{0}】原件 PDF 已加密，无法合并打印。").format(inv_no))
                if len(inv_reader.pages) <= 0:
                    frappe.throw(_("发票【{0}】原件 PDF 为空页，无法合并打印。").format(inv_no))
                for pg in inv_reader.pages:
                    writer.add_page(pg)
            except frappe.ValidationError:
                raise
            except Exception as exc:
                frappe.throw(_("读取发票【{0}】原件 PDF 失败：{1}").format(inv_no, exc))
        elif suffix in (".png", ".jpg", ".jpeg", ".webp", ".bmp"):
            try:
                with Image.open(str(pdf_path)) as inv_im:
                    inv_rgb = inv_im.convert("RGB")
                image_page_w_mm, image_page_h_mm = 210.0, 297.0
                if orientation == "landscape":
                    image_page_w_mm, image_page_h_mm = image_page_h_mm, image_page_w_mm
                a4_w = int(round(image_page_w_mm / 25.4 * dpi))
                a4_h = int(round(image_page_h_mm / 25.4 * dpi))
                pad = int(round(8.0 / 25.4 * dpi))
                sc = min((a4_w - 2 * pad) / max(1, inv_rgb.width), (a4_h - 2 * pad) / max(1, inv_rgb.height))
                nw = max(1, int(round(inv_rgb.width * sc)))
                nh = max(1, int(round(inv_rgb.height * sc)))
                canvas = Image.new("RGB", (a4_w, a4_h), (255, 255, 255))
                canvas.paste(inv_rgb.resize((nw, nh), Image.Resampling.LANCZOS), ((a4_w - nw) // 2, (a4_h - nh) // 2))
                img_buf = io.BytesIO()
                canvas.save(img_buf, format="PDF", resolution=dpi)
                img_buf.seek(0)
                for pg in pypdf.PdfReader(img_buf).pages:
                    writer.add_page(pg)
            except Exception as exc:
                frappe.throw(_("读取发票【{0}】图像附件失败：{1}").format(inv_no, exc))
        else:
            frappe.throw(_("发票【{0}】原件文件格式（{1}）不支持合并打印，仅支持 PDF 或常见图片格式。").format(inv_no, suffix or "未知"))

    out_buf = io.BytesIO()
    writer.write(out_buf)
    return out_buf.getvalue(), len(writer.pages)


def _get_reimbursement_print_meta(rr) -> dict:
    """Build print count and last-print metadata for a Reimbursement Request."""
    print_count = cint(getattr(rr, "print_count", 0) or 0) if _meta_has("Reimbursement Request", "print_count") else 0
    last_printed_by = (getattr(rr, "last_printed_by", None) or "").strip() if _meta_has("Reimbursement Request", "last_printed_by") else ""
    last_printed_at = getattr(rr, "last_printed_at", None) if _meta_has("Reimbursement Request", "last_printed_at") else None
    last_printed_by_fullname = (
        frappe.db.get_value("User", last_printed_by, "full_name") or last_printed_by
    ) if last_printed_by else ""
    return {
        "print_count": print_count,
        "last_printed_by": last_printed_by,
        "last_printed_by_fullname": last_printed_by_fullname,
        "last_printed_at": str(last_printed_at or "")[:16],
        "can_print": bool(frappe.has_permission("Reimbursement Request", "print", rr)),
    }


def _build_reimbursement_excel_print_payload(
    detail_dict: dict,
    *,
    just_printed: bool = False,
    printed_at_override: str | None = None,
) -> dict:
    """Bind a Reimbursement Request detail payload to the active Print Studio schema."""
    from ashan_cn_procurement.services.print_template_service import (
        render_doctype_voucher,
    )

    return render_doctype_voucher(
        "Reimbursement Request",
        detail_dict=detail_dict,
        just_printed=just_printed,
        printed_at_override=printed_at_override,
    )


def _assemble_reimbursement_detail_dict(rr) -> dict:
    """Assemble full Reimbursement Request payload for edit drawer and Excel print."""
    from ashan_cn_procurement.business_center.reports.purchase_invoice_export import (
        _invoice_type as _normalize_pi_invoice_type,
        _is_reimbursement_bill_no,
    )
    source_pi_types = {}
    source_pi_docstatuses = {}
    source_pi_bills = {}
    source_pi_names = list({item.source_pi for item in rr.invoice_items if getattr(item, "source_pi", None)})
    if source_pi_names:
        pi_fields = ["name", "docstatus", "bill_no", "supplier"]
        if _meta_has("Purchase Invoice", "custom_invoice_type"):
            pi_fields.append("custom_invoice_type")
        for row in frappe.get_all(
            "Purchase Invoice",
            filters={"name": ["in", source_pi_names]},
            fields=pi_fields,
        ):
            source_pi_docstatuses[row.name] = cint(row.docstatus or 0)
            source_pi_bills[row.name] = (row.bill_no or "").strip()
            if getattr(row, "custom_invoice_type", None):
                source_pi_types[row.name] = row.custom_invoice_type

    source_pii_map = {}
    source_pii_names = list({getattr(item, "source_pi_item", None) for item in rr.invoice_items if getattr(item, "source_pi_item", None)})
    if source_pii_names:
        pii_fields = ["name", "item_code", "uom", "qty", "rate", "amount"]
        if _meta_has("Purchase Invoice Item", "is_free_item"):
            pii_fields.append("is_free_item")
        if _meta_has("Purchase Invoice Item", "custom_tax_rate"):
            pii_fields.append("custom_tax_rate")
        if _meta_has("Purchase Invoice Item", "custom_tax_amount"):
            pii_fields.append("custom_tax_amount")
        for pii_row in frappe.get_all(
            "Purchase Invoice Item",
            filters={"name": ["in", source_pii_names]},
            fields=pii_fields,
        ):
            source_pii_map[pii_row.name] = pii_row

    ti_fuel_rows_by_inv = {}
    is_rr_draft = cint(rr.docstatus or 0) == 0
    invoices_map = {}
    for item in rr.invoice_items:
        raw_source_pi = getattr(item, "source_pi", None) or ""
        # Draft RRs own temporary Draft PIs that are replaced atomically on re-save;
        # only keep source_pi bound across edits when it points to a submitted Purchase Invoice.
        effective_source_pi = (
            ""
            if (is_rr_draft and raw_source_pi and source_pi_docstatuses.get(raw_source_pi, 0) == 0)
            else raw_source_pi
        )
        inv_key = f"{effective_source_pi or 'NEW'}___{item.invoice_no or 'NOINV'}___{item.supplier or 'NOSUPP'}"
        if inv_key not in invoices_map:
            inv_no_str = (item.invoice_no or "").strip() or source_pi_bills.get(raw_source_pi, "")
            src_ti_hint = (getattr(item, "source_tax_invoice", None) or "").strip() or None
            ti_row = (
                _lookup_tax_invoice_for_rr_row(rr.company, inv_no_str, source_ti_name=src_ti_hint, source_pi=raw_source_pi)
                if (inv_no_str not in ("", "0", "无发票", "无票") or src_ti_hint)
                else None
            )
            ti_meta = (
                ti_row
                if (ti_row and not ti_row.get("_permission_denied") and ti_row.business_status in ("待录入", "已录入"))
                else None
            )
            resolved_inv_type = _normalize_pi_invoice_type({
                "tax_invoice_type": ti_meta.get("invoice_type") if ti_meta else "",
                "custom_invoice_type": source_pi_types.get(raw_source_pi) or getattr(item, "invoice_type", None) or "",
                "bill_no": inv_no_str,
                "supplier": item.supplier,
            })
            if not resolved_inv_type:
                resolved_inv_type = (
                    "无发票"
                    if (inv_no_str in ("", "0", "无发票", "无票") or _is_reimbursement_bill_no(inv_no_str))
                    else "专用发票"
                )
            ti_seller_name = (ti_meta.seller_name or "").strip() if ti_meta else ""
            ti_matched = _find_exact_supplier(ti_seller_name) if ti_seller_name else None
            supp_display = OTHER_SUPPLIER if (item.supplier or "").strip() == LEGACY_OTHER_SUPPLIER else (item.supplier or "")
            raw_ti_pdf = (ti_meta.invoice_pdf or "") if (ti_meta and cint(ti_meta.get("pdf_removed") or 0) == 0) else ""
            has_usable_pdf = bool(raw_ti_pdf and _resolve_tax_invoice_pdf_path(raw_ti_pdf) is not None)
            invoices_map[inv_key] = {
                "source_pi": effective_source_pi,
                "invoice_link_unresolved": bool(src_ti_hint and not ti_row),
                "tax_invoice_no": ti_meta.name if ti_meta else "",
                "tax_invoice_tax_amount": flt(ti_meta.tax_amount or 0.0, 2) if ti_meta else 0.0,
                "tax_invoice_total": flt(
                    (ti_meta.payable_total if ti_meta.payable_total is not None else ti_meta.invoice_grand_total)
                    if ti_meta else 0.0,
                    2,
                ),
                "tax_invoice_pdf": raw_ti_pdf if has_usable_pdf else "",
                "tax_seller_name": ti_seller_name,
                "tax_seller_tax_id": ((ti_meta.seller_tax_id or "").strip() if ti_meta else ""),
                "tax_matched_supplier": (ti_matched["name"] if ti_matched else ""),
                "tax_matched_supplier_name": ((ti_matched["supplier_name"] or ti_matched["name"]) if ti_matched else ""),
                "invoice_type": resolved_inv_type,
                "supplier": supp_display,
                "invoice_no": item.invoice_no or "",
                "invoice_date": str(getattr(item, "invoice_date", None) or rr.posting_date),
                "items": [],
            }

        raw_pii = source_pii_map.get(getattr(item, "source_pi_item", None) or "")
        is_free_row = bool(
            cint(getattr(item, "is_free_item", 0))
            or (raw_pii and cint(raw_pii.get("is_free_item") or 0))
        )
        tax_rate = 0.0 if is_free_row else flt(getattr(item, "tax_rate", None) or (raw_pii.get("custom_tax_rate") if raw_pii else 0) or 0)
        tax_amount = 0.0 if is_free_row else flt(getattr(item, "tax_amount", None) or (raw_pii.get("custom_tax_amount") if raw_pii else 0) or 0)
        amount = 0.0 if is_free_row else flt(item.amount)
        if not is_free_row and tax_amount > 0 and amount >= tax_amount:
            net_amount = flt(amount - tax_amount, 2)
        else:
            net_amount = amount

        effective_source_pi_item = (
            ""
            if (is_rr_draft and raw_source_pi and source_pi_docstatuses.get(raw_source_pi, 0) == 0)
            else (getattr(item, "source_pi_item", None) or "")
        )
        card_tax_inv_no = (invoices_map[inv_key].get("tax_invoice_no") or "").strip()
        matched_fuel_info = None
        if card_tax_inv_no and frappe.has_permission("Tax Invoice", "read"):
            if card_tax_inv_no not in ti_fuel_rows_by_inv:
                ti_doc = frappe.get_doc("Tax Invoice", card_tax_inv_no)
                ti_raw_rows = [
                    {
                        "source_key": str(getattr(src_row, "name", "") or getattr(src_row, "idx", "")),
                        "item_name": getattr(src_row, "item_name", ""),
                        "spec_model": getattr(src_row, "spec_model", ""),
                        "unit": getattr(src_row, "unit", ""),
                        "quantity": getattr(src_row, "quantity", None),
                        "unit_price": getattr(src_row, "unit_price", None),
                        "amount": getattr(src_row, "amount", None),
                        "tax_rate": getattr(src_row, "tax_rate", None),
                        "tax_rate_text": getattr(src_row, "tax_rate_text", ""),
                        "tax_amount": getattr(src_row, "tax_amount", None),
                        "line_total": getattr(src_row, "line_total", None),
                    }
                    for src_row in (ti_doc.get("items") or [])
                ]
                fuel_entries = []
                for entry in consolidate_fuel_invoice_items(ti_raw_rows):
                    if not entry.get("is_fuel"):
                        continue
                    fuel_entries.append((entry["source_key"], entry["fuel_line"], False))
                ti_fuel_rows_by_inv[card_tax_inv_no] = fuel_entries
            for idx_fe, (src_key, fl, used) in enumerate(ti_fuel_rows_by_inv[card_tax_inv_no]):
                if used:
                    continue
                if abs(flt(fl.get("line_total"), 2) - flt(amount, 2)) < 0.01 and abs(flt(fl.get("tax_amount"), 2) - flt(tax_amount, 2)) < 0.01:
                    ti_fuel_rows_by_inv[card_tax_inv_no][idx_fe] = (src_key, fl, True)
                    matched_fuel_info = (card_tax_inv_no, src_key, fl)
                    break

        is_fuel_locked = bool(matched_fuel_info) and not effective_source_pi
        fuel_mapping_for_item = _get_configured_fuel_mapping(matched_fuel_info[2]) if matched_fuel_info else None
        item_code_out = (raw_pii.get("item_code") if raw_pii else "") or (
            fuel_mapping_for_item.get("item_code") if fuel_mapping_for_item else ""
        ) or ""
        uom_out = (raw_pii.get("uom") if raw_pii else "") or getattr(item, "uom", None) or "个"
        qty_out = flt((raw_pii.get("qty") if raw_pii else None) or item.qty, 4) if is_fuel_locked else flt(item.qty, 6)
        raw_rate_out = (raw_pii.get("rate") if raw_pii else None) or item.rate
        rate_out = 0.0 if is_free_row else (
            flt(raw_rate_out, 6)
            if is_fuel_locked
            else _derive_authoritative_rate(raw_rate_out, qty_out, net_amount)
        )

        invoices_map[inv_key]["items"].append({
            "item_code": item_code_out,
            "item_name": item.item_name,
            "spec": item.description or "",
            "uom": uom_out,
            "qty": qty_out,
            "rate": rate_out,
            "tax_rate": tax_rate,
            "amount": net_amount,
            "tax_amount": tax_amount,
            "line_total": 0.0 if is_free_row else amount,
            "remarks": getattr(item, "custom_line_remark", None) or "",
            "is_free_item": is_free_row,
            "source_pi": effective_source_pi,
            "source_pi_item": effective_source_pi_item,
            "remark_locked": bool(effective_source_pi or effective_source_pi_item),
            "fuel_locked": is_fuel_locked,
            "source_tax_invoice": matched_fuel_info[0] if matched_fuel_info else "",
            "source_tax_item": matched_fuel_info[1] if matched_fuel_info else "",
        })

    paid_amount = max(0.0, flt(rr.total_amount) - flt(rr.outstanding_amount))
    can_delete_perm = frappe.has_permission("Reimbursement Request", "delete", rr)
    can_cancel_perm = frappe.has_permission("Reimbursement Request", "cancel", rr)
    can_del = (rr.docstatus == 0 and can_delete_perm) or (
        rr.docstatus == 1 and paid_amount <= 0.0001 and can_delete_perm and can_cancel_perm
    ) or (rr.docstatus == 2 and can_delete_perm)

    owner_fullname = frappe.db.get_value("User", rr.owner, "full_name") or rr.owner or "-"
    modified_by_fullname = frappe.db.get_value("User", rr.modified_by, "full_name") or rr.modified_by or "-"

    from ashan_cn_procurement.services.procurement_picker_service import build_document_traceability

    trace = build_document_traceability("Reimbursement Request", rr.name, root_doc=rr)
    linked_upstream = trace["linked_upstream"]
    linked_downstream = trace["linked_downstream"]

    can_fold_bill = can_manage_bill_folding()
    biz_mode = getattr(rr, "custom_biz_mode", None) or ""
    exp_label = _format_expense_mode_label(biz_mode, rr.title)
    payee_name = (
        (getattr(rr, "reimbursement_payee", None) or "").strip()
        if exp_label == "报销"
        else ""
    )
    invoices_out = list(invoices_map.values())
    invoice_print_bundle, _unused_ready_pdfs = _inspect_reimbursement_invoice_pdf_bundle(rr, invoices_out)

    company_abbr = (frappe.db.get_value("Company", rr.company, "abbr") or "").strip() if rr.company else ""
    return {
        "rr_name": rr.name,
        "company": rr.company,
        "company_abbr": company_abbr,
        "custom_biz_mode": biz_mode or "报销",
        "expense_mode_label": exp_label,
        "reimbursement_payee": payee_name,
        "docstatus": rr.docstatus,
        "posting_date": str(rr.posting_date),
        "creation": str(rr.creation or "")[:16],
        "owner": rr.owner,
        "owner_fullname": owner_fullname,
        "modified": str(rr.modified or "")[:16],
        "modified_by": rr.modified_by,
        "modified_by_fullname": modified_by_fullname,
        "title": rr.title or "",
        "total_amount": flt(rr.total_amount, 2),
        "outstanding_amount": flt(rr.outstanding_amount, 2),
        "paid_amount": paid_amount,
        "invoices": invoices_out,
        "invoice_print_bundle": invoice_print_bundle,
        "linked_upstream": linked_upstream,
        "linked_downstream": linked_downstream,
        "flow_trace": trace["flow_trace"],
        "can_write": frappe.has_permission("Reimbursement Request", "write", rr),
        "can_create_supplier": bool(frappe.has_permission("Supplier", "create")),
        "can_pay": bool(
            frappe.has_permission("Payment Entry", "create")
            and frappe.has_permission("Payment Entry", "submit")
        ),
        "can_delete": can_del,
        "can_toggle_bill_folding": can_fold_bill,
        "can_edit_print_template": bool(frappe.has_permission("Ashan Print Template", "write")),
        "collapse_in_bill": int(bool(getattr(rr, "custom_collapse_in_bill", 0))) if can_fold_bill else 0,
        "fold_remark": (getattr(rr, "custom_fold_remark", None) or "").strip() if can_fold_bill else "",
        **_get_reimbursement_print_meta(rr),
    }


@frappe.whitelist()
def get_reimbursement_detail_for_edit(rr_name: str) -> dict:
    """Fetch complete hierarchical invoice structure and Excel print model for Settlement Modal."""
    assert_page_access("reimbursement-picker", "read")
    if not frappe.db.exists("Reimbursement Request", rr_name):
        frappe.throw(_("整算单 {0} 不存在。").format(rr_name))

    rr = frappe.get_doc("Reimbursement Request", rr_name)
    assert_company_access(rr.company)
    if not frappe.has_permission("Reimbursement Request", "read", rr):
        frappe.throw(_("您没有查看该整算单的权限。"), frappe.PermissionError)

    detail = _assemble_reimbursement_detail_dict(rr)
    detail["excel_print"] = _build_reimbursement_excel_print_payload(detail, just_printed=False)
    return detail


@frappe.whitelist(methods=["POST"])
def delete_reimbursement_bundle(rr_name: str) -> dict:
    """删除/作废整算单：只动整算单本身，绝不级联作废采购发票、采购入库或材料出库。"""
    assert_page_access("reimbursement-picker", "delete")
    if not rr_name or not rr_name.strip():
        frappe.throw(_("请指定需要删除的整算单号。"))

    if not frappe.db.exists("Reimbursement Request", rr_name):
        return {"success": True, "deleted_rr": rr_name}

    rr = frappe.get_doc("Reimbursement Request", rr_name)
    assert_company_access(rr.company)

    if not frappe.has_permission("Reimbursement Request", "delete", rr):
        frappe.throw(_("您没有删除整算单【{0}】的权限。").format(rr_name), frappe.PermissionError)

    # 1. 查找关联采购发票
    pi_names = list(set([item.source_pi for item in rr.invoice_items if item.source_pi]))

    # 2. 已提交单据处理逻辑 (docstatus == 1)
    if rr.docstatus == 1:
        if not frappe.has_permission("Reimbursement Request", "cancel", rr):
            frappe.throw(_("整算单【{0}】已提交，删除前需先作废，但您缺少作废权限。").format(rr_name), frappe.PermissionError)

        paid = max(0.0, flt(rr.total_amount) - flt(rr.outstanding_amount))
        if flt(rr.paid_amount) > 0.0001 or paid > 0.0001:
            frappe.throw(
                _("报销单【{0}】已发生付款（已付 ¥{1}），严禁直接删除！如需处理，请先在系统中作废关联付款单。").format(
                    rr_name, flt(paid or rr.paid_amount, 2)
                )
            )

        # 检查采购发票是否存在生效的付款记录。
        # Payment Entry Reference 是子表，其自身 docstatus 恒为 0，必须 join
        # Payment Entry 父单读取 docstatus 才可能命中（旧写法是永不触发的死守卫）。
        if pi_names:
            payments = get_purchase_invoice_submitted_payments(pi_names)
            submitted_payments = payments.get("submitted") or {}
            if submitted_payments:
                pe_list = "、".join(
                    sorted(
                        {
                            (row.get("payment_entry") or "")
                            for rows in submitted_payments.values()
                            for row in rows
                            if row.get("payment_entry")
                        }
                    )
                )
                paid_invoices = "、".join(sorted(submitted_payments))
                frappe.throw(
                    _(
                        "报销单【{0}】关联采购发票存在生效的付款单（{1}，发票：{2}），无法删除！"
                        "部分付款同样视为已付款，请先作废付款单。草稿付款单不作拦截。"
                    ).format(rr_name, pe_list or "-", paid_invoices)
                )

        # 只作废整算单本身。整算单只是「认领汇总」，采购发票 / 采购入库 / 材料出库
        # 都是独立的业务事实，绝不能因为整算单作废而连带作废，否则明细永远回不来、
        # 库存还会被冲掉。要作废发票请到发票自己的入口操作。
        rr.flags.ignore_permissions = True
        rr.cancel()

    elif rr.docstatus == 0:
        # 草稿单据预检：仅当草稿报销单独占草稿采购发票时级联检查，已提交的共享来源发票不阻断且不删除
        draft_pi_cleanup = []
        draft_pr_cleanup = []
        for pi_name in pi_names:
            if not frappe.db.exists("Purchase Invoice", pi_name):
                continue
            pi = frappe.get_doc("Purchase Invoice", pi_name)
            if pi.docstatus == 0:
                pr_set = {p_item.purchase_receipt for p_item in pi.items if p_item.purchase_receipt}
                has_po_link = any(getattr(p_item, "purchase_order", None) for p_item in pi.items)
                all_prs_draft = True
                for pr_name in pr_set:
                    if not frappe.db.exists("Purchase Receipt", pr_name):
                        continue
                    if frappe.get_doc("Purchase Receipt", pr_name).docstatus != 0:
                        all_prs_draft = False
                        frappe.throw(_("关联采购入库单 {0} 已提交，不能直接删除报销草稿。").format(pr_name))
                other_rr_ref = frappe.db.sql(
                    """
                    SELECT rr2.name
                    FROM `tabReimbursement Invoice Item` rii2
                    INNER JOIN `tabReimbursement Request` rr2 ON rr2.name = rii2.parent
                    WHERE rii2.source_pi = %s AND rr2.name != %s AND rr2.docstatus < 2
                    LIMIT 1
                    """,
                    (pi.name, rr.name),
                )
                if not other_rr_ref and not has_po_link and all_prs_draft:
                    draft_pi_cleanup.append(pi.name)
                    for pr_name in pr_set:
                        if pr_name and pr_name not in draft_pr_cleanup:
                            draft_pr_cleanup.append(pr_name)
    else:
        draft_pi_cleanup = []
        draft_pr_cleanup = []

    # 3. 预留/占用记录是审计底稿：只允许置为 Released（由 RR 的 on_cancel /
    #    on_trash 生命周期钩子统一释放），绝不物理删除，也不吞掉释放异常。
    #    这里不再额外处理，避免与钩子重复或掩盖失败。

    # 4. 如果是已过账单据作废，绝不物理删除，严格遵循官方审计底稿留存铁律！
    if rr.docstatus == 2:
        try:
            rr.add_comment("Comment", _("【审计追踪】整算单已成功作废；采购发票与采购入库单为独立业务事实，未随之作废。单据保留作为官方审计底稿。"))
        except Exception:
            # 作废本身已成功，不能因审计备注失败而回滚；但必须留下可追溯的错误日志。
            frappe.log_error(
                title=_("整算单作废审计备注写入失败"),
                message=frappe.get_traceback(),
            )
        return {
            "success": True,
            "cancelled_rr": rr_name,
            "docstatus": 2,
            "message": _("整算单【{0}】已作废并冲销其自身分录；关联采购发票与入库单保持原状，审计记录已保留。如需更正，请使用【修订 (Amend)】功能。").format(rr_name),
        }

    # 仅允许对草稿单据 (docstatus == 0) 执行物理删除
    if rr.docstatus == 0:
        # AI-GOVERNANCE-EXCEPTION: draft cascade deletion requires ignore_permissions for draft records
        frappe.delete_doc("Reimbursement Request", rr.name, force=True, ignore_permissions=True)

        # Clean up exclusively-owned Draft Purchase Invoices / Draft Purchase Receipts spawned by this draft
        # so re-saving / editing a draft never leaves orphan draft PIs locking Tax Invoices.
        for draft_pi_name in draft_pi_cleanup:
            if not frappe.db.exists("Purchase Invoice", draft_pi_name):
                continue
            still_referenced = frappe.db.sql(
                """
                SELECT 1
                FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr_act ON rr_act.name = rii.parent
                WHERE rii.source_pi = %s AND rr_act.docstatus < 2
                LIMIT 1
                """,
                (draft_pi_name,),
            )
            if not still_referenced and cint(frappe.db.get_value("Purchase Invoice", draft_pi_name, "docstatus") or 0) == 0:
                # AI-GOVERNANCE-EXCEPTION: cascade deletion of exclusive ephemeral draft PI owned solely by deleted draft RR
                frappe.delete_doc("Purchase Invoice", draft_pi_name, force=True, ignore_permissions=True)

        for draft_pr_name in draft_pr_cleanup:
            if not frappe.db.exists("Purchase Receipt", draft_pr_name):
                continue
            still_used = frappe.db.sql(
                """
                SELECT 1 FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_receipt = %s AND pi.docstatus < 2
                LIMIT 1
                """,
                (draft_pr_name,),
            )
            if not still_used and cint(frappe.db.get_value("Purchase Receipt", draft_pr_name, "docstatus") or 0) == 0:
                # AI-GOVERNANCE-EXCEPTION: cascade deletion of exclusive ephemeral draft PR owned solely by deleted draft RR
                frappe.delete_doc("Purchase Receipt", draft_pr_name, force=True, ignore_permissions=True)

        return {"success": True, "deleted_rr": rr_name, "docstatus": 0, "message": _("草稿整算单【{0}】已删除。").format(rr_name)}

    return {"success": True, "rr_name": rr_name, "docstatus": rr.docstatus}


@frappe.whitelist(methods=["POST"])
def cancel_reimbursement_bundle(rr_name: str) -> dict:
    """Official cancellation: cancels RR and its linked PI & PR without deleting records."""
    assert_page_access("reimbursement-picker", "delete")
    return delete_reimbursement_bundle(rr_name)


@frappe.whitelist(methods=["POST"])
def amend_reimbursement_bundle(rr_name: str) -> dict:
    """Official amendment: creates a new draft version from a cancelled Reimbursement Request."""
    assert_page_access("reimbursement-picker", "amend")
    if not rr_name or not rr_name.strip():
        frappe.throw(_("请指定需要修订的整算单号。"))
    if not frappe.db.exists("Reimbursement Request", rr_name):
        frappe.throw(_("整算单【{0}】不存在。").format(rr_name))

    old_doc = frappe.get_doc("Reimbursement Request", rr_name)
    assert_company_access(old_doc.company)
    if old_doc.docstatus != 2:
        frappe.throw(_("只有已作废 (Cancelled) 的整算单才能进行修订，当前单据状态不为作废状态。"))

    from ashan_cn_procurement.services.line_remark_guard import enforce_reimbursement_source_pi_remarks

    new_doc = frappe.copy_doc(old_doc)
    new_doc.amended_from = rr_name
    new_doc.docstatus = 0
    enforce_reimbursement_source_pi_remarks(new_doc)
    # AI-GOVERNANCE-EXCEPTION: creating amendment draft requires ignore_permissions to clone cancelled doc
    new_doc.insert(ignore_permissions=True)
    return {
        "success": True,
        "new_rr_name": new_doc.name,
        "amended_from": rr_name,
        "message": _("已基于作废单【{0}】成功生成修订新草稿【{1}】。").format(rr_name, new_doc.name),
    }


@frappe.whitelist(methods=["POST"])
def batch_delete_reimbursements(rr_names: list[str] | str) -> dict:
    """Safely batch cancel selected settlement requests (or delete drafts). Preserves audit trail."""
    assert_page_access("reimbursement-picker", "delete")
    if isinstance(rr_names, str):
        rr_names = frappe.parse_json(rr_names) or []

    if not rr_names:
        frappe.throw(_("请指定需要作废或删除的整算单。"))

    unique_names = list(dict.fromkeys([str(n).strip() for n in rr_names if n and str(n).strip()]))
    if not unique_names:
        frappe.throw(_("请选择有效的整算单。"))

    processed = []
    for name in unique_names:
        if not frappe.db.exists("Reimbursement Request", name):
            continue
        delete_reimbursement_bundle(name)
        processed.append(name)

    return {
        "success": True,
        "count": len(processed),
        "names": processed,
        "message": _("已处理 {0} 张整算单：{1}（已提交单据已作废冲销并保留审计底稿）").format(len(processed), "、".join(processed)),
    }


@frappe.whitelist(methods=["POST"])
def delete_bundle_and_cancel_pi(rr_name: str) -> dict:
    """Compatibility alias for delete_reimbursement_bundle."""
    assert_page_access("reimbursement-picker", "delete")
    return delete_reimbursement_bundle(rr_name)


# =========================================================================
# 7. Reimbursement Payment Entry Engine (Smart Partial / Percentage Payment)
# =========================================================================

@frappe.whitelist(methods=["POST"])
def create_reimbursement_payment_entry(
    rr_name: str,
    paid_amount: float | None = None,
    mode_of_payment: str | None = None,
    posting_date: str | None = None,
    reference_no: str | None = None,
    remarks: str | None = None,
    paid_from_account: str | None = None,
) -> dict:
    """Create and submit a Payment Entry (Pay) for a Reimbursement Request."""
    assert_page_access("reimbursement-picker", "write")
    assert_doctype_permission("Reimbursement Request", "read")
    assert_doctype_permission("Payment Entry", "create")
    assert_doctype_permission("Payment Entry", "submit")
    if not rr_name or not rr_name.strip():
        frappe.throw(_("请指定整算单号。"))
    rr = frappe.get_doc("Reimbursement Request", rr_name.strip())
    assert_company_access(rr.company)

    if rr.docstatus != 1:
        frappe.throw(_("只有已提交过账的整算单才能进行付款结算。"))

    outstanding = flt(rr.outstanding_amount)
    if outstanding <= 0.0001:
        frappe.throw(_("整算单【{0}】待结款余额为 0，无需重复生成付款单。").format(rr.name))

    pay_amt = flt(paid_amount) if (paid_amount and flt(paid_amount) > 0) else outstanding
    if pay_amt > outstanding + 0.01:
        frappe.throw(_("本次付款金额 (¥ {0:,.2f}) 不能大于待付欠款余额 (¥ {1:,.2f})。").format(pay_amt, outstanding))

    # 解析资金出账账单科目 (paid_from_account) 与 Mode of Payment
    resolved_paid_from = None
    candidate_acc = (paid_from_account or "").strip()
    if candidate_acc:
        acc_row = frappe.db.get_value(
            "Account",
            {"name": candidate_acc, "company": rr.company, "is_group": 0, "disabled": 0},
            ["name", "account_type"],
            as_dict=True,
        )
        if not acc_row or acc_row.account_type not in ("Cash", "Bank"):
            frappe.throw(_("付款账单科目【{0}】不属于公司【{1}】或不是有效的现金/银行叶子科目。").format(candidate_acc, rr.company))
        resolved_paid_from = acc_row.name

    if not resolved_paid_from and mode_of_payment:
        mop_key = mode_of_payment.strip()
        resolved_paid_from = frappe.db.get_value(
            "Account",
            {
                "company": rr.company,
                "account_name": mop_key,
                "account_type": ["in", ["Cash", "Bank"]],
                "is_group": 0,
                "disabled": 0,
            },
            "name",
        ) or frappe.db.get_value(
            "Mode of Payment Account",
            {"company": rr.company, "parent": mop_key},
            "default_account",
        )

    if not resolved_paid_from:
        pi_names_for_default = [it.source_pi for it in rr.invoice_items if getattr(it, "source_pi", None)]
        pi_types_for_default = []
        if pi_names_for_default and _meta_has("Purchase Invoice", "custom_invoice_type"):
            pi_types_for_default = frappe.get_all(
                "Purchase Invoice",
                filters={"name": ["in", list(set(pi_names_for_default))]},
                pluck="custom_invoice_type",
            )
        is_no_inv = (
            bool(pi_types_for_default) and all(t == "无发票" for t in pi_types_for_default)
        ) or (
            bool(rr.invoice_items)
            and all(
                (getattr(it, "invoice_type", None) == "无发票")
                or ((it.invoice_no or "").strip() in ("", "0", "无发票", "无票"))
                for it in rr.invoice_items
            )
        )
        is_wire_mode = resolve_rr_expense_mode(
            getattr(rr, "custom_biz_mode", None),
            getattr(rr, "title", None),
        ) == "电汇"
        if is_wire_mode:
            preferred_names = ["银行", "银行转账", "现金-孟祥山"]
        else:
            preferred_names = ["无票支出", "现金-孟祥山"] if is_no_inv else ["现金-孟祥山", "银行"]
        for acc_nm in preferred_names:
            found = frappe.db.get_value(
                "Account",
                {
                    "company": rr.company,
                    "account_name": acc_nm,
                    "account_type": ["in", ["Cash", "Bank"]],
                    "is_group": 0,
                    "disabled": 0,
                },
                "name",
            )
            if found:
                resolved_paid_from = found
                break
        if not resolved_paid_from:
            resolved_paid_from = frappe.db.get_value("Company", rr.company, "default_cash_account") or frappe.db.get_value(
                "Account",
                {"company": rr.company, "account_type": ["in", ["Cash", "Bank"]], "is_group": 0, "disabled": 0},
                "name",
                order_by="account_type desc, name asc",
            )

    if not resolved_paid_from:
        frappe.throw(_("公司【{0}】下未找到可用的现金/银行账单科目。").format(rr.company))

    acc_name, acc_type, acc_currency = frappe.db.get_value(
        "Account", resolved_paid_from, ["account_name", "account_type", "account_currency"]
    ) or (resolved_paid_from, "Cash", "CNY")

    # 查找关联的采购发票
    pi_names = list(dict.fromkeys([it.source_pi for it in rr.invoice_items if it.source_pi]))
    valid_pis = []
    for pi_n in pi_names:
        if frappe.db.exists("Purchase Invoice", pi_n):
            pi_doc = frappe.get_doc("Purchase Invoice", pi_n)
            if pi_doc.docstatus == 1 and flt(pi_doc.outstanding_amount) > 0.0001:
                valid_pis.append(pi_doc)

    if not valid_pis:
        if pi_names:
            frappe.throw(_("整算单【{0}】关联的采购发票已全部结清或未提交，无法重复生成付款单。").format(rr.name))
        frappe.throw(_("整算单【{0}】未关联有效的待付款采购发票，无法自动生成付款单。").format(rr.name))

    created_pes = []
    rem_to_pay = pay_amt

    if valid_pis:
        from erpnext.accounts.doctype.payment_entry.payment_entry import get_payment_entry

        quota_map = get_purchase_invoices_quota_map([p.name for p in valid_pis])
        for pi_doc in valid_pis:
            snap = quota_map.get(pi_doc.name)
            if snap and snap.get("is_overclaimed"):
                frappe.throw(_build_quota_conflict_message(snap))

        # 解析 Mode of Payment，优先匹配账单科目同名方式（银行/现金-孟祥山/现金-其他/无票支出）
        mop = None
        if acc_name and frappe.db.exists("Mode of Payment", {"name": acc_name, "enabled": 1}):
            mop = acc_name
        if not mop:
            mop = frappe.db.get_value(
                "Mode of Payment Account",
                {"company": rr.company, "default_account": resolved_paid_from},
                "parent",
            )
        if not mop and mode_of_payment and frappe.db.exists("Mode of Payment", mode_of_payment):
            mop = mode_of_payment
        if not mop:
            for candidate in (["银行", "电汇", "银行转账"] if acc_type == "Bank" else ["现金-孟祥山", "现金-其他", "无票支出"]):
                if frappe.db.exists("Mode of Payment", candidate):
                    mop = candidate
                    break

        # 一张整算单出款时，按「供应商」合并成一张付款单（同一供应商的多张发票
        # 作为同一张凭证里的多条核销行）。会计上付款对象的收付方只能是单一供应商，
        # 所以跨供应商的整算单才会拆成多张，而不是按发票一张一张开。
        supplier_groups: dict[str, list] = {}
        for pi_doc in valid_pis:
            supplier_groups.setdefault((pi_doc.supplier or "").strip(), []).append(pi_doc)

        cur_posting_date = posting_date or rr.posting_date or get_effective_work_date()
        rr_biz_mode = getattr(rr, "custom_biz_mode", None) or "现金报销"

        for supplier, sup_pis in supplier_groups.items():
            if rem_to_pay <= 0.0001:
                break
            allocs: list[tuple] = []
            for pi_doc in sup_pis:
                if rem_to_pay <= 0.0001:
                    break
                curr_pay = min(rem_to_pay, flt(pi_doc.outstanding_amount))
                if curr_pay <= 0.0001:
                    continue
                allocs.append((pi_doc, flt(curr_pay, 2)))
                rem_to_pay = flt(rem_to_pay - curr_pay, 2)
            if not allocs:
                continue

            total_alloc = flt(sum(a for _, a in allocs), 2)
            first_pi, first_amt = allocs[0]
            pe = get_payment_entry(
                "Purchase Invoice",
                first_pi.name,
                party_amount=first_amt,
            )
            # 用本组全部发票重建核销明细（get_payment_entry 只带了第一张）
            pe.set("references", [])
            for pi_doc, amt in allocs:
                pe.append(
                    "references",
                    {
                        "reference_doctype": "Purchase Invoice",
                        "reference_name": pi_doc.name,
                        "total_amount": flt(pi_doc.grand_total, 2),
                        "outstanding_amount": flt(pi_doc.outstanding_amount, 2),
                        "allocated_amount": flt(amt, 2),
                        "bill_no": pi_doc.bill_no or "",
                        "bill_date": pi_doc.bill_date or pi_doc.posting_date,
                        "exchange_rate": 1.0,
                    },
                )
            pe.paid_amount = total_alloc
            pe.received_amount = total_alloc
            pe.base_paid_amount = flt(total_alloc * flt(pe.source_exchange_rate or 1.0, 6), 2)
            pe.base_received_amount = flt(total_alloc * flt(pe.target_exchange_rate or 1.0, 6), 2)

            pe.posting_date = cur_posting_date
            pe.paid_from = resolved_paid_from
            pe.paid_from_account_currency = acc_currency or "CNY"
            if mop:
                pe.mode_of_payment = mop
            pe.reference_no = reference_no or rr.name
            pe.reference_date = pe.posting_date
            pi_list = "、".join(p.name for p, _ in allocs)
            pe.remarks = remarks or (
                f"整算付款出账（{acc_name}） · 整算单: {rr.name} · 供应商: {supplier} · 发票: {pi_list}"
            )
            if _meta_has("Payment Entry", "custom_biz_mode"):
                pe.custom_biz_mode = rr_biz_mode

            pe.flags.ignore_permissions = False
            pe.insert()
            pe.submit()
            created_pes.append(pe.name)

    # 幂等重算 RR 的 paid_amount / outstanding_amount / payment_status（绝不重复累加）
    recompute_reimbursement_payment_status([rr.name])
    refreshed = frappe.db.get_value(
        "Reimbursement Request",
        rr.name,
        ["paid_amount", "outstanding_amount"],
        as_dict=True,
    ) or {}
    new_outstanding = flt(refreshed.get("outstanding_amount"), 2)

    rr.add_comment("Comment", text=f"【报销整算付款 · {acc_name}】已完成付款结算：金额 ¥ {pay_amt:,.2f}，付款单：{', '.join(created_pes) or '已核销'}")

    return {
        "success": True,
        "rr_name": rr.name,
        "paid_from_account": resolved_paid_from,
        "account_name": acc_name,
        "paid_amount": pay_amt,
        "remaining_outstanding": new_outstanding,
        "pe_names": created_pes,
        "message": _("报销付款单生成成功（出账账单：{0}）！本次实付金额：¥ {1:,.2f}，剩余待结款：¥ {2:,.2f}").format(acc_name, pay_amt, new_outstanding),
    }


# =========================================================================
# 8. Reimbursement Print Audit & Counter Engine
# =========================================================================

@frappe.whitelist(methods=["POST"])
def record_reimbursement_print(
    rr_name: str,
    include_invoices: int | bool = 0,
    voucher_pages_b64: str | list | None = None,
    invoices_only: int | bool = 0,
) -> dict:
    """Record a confirmed print event for Reimbursement Request (dual-track: print_count + Access Log + Comment).

    Submitted documents (docstatus=1) atomically increment print_count and update last_printed_by/at
    for voucher prints (voucher-only or combined with invoices).
    Draft (docstatus=0), Cancelled (docstatus=2), and invoices_only prints record Access Log and audit
    comment without incrementing the voucher print_count.

    When include_invoices or invoices_only is truthy, validates that the request has real invoices
    and that every real invoice has an accessible PDF on disk before building the merged PDF.
    """
    assert_page_access("reimbursement-picker", "read")
    rr_name = (rr_name or "").strip()
    if not rr_name:
        frappe.throw(_("请指定需要打印的整算单号。"))
    if not frappe.db.exists("Reimbursement Request", rr_name):
        frappe.throw(_("整算单 {0} 不存在。").format(rr_name))

    rr = frappe.get_doc("Reimbursement Request", rr_name)
    assert_company_access(rr.company)
    if not frappe.has_permission("Reimbursement Request", "read", rr):
        frappe.throw(_("您没有查看该整算单的权限。"), frappe.PermissionError)
    only_invoices = bool(cint(invoices_only))
    if only_invoices:
        if not frappe.has_permission("Reimbursement Request", "read", rr):
            frappe.throw(_("您没有查看该整算单的权限。"), frappe.PermissionError)
    elif not frappe.has_permission("Reimbursement Request", "print", rr):
        frappe.throw(_("您没有打印该整算单的权限。"), frappe.PermissionError)

    with_invoices = bool(cint(include_invoices)) and not only_invoices
    needs_invoice_bundle = with_invoices or only_invoices
    docstatus = int(rr.docstatus or 0)
    current_user = frappe.session.user
    now_ts = now_datetime()
    printed_at_str = str(now_ts)[:16]
    merged_pdf_b64 = ""
    merged_pdf_filename = ""
    merged_page_count = 0
    invoice_pdf_count = 0

    if needs_invoice_bundle:
        pre_detail = _assemble_reimbursement_detail_dict(rr)
        bundle, ready_pdfs = _inspect_reimbursement_invoice_pdf_bundle(rr, pre_detail.get("invoices") or [])
        if bundle.get("permission_denied"):
            frappe.throw(_("您没有查看关联税局发票原件的权限，禁止打印发票合集。"), frappe.PermissionError)
        if not bundle.get("has_real_invoices"):
            frappe.throw(_("仅限有发票的整算单支持打印发票集合；当前单据无有效发票。"))
        if not bundle.get("can_print_with_invoices") or bundle.get("missing_invoice_count", 0) > 0:
            frappe.throw(_(bundle.get("blocked_reason") or "存在缺失发票原件，禁止打印发票合集。"))

        invoice_pdf_count = len(ready_pdfs)
        if only_invoices:
            merged_bytes, merged_page_count = _build_merged_voucher_and_invoice_pdf(
                None,
                ready_pdfs,
                require_voucher=False,
            )
            merged_pdf_filename = f"{rr.name}_仅发票合集_{invoice_pdf_count}张.pdf"
        else:
            voucher_pages = _parse_voucher_pages_b64(voucher_pages_b64)
            if not voucher_pages:
                frappe.throw(_("缺少整算单渲染页面图像，无法合成含发票的合集 PDF。"))

            pre_excel = _build_reimbursement_excel_print_payload(
                pre_detail,
                just_printed=False,
                printed_at_override=printed_at_str,
            )
            merged_bytes, merged_page_count = _build_merged_voucher_and_invoice_pdf(
                voucher_pages,
                ready_pdfs,
                paper_size=str(pre_excel.get("paper_size") or "A4"),
                orientation=str(pre_excel.get("orientation") or "landscape"),
                paper_width_mm=pre_excel.get("paper_width_mm"),
                paper_height_mm=pre_excel.get("paper_height_mm"),
                margins_mm=pre_excel.get("margins_mm"),
                expected_pages=cint((pre_excel.get("template_meta") or {}).get("pages")),
                require_voucher=True,
            )
            merged_pdf_filename = f"{rr.name}_含{invoice_pdf_count}张发票.pdf"
        merged_pdf_b64 = base64.b64encode(merged_bytes).decode("ascii")

    counted = False

    if only_invoices:
        mode_note = f"【单独打印发票集合】共 {invoice_pdf_count} 张发票原件（共 {merged_page_count} 页），不计入整算单打印次数"
        rr.add_comment("Comment", text=mode_note)
        access_method = "PrintInvoicesOnly"
    elif docstatus == 1:
        if _meta_has("Reimbursement Request", "print_count"):
            frappe.db.sql(
                """
                UPDATE `tabReimbursement Request`
                SET print_count = COALESCE(print_count, 0) + 1,
                    last_printed_by = %s,
                    last_printed_at = %s
                WHERE name = %s
                """,
                (current_user, now_ts, rr.name),
            )
            counted = True
            rr.reload()
        new_count = cint(getattr(rr, "print_count", 0) or 0) if _meta_has("Reimbursement Request", "print_count") else 1
        reprint_suffix = "（补打）" if new_count > 1 else ""
        mode_note = (
            f"【单据连同发票打印】第 {new_count} 次打印{reprint_suffix}（含 {invoice_pdf_count} 张发票原件，共 {merged_page_count} 页）"
            if with_invoices
            else f"【单据打印】第 {new_count} 次打印{reprint_suffix}"
        )
        rr.add_comment("Comment", text=mode_note)
        access_method = "PrintWithInvoices" if with_invoices else "Print"
    else:
        status_note = "草稿（仅供核对）" if docstatus == 0 else "已作废底稿"
        mode_note = (
            f"【单据连同发票打印预览】打印{status_note}（含 {invoice_pdf_count} 张发票原件，共 {merged_page_count} 页），不计入正式打印次数"
            if with_invoices
            else f"【单据打印预览】打印{status_note}，不计入正式打印次数"
        )
        rr.add_comment("Comment", text=mode_note)
        access_method = "PrintWithInvoices" if with_invoices else "Print"

    make_access_log(
        doctype="Reimbursement Request",
        document=rr.name,
        method=access_method,
        page="reimbursement-picker",
    )

    meta = _get_reimbursement_print_meta(rr)
    current_fullname = frappe.db.get_value("User", current_user, "full_name") or current_user
    detail = _assemble_reimbursement_detail_dict(rr)
    excel_print = _build_reimbursement_excel_print_payload(
        detail,
        just_printed=bool(counted),
        printed_at_override=printed_at_str if counted else None,
    )
    out = {
        "success": True,
        "rr_name": rr.name,
        "docstatus": docstatus,
        "counted": counted,
        "is_reprint": bool(counted and meta["print_count"] > 1),
        "printed_by": current_user,
        "printed_by_fullname": current_fullname,
        "printed_at": printed_at_str,
        "excel_print": excel_print,
        "invoice_print_bundle": detail.get("invoice_print_bundle"),
        "include_invoices": with_invoices,
        "invoices_only": only_invoices,
        **meta,
    }
    if needs_invoice_bundle:
        out.update({
            "merged_pdf_b64": merged_pdf_b64,
            "merged_pdf_filename": merged_pdf_filename,
            "merged_page_count": merged_page_count,
            "invoice_pdf_count": invoice_pdf_count,
        })
    return out


# =========================================================================
# 9. Bidirectional Tax Invoice <-> Unsettled Purchase Invoice Card Resolvers
# =========================================================================

def _find_tax_invoice_meta_for_pi(pi_doc, snapshot: dict) -> dict | None:
    """Read only the company-scoped tax invoice identified by the quota service."""
    if not snapshot.get("tax_invoice"):
        return None
    row = _lookup_tax_invoice_for_rr_row(
        pi_doc.company, pi_doc.bill_no, source_ti_name=snapshot["tax_invoice"], source_pi=pi_doc.name,
    )
    return row if row and not row.get("_permission_denied") else None


def _build_settlement_card_from_purchase_invoice(pi_doc, snapshot: dict | None = None, tax_inv=None) -> dict:
    """Build a Settlement Modal invoice card bound to an existing submitted Purchase Invoice."""
    from ashan_cn_procurement.services.line_remark_guard import resolve_mr_origin_remark

    snapshot = snapshot or (get_purchase_invoice_quota_snapshot(pi_doc.name) or {})
    available_amt = flt(snapshot.get("available_amount"), 2)
    if available_amt <= 0.01:
        frappe.throw(_build_quota_conflict_message(snapshot))

    if tax_inv is None:
        tax_inv = _find_tax_invoice_meta_for_pi(pi_doc, snapshot)

    ti_seller_name = (getattr(tax_inv, "seller_name", None) or "").strip() if tax_inv else ""
    ti_matched = _find_exact_supplier(ti_seller_name) if ti_seller_name else None

    pi_candidates = get_purchase_invoice_item_candidates(
        company=pi_doc.company,
        purchase_invoice_names=[pi_doc.name],
    )
    pii_by_name = {row.name: row for row in (pi_doc.items or [])}
    mr_remark_cache: dict = {}

    card_items = []
    if pi_candidates:
        for cand in pi_candidates:
            c_row = cand["row"]
            pii_name = cand["source_pi_item"]
            pii_doc = pii_by_name.get(pii_name)
            tax_rate = flt(c_row.get("tax_rate") or (getattr(pii_doc, "custom_tax_rate", 0.0) if pii_doc else 0.0), 2)
            line_total = flt(c_row.get("amount") or 0.0, 2)
            # Compute tax/net from authoritative PI item ratios when partial quota allocation applies
            pii_total = flt(getattr(pii_doc, "custom_total_amount", None) or getattr(pii_doc, "amount", 0.0) or 0.0, 2) if pii_doc else line_total
            pii_tax = flt(getattr(pii_doc, "custom_tax_amount", 0.0) or 0.0, 2) if pii_doc else 0.0
            if pii_doc and pii_total > 0.0001 and abs(line_total - pii_total) < 0.01 and pii_tax > 0.0:
                tax_amount = flt(pii_tax, 2)
                net_amount = flt(line_total - tax_amount, 2)
            elif tax_rate > 0.0:
                net_amount = flt(line_total / (1.0 + tax_rate / 100.0), 2)
                tax_amount = flt(line_total - net_amount, 2)
            else:
                net_amount = line_total
                tax_amount = 0.0

            qty = flt(c_row.get("qty") or (getattr(pii_doc, "qty", 1.0) if pii_doc else 1.0), 6) or 1.0
            rate = _derive_authoritative_rate(getattr(c_row, "rate", None), qty, net_amount)
            locked_remark = ""
            if pii_doc is not None:
                _mr_ref, _mr_it, mr_locked_remark = resolve_mr_origin_remark(pii_doc, cache=mr_remark_cache)
                locked_remark = mr_locked_remark or (getattr(pii_doc, "custom_line_remark", None) or "").strip()

            is_free_pii = bool(pii_doc and cint(getattr(pii_doc, "is_free_item", 0)))
            card_items.append({
                "item_code": getattr(pii_doc, "item_code", "") if pii_doc else "",
                "item_name": c_row.get("item_name") or "",
                "spec": c_row.get("description") or (getattr(pii_doc, "custom_spec_model", "") if pii_doc else "") or "",
                "uom": (getattr(pii_doc, "uom", None) or getattr(pii_doc, "stock_uom", None) or "个") if pii_doc else "个",
                "qty": flt(qty, 6),
                "rate": 0.0 if is_free_pii else flt(rate, 9),
                "tax_rate": 0.0 if is_free_pii else tax_rate,
                "amount": 0.0 if is_free_pii else net_amount,
                "tax_amount": 0.0 if is_free_pii else tax_amount,
                "line_total": 0.0 if is_free_pii else line_total,
                "remarks": locked_remark or c_row.get("custom_line_remark") or ("随单赠品（全额折让）" if is_free_pii else ""),
                "is_free_item": is_free_pii,
                "source_pi": pi_doc.name,
                "source_pi_item": pii_name,
                "remark_locked": bool(locked_remark),
            })

    inv_type = (
        (getattr(pi_doc, "custom_invoice_type", None) or "").strip()
        or ("无发票" if (pi_doc.supplier == NO_INVOICE_SUPPLIER or not is_real_invoice_no(pi_doc.bill_no)) else "专用发票")
    )
    return {
        "mode": "import_existing_pi",
        "source_pi": pi_doc.name,
        "company": pi_doc.company,
        "supplier": pi_doc.supplier or "",
        "invoice_type": inv_type,
        "invoice_no": (pi_doc.bill_no or "").strip(),
        "invoice_date": str(pi_doc.bill_date or pi_doc.posting_date),
        "grand_total": flt(pi_doc.grand_total, 2),
        "available_amount": available_amt,
        "occupied_amount": flt(snapshot.get("occupied_amount", 0.0), 2),
        "tax_invoice_no": tax_inv.name if tax_inv else "",
        "tax_invoice_tax_amount": flt(getattr(tax_inv, "tax_amount", 0.0) or 0.0, 2) if tax_inv else 0.0,
        "tax_invoice_total": flt(
            (tax_inv.payable_total if getattr(tax_inv, "payable_total", None) is not None else getattr(tax_inv, "invoice_grand_total", 0.0))
            if tax_inv else pi_doc.grand_total,
            2,
        ),
        "tax_invoice_pdf": (getattr(tax_inv, "invoice_pdf", None) or "") if tax_inv else "",
        "tax_seller_name": ti_seller_name,
        "tax_seller_tax_id": (getattr(tax_inv, "seller_tax_id", None) or "").strip() if tax_inv else "",
        "tax_matched_supplier": (ti_matched["name"] if ti_matched else ""),
        "tax_matched_supplier_name": ((ti_matched["supplier_name"] or ti_matched["name"]) if ti_matched else ""),
        "items": card_items,
    }


def _get_configured_fuel_mapping(fuel_line: dict) -> dict | None:
    """Read the administrator-maintained Tax Invoice Settings oil mapping."""
    if not fuel_line or not fuel_line.get("fuel_grade"):
        return None
    rows = frappe.get_single("Tax Invoice Settings").get("fuel_mappings") or []
    wanted_type = fuel_line.get("fuel_type") or ""
    wanted_grade = (fuel_line.get("fuel_grade") or "").split("#", 1)[0].strip()
    for row in rows:
        if not int(row.get("enabled") or 0):
            continue
        if row.get("fuel_type") != wanted_type:
            continue
        configured_grade = str(row.get("fuel_grade") or "").replace("#", "").strip()
        if configured_grade == wanted_grade:
            return row.as_dict() if hasattr(row, "as_dict") else dict(row)
    return None


def _resolve_configured_fuel_display(mapping: dict, fuel_line: dict) -> dict:
    """Resolve authoritative ERPNext Item fields for a Tax Invoice Settings fuel mapping."""
    spec_col = _get_item_spec_column()
    item_fields = ["name", "item_name", "stock_uom", spec_col]
    if spec_col != "description":
        item_fields.append("description")

    mapped_code = (mapping.get("item_code") or "").strip()
    mapped_name = (mapping.get("item_name") or fuel_line.get("item_name") or "").strip()
    matched_item = (
        frappe.db.get_value("Item", {"name": mapped_code, "disabled": 0}, item_fields, as_dict=True)
        if mapped_code
        else None
    )
    if not matched_item and mapped_name:
        matched_item = frappe.db.get_value(
            "Item", {"name": mapped_name, "disabled": 0}, item_fields, as_dict=True
        ) or frappe.db.get_value(
            "Item", {"item_name": mapped_name, "disabled": 0}, item_fields, as_dict=True
        )

    item_code = (matched_item.get("name") if matched_item else mapped_code) or ""
    item_name = (matched_item.get("item_name") if matched_item else "") or mapped_name
    spec_val = (
        (mapping.get("spec_model") or "").strip()
        or ((matched_item.get(spec_col) or matched_item.get("description") or "").strip() if matched_item else "")
        or (fuel_line.get("spec_model") or "").strip()
    )
    uom_val = (
        (mapping.get("uom") or "").strip()
        or ((matched_item.get("stock_uom") or "").strip() if matched_item else "")
        or (fuel_line.get("uom") or "升").strip()
    )
    return {
        "matched_item": matched_item,
        "item_code": item_code,
        "item_name": item_name,
        "spec": spec_val,
        "uom": uom_val,
    }


def _extract_consolidated_tax_invoice_entries(tax_invoice) -> list[dict]:
    """Consolidate Tax Invoice rows (merging same-grade fuel + discount lines) with strict validation."""
    raw_rows = []
    for idx, src in enumerate(tax_invoice.get("items") or [], 1):
        raw_rows.append({
            "source_key": str(getattr(src, "name", "") or getattr(src, "idx", "") or idx),
            "item_name": (getattr(src, "item_name", None) or "").strip(),
            "spec_model": getattr(src, "spec_model", None),
            "unit": getattr(src, "unit", None),
            "quantity": getattr(src, "quantity", None),
            "unit_price": getattr(src, "unit_price", None),
            "amount": getattr(src, "amount", None),
            "tax_rate": getattr(src, "tax_rate", None),
            "tax_rate_text": getattr(src, "tax_rate_text", None),
            "tax_amount": getattr(src, "tax_amount", None),
            "line_total": getattr(src, "line_total", None),
            "source_note": getattr(src, "source_note", None),
            "raw_doc": src,
        })

    payable_val = getattr(tax_invoice, "payable_total", None)
    if payable_val is None:
        payable_val = getattr(tax_invoice, "invoice_grand_total", None)
    consolidated = consolidate_tax_invoice_items(raw_rows, invoice_payable_total=payable_val)
    seen_fuel_keys = set()
    display_summary = getattr(tax_invoice, "display_summary", None) or ""
    invoice_label = getattr(tax_invoice, "invoice_no", None) or tax_invoice.name

    for entry in consolidated:
        if not entry.get("is_fuel"):
            continue
        fuel_line = entry["fuel_line"]
        if fuel_line.get("unit_mismatch"):
            frappe.throw(
                _("税局发票【{0}】成品油明细单位不是升，不能安全换算或锁定为升制物料。请先核对原票。").format(invoice_label)
            )
        mapping = _get_configured_fuel_mapping(fuel_line)
        if not mapping:
            frappe.throw(
                _("税局发票【{0}】的成品油油号【{1}】尚未在整算设置中配置物料。请先维护汽油/柴油油号对应物料。").format(
                    invoice_label, fuel_line.get("fuel_grade") or "未识别"
                )
            )
        if flt(fuel_line.get("quantity"), 4) <= 0 or flt(fuel_line.get("amount"), 2) <= 0 or flt(fuel_line.get("line_total"), 2) <= 0:
            frappe.throw(
                _("税局发票【{0}】成品油【{1}】合并优惠后升数或金额必须大于 0，不能直接生成整算单。").format(
                    invoice_label, fuel_line.get("fuel_grade") or fuel_line.get("item_name")
                )
            )
        source_key = (entry.get("source_key") or "").strip()
        if not source_key or source_key in seen_fuel_keys:
            frappe.throw(_("税局发票【{0}】成品油明细来源标识异常，不能生成整算单。").format(invoice_label))
        seen_fuel_keys.add(source_key)

        primary_raw = entry.get("raw") or {}
        primary_note = primary_raw.get("source_note")
        primary_name = (primary_raw.get("item_name") or "").strip()
        entry["mapping"] = mapping
        entry["expected_remark"] = (primary_note or display_summary or primary_name or "").strip()

    return consolidated


def _assert_tax_invoice_fuel_rows_immutable(tax_invoice, submitted_items: list[dict]) -> None:
    """Require every consolidated sourced fuel row to be present exactly once and match its snapshot."""
    entries = _extract_consolidated_tax_invoice_entries(tax_invoice)
    source_fuel = {
        entry["source_key"]: entry
        for entry in entries
        if entry.get("is_fuel")
    }
    if not source_fuel:
        return

    submitted_by_key = {}
    for row in submitted_items:
        source_invoice = (row.get("source_tax_invoice") or "").strip()
        source_key = (row.get("source_tax_item") or "").strip()
        if source_invoice and source_invoice != tax_invoice.name:
            frappe.throw(_("成品油明细来源发票与整算单关联发票不一致。"))
        if source_invoice == tax_invoice.name and source_key in source_fuel:
            if source_key in submitted_by_key:
                frappe.throw(_("税局成品油明细重复加入，不能生成整算单。"))
            submitted_by_key[source_key] = row

    if set(submitted_by_key) != set(source_fuel):
        frappe.throw(_("税局发票【{0}】成品油明细被删除或来源被修改。请重新关联发票后保存。").format(tax_invoice.name))

    checks = (
        ("qty", "quantity", 4),
        ("rate", "unit_price", 6),
        ("amount", "amount", 2),
        ("tax_amount", "tax_amount", 2),
        ("line_total", "line_total", 2),
    )
    for source_key, row in submitted_by_key.items():
        entry = source_fuel[source_key]
        fuel_line = entry["fuel_line"]
        mapping = entry["mapping"]
        assert mapping is not None
        resolved_disp = _resolve_configured_fuel_display(mapping, fuel_line)
        source_code = resolved_disp["item_code"]
        source_name = resolved_disp["item_name"]
        source_spec = resolved_disp["spec"]
        source_uom = resolved_disp["uom"]
        expected_tax_rate = flt(fuel_line.get("tax_rate") or 0, 2)
        if expected_tax_rate <= 0 and fuel_line["amount"] > 0 and fuel_line["tax_amount"] > 0:
            expected_tax_rate = flt(fuel_line["tax_amount"] / fuel_line["amount"] * 100, 2)
        if (row.get("item_code") or "").strip() != source_code:
            frappe.throw(_("税局发票【{0}】成品油物料号已被修改，不能保存。").format(tax_invoice.name))
        if (row.get("item_name") or "").strip() != source_name:
            frappe.throw(_("税局发票【{0}】成品油物料名称已被修改，不能保存。").format(tax_invoice.name))
        if (row.get("spec") or "").strip() != source_spec or (row.get("uom") or "").strip() != source_uom:
            frappe.throw(_("税局发票【{0}】成品油规格或单位已被修改，不能保存。").format(tax_invoice.name))
        for submitted_field, expected_field, precision in checks:
            actual = flt(row.get(submitted_field) or 0, precision)
            expected = flt(fuel_line.get(expected_field) or 0, precision)
            if actual != expected:
                frappe.throw(_("税局发票【{0}】成品油字段【{1}】已被修改，不能保存。").format(tax_invoice.name, submitted_field))
        if flt(row.get("tax_rate") or 0, 2) != expected_tax_rate:
            frappe.throw(_("税局发票【{0}】成品油税率已被修改，不能保存。").format(tax_invoice.name))
        # 注：成品油行锁定物料、规格、单位及金额口径，但允许经办人自由修改备注（用途/车牌等）。


def _match_tax_item_to_catalog(
    clean_name: str,
    spec_model: str,
    item_fields: list[str],
    spec_col: str,
) -> dict | None:
    """Safely resolve a catalog Item only when name or name+spec match is unambiguous."""
    if not clean_name:
        return None
    by_code = frappe.db.get_value("Item", {"name": clean_name, "disabled": 0}, item_fields, as_dict=True)
    if by_code:
        return by_code
    candidates = frappe.get_list(
        "Item",
        filters={"item_name": clean_name, "disabled": 0},
        fields=item_fields,
        limit=12,
    )
    if len(candidates) == 1:
        return candidates[0]
    if len(candidates) > 1 and spec_model:
        norm_spec = "".join(str(spec_model).split()).lower()
        spec_matches = []
        for cand in candidates:
            cand_spec = "".join(
                str(cand.get(spec_col) or cand.get("description") or "").split()
            ).lower()
            if cand_spec and (norm_spec == cand_spec or norm_spec in cand_spec or cand_spec in norm_spec):
                spec_matches.append(cand)
        if len(spec_matches) == 1:
            return spec_matches[0]
    return None


def _build_settlement_card_from_tax_invoice(tax_inv) -> dict:
    """Build a new-invoice Settlement Modal card prefilled from a Tax Invoice."""
    seller_name = (getattr(tax_inv, "seller_name", None) or "").strip()
    matched_supp = _find_exact_supplier(seller_name) if seller_name else None
    supp_val = matched_supp["name"] if matched_supp else OTHER_SUPPLIER

    inv_type = "专用发票" if "专" in (getattr(tax_inv, "invoice_type", None) or "") else "普通发票"
    spec_col = _get_item_spec_column()
    item_fields = ["name", "item_name", "stock_uom", spec_col]
    if spec_col != "description":
        item_fields.append("description")

    entries = _extract_consolidated_tax_invoice_entries(tax_inv)
    card_items = []
    total_discount_absorbed = 0.0
    any_prorated_discount = False
    free_gift_count = 0

    for entry in entries:
        is_free_item = False
        if entry.get("is_fuel"):
            fuel_line = dict(entry["fuel_line"])
            fuel_mapping = entry["mapping"]
            assert fuel_mapping is not None
            resolved_disp = _resolve_configured_fuel_display(fuel_mapping, fuel_line)
            matched_item = resolved_disp["matched_item"]
            item_name = resolved_disp["item_name"]
            fuel_line["item_code"] = resolved_disp["item_code"]
            fuel_line["item_name"] = item_name
            fuel_line["spec_model"] = resolved_disp["spec"]
            fuel_line["uom"] = resolved_disp["uom"]

            amt = flt(fuel_line["amount"], 2)
            tax_amt = flt(fuel_line["tax_amount"], 2)
            tax_rate = flt(fuel_line.get("tax_rate") or 0.0, 2)
            if tax_rate <= 0.0 and tax_amt > 0.0 and amt > 0.0:
                tax_rate = flt(tax_amt / amt * 100.0, 2)
            qty = flt(fuel_line["quantity"], 4)
            rate = flt(fuel_line["unit_price"], 6)
            line_total = flt(fuel_line["line_total"], 2)
            source_key = entry["source_key"]
            remark_text = entry["expected_remark"]
            spec_val = resolved_disp["spec"]
            uom_val = resolved_disp["uom"]
        else:
            fuel_line = None
            raw_entry = entry.get("raw") or {}
            row = raw_entry.get("raw_doc")
            raw_item_name = (
                (getattr(row, "item_name", None) if row else None)
                or raw_entry.get("item_name")
                or ""
            ).strip()
            clean_item_name = strip_tax_category_prefix(raw_item_name) or raw_item_name
            raw_spec_model = (
                (getattr(row, "spec_model", None) if row else None)
                or raw_entry.get("spec_model")
                or ""
            ).strip()
            matched_item = _match_tax_item_to_catalog(
                clean_item_name, raw_spec_model, item_fields, spec_col
            )
            item_name = clean_item_name or raw_item_name
            is_free_item = bool(entry.get("is_free_item"))
            has_discount = bool(entry.get("has_discount"))
            if has_discount:
                total_discount_absorbed = flt(
                    total_discount_absorbed + flt(entry.get("discount_total") or 0.0, 2), 2
                )
            if entry.get("is_prorated_discount"):
                any_prorated_discount = True
            if is_free_item:
                free_gift_count += 1

            amt = 0.0 if is_free_item else flt(entry.get("amount"), 2)
            tax_amt = 0.0 if is_free_item else flt(entry.get("tax_amount"), 2)
            tax_rate = 0.0 if is_free_item else flt(entry.get("tax_rate") or 0.0, 2)
            if not is_free_item and tax_rate <= 0.0 and tax_amt > 0.0 and amt > 0.0:
                tax_rate = flt(tax_amt / amt * 100.0, 2)
            qty = flt(entry.get("quantity") or 1.0, 6) or 1.0
            rate = (
                0.0
                if is_free_item
                else _derive_authoritative_rate(entry.get("unit_price"), qty, amt)
            )
            line_total = 0.0 if is_free_item else flt(entry.get("line_total"), 2)
            source_key = entry["source_key"]
            raw_source_note = (
                (getattr(row, "source_note", None) if row else None)
                or raw_entry.get("source_note")
                or ""
            ).strip()
            if is_free_item:
                remark_text = entry.get("remark_hint") or "随单赠品（全额折让）"
            else:
                base_note = raw_source_note or tax_inv.display_summary or item_name or ""
                if has_discount and entry.get("remark_hint") and entry["remark_hint"] not in base_note:
                    remark_text = f"{base_note}（{entry['remark_hint']}）" if base_note else entry["remark_hint"]
                else:
                    remark_text = base_note
            spec_val = (
                raw_spec_model
                or ((matched_item.get(spec_col) or matched_item.get("description") or "") if matched_item else "")
            )
            uom_val = (
                (matched_item.get("stock_uom") if matched_item else None)
                or (getattr(row, "unit", None) if row else None)
                or raw_entry.get("unit")
                or "个"
            )

        card_items.append({
            "fuel_locked": bool(fuel_line),
            "is_free_item": is_free_item,
            "source_tax_invoice": tax_inv.name,
            "source_tax_item": source_key,
            "item_code": (fuel_line.get("item_code") if fuel_line else "") or (matched_item["name"] if matched_item else ""),
            "item_name": (matched_item.get("item_name") or item_name) if matched_item else item_name,
            "spec": spec_val,
            "uom": uom_val,
            "qty": flt(qty, 4) if fuel_line else flt(qty, 6),
            "rate": flt(rate, 6) if fuel_line else flt(rate, 9),
            "tax_rate": tax_rate,
            "amount": amt,
            "tax_amount": tax_amt,
            "line_total": line_total,
            "remarks": remark_text,
            "remark_is_default": True,
            "source_pi": "",
            "source_pi_item": "",
            "remark_locked": False,
        })

    discount_notice = ""
    if any_prorated_discount and total_discount_absorbed > 0:
        discount_notice = _("已按同税率正项含税金额比例分摊抵扣发票优惠 ¥{0:,.2f}").format(total_discount_absorbed)
        if free_gift_count:
            discount_notice += _("（含 {0} 行全额折让赠品）").format(free_gift_count)
    elif total_discount_absorbed > 0 or free_gift_count:
        discount_notice = _("已自动归并发票优惠折让 ¥{0:,.2f}").format(total_discount_absorbed)
        if free_gift_count:
            discount_notice += _("（含 {0} 行全额折让赠品）").format(free_gift_count)

    return {
        "mode": "new_from_tax",
        "source_pi": "",
        "company": tax_inv.company or "",
        "supplier": supp_val,
        "invoice_type": inv_type,
        "invoice_no": tax_inv.invoice_no or "",
        "invoice_date": str(tax_inv.issue_date or nowdate()),
        "tax_invoice_no": tax_inv.name,
        "tax_invoice_tax_amount": flt(tax_inv.tax_amount or 0.0, 2),
        "tax_invoice_total": flt(
            tax_inv.payable_total if tax_inv.payable_total is not None else tax_inv.invoice_grand_total,
            2,
        ),
        "tax_invoice_pdf": tax_inv.invoice_pdf or "",
        "tax_seller_name": seller_name,
        "tax_seller_tax_id": (getattr(tax_inv, "seller_tax_id", None) or "").strip(),
        "tax_matched_supplier": matched_supp["name"] if matched_supp else "",
        "tax_matched_supplier_name": (matched_supp["supplier_name"] or matched_supp["name"]) if matched_supp else "",
        "discount_notice": discount_notice,
        "items": card_items,
    }


def _parse_str_list_arg(raw_value: str | list | tuple | None) -> list[str]:
    if raw_value in (None, ""):
        return []
    if isinstance(raw_value, str):
        stripped = raw_value.strip()
        if stripped.startswith("["):
            try:
                parsed = json.loads(stripped)
                if isinstance(parsed, list):
                    return list(dict.fromkeys(str(x).strip() for x in parsed if str(x).strip()))
            except Exception:
                pass
        return list(dict.fromkeys(part.strip() for part in stripped.split(",") if part.strip()))
    if isinstance(raw_value, (list, tuple, set)):
        return list(dict.fromkeys(str(x).strip() for x in raw_value if str(x).strip()))
    return []


@frappe.whitelist(methods=["GET", "POST"])
def resolve_tax_invoices_for_settlement(
    company: str | None = None,
    tax_invoice_nos: str | list | None = None,
) -> dict:
    """Resolve Tax Invoice(s) into Settlement Modal card payloads (supports new entry & existing unsettled PI import)."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Tax Invoice", "read")
    nos = _parse_str_list_arg(tax_invoice_nos)
    if not nos:
        frappe.throw(_("请先选择至少一张税局发票。"))

    if company and company != "All":
        assert_company_access(company)
        target_company = company
    else:
        target_company = ""

    from ashan_cn_procurement.services.tax_invoice_matcher import update_tax_invoice_match_state

    cards = []
    conflicts = []
    detected_companies = set()

    for inv_no in nos:
        if not frappe.db.exists("Tax Invoice", inv_no):
            conflicts.append({"invoice_no": inv_no, "reason": _("税局发票【{0}】不存在。").format(inv_no)})
            continue
        tax_inv = frappe.get_doc("Tax Invoice", inv_no)
        if not frappe.has_permission("Tax Invoice", "read", tax_inv):
            conflicts.append({"invoice_no": inv_no, "reason": _("您没有查看税局发票【{0}】的权限。").format(inv_no)})
            continue
        if not tax_inv.company:
            conflicts.append({"invoice_no": inv_no, "reason": _("税局发票【{0}】购买方异常，尚未匹配所属公司。").format(inv_no)})
            continue
        assert_company_access(tax_inv.company)
        if target_company and tax_inv.company != target_company:
            conflicts.append({"invoice_no": inv_no, "reason": _("税局发票【{0}】属于【{1}】，不能与【{2}】混开同一张整算单。").format(inv_no, tax_inv.company, target_company)})
            continue
        detected_companies.add(tax_inv.company)
        if not target_company:
            target_company = tax_inv.company

        if len(detected_companies) > 1:
            frappe.throw(_("所选税局发票属于多家不同公司（{0}），同一张整算单仅支持单家公司。").format("、".join(sorted(detected_companies))))

        if int(tax_inv.is_red_invoice or 0) == 1:
            conflicts.append({"invoice_no": inv_no, "reason": _("税局发票【{0}】为红字发票，不能直接用于整算生成。").format(inv_no)})
            continue
        if tax_inv.business_status in ("已废弃", "已对冲"):
            conflicts.append({"invoice_no": inv_no, "reason": _("税局发票【{0}】当前状态为【{1}】，无法生成整算单。").format(inv_no, tax_inv.business_status)})
            continue

        if tax_inv.business_status not in ("待录入",):
            update_tax_invoice_match_state(tax_inv.name)
            tax_inv.reload()

        if tax_inv.business_status == "待录入":
            cards.append(_build_settlement_card_from_tax_invoice(tax_inv))
            continue

        linked_pi = (getattr(tax_inv, "matched_purchase_invoice", None) or "").strip()
        if linked_pi and frappe.db.exists("Purchase Invoice", linked_pi):
            pi_doc = frappe.get_doc("Purchase Invoice", linked_pi)
            pi_doc.check_permission("read")
            if pi_doc.company != tax_inv.company:
                conflicts.append({"invoice_no": inv_no, "reason": _("发票所属公司不一致，请财务核对。")})
                continue
            if int(pi_doc.docstatus or 0) == 1:
                snapshot = get_purchase_invoice_quota_snapshot(pi_doc.name) or {}
                avail = flt(snapshot.get("available_amount"), 2)
                if avail > 0.01 and not snapshot.get("is_overclaimed"):
                    card = _build_settlement_card_from_purchase_invoice(pi_doc, snapshot=snapshot, tax_inv=tax_inv)
                    card["auto_converted_from_tax"] = True
                    card["notice"] = _(
                        "税局发票【{0}】已关联待整算采购发票【{1}】，已自动转为导入该采购发票（可用额度 ¥{2}）。"
                    ).format(tax_inv.invoice_no, pi_doc.name, f"{avail:,.2f}")
                    cards.append(card)
                    continue
                conflicts.append({
                    "invoice_no": inv_no,
                    "reason": _build_quota_conflict_message(snapshot),
                    "linked_pi": pi_doc.name,
                })
                continue
            if int(pi_doc.docstatus or 0) == 0:
                draft_rrs = frappe.db.sql(
                    """
                    SELECT DISTINCT rr.name
                    FROM `tabReimbursement Invoice Item` rii
                    INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
                    WHERE rii.source_pi = %s AND rr.docstatus < 2 AND rr.company = %s
                    ORDER BY rr.name DESC LIMIT 1
                    """,
                    (pi_doc.name, pi_doc.company),
                    pluck=True,
                )
                if draft_rrs:
                    conflicts.append({
                        "invoice_no": inv_no,
                        "reason": _("该税局发票已有整算记录，请财务核对。"),
                    })
                else:
                    conflicts.append({
                        "invoice_no": inv_no,
                        "reason": _("税局发票【{0}】已关联未提交草稿采购发票【{1}】，请先在采购发票中提交或废弃草稿【{1}】后再试。").format(inv_no, pi_doc.name),
                    })
                continue

        conflicts.append({
            "invoice_no": inv_no,
            "reason": _("税局发票【{0}】当前状态为【{1}】，无法生成整算单。").format(inv_no, tax_inv.business_status),
        })

    return {
        "company": target_company,
        "cards": cards,
        "conflicts": conflicts,
    }


@frappe.whitelist(methods=["GET", "POST"])
def get_unsettled_purchase_invoices_for_picker(
    company: str,
    filters: dict | str | None = None,
) -> dict:
    """List submitted Purchase Invoices with remaining unsettled quota for selection inside reimbursement-picker."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Purchase Invoice", "read")
    assert_company_access(company)

    if isinstance(filters, str):
        filters = frappe.parse_json(filters) or {}
    filters = dict(filters or {})

    conditions = [
        "pi.company = %(company)s",
        "pi.docstatus = 1",
        "pi.outstanding_amount > 0.0001",
    ]
    params: dict = {"company": company}

    if filters.get("period_month"):
        month_val = str(filters["period_month"]).strip()
        if len(month_val) == 7 and "-" in month_val:
            conditions.append("DATE_FORMAT(pi.posting_date, '%%Y-%%m') = %(period_month)s")
            params["period_month"] = month_val
    if filters.get("supplier"):
        conditions.append("(pi.supplier LIKE %(supp)s OR pi.supplier_name LIKE %(supp)s)")
        params["supp"] = f"%{str(filters['supplier']).strip()}%"
    if filters.get("invoice_type"):
        if _meta_has("Purchase Invoice", "custom_invoice_type"):
            conditions.append("COALESCE(pi.custom_invoice_type, '') = %(inv_type)s")
            params["inv_type"] = str(filters["invoice_type"]).strip()
    if filters.get("search_text"):
        st = f"%{str(filters['search_text']).strip()}%"
        params["st"] = st
        conditions.append(
            "(pi.name LIKE %(st)s OR COALESCE(pi.bill_no, '') LIKE %(st)s "
            "OR pi.supplier LIKE %(st)s OR COALESCE(pi.supplier_name, '') LIKE %(st)s "
            "OR COALESCE(pi.owner, '') LIKE %(st)s OR COALESCE(u.full_name, '') LIKE %(st)s)"
        )

    has_inv_type = _meta_has("Purchase Invoice", "custom_invoice_type")
    has_doc_details = _meta_has("Purchase Invoice", "custom_doc_details")
    has_biz_mode = _meta_has("Purchase Invoice", "custom_biz_mode")
    inv_type_col = "COALESCE(pi.custom_invoice_type, '专用发票')" if has_inv_type else "'专用发票'"
    details_col = "COALESCE(pi.custom_doc_details, '')" if has_doc_details else "''"
    biz_mode_col = "COALESCE(pi.custom_biz_mode, '')" if has_biz_mode else "''"

    sql = f"""
        SELECT
            pi.name AS pi_name,
            pi.company,
            pi.supplier,
            COALESCE(pi.supplier_name, pi.supplier) AS supplier_name,
            COALESCE(pi.bill_no, '') AS bill_no,
            pi.bill_date,
            pi.posting_date,
            pi.net_total,
            pi.total_taxes_and_charges,
            pi.grand_total,
            pi.outstanding_amount,
            pi.creation AS creation_dt,
            COALESCE(pi.owner, '') AS owner,
            COALESCE(NULLIF(TRIM(MAX(u.full_name)), ''), pi.owner, '') AS owner_full_name,
            {inv_type_col} AS invoice_type,
            {details_col} AS custom_doc_details,
            {biz_mode_col} AS custom_biz_mode,
            GROUP_CONCAT(DISTINCT pii.item_name SEPARATOR '、') AS item_summary
        FROM `tabPurchase Invoice` pi
        LEFT JOIN `tabPurchase Invoice Item` pii ON pii.parent = pi.name
        LEFT JOIN `tabUser` u ON u.name = pi.owner
        WHERE {" AND ".join(conditions)}
        GROUP BY pi.name
        ORDER BY pi.posting_date DESC, pi.name DESC
        LIMIT 300
    """
    raw_rows = frappe.db.sql(sql, params, as_dict=True)
    raw_rows = filter_rows_by_doctype_permission(raw_rows, "Purchase Invoice", "pi_name")
    if not raw_rows:
        return {"company": company, "count": 0, "rows": []}

    pi_names = [r["pi_name"] for r in raw_rows]
    quota_map = get_purchase_invoices_quota_map(pi_names)
    _filter_visible_claims(quota_map)

    # Batch load matching Tax Invoice info when available
    from ashan_cn_procurement.business_center.reports.purchase_invoice_export import (
        _invoice_type as _normalize_pi_invoice_type,
        _is_reimbursement_bill_no,
    )
    tax_names = sorted({snap["tax_invoice"] for snap in quota_map.values() if snap.get("tax_invoice")})
    visible_tax = {}
    if tax_names and frappe.has_permission("Tax Invoice", "read"):
        visible_tax = {ti.name: ti for ti in frappe.get_list(
            "Tax Invoice", filters={"company": company, "name": ["in", tax_names]},
            fields=["name", "invoice_type", "tax_amount", "amount_without_tax", "invoice_pdf"],
            order_by="name asc", limit_page_length=len(tax_names),
        )}

    rows = []
    for r in raw_rows:
        snap = quota_map.get(r["pi_name"]) or {}
        available = flt(snap.get("available_amount"), 2)
        if snap.get("is_overclaimed") or available <= 0.01:
            continue
        bill_no = (r.get("bill_no") or "").strip()
        ti = visible_tax.get(snap.get("tax_invoice"))
        resolved_type = _normalize_pi_invoice_type({
            "tax_invoice_type": ti.get("invoice_type") if ti else "",
            "custom_invoice_type": r.get("invoice_type") or "",
            "bill_no": bill_no,
            "supplier": r.get("supplier"),
            "supplier_name": r.get("supplier_name"),
        })
        display_bill_no = (
            "无发票"
            if (resolved_type in ("无发票", "无票", "未开票") or _is_reimbursement_bill_no(bill_no) or not bill_no)
            else bill_no
        )
        occupancies = snap.get("occupancies") or []
        net_amt = flt(ti.amount_without_tax, 2) if ti and flt(ti.amount_without_tax) > 0 else flt(r.get("net_total"), 2)
        tax_amt = flt(ti.tax_amount, 2) if ti else flt(r.get("total_taxes_and_charges"), 2)
        owner_raw = str(r.get("owner") or "").strip()
        owner_full = str(r.get("owner_full_name") or "").strip()
        if owner_raw.lower() == "administrator" or owner_full.lower() == "administrator":
            owner_display = "系统管理员"
        elif owner_full and "@" not in owner_full:
            owner_display = owner_full
        elif owner_raw:
            owner_display = owner_raw.split("@")[0]
        else:
            owner_display = "-"
        creation_ts = str(r.get("creation_dt") or "")[:16]
        entry_date = (creation_ts[:10] if creation_ts else "") or str(r.get("posting_date") or "")
        rows.append({
            "pi_name": r["pi_name"],
            "company": r["company"],
            "supplier": r["supplier"],
            "supplier_name": r["supplier_name"] or r["supplier"],
            "bill_no": display_bill_no,
            "bill_date": str(r["bill_date"] or r["posting_date"] or ""),
            "posting_date": str(r["posting_date"] or ""),
            "entry_date": entry_date,
            "creation_time": creation_ts,
            "owner": owner_raw,
            "owner_name": owner_display,
            "biz_mode": str(r.get("custom_biz_mode") or "").strip(),
            "invoice_type": resolved_type or r["invoice_type"],
            "item_summary": (r["item_summary"] or r["custom_doc_details"] or "-"),
            "net_total": net_amt,
            "tax_amount": tax_amt,
            "grand_total": flt(r["grand_total"], 2),
            "occupied_amount": flt(snap.get("occupied_amount", 0.0), 2),
            "available_amount": available,
            "linked_rr_names": [o["rr_name"] for o in occupancies if o.get("rr_name")],
            "tax_invoice_no": ti.name if ti else "",
            "invoice_pdf": (ti.invoice_pdf or "") if ti else "",
        })

    return {"company": company, "count": len(rows), "rows": rows}


@frappe.whitelist(methods=["GET", "POST"])
def get_purchase_invoice_cards_for_settlement(
    company: str,
    purchase_invoice_names: str | list | None = None,
) -> dict:
    """Build Settlement Modal card payloads for selected submitted Purchase Invoices."""
    assert_page_access("reimbursement-picker", "read")
    assert_doctype_permission("Purchase Invoice", "read")
    assert_company_access(company)
    pi_names = _parse_str_list_arg(purchase_invoice_names)
    if not pi_names:
        frappe.throw(_("请先选择至少一张待整算的采购发票。"))

    quota_map = get_purchase_invoices_quota_map(pi_names)
    cards = []
    for pi_name in pi_names:
        if not frappe.db.exists("Purchase Invoice", pi_name):
            frappe.throw(_("采购发票【{0}】不存在。").format(pi_name))
        pi_doc = frappe.get_doc("Purchase Invoice", pi_name)
        pi_doc.check_permission("read")
        if pi_doc.company != company:
            frappe.throw(_("采购发票【{0}】属于【{1}】，与当前整算公司【{2}】不一致。").format(
                pi_doc.name, pi_doc.company, company
            ))
        if int(pi_doc.docstatus or 0) != 1:
            frappe.throw(_("采购发票【{0}】尚未提交生效，无法导入整算单。").format(pi_doc.name))
        cards.append(_build_settlement_card_from_purchase_invoice(pi_doc, snapshot=quota_map.get(pi_doc.name)))

    return {"company": company, "cards": cards}
