# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt
"""无票入库单的行税率归一化。

## 问题

入库单的明细行会带上 `custom_tax_rate = 13`，但 `custom_tax_amount = 0`、
`custom_gross_amount = 0`，打印出来就是：

    数量 1  单价 7,800.00  金额 7,800.00  税率 13%  税额 0.00  价税合计 7,800.00

税率写 13% 却一分税没有，字段自相矛盾。根源是同步/报销建单时只复制了税率，
没有计算税额与价税合计，而服务端此前没有任何归一化逻辑（只有前端 JS 联动）。

## 规则

**无票单据**（`custom_no_invoice_supplier = 1`，或已关联的采购发票是「无发票」）：

- `custom_tax_rate = 0`
- `custom_tax_amount = 0`
- `custom_gross_rate = rate`
- `custom_gross_amount = amount`

无票意味着没有增值税发票，不可能有可抵扣进项，税率栏显示 13% 是错的。
有票单据不在这里处理——那属于「含税价当净价」的口径问题，需要单独决策。

## 落地方式

- 入库单 `validate`：保存即归一化，新单据不会再出现矛盾；
- 采购发票 `on_submit` / `on_cancel`：报销直通是「先建入库单、后建发票」，
  发票落定后回头把入库单归一化，覆盖 `custom_no_invoice_supplier` 没打勾的情况；
- `repair_no_invoice_tax()`：一次性修历史数据，支持 dry-run。
"""

import frappe
from frappe.utils import cint, flt

NO_INVOICE_TYPE = "无发票"


def is_no_invoice_receipt(doc) -> bool:
	"""判断入库单是否属于无票业务。"""
	if cint(doc.get("custom_no_invoice_supplier")):
		return True
	if cint(doc.get("docstatus")) != 1:
		return False
	return bool(
		frappe.db.sql(
			"""
			SELECT 1
			FROM `tabPurchase Invoice Item` pii
			INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
			WHERE pii.purchase_receipt = %s
				AND pi.docstatus = 1
				AND pi.custom_invoice_type = %s
			LIMIT 1
			""",
			(doc.name, NO_INVOICE_TYPE),
		)
	)


def _target_values(row) -> dict:
	"""无票行应有的税率四件套。"""
	return {
		"custom_tax_rate": 0.0,
		"custom_tax_amount": 0.0,
		"custom_gross_rate": flt(row.get("rate")),
		"custom_gross_amount": flt(row.get("amount")),
	}


def _row_is_dirty(row) -> bool:
	target = _target_values(row)
	return any(abs(flt(row.get(field)) - value) > 0.0001 for field, value in target.items())


def normalize_receipt_taxes(doc, method=None) -> int:
	"""入库单 validate 钩子：无票单据的行税率全部归零。"""
	if not frappe.db.has_column("Purchase Receipt Item", "custom_tax_rate"):
		return 0
	if not is_no_invoice_receipt(doc):
		return 0

	changed = 0
	for row in doc.get("items") or []:
		if not _row_is_dirty(row):
			continue
		for field, value in _target_values(row).items():
			if row.meta.has_field(field):
				row.set(field, value)
		changed += 1
	if changed and doc.meta.has_field("total_taxes_and_charges"):
		doc.total_taxes_and_charges = 0.0
	return changed


def normalize_receipt_by_name(name: str) -> dict:
	"""对已提交的入库单做同样的归一化（直写子表，不触发单据流程）。"""
	if not frappe.db.has_column("Purchase Receipt Item", "custom_tax_rate"):
		return {"receipt": name, "skipped": "字段不存在"}
	if not frappe.db.exists("Purchase Receipt", name):
		return {"receipt": name, "skipped": "单据不存在"}

	rows = frappe.get_all(
		"Purchase Receipt Item",
		filters={"parent": name},
		fields=["name", "rate", "amount", "custom_tax_rate", "custom_tax_amount",
		        "custom_gross_rate", "custom_gross_amount"],
	)
	fixed = 0
	for row in rows:
		if not _row_is_dirty(row):
			continue
		frappe.db.set_value("Purchase Receipt Item", row.name, _target_values(row), update_modified=False)
		fixed += 1
	if fixed:
		frappe.db.set_value(
			"Purchase Receipt", name, "total_taxes_and_charges", 0.0, update_modified=False
		)
	return {"receipt": name, "rows_fixed": fixed}


