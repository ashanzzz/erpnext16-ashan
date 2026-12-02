# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt
"""采购申请（Material Request）被发票覆盖的登记与释放。

## 为什么需要它

采购申请的"待下单量"原来只减 `ordered_qty`，而 `ordered_qty` 只有在
"采购订单→采购入库"标准链路里才会被回写。祺富大量使用**报销直通**
（只录发票 + 入库，不建采购订单），于是：

1. 发票已经入账、货也已经入库；
2. 采购申请仍然显示"待下单"；
3. 有人在采购中心点"转订单"，又生成一张重复的采购订单。

CG-00012 / RK-00044 就是这么产生的。本模块把"发票已经覆盖了这条申请"
显式登记到明细上，采购中心按
`stock_qty - ordered_qty - custom_invoice_covered_qty` 判断剩余量，
从源头堵住重复建单。

## 口径约定

- 覆盖量按 **库存单位（stock UOM）** 记账，与 `stock_qty` / `ordered_qty` 同口径。
- 只处理 **没有 purchase_order 的行**；有 PO 的行由 ERPNext 标准逻辑回写
  `ordered_qty`，这里不重复冲抵。
- 冲抵顺序 **FIFO**：按申请单日期、单号、行号升序，先申请先覆盖。
  顺序固定可复现，不做智能匹配，避免同一笔发票在不同时间落到不同申请上。
"""

import frappe
from frappe.utils import flt

MR_ITEM = "Material Request Item"
COVERED_QTY_FIELD = "custom_invoice_covered_qty"
COVERED_BY_FIELD = "custom_invoice_covered_by"
EPS = 0.0001


def _parse_entries(raw: str) -> dict:
	"""把 `FP-00098=6.0;FP-00102=0.5` 解析成 {name: qty}。"""
	out = {}
	for part in (raw or "").split(";"):
		part = part.strip()
		if not part or "=" not in part:
			continue
		name, _, qty = part.partition("=")
		out[name.strip()] = flt(qty)
	return out


def _dump_entries(entries: dict) -> str:
	return ";".join(f"{k}={flt(v, 4)}" for k, v in entries.items() if flt(v) > EPS)


def _open_mr_items(company: str, item_code: str) -> list[dict]:
	"""取该公司该物料所有仍未满足的采购申请明细，FIFO 排序。"""
	return frappe.db.sql(
		f"""
		SELECT
			mri.name,
			mri.parent AS mr_name,
			mri.idx,
			COALESCE(mri.stock_qty, 0) AS stock_qty,
			COALESCE(mri.ordered_qty, 0) AS ordered_qty,
			COALESCE(mri.{COVERED_QTY_FIELD}, 0) AS covered_qty,
			COALESCE(mri.{COVERED_BY_FIELD}, '') AS covered_by,
			mr.transaction_date
		FROM `tabMaterial Request Item` mri
		INNER JOIN `tabMaterial Request` mr ON mr.name = mri.parent
		WHERE mr.docstatus = 1
			AND mr.material_request_type = 'Purchase'
			AND mr.company = %(company)s
			AND mri.item_code = %(item_code)s
			AND (
				COALESCE(mri.stock_qty, 0)
				- COALESCE(mri.ordered_qty, 0)
				- COALESCE(mri.{COVERED_QTY_FIELD}, 0)
			) > %(eps)s
		ORDER BY mr.transaction_date ASC, mr.name ASC, mri.idx ASC
		""",
		{"company": company, "item_code": item_code, "eps": EPS},
		as_dict=True,
	)


def plan_coverage(purchase_invoice: str, company: str | None = None) -> list[dict]:
	"""计算一张采购发票会覆盖哪些申请明细（只算不写）。"""
	doc = frappe.get_doc("Purchase Invoice", purchase_invoice)
	company = company or doc.company
	plan = []

	for row in doc.items:
		if row.get("purchase_order"):
			continue
		need = flt(row.get("stock_qty") or row.qty)
		if need <= EPS:
			continue

		for mri in _open_mr_items(company, row.item_code):
			if need <= EPS:
				break
			gap = flt(mri.stock_qty) - flt(mri.ordered_qty) - flt(mri.covered_qty)
			if gap <= EPS:
				continue
			take = min(gap, need)
			plan.append(
				{
					"mri_name": mri.name,
					"mr_name": mri.mr_name,
					"item_code": row.item_code,
					"item_name": row.item_name,
					"take_qty": flt(take, 4),
					"open_qty": flt(gap, 4),
					"invoice": doc.name,
					"invoice_row": row.name,
				}
			)
			need -= take
			# 同一张发票的同一行不会再落到更晚的申请上
			mri["covered_qty"] = flt(mri.covered_qty) + take

	return plan


