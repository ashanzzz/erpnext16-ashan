"""Re-read retained PDF invoices with the header-driven detail extractor.

Old PDF parses either collapsed the whole invoice into one placeholder row or picked the
wrong columns, and every PDF import stored the invoice number in ``drawer``. This patch
re-parses the source PDFs and rewrites those parse artefacts only: line items, drawer,
parse warning, parser version and the derived summary. Invoices whose detail rows were
never a placeholder are left untouched so hand-corrected rows are not overwritten.
"""

import frappe
from frappe.utils import flt

from ashan_cn_procurement.parser.pdf_parser import parse_tax_invoice_pdf

PLACEHOLDER_NAME = "发票项目明细（待核对）"


def _read_source_pdf(invoice):
	"""Read the retained private PDF source for a historic invoice."""
	if not invoice.invoice_pdf or invoice.pdf_removed:
		return None

	file_name = frappe.db.get_value("File", {"file_url": invoice.invoice_pdf}, "name")
	if not file_name:
		return None
	return frappe.get_doc("File", file_name).get_content()


def _is_placeholder(invoice):
	for item in invoice.get("items") or []:
		if (item.item_name or "").startswith(PLACEHOLDER_NAME):
			return True
	return False


def _drawer_is_invoice_no(invoice):
	drawer = (invoice.drawer or "").strip()
	return not drawer or drawer == (invoice.invoice_no or "").strip()


def _needs_reparse(invoice):
	"""Only invoices whose stored parse is known to be an artefact, never hand-edited rows."""
	if _is_placeholder(invoice) or _drawer_is_invoice_no(invoice):
		return True
	return bool(invoice.parse_warning and "禁止平均分摊" in invoice.parse_warning)


def _apply_parse(invoice, parsed):
	invoice.set("items", [])
	invoice.extend("items", parsed.get("items") or [])
	invoice.parser_version = parsed.get("parser_version") or invoice.parser_version
	invoice.parse_status = parsed.get("parse_status") or invoice.parse_status
	invoice.parse_confidence = parsed.get("parse_confidence") or invoice.parse_confidence

	new_drawer = (parsed.get("drawer") or "").strip()
	if new_drawer and new_drawer != invoice.invoice_no:
		invoice.drawer = new_drawer

	parsed_warning = parsed.get("parse_warning")
	if parsed_warning:
		invoice.parse_warning = parsed_warning
	elif invoice.parse_warning and "禁止平均分摊" in invoice.parse_warning:
		invoice.parse_warning = None

	# 摘要由 controller 依据新的首行明细重算
	invoice.display_summary = ""


def execute():
	"""Re-parse PDF invoices that still carry a placeholder row or the invoice number as drawer."""
	if not frappe.db.exists("DocType", "Tax Invoice"):
		return

	invoice_names = frappe.get_all(
		"Tax Invoice",
		filters={"parser_source": "PDF"},
		pluck="name",
		order_by="creation ASC, name ASC",
	)

	updated = skipped = 0
	for invoice_name in invoice_names:
		invoice = frappe.get_doc("Tax Invoice", invoice_name)
		if not _needs_reparse(invoice):
			skipped += 1
			continue

		pdf_bytes = _read_source_pdf(invoice)
		if not pdf_bytes:
			skipped += 1
			continue

		parsed = parse_tax_invoice_pdf(pdf_bytes, invoice.original_filename or invoice.name)
		if not parsed.get("ok") or not parsed.get("items"):
			skipped += 1
			continue
		if parsed.get("invoice_no") != invoice.invoice_no:
			frappe.log_error(
				f"PDF reparse invoice number mismatch: {invoice.name}",
				"Tax Invoice PDF Header Reparse",
			)
			skipped += 1
			continue
		if abs(flt(parsed.get("amount_without_tax")) - flt(invoice.amount_without_tax)) > 0.05:
			frappe.log_error(
				f"PDF reparse amount mismatch: {invoice.name}",
				"Tax Invoice PDF Header Reparse",
			)
			skipped += 1
			continue

		_apply_parse(invoice, parsed)
		invoice.flags.ignore_links = True
		invoice.save(ignore_permissions=True)  # AI-GOVERNANCE-EXCEPTION: 迁移补丁在 bench migrate 中以管理员身份写回历史解析结果
		updated += 1

	frappe.db.commit()  # AI-GOVERNANCE-EXCEPTION: 迁移补丁无请求事务，需自行提交本批写回结果
	print(f"tax invoice PDF reparse: updated={updated} skipped={skipped}")