def on_no_invoice_invoice_change(doc, method=None):
	"""采购发票提交/取消后，把关联入库单的税率对齐。"""
	inv_type = (doc.get("custom_invoice_type") or "").strip()
	if inv_type != NO_INVOICE_TYPE:
		return

	receipts = {
		row.get("purchase_receipt")
		for row in (doc.get("items") or [])
		if row.get("purchase_receipt")
	}
	for name in receipts:
		try:
			result = normalize_receipt_by_name(name)
			if result.get("rows_fixed"):
				frappe.logger("line_tax").info(f"normalized: {result}")
		except Exception:
			frappe.logger("line_tax").error(f"normalize failed for {name}", exc_info=True)


@frappe.whitelist(methods=["POST"])
def repair_no_invoice_tax(dry_run: int = 1) -> dict:
	"""一次性修复历史无票入库单的行税率。

	dry_run=1 只出清单，dry_run=0 才写库。
	"""
	frappe.only_for("System Manager")
	receipts = frappe.get_all(
		"Purchase Receipt",
		filters={"docstatus": 1},
		fields=["name", "posting_date", "company", "grand_total", "custom_no_invoice_supplier"],
		order_by="posting_date asc",
	)

	report = []
	for rec in receipts:
		doc = frappe.get_doc("Purchase Receipt", rec.name)
		if not is_no_invoice_receipt(doc):
			continue
		rows = [r for r in doc.items if _row_is_dirty(r)]
		if not rows:
			continue
		report.append(
			{
				"receipt": rec.name,
				"posting_date": str(rec.posting_date),
				"company": rec.company,
				"grand_total": flt(rec.grand_total),
				"dirty_rows": len(rows),
				"sample": [
					{
						"item": r.item_code,
						"rate": flt(r.rate),
						"tax_rate": flt(r.get("custom_tax_rate")),
						"tax_amount": flt(r.get("custom_tax_amount")),
					}
					for r in rows[:3]
				],
			}
		)

	if cint(dry_run):
		return {
			"dry_run": 1,
			"receipts": len(report),
			"rows": sum(r["dirty_rows"] for r in report),
			"amount": round(sum(r["grand_total"] for r in report), 2),
			"plan": report,
		}

	applied = [normalize_receipt_by_name(r["receipt"]) for r in report]
	return {
		"dry_run": 0,
		"receipts": len(applied),
		"rows_fixed": sum(a.get("rows_fixed", 0) for a in applied),
		"applied": applied,
	}


# ---------------------------------------------------------------------------
# 底账优先：含票单据的税率一律以税局发票底账（Tax Invoice）为准
# ---------------------------------------------------------------------------

TAX_FREE_TOKENS = ("免税", "不征税", "零税率", "未发生销售行为")


def parse_rate_text(text) -> float:
	"""把底账里的税率文本转成百分比数值。`13%` → 13.0，`免税`/空 → 0.0。"""
	raw = (text or "").strip()
	if not raw:
		return 0.0
	if any(token in raw for token in TAX_FREE_TOKENS):
		return 0.0
	cleaned = raw.replace("%", "").replace("％", "").strip()
	try:
		return flt(cleaned)
	except Exception:
		return 0.0


def _ledger_lines(bill_no: str) -> list[dict]:
	"""按票号取底账明细行（有序）。"""
	if not bill_no:
		return []
	rows = frappe.db.sql(
		"""
		SELECT ti.idx, ti.tax_rate_text, ti.tax_amount, ti.amount, ti.line_total
		FROM `tabTax Invoice` t
		INNER JOIN `tabTax Invoice Item` ti ON ti.parent = t.name
		WHERE t.invoice_no = %s
		ORDER BY ti.idx ASC
		""",
		(bill_no,),
		as_dict=True,
	)
	return rows or []


