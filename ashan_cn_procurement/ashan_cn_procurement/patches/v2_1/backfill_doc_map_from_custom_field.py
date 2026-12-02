# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt
"""把历史单据上已有的 custom_v15_voucher_no 全部登记进 Ashan Doc Map。

背景：同步引擎过去只把对应关系写进单据字段，无法集中查看、无法删除、
也无法回答"这个映射是什么时候、为什么建立的"。本补丁把存量关系一次性
搬进登记表，并为每条写入 Create 日志。

幂等：重复执行只会命中 Unchanged，不会产生重复日志。
"""

import frappe

from ashan_cn_procurement.services.doc_mapping_service import (
	SYNCED_DOCTYPES,
	backfill_from_custom_field,
)


def execute():
	if not frappe.db.table_exists("Ashan Doc Map"):
		frappe.logger("doc_mapping").info(
			"Ashan Doc Map 表尚未建立，跳过本次回填（由 after_migrate 钩子兜底）"
		)
		return

	report = backfill_from_custom_field(dry_run=0, doctypes=list(SYNCED_DOCTYPES))
	frappe.logger("doc_mapping").info(f"doc map backfill: {report}")
	print(f"[doc_map backfill] {report}")
