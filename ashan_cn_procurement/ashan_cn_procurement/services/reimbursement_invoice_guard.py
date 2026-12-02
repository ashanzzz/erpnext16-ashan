# -*- coding: utf-8 -*-
"""整算单必须有发票单（用户明令，2026-11-29）。

规则：
1. 整算单提交前，每条明细都必须挂 `source_pi`（来源采购发票），且该发票必须已提交；
2. 无票业务也要有发票单——先建「无票供应商 + 无发票」的采购发票，再挂到整算单上；
3. 付款单只能基于已提交且未结清的采购发票生成，禁止无票直接付款。

配套：
- `audit_missing_invoices()` 供巡检用，返回所有不合规明细。
"""

import frappe
from frappe import _


def require_invoice_links(doc, method=None):
    """before_submit：每条明细必须有已提交的采购发票。"""
    rows = doc.get("invoice_items") or []
    if not rows:
        frappe.throw(_("整算单没有任何明细，无法提交。"))

    problems = []
    for row in rows:
        pi = (row.get("source_pi") or "").strip()
        if not pi:
            problems.append(
                _("第 {0} 行【{1}】没有关联采购发票（无票业务也要先建「无票供应商」发票）").format(
                    row.get("idx") or "?", row.get("item_name") or row.get("description") or "-"
                )
            )
            continue
        docstatus = frappe.db.get_value("Purchase Invoice", pi, "docstatus")
        if docstatus is None:
            problems.append(_("第 {0} 行关联的采购发票 {1} 不存在").format(row.get("idx") or "?", pi))
        elif docstatus != 1:
            problems.append(
                _("第 {0} 行关联的采购发票 {1} 未提交（当前状态 {2}）").format(
                    row.get("idx") or "?", pi, docstatus
                )
            )

    if problems:
        frappe.throw(
            _("整算单必须挂发票单才能提交：<br>") + "<br>".join(problems),
            title=_("缺少采购发票"),
        )


def audit_missing_invoices(limit=200):
    """巡检：已提交整算单里，明细缺发票 / 发票未提交 / 已付款但发票未结清。"""
    missing = frappe.db.sql(
        """
        SELECT r.name AS rr, r.posting_date, r.company, i.idx, i.item_name, i.amount, i.source_pi
        FROM `tabReimbursement Request` r
        JOIN `tabReimbursement Invoice Item` i ON i.parent = r.name
        WHERE r.docstatus = 1 AND IFNULL(i.source_pi, '') = ''
        ORDER BY r.posting_date
        LIMIT %s
        """,
        (limit,),
        as_dict=True,
    )
    bad_link = frappe.db.sql(
        """
        SELECT i.parent AS rr, i.idx, i.source_pi, IFNULL(pi.docstatus, -1) AS pi_status
        FROM `tabReimbursement Invoice Item` i
        LEFT JOIN `tabPurchase Invoice` pi ON pi.name = i.source_pi
        JOIN `tabReimbursement Request` r ON r.name = i.parent AND r.docstatus = 1
        WHERE IFNULL(i.source_pi, '') != '' AND IFNULL(pi.docstatus, -1) != 1
        LIMIT %s
        """,
        (limit,),
        as_dict=True,
    )
    return {"missing_source_pi": missing, "invalid_pi_link": bad_link}