def _allocate_ledger_tax(items: list[dict], ledger: list[dict]) -> list[dict]:
	"""把底账行的税率与税额分配到单据行。

	行数一致时按顺序一一对应；行数不一致时按金额比例分摊税额，税率取底账加权平均。
	"""
	if not ledger:
		return []

	if len(ledger) == len(items):
		out = []
		for row in ledger:
			rate = parse_rate_text(row.get("tax_rate_text"))
			tax = flt(row.get("tax_amount"))
			total = flt(row.get("line_total"))
			# 底账税率文本为空但有税额时，按「税额 / 不含税额」反算，避免出现 0% 却带税额
			if rate <= 0 and tax > 0 and total - tax > 0:
				rate = flt(tax / (total - tax) * 100, 2)
			out.append({"tax_rate": rate, "tax_amount": tax, "line_total": total})
		return out

	total_tax = sum(flt(row.get("tax_amount")) for row in ledger)
	weights = [abs(flt(it.get("amount"))) for it in items]
	total_w = sum(weights) or 1.0
	rate_sum = sum(parse_rate_text(row.get("tax_rate_text")) for row in ledger) / len(ledger)
	return [
		{"tax_rate": flt(rate_sum, 2), "tax_amount": flt(total_tax * w / total_w, 2), "line_total": 0.0}
		for w in weights
	]


def gross_from_ledger(qty, net_amount, tax_amount, ledger_line_total) -> tuple[float, float]:
	"""按底账行价税合计推导 (价税合计, 含税单价)。

	税票上印出的 `line_total` 是真实价税合计，比「净额 ×(1+税率)」更权威：
	税票存在分位抹零时两者会差 1 分，必须以票面为准。底账缺该列（或行数不一致
	走比例分摊）时才回退到「净额 + 税额」。

	历史缺陷：提交时把 `custom_gross_rate/custom_gross_amount` 写成 `rate/amount`
	（本身已是净额），行「价税合计」等于净额，下游按「价税合计」取数的认领、
	付款与打印全部少算一道税。
	"""
	qty = flt(qty) or 1.0
	line_total = flt(ledger_line_total)
	if line_total > 0:
		gross_amount = flt(line_total, 2)
	else:
		gross_amount = flt(flt(net_amount) + flt(tax_amount), 2)
	return gross_amount, flt(gross_amount / qty, 4)


def _apply_to_purchase_invoice(invoice_name: str, dry_run: bool) -> dict:
	doc = frappe.get_doc("Purchase Invoice", invoice_name)
	ledger = _ledger_lines(doc.get("bill_no"))
	if not ledger:
		return {"invoice": invoice_name, "status": "底账未收录", "rows": 0}

	items = [it for it in doc.items]
	alloc = _allocate_ledger_tax(items, ledger)
	if not alloc:
		return {"invoice": invoice_name, "status": "无可用底账行", "rows": 0}

	changes = []
	for item, target in zip(items, alloc):
		rate = flt(target["tax_rate"])
		tax_amount = flt(target["tax_amount"])
		gross_amount, gross_rate = gross_from_ledger(
			item.get("qty"), item.get("amount"), tax_amount, target.get("line_total")
		)
		before = (
			flt(item.get("custom_tax_rate")),
			flt(item.get("custom_tax_amount")),
			flt(item.get("custom_gross_rate")),
			flt(item.get("custom_gross_amount")),
		)
		after = (rate, tax_amount, gross_rate, gross_amount)
		if (
			abs(before[0] - after[0]) < 0.0001
			and abs(before[1] - after[1]) < 0.01
			and abs(before[2] - after[2]) < 0.0001
			and abs(before[3] - after[3]) < 0.01
		):
			continue
		changes.append(
			{
				"item": item.item_code,
				"before": f"{before[0]:g}% / 税额 {before[1]:,.2f} / 价税合计 {before[3]:,.2f}",
				"after": f"{after[0]:g}% / 税额 {after[1]:,.2f} / 价税合计 {after[3]:,.2f}",
			}
		)
		if not dry_run:
			frappe.db.set_value(
				"Purchase Invoice Item",
				item.name,
				{
					"custom_tax_rate": rate,
					"custom_tax_amount": tax_amount,
					"custom_gross_rate": gross_rate,
					"custom_gross_amount": gross_amount,
				},
				update_modified=False,
			)

	return {
		"invoice": invoice_name,
		"bill_no": doc.get("bill_no"),
		"status": "已更新" if changes else "无需变更",
		"rows": len(changes),
		"changes": changes,
	}


