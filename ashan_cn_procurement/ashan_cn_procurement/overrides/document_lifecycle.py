# -*- coding: utf-8 -*-
"""
ERPNext 16 Document Lifecycle & Deletion Audit Guard
Enforces:
1. Draft documents (docstatus=0) can be modified and deleted freely by authorized users.
2. Submitted/cancelled documents (docstatus in (1, 2)) cannot be deleted unless:
   - the user holds explicit `delete` permission on the document, AND
   - there are no active downstream linked documents (docstatus < 2).
3. Every permitted deletion of a submitted/cancelled document records a traceable
   audit row in `Ashan Doc Map Log` (`action="Remove"`).
"""

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.utils import cint, flt, now_datetime


def _sql_has_links(query: str, params: tuple) -> list[str]:
    try:
        return [str(x) for x in frappe.db.sql_list(query, params) if x]
    except Exception:
        return []


def find_active_downstream_links(doctype: str, name: str) -> list[str]:
    """Return active (docstatus < 2) downstream linked document labels for one doc."""
    if not doctype or not name:
        return []

    links: list[str] = []

    if doctype == "Material Request":
        checks = (
            ("采购订单", """
                SELECT DISTINCT poi.parent FROM `tabPurchase Order Item` poi
                INNER JOIN `tabPurchase Order` po ON po.name = poi.parent
                WHERE poi.material_request = %s AND po.docstatus < 2
            """),
            ("询价单", """
                SELECT DISTINCT rfqi.parent FROM `tabRequest for Quotation Item` rfqi
                INNER JOIN `tabRequest for Quotation` rfq ON rfq.name = rfqi.parent
                WHERE rfqi.material_request = %s AND rfq.docstatus < 2
            """),
            ("供应商报价单", """
                SELECT DISTINCT sqi.parent FROM `tabSupplier Quotation Item` sqi
                INNER JOIN `tabSupplier Quotation` sq ON sq.name = sqi.parent
                WHERE sqi.material_request = %s AND sq.docstatus < 2
            """),
            ("库存出入库单", """
                SELECT DISTINCT sed.parent FROM `tabStock Entry Detail` sed
                INNER JOIN `tabStock Entry` se ON se.name = sed.parent
                WHERE sed.material_request = %s AND se.docstatus < 2
            """),
            ("采购入库单", """
                SELECT DISTINCT pri.parent FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
                WHERE pri.material_request = %s AND pr.docstatus < 2
            """),
        )
        for label, sql in checks:
            found = _sql_has_links(sql, (name,))
            if found:
                links.append(f"{label}: {', '.join(found)}")

    elif doctype == "Purchase Order":
        for label, sql in (
            ("采购入库单", """
                SELECT DISTINCT pri.parent FROM `tabPurchase Receipt Item` pri
                INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
                WHERE pri.purchase_order = %s AND pr.docstatus < 2
            """),
            ("采购发票", """
                SELECT DISTINCT pii.parent FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_order = %s AND pi.docstatus < 2
            """),
            ("付款凭单", """
                SELECT DISTINCT per.parent FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Purchase Order'
                  AND per.reference_name = %s AND pe.docstatus < 2
            """),
        ):
            found = _sql_has_links(sql, (name,))
            if found:
                links.append(f"{label}: {', '.join(found)}")

    elif doctype == "Purchase Receipt":
        for label, sql in (
            ("采购发票", """
                SELECT DISTINCT pii.parent FROM `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
                WHERE pii.purchase_receipt = %s AND pi.docstatus < 2
            """),
            ("采购退货单", """
                SELECT name FROM `tabPurchase Receipt`
                WHERE is_return = 1 AND return_against = %s AND docstatus < 2
            """),
        ):
            found = _sql_has_links(sql, (name,))
            if found:
                links.append(f"{label}: {', '.join(found)}")

    elif doctype == "Purchase Invoice":
        for label, sql in (
            ("整算/报销单", """
                SELECT DISTINCT rii.parent FROM `tabReimbursement Invoice Item` rii
                INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
                WHERE rii.source_pi = %s AND rr.docstatus < 2
            """),
            ("付款凭单", """
                SELECT DISTINCT per.parent FROM `tabPayment Entry Reference` per
                INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
                WHERE per.reference_doctype = 'Purchase Invoice'
                  AND per.reference_name = %s AND pe.docstatus < 2
            """),
            ("红字采购发票", """
                SELECT name FROM `tabPurchase Invoice`
                WHERE is_return = 1 AND return_against = %s AND docstatus < 2
            """),
        ):
            found = _sql_has_links(sql, (name,))
            if found:
                links.append(f"{label}: {', '.join(found)}")

    elif doctype == "Reimbursement Request":
        found = _sql_has_links("""
            SELECT DISTINCT per.parent FROM `tabPayment Entry Reference` per
            INNER JOIN `tabPayment Entry` pe ON pe.name = per.parent
            WHERE per.reference_doctype = 'Reimbursement Request'
              AND per.reference_name = %s AND pe.docstatus < 2
        """, (name,))
        if found:
            links.append(f"付款凭单: {', '.join(found)}")

    return links


