# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt
"""在 Material Request Item 上增加"已被发票覆盖"的两个字段。

采购中心据此把"已经付钱开票、只是没走采购订单"的申请从待下单池里排除，
避免同一笔采购被重复建 PO（CG-00012 事故的根因）。

幂等：已存在则跳过，可反复执行。
"""

import frappe
from frappe.custom.doctype.custom_field.custom_field import create_custom_field

FIELDS = [
	{
		"fieldname": "custom_invoice_covered_qty",
		"label": "已开票覆盖数量",
		"fieldtype": "Float",
		"precision": "4",
		"read_only": 1,
		"no_copy": 1,
		"insert_after": "ordered_qty",
		"description": "报销直通模式下，由采购发票冲抵的库存单位数量。待下单量 = 申请量 - 已下单量 - 本字段。",
	},
	{
		"fieldname": "custom_invoice_covered_by",
		"label": "覆盖凭据",
		"fieldtype": "Small Text",
		"read_only": 1,
		"no_copy": 1,
		"insert_after": "custom_invoice_covered_qty",
		"description": "格式：发票号=数量，多条用分号分隔。取消发票时会按此退回覆盖量。",
	},
]


def execute():
	if not frappe.db.table_exists("Material Request Item"):
		print("[mr_coverage] tabMaterial Request Item 不存在，跳过")
		return

	for spec in FIELDS:
		if frappe.db.exists(
			"Custom Field", {"dt": "Material Request Item", "fieldname": spec["fieldname"]}
		):
			print(f"[mr_coverage] exists: {spec['fieldname']}")
			continue
		create_custom_field("Material Request Item", spec)
		print(f"[mr_coverage] created: {spec['fieldname']}")

	frappe.clear_cache(doctype="Material Request")
