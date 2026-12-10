# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from frappe.model.document import Document
import frappe
from ashan_cn_procurement.services.tax_invoice_validation import (
	get_buyer_validation_error,
	normalize_buyer_name,
)

class TaxInvoiceSettings(Document):
	def validate(self):
		"""Allow mappings only for the two approved tax-invoice buyer entities."""
		seen_buyer_names = set()
		for mapping in self.get("company_mappings") or []:
			buyer_name = normalize_buyer_name(mapping.buyer_name)
			buyer_error = get_buyer_validation_error(buyer_name)
			if buyer_error:
				frappe.throw(f"公司识别规则无效：{buyer_error}")
			if buyer_name in seen_buyer_names:
				frappe.throw(f"购买方“{buyer_name}”只能配置一条公司识别规则。")
			seen_buyer_names.add(buyer_name)
			mapping.buyer_name = buyer_name

		seen_fuel_keys = set()
		for mapping in self.get("fuel_mappings") or []:
			fuel_type = (mapping.fuel_type or "").strip()
			fuel_grade = str(mapping.fuel_grade or "").translate(str.maketrans("０１２３４５６７８９－", "0123456789-")).replace("号", "").replace("#", "").strip().upper()
			if not fuel_grade:
				frappe.throw(f"成品油映射“{fuel_type}”必须填写油号。")
			mapping.fuel_grade = fuel_grade
			key = (fuel_type, fuel_grade)
			if key in seen_fuel_keys:
				frappe.throw(f"成品油映射“{fuel_type} {fuel_grade}#”重复配置。")
			seen_fuel_keys.add(key)
			if not mapping.item_code or not frappe.db.exists("Item", mapping.item_code):
				frappe.throw(f"成品油映射“{fuel_type} {fuel_grade}#”的物料号不存在：{mapping.item_code or '空'}")
			item = frappe.get_cached_doc("Item", mapping.item_code)
			if item.disabled:
				frappe.throw(f"成品油映射物料已停用：{mapping.item_code}")
			if item.stock_uom != mapping.uom:
				frappe.throw(f"成品油映射单位不一致：{mapping.item_code} 的库存单位为 {item.stock_uom}，配置为 {mapping.uom}。")
			if item.stock_uom != "升" or int(item.is_stock_item or 0):
				frappe.throw(f"成品油映射物料必须为非库存升制物料：{mapping.item_code}")
			mapping.item_name = item.item_name
			mapping.spec_model = (mapping.spec_model or "").strip() or f"{fuel_grade}#"
