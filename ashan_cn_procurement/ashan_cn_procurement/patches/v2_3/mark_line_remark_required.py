# -*- coding: utf-8 -*-
"""把各单据明细行的「备注」字段设为必填（用户明令：备注是必填项，不允许丢失）。

只改 Custom Field 的 reqd 标记；实际空值回填由
`ashan_cn_procurement.services.line_remark_guard.ensure_line_remarks` 在 validate 阶段完成，
因此设成必填不会把正常录入卡死，反而能在 UI 上显示必填星号。
"""

import frappe

TARGETS = (
    "Material Request Item-custom_line_remark",
    "Purchase Order Item-custom_line_remark",
    "Purchase Receipt Item-custom_line_remark",
    "Purchase Invoice Item-custom_line_remark",
)


def execute():
    for name in TARGETS:
        if not frappe.db.exists("Custom Field", name):
            continue
        if frappe.db.get_value("Custom Field", name, "reqd"):
            continue
        frappe.db.set_value("Custom Field", name, "reqd", 1, update_modified=False)

    frappe.clear_cache()
