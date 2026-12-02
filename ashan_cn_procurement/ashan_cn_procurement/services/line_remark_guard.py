# -*- coding: utf-8 -*-
"""明细行备注守卫：备注是必填项，任何单据都不允许失去备注。

规则（用户明令，2026-11-29）：
1. 明细行 `custom_line_remark`（备注）永远不允许为空；
2. 源单没填备注时，依次回退到「明细说明 description」→「物料名称 item_name」→「单据 remarks」；
3. 全部为空则直接报错拦单，禁止用 "-"、"无" 之类占位符糊过去。

覆盖单据：采购申请、采购订单、采购入库、采购发票、整算单。
"""

import frappe
from frappe import _

REMARK_FIELD = "custom_line_remark"

# 单据级备注回退顺序（子表字段名在各单据里不完全一致）
FALLBACK_CHAIN = ("description", "item_name")


def _doc_remark(doc):
    """单据级备注，兜底用。"""
    for fieldname in ("remarks", "custom_备注", "custom_明细摘要"):
        try:
            value = (doc.get(fieldname) or "").strip()
        except Exception:
            value = ""
        if value:
            return value
    return ""


def ensure_line_remarks(doc, method=None):
    """保证每条明细都有备注；缺失时用真实内容回填，实在没有就拦单。"""
    rows = doc.get("items") or []
    if not rows:
        return

    meta = frappe.get_meta(doc.doctype)
    if not meta.has_field(REMARK_FIELD):
        child_meta = None
        for row in rows:
            child_meta = frappe.get_meta(row.doctype)
            break
        if not child_meta or not child_meta.has_field(REMARK_FIELD):
            return

    doc_level = _doc_remark(doc)
    for row in rows:
        current = (row.get(REMARK_FIELD) or "").strip()
        if current:
            continue

        replacement = ""
        for fieldname in FALLBACK_CHAIN:
            candidate = (row.get(fieldname) or "").strip()
            if candidate:
                replacement = candidate
                break
        if not replacement:
            replacement = doc_level

        if not replacement:
            frappe.throw(
                _("第 {0} 行【{1}】没有备注，且无法从规格型号/物料名称推断。备注是必填项，请补全后再保存。").format(
                    row.get("idx") or "?", row.get("item_code") or row.get("item_name") or "-"
                ),
                title=_("备注不能为空"),
            )

        row.set(REMARK_FIELD, replacement)