def apply_coverage(purchase_invoice: str) -> dict:
	"""把 plan 落库，并重算受影响申请的待办缓存。"""
	plan = plan_coverage(purchase_invoice)
	touched_mrs = set()

	for row in plan:
		entries = _parse_entries(frappe.db.get_value(MR_ITEM, row["mri_name"], COVERED_BY_FIELD))
		entries[row["invoice"]] = flt(entries.get(row["invoice"])) + row["take_qty"]
		new_qty = flt(frappe.db.get_value(MR_ITEM, row["mri_name"], COVERED_QTY_FIELD)) + row["take_qty"]
		frappe.db.set_value(
			MR_ITEM,
			row["mri_name"],
			{COVERED_QTY_FIELD: flt(new_qty, 4), COVERED_BY_FIELD: _dump_entries(entries)},
			update_modified=False,
		)
		touched_mrs.add(row["mr_name"])

	from ashan_cn_procurement.services.procurement_picker_service import compute_mr_pending_cache

	for mr_name in touched_mrs:
		compute_mr_pending_cache(mr_name)

	return {"invoice": purchase_invoice, "rows": len(plan), "material_requests": sorted(touched_mrs)}


def release_coverage(purchase_invoice: str) -> dict:
	"""发票取消时，把它贡献的覆盖量全部退回。"""
	rows = frappe.db.sql(
		f"""
		SELECT name, parent, {COVERED_QTY_FIELD} AS covered_qty, {COVERED_BY_FIELD} AS covered_by
		FROM `tabMaterial Request Item`
		WHERE {COVERED_BY_FIELD} LIKE %(pat)s
		""",
		{"pat": f"%{purchase_invoice}%"},
		as_dict=True,
	)

	from ashan_cn_procurement.services.procurement_picker_service import compute_mr_pending_cache

	touched_mrs = set()
	for row in rows:
		entries = _parse_entries(row.covered_by)
		back = flt(entries.pop(purchase_invoice, 0))
		if back <= EPS:
			continue
		frappe.db.set_value(
			MR_ITEM,
			row.name,
			{
				COVERED_QTY_FIELD: max(flt(row.covered_qty) - back, 0.0),
				COVERED_BY_FIELD: _dump_entries(entries),
			},
			update_modified=False,
		)
		touched_mrs.add(row.parent)

	for mr_name in touched_mrs:
		compute_mr_pending_cache(mr_name)

	return {"invoice": purchase_invoice, "released_rows": len(rows), "material_requests": sorted(touched_mrs)}


def on_purchase_invoice_submit(doc, method=None):
	if doc.get("is_return"):
		return
	if not frappe.db.has_column(MR_ITEM, COVERED_QTY_FIELD):
		return
	try:
		result = apply_coverage(doc.name)
		if result["rows"]:
			frappe.logger("mr_invoice_coverage").info(f"covered: {result}")
	except Exception:
		frappe.logger("mr_invoice_coverage").error(
			f"coverage failed for {doc.name}", exc_info=True
		)


def on_purchase_invoice_cancel(doc, method=None):
	if not frappe.db.has_column(MR_ITEM, COVERED_QTY_FIELD):
		return
	try:
		result = release_coverage(doc.name)
		if result["released_rows"]:
			frappe.logger("mr_invoice_coverage").info(f"released: {result}")
	except Exception:
		frappe.logger("mr_invoice_coverage").error(
			f"release failed for {doc.name}", exc_info=True
		)


@frappe.whitelist()
def preview_backfill(dry_run: int = 1, limit: int = 200) -> dict:
	"""给历史"只录发票不建订单"的报销补登记覆盖量。

	dry_run=1 只出清单；dry_run=0 才落库。清单里每行都能追到具体发票与申请。
	"""
	rows = frappe.db.sql(
		"""
		SELECT pi.name AS invoice, pi.posting_date, pi.company
		FROM `tabPurchase Invoice` pi
		WHERE pi.docstatus = 1
			AND pi.is_return = 0
			AND NOT EXISTS (
				SELECT 1 FROM `tabPurchase Invoice Item` pii
				WHERE pii.parent = pi.name AND IFNULL(pii.purchase_order, '') != ''
			)
		ORDER BY pi.posting_date ASC, pi.name ASC
		LIMIT %(limit)s
		""",
		{"limit": int(limit)},
		as_dict=True,
	)

	out = []
	for r in rows:
		try:
			plan = plan_coverage(r.invoice, r.company)
		except Exception as exc:  # 单张失败不影响整体
			out.append({"invoice": r.invoice, "error": str(exc)[:200]})
			continue
		if plan:
			out.append(
				{
					"invoice": r.invoice,
					"posting_date": str(r.posting_date),
					"rows": [
						{
							"mr_name": p["mr_name"],
							"item_code": p["item_code"],
							"take_qty": p["take_qty"],
							"open_qty": p["open_qty"],
						}
						for p in plan
					],
				}
			)

	if not int(dry_run):
		applied = [apply_coverage(item["invoice"]) for item in out if "invoice" in item]

		return {"dry_run": 0, "candidates": len(out), "applied": applied}

	return {"dry_run": 1, "candidates": len(out), "plan": out}