def _apply_to_linked_receipts(invoice_name: str, dry_run: bool) -> int:
	"""把发票行的税率税额同步到关联入库单行（同一口径）。"""
	rows = frappe.db.sql(
		"""
		SELECT pii.name pi_item, pii.pr_detail, pii.custom_tax_rate, pii.custom_tax_amount
		FROM `tabPurchase Invoice Item` pii
		WHERE pii.parent = %s AND IFNULL(pii.pr_detail, '') != ''
		""",
		(invoice_name,),
		as_dict=True,
	)
	fixed = 0
	for row in rows:
		pr_item = frappe.db.get_value(
			"Purchase Receipt Item",
			row.pr_detail,
			["qty", "rate", "amount", "custom_tax_rate", "custom_tax_amount",
			 "custom_gross_rate", "custom_gross_amount"],
			as_dict=True,
		)
		if not pr_item:
			continue
		gross_amount, gross_rate = gross_from_ledger(
			pr_item.qty, pr_item.amount, row.custom_tax_amount, 0.0
		)
		same = (
			abs(flt(pr_item.custom_tax_rate) - flt(row.custom_tax_rate)) < 0.0001
			and abs(flt(pr_item.custom_tax_amount) - flt(row.custom_tax_amount)) < 0.01
			and abs(flt(pr_item.custom_gross_rate) - gross_rate) < 0.0001
			and abs(flt(pr_item.custom_gross_amount) - gross_amount) < 0.01
		)
		if same:
			continue
		fixed += 1
		if not dry_run:
			frappe.db.set_value(
				"Purchase Receipt Item",
				row.pr_detail,
				{
					"custom_tax_rate": flt(row.custom_tax_rate),
					"custom_tax_amount": flt(row.custom_tax_amount),
					"custom_gross_rate": gross_rate,
					"custom_gross_amount": gross_amount,
				},
				update_modified=False,
			)
	return fixed


@frappe.whitelist(methods=["POST"])
def apply_ledger_taxes(dry_run: int = 1, limit: int = 500) -> dict:
	"""把含票单据的行税率统一到税局发票底账。

	规则（用户口径）：
	- 无发票单据按税后价处理，税率 0（由 `repair_no_invoice_tax` 负责）；
	- 含发票单据一律以底账（Tax Invoice）为准，底账未收录的保持原值并单独列出。
	"""
	frappe.only_for("System Manager")
	invoices = frappe.db.sql(
		"""
		SELECT name FROM `tabPurchase Invoice`
		WHERE docstatus = 1 AND IFNULL(bill_no, '') != ''
		ORDER BY posting_date ASC, name ASC
		LIMIT %(limit)s
		""",
		{"limit": int(limit)},
		as_dict=True,
	)

	report = []
	receipt_rows = 0
	for rec in invoices:
		result = _apply_to_purchase_invoice(rec.name, bool(cint(dry_run)))
		receipt_rows += _apply_to_linked_receipts(rec.name, bool(cint(dry_run)))
		report.append(result)

	updated = [r for r in report if r.get("rows")]
	missing = [r for r in report if r.get("status") == "底账未收录"]
	return {
		"dry_run": cint(dry_run),
		"invoices": len(report),
		"updated_invoices": len(updated),
		"updated_rows": sum(r["rows"] for r in updated),
		"receipt_rows": receipt_rows,
		"ledger_missing": len(missing),
		"ledger_missing_invoices": [r["invoice"] for r in missing][:50],
		"details": updated[:100],
	}


def on_purchase_invoice_ledger_sync(doc, method=None):
	"""发票提交后：按底账回填本单行税率，并同步到关联入库单。"""
	if cint(doc.docstatus) != 1:
		return
	if not (doc.get("bill_no") or "").strip():
		return
	try:
		result = _apply_to_purchase_invoice(doc.name, dry_run=False)
		if result.get("rows"):
			_apply_to_linked_receipts(doc.name, dry_run=False)
			frappe.logger("line_tax").info(f"ledger tax applied: {doc.name} {result['rows']} rows")
	except Exception:
		frappe.logger("line_tax").error(f"ledger tax failed for {doc.name}", exc_info=True)