def record_document_deletion_audit(doc, reason: str = "") -> None:
    """Persist an immutable deletion trace record in Ashan Doc Map Log."""
    if getattr(doc, "flags", None) and getattr(doc.flags, "_deletion_audit_recorded", False):
        return
    if not frappe.db.exists("DocType", "Ashan Doc Map Log"):
        return

    amount = flt(
        doc.get("grand_total")
        or doc.get("total_amount")
        or doc.get("paid_amount")
        or doc.get("total_debit")
        or doc.get("total")
        or 0.0,
        2,
    )
    payload = {
        "company": doc.get("company") or "",
        "docstatus": cint(doc.get("docstatus")),
        "owner": doc.get("owner") or "",
        "date": str(doc.get("posting_date") or doc.get("transaction_date") or "")[:10],
        "supplier": doc.get("supplier") or doc.get("party_name") or "",
        "amount": amount,
        "title": str(doc.get("title") or doc.get("remarks") or "")[:80],
    }
    if reason:
        payload["reason"] = str(reason)[:120]

    detail_json = json.dumps(payload, ensure_ascii=False)
    if len(detail_json) > 480:
        detail_json = detail_json[:477] + "..."

    log_doc = frappe.get_doc({
        "doctype": "Ashan Doc Map Log",
        "doc_key": f"DEL:{doc.doctype}:{doc.name}",
        "target_doctype": doc.doctype,
        "v16_name": doc.name,
        "action": "Remove",
        "actor": frappe.session.user or "Administrator",
        "at": now_datetime(),
        "detail": detail_json,
    })
    # AI-GOVERNANCE-EXCEPTION: ignore_permissions Deletion audit log written automatically after verified delete permission on target document
    log_doc.insert(ignore_permissions=True)
    if getattr(doc, "flags", None) is not None:
        doc.flags._deletion_audit_recorded = True


def prevent_submitted_or_cancelled_doc_deletion(doc, method=None):
    """Allow physical deletion of submitted/cancelled docs only with explicit delete permission and zero downstream links."""
    if cint(doc.docstatus) == 0:
        return

    if cint(doc.docstatus) in (1, 2):
        has_delete_perm = (
            frappe.session.user == "Administrator"
            or frappe.has_permission(doc.doctype, "delete", doc)
        )
        if not has_delete_perm:
            status_name = _("已提交") if cint(doc.docstatus) == 1 else _("已作废")
            frappe.throw(
                _(
                    "【安全审计拦截】禁止删除{0}单据【{1}】！"
                    "仅在权限中心拥有该单据「删除」权限且不存在下级关联单据时方可执行物理删除；"
                    "如需改单，请在无下级单据时使用【修改/修订】。"
                ).format(status_name, doc.name),
                frappe.PermissionError,
                title=_("禁止物理删除"),
            )

        downstream = find_active_downstream_links(doc.doctype, doc.name)
        if downstream:
            frappe.throw(
                _(
                    "【下级单据拦截】单据【{0}】仍存在关联下级单据（{1}），"
                    "请先处理或删除下级单据后再执行删除。"
                ).format(doc.name, "；".join(downstream)),
                title=_("存在下级单据"),
            )

        reason = getattr(getattr(doc, "flags", None), "_deletion_reason", "") or ""
        record_document_deletion_audit(doc, reason=reason)
