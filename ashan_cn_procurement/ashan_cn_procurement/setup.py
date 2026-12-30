# -*- coding: utf-8 -*-
# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

import frappe
from frappe.permissions import setup_custom_perms
from ashan_cn_procurement.services.authorization_service import (
	MODULE_ACCESS_MODEL,
	ensure_p2p_baseline_permissions,
	resync_all_active_permission_groups,
)

def after_migrate():
	"""
	系统迁移后初始化标准与自定义业务角色，并清理废弃角色
	"""
	create_custom_roles()
	migrate_legacy_module_role_assignments()
	cleanup_deprecated_roles()
	setup_doctype_and_page_permissions()
	ensure_p2p_baseline_permissions()
	setup_material_request_commercial_permlevel()
	setup_procurement_custom_biz_mode()
	setup_vehicle_custom_fields()
	setup_document_details_custom_fields()
	setup_material_request_pending_cache_fields()
	retire_purchase_invoice_items_summary_column()
	optimize_all_list_view_columns()
	setup_default_app_system_settings()
	migrate_property_lease_and_rates()
	cleanup_deprecated_sidebar_items()
	sync_all_workspace_sidebars()
	setup_stock_restricted_custom_fields()
	setup_no_invoice_supplier_and_fields()
	setup_procurement_line_remark_metadata()
	setup_item_chinese_naming_series()
	setup_rate_precision_property_setters()
	backfill_all_document_details()
	backfill_material_request_pending_cache()
	setup_mode_of_payment_defaults()
	setup_default_print_templates()
	try:
		from ashan_cn_procurement.services.doc_mapping_service import after_migrate_backfill
		after_migrate_backfill()
	except Exception:
		frappe.logger("doc_mapping").warning("doc map backfill failed", exc_info=True)

def optimize_all_list_view_columns():
	"""
	通过 Property Setter 优化 5 大单据的列表页列展示，确保【单据明细】(custom_doc_details)
	以适当宽度、显著次序在 List View 中呈现
	"""
	try:
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		# 1. Reimbursement Request
		make_property_setter("Reimbursement Request", "department", "in_list_view", "0", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "company", "in_list_view", "0", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "custom_doc_details", "in_list_view", "1", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "custom_doc_details", "columns", "3", "Int", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "company", "label", "所属公司", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "posting_date", "label", "单据日期", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "outstanding_amount", "label", "待付金额", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "title", "label", "报销标题", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "employee", "label", "报销人", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "employee", "hidden", "0", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Request", "employee_name", "label", "报销人姓名", "Data", for_doctype=False, validate_fields_for_doctype=False)

		# Subtable: Reimbursement Invoice Item
		make_property_setter("Reimbursement Invoice Item", "description", "label", "规格型号", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Invoice Item", "rate", "label", "单价", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Invoice Item", "amount", "label", "金额", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Invoice Item", "invoice_no", "label", "发票号码", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Invoice Item", "source_pi", "label", "来源采购发票", "Data", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Reimbursement Invoice Item", "source_pi_item", "label", "来源发票明细", "Data", for_doctype=False, validate_fields_for_doctype=False)

		# 2. Material Request
		make_property_setter("Material Request", "custom_doc_details", "in_list_view", "1", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Material Request", "custom_doc_details", "columns", "3", "Int", for_doctype=False, validate_fields_for_doctype=False)

		# 3. Purchase Order
		make_property_setter("Purchase Order", "custom_doc_details", "in_list_view", "1", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Purchase Order", "custom_doc_details", "columns", "3", "Int", for_doctype=False, validate_fields_for_doctype=False)

		# 4. Purchase Receipt
		make_property_setter("Purchase Receipt", "custom_doc_details", "in_list_view", "1", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Purchase Receipt", "custom_doc_details", "columns", "3", "Int", for_doctype=False, validate_fields_for_doctype=False)

		# 5. Purchase Invoice
		make_property_setter("Purchase Invoice", "custom_doc_details", "in_list_view", "1", "Check", for_doctype=False, validate_fields_for_doctype=False)
		make_property_setter("Purchase Invoice", "custom_doc_details", "columns", "3", "Int", for_doctype=False, validate_fields_for_doctype=False)

		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").warning(f"Optimize list view columns failed: {e}")


def retire_purchase_invoice_items_summary_column():
	"""Hide the superseded Purchase Invoice summary column without deleting history."""
	try:
		name = "Purchase Invoice-custom_items_summary"
		if not frappe.db.exists("Custom Field", name):
			return

		field = frappe.get_doc("Custom Field", name)
		field.hidden = 1
		field.in_list_view = 0
		field.in_standard_filter = 0
		field.in_global_search = 0
		field.save(ignore_permissions=True)
		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").warning(
			f"Retire Purchase Invoice items summary column failed: {e}"
		)


def setup_procurement_custom_biz_mode():
	"""
	确保采购全流程 5 大单据上的 custom_biz_mode (业务模式) 选项包含最新规范：
	常规采购\n采购申请\n报销\n现金\n现金报销\n报销申请\n自办电汇\n电汇申请\n月结补录
	"""
	options_str = "常规采购\n采购申请\n报销\n现金\n现金报销\n报销申请\n自办电汇\n电汇申请\n月结补录"
	doctypes = [
		"Material Request",
		"Purchase Order",
		"Purchase Receipt",
		"Purchase Invoice",
		"Reimbursement Request",
	]
	for dt in doctypes:
		cf_name = f"{dt}-custom_biz_mode"
		if frappe.db.exists("Custom Field", cf_name):
			cf = frappe.get_doc("Custom Field", cf_name)
			cf.options = options_str
			cf.save(ignore_permissions=True)
		else:
			try:
				from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
				create_custom_fields({
					dt: [{
						"fieldname": "custom_biz_mode",
						"label": "业务模式",
						"fieldtype": "Select",
						"options": options_str,
						"insert_after": "company",
					}]
				}, ignore_validate=True)
			except Exception:
				pass
	frappe.db.commit()


def setup_document_details_custom_fields():
	"""
	为采购申请、采购订单、物资入库、采购发票、报销申请 5 大单据统一添加【单据明细】(custom_doc_details) 自定义字段
	"""
	custom_fields = {
		"Material Request": [
			{
				"fieldname": "custom_doc_details",
				"label": "单据明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 1,
				"in_standard_filter": 1,
				"no_copy": 1,
				"insert_after": "material_request_type",
				"description": "系统根据物料明细子表自动汇总生成"
			}
		],
		"Purchase Order": [
			{
				"fieldname": "custom_doc_details",
				"label": "单据明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 1,
				"in_standard_filter": 1,
				"no_copy": 1,
				"insert_after": "supplier_name",
				"description": "系统根据采购物料明细子表自动汇总生成"
			}
		],
		"Purchase Receipt": [
			{
				"fieldname": "custom_doc_details",
				"label": "单据明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 1,
				"in_standard_filter": 1,
				"no_copy": 1,
				"insert_after": "supplier_name",
				"description": "系统根据入库物资明细子表自动汇总生成"
			}
		],
		"Purchase Invoice": [
			{
				"fieldname": "custom_doc_details",
				"label": "单据明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 1,
				"in_standard_filter": 1,
				"no_copy": 1,
				"insert_after": "supplier_name",
				"description": "系统根据发票物料明细子表自动汇总生成"
			}
		],
		"Reimbursement Request": [
			{
				"fieldname": "custom_doc_details",
				"label": "单据明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 1,
				"in_standard_filter": 1,
				"no_copy": 1,
				"insert_after": "applicant",
				"description": "系统根据发票与报销明细子表自动汇总生成"
			}
		]
	}

	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
	create_custom_fields(custom_fields, ignore_validate=True)
	frappe.db.commit()


def setup_material_request_pending_cache_fields():
	"""
	为采购申请 (Material Request) 添加待采状态物化缓存字段：
	- custom_pending_item_count: 待采物料项数 (Int)
	- custom_pending_qty_total: 待采总数量 (Float, 业务计量单位)
	- custom_pending_doc_details: 待采购明细 (Small Text, 仅包含尚未完全订购的物料及剩余数量)
	用于彻底消除 1000+ 历史单据大宽表扫描延迟，防止已完成历史单据倒灌。
	"""
	custom_fields = {
		"Material Request": [
			{
				"fieldname": "custom_pending_item_count",
				"label": "待采项数",
				"fieldtype": "Int",
				"read_only": 1,
				"in_list_view": 0,
				"in_standard_filter": 0,
				"no_copy": 1,
				"insert_after": "custom_doc_details",
				"description": "系统自动维护的待采项数物化缓存（勿手工修改）"
			},
			{
				"fieldname": "custom_pending_qty_total",
				"label": "待采总量",
				"fieldtype": "Float",
				"read_only": 1,
				"in_list_view": 0,
				"in_standard_filter": 0,
				"no_copy": 1,
				"insert_after": "custom_pending_item_count",
				"description": "系统自动维护的待采总量物化缓存（业务单位，勿手工修改）"
			},
			{
				"fieldname": "custom_pending_doc_details",
				"label": "待采购明细",
				"fieldtype": "Small Text",
				"read_only": 1,
				"in_list_view": 0,
				"in_standard_filter": 0,
				"no_copy": 1,
				"insert_after": "custom_pending_qty_total",
				"description": "系统自动维护的剩余待采购物料明细缓存（仅包含尚未完全订购的物料及剩余数量）"
			}
		]
	}
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
	create_custom_fields(custom_fields, ignore_validate=True)

	try:
		frappe.db.add_index("Material Request", ["company", "docstatus", "custom_pending_item_count"])
	except Exception:
		pass


def setup_stock_restricted_custom_fields():
	"""
	确保采购、库存与物料相关单据（Material Request, Purchase Order, Purchase Receipt, Stock Entry, Delivery Note, Item）具备受限单据自定义字段
	"""
	custom_fields = {
		"Material Request": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "material_request_type",
				"default": "0",
				"description": "勾选后此单据及下游采购单、入库单、发票仅限高权限授权人员可见。"
			}
		],
		"Purchase Order": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "supplier",
				"default": "0",
				"description": "勾选或由受限物料申请流转后，仅限高权限授权人员可见。"
			}
		],
		"Purchase Receipt": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "supplier",
				"default": "0",
				"description": "勾选或由受限采购订单流转后，仅限高权限授权人员可见。"
			}
		],
		"Payment Entry": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "party",
				"default": "0",
				"description": "勾选或关联受限采购发票、报销单据后，仅限高权限授权人员可见。"
			}
		],
		"Stock Entry": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "purpose",
				"default": "0",
				"description": "勾选后此单据仅高权限授权人员可见，普通库存台账中不予计算。"
			}
		],
		"Delivery Note": [
			{
				"fieldname": "custom_is_restricted_doc",
				"label": "高权限受限单据",
				"fieldtype": "Check",
				"insert_after": "title",
				"default": "0",
				"description": "勾选后此单据仅高权限授权人员可见，普通库存台账中不予计算。"
			}
		],
		"Item": [
			{
				"fieldname": "custom_is_restricted_item",
				"label": "受限保密物料",
				"fieldtype": "Check",
				"insert_after": "item_group",
				"default": "0",
				"description": "勾选后此物料及其库存仅高权限授权人员可见，普通库存台账中不予呈现。"
			}
		]
	}
	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
	create_custom_fields(custom_fields, ignore_validate=True)
	frappe.db.commit()


def backfill_all_document_details():
	"""
	批量扫描并回填历史单据的【单据明细】
	"""
	try:
		from ashan_cn_procurement.overrides.document_details import update_doc_details

		doctypes = ["Material Request", "Purchase Order", "Purchase Receipt", "Purchase Invoice", "Reimbursement Request"]
		for dt in doctypes:
			if not frappe.db.exists("DocType", dt):
				continue
			docs = frappe.get_all(dt, fields=["name"], limit=300)
			for d in docs:
				try:
					doc = frappe.get_doc(dt, d.name)
					update_doc_details(doc)
					if doc.get("custom_doc_details"):
						frappe.db.set_value(dt, d.name, "custom_doc_details", doc.custom_doc_details, update_modified=False)
						if dt == "Purchase Invoice" and hasattr(doc, "custom_items_summary"):
							frappe.db.set_value(dt, d.name, "custom_items_summary", doc.custom_doc_details, update_modified=False)
				except Exception as err:
					frappe.logger("setup").warning(f"Backfill doc details failed for {dt} {d.name}: {err}")

		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").warning(f"Backfill all document details failed: {e}")


def backfill_material_request_pending_cache():
	"""
	批量扫描并回填所有已提交 (docstatus=1) 采购申请的待采状态物化缓存
	"""
	try:
		from ashan_cn_procurement.services.procurement_picker_service import backfill_all_mr_pending_cache
		backfill_all_mr_pending_cache()
	except Exception as e:
		frappe.logger("setup").warning(f"Backfill MR pending cache failed: {e}")


def sync_all_workspace_sidebars():
	"""
	同步所有核心 Workspace 侧边栏（Home, My Business, Ashan CN Procurement 等），
	确保包含完整的【物业与租赁】、【车辆和车用油管理】、【企业合规中心】、【财务与报销】等全部定制功能项。
	"""
	import json, os
	cur_dir = os.path.dirname(os.path.abspath(__file__))
	sidebar_json_path = os.path.join(cur_dir, "ashan_cn_procurement", "workspace_sidebar", "home.json")
	if not os.path.exists(sidebar_json_path):
		return

	with open(sidebar_json_path, "r", encoding="utf-8") as f:
		sidebar_def = json.load(f)

	items_template = sidebar_def.get("items", [])
	target_sidebars = [
		"Home",
		"My Business",
		"Ashan CN Procurement",
		"Property and Lease",
		"Vehicle Fuel Hub",
		"Stock and Inventory",
		"Procurement Management",
		"Company Compliance Center",
		"Accounting and Finance"
	]

	for sb_name in target_sidebars:
		try:
			if frappe.db.exists("Workspace Sidebar", sb_name):
				doc = frappe.get_doc("Workspace Sidebar", sb_name)
			else:
				doc = frappe.new_doc("Workspace Sidebar")
				doc.name = sb_name
				doc.title = sb_name
				doc.header_icon = "home"
				doc.app = "ashan_cn_procurement"

			doc.set("items", [])
			for idx, it in enumerate(items_template, 1):
				it_copy = dict(it)
				# The browser accordion restores exactly one section after render.
				# Starting native sections closed prevents a brief "all expanded" state.
				if it_copy.get("type") == "Section Break":
					it_copy["keep_closed"] = 1
				it_copy["idx"] = idx
				it_copy["parent"] = sb_name
				it_copy["parenttype"] = "Workspace Sidebar"
				it_copy["parentfield"] = "items"
				doc.append("items", it_copy)

			doc.flags.ignore_permissions = True
			doc.save()
		except Exception as e:
			frappe.logger("setup").warning(f"Failed to sync sidebar {sb_name}: {e}")

	try:
		from ashan_cn_procurement.patches.v2_4.install_unified_business_sidebar import (
			execute as sync_unified_sidebar,
		)

		prev_in_patch = bool(frappe.flags.get("in_patch"))
		frappe.flags.in_patch = True
		try:
			sync_unified_sidebar()
		finally:
			frappe.flags.in_patch = prev_in_patch
	except Exception as e:
		frappe.logger("setup").warning(f"Failed to sync unified Sidebar: {e}")

	frappe.db.commit()

def cleanup_deprecated_sidebar_items():
	"""
	清理数据库中已废弃的 Property Charge Rate 侧边栏项
	"""
	try:
		frappe.db.sql("DELETE FROM `tabWorkspace Sidebar Item` WHERE link_to = 'Property Charge Rate' OR label = '收费标准版本'")
		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").warning(f"Clean sidebar items failed: {e}")



def setup_default_app_system_settings():
	"""
	Frappe 16 官方标准机制：将系统默认 App (default_app) 设置为 ashan_cn_procurement
	使 get_default_path() 原生返回 /desk/Workspaces/Home，登录与主页直达业务工作台，不再回退官方应用选择页或空白页。
	"""
	try:
		frappe.db.set_single_value("System Settings", "default_app", "ashan_cn_procurement")
		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").error(f"Failed to set default_app in System Settings: {e}")

def migrate_property_lease_and_rates():
	"""
	平滑数据合并：将现存 Property Charge Rate 记录数据无缝回填至 Property Lease 中
	并确保出租方 Supplier、税率 5% 等字段初始化
	"""
	# 1. 确保发票中的出租方 Supplier 存在
	sample_landlords = [
		{"name": "圣凯（天津）工业有限公司", "tax_id": "9112011667149649XU", "alias": "圣凯工业"},
		{"name": "天津金利达物业管理有限公司", "alias": "金利达物业"}
	]
	for l in sample_landlords:
		if not frappe.db.exists("Supplier", l["name"]):
			try:
				s_doc = frappe.new_doc("Supplier")
				s_doc.supplier_name = l["name"]
				s_doc.supplier_group = "Services" if frappe.db.exists("Supplier Group", "Services") else "All Supplier Groups"
				s_doc.tax_id = l.get("tax_id") or ""
				s_doc.insert(ignore_permissions=True)
			except Exception as e:
				frappe.logger("setup").warning(f"Create landlord supplier failed: {e}")

	# 2. 如果存在旧的 Charge Rate 记录，回填进 Lease
	if frappe.db.exists("DocType", "Property Charge Rate"):
		try:
			rates = frappe.get_all("Property Charge Rate", fields=["*"], order_by="effective_from DESC")
			for r in rates:
				p_lease = r.get("property_lease")
				if p_lease and frappe.db.exists("Property Lease", p_lease):
					doc = frappe.get_doc("Property Lease", p_lease)
					doc.rent_pricing_mode = r.get("rent_pricing_mode") or "按年总金额 (元/年)"
					doc.rent_annual_amount = r.get("rent_annual_amount") or 0.0
					doc.rent_monthly_amount = r.get("rent_monthly_amount") or 0.0
					doc.rent_daily_rate = r.get("rent_daily_rate") or 0.0
					doc.rent_monthly_rate = r.get("rent_monthly_rate") or 0.0
					doc.rent_annual_rate = r.get("rent_annual_rate") or 0.0
					doc.rent_tax_rate = r.get("rent_tax_rate") or 5.0
					doc.is_tax_inclusive = 1

					doc.property_fee_mode = r.get("property_fee_mode") or "免物业费"
					doc.property_fee_pricing_mode = r.get("property_fee_pricing_mode") or "按月单价 (元/㎡·月)"
					doc.property_fee_monthly_rate = r.get("property_fee_monthly_rate") or 0.0
					doc.property_fee_annual_amount = r.get("property_fee_annual_amount") or 0.0
					doc.property_fee_monthly_amount = r.get("property_fee_monthly_amount") or 0.0
					doc.property_fee_daily_rate = r.get("property_fee_daily_rate") or 0.0
					doc.property_fee_annual_rate = r.get("property_fee_annual_rate") or 0.0
					doc.property_fee_tax_rate = r.get("property_fee_tax_rate") or 6.0
					doc.property_fee_is_tax_inclusive = 1

					if not doc.supplier:
						doc.supplier = "圣凯（天津）工业有限公司"
					doc.save(ignore_permissions=True)
		except Exception as e:
			frappe.logger("setup").warning(f"Migrate property charge rate to lease failed: {e}")

	# 3. 确保天津祺富机械加工有限公司拥有发票中的 930㎡ 仓库记录
	sample_lease_name = "天津祺富机械加工有限公司-仓库-930平米"
	if not frappe.db.exists("Property Lease", sample_lease_name):
		try:
			comp = "天津祺富机械加工有限公司"
			if not frappe.db.exists("Company", comp):
				companies = frappe.get_all("Company", fields=["name"], limit=1)
				comp = companies[0].name if companies else None

			if comp:
				doc = frappe.new_doc("Property Lease")
				doc.property_name = "仓库-930平米 (空港中环南路106号)"
				doc.company = comp
				doc.supplier = "圣凯（天津）工业有限公司"
				doc.area = 930.0
				doc.property_certificate_no = "115011400759"
				doc.location_address = "天津市东丽区空港经济区中环南路106号"
				doc.start_date = "2026-07-01"
				doc.end_date = "2027-06-30"
				doc.enabled = 1

				doc.rent_pricing_mode = "按年总金额 (元/年)"
				doc.is_tax_inclusive = 1
				doc.rent_tax_rate = 5.0
				doc.rent_annual_amount = 238800.0
				doc.property_fee_mode = "免物业费"
				doc.remark = "发票号码: 26122000001028974306，不动产经营租赁服务专票"
				doc.insert(ignore_permissions=True)
		except Exception as e:
			frappe.logger("setup").warning(f"Create sample lease record failed: {e}")

	frappe.db.commit()


def setup_vehicle_custom_fields():
	"""
	为 Vehicle 标准 DocType 扩展业务状态（启用/封存）、主要驾驶员以及默认油品型号
	"""
	custom_fields = {
		"Vehicle": [
			{
				"fieldname": "custom_vehicle_status",
				"label": "车辆状态",
				"fieldtype": "Select",
				"options": "正常在用\n封存停用",
				"default": "正常在用",
				"insert_after": "license_plate",
				"in_list_view": 1,
				"in_standard_filter": 1,
				"description": "封存停用后将从油卡加油录入、高速费入池选择中自动隐藏"
			},
			{
				"fieldname": "custom_primary_driver",
				"label": "主要驾驶员",
				"fieldtype": "Data",
				"insert_after": "model",
				"in_list_view": 1,
				"in_standard_filter": 1,
				"description": "车辆主要使用人/驾驶员姓名，与高速费台账联动同步"
			},
			{
				"fieldname": "custom_vehicle_remark",
				"label": "车辆备注/用途",
				"fieldtype": "Data",
				"insert_after": "custom_primary_driver",
				"in_list_view": 1,
				"in_standard_filter": 1,
				"description": "如：应急车、专职配送等，将在台账与选项卡中联动显示"
			},
			{
				"fieldname": "custom_default_fuel_grade",
				"label": "默认/上次加油油号",
				"fieldtype": "Select",
				"options": "0# 柴油\n-10# 柴油\n92# 汽油\n95# 汽油\n98# 汽油\n纯电动\n天然气\n其他",
				"insert_after": "fuel_type",
				"in_list_view": 1,
				"description": "系统自动记忆该车上次加油油品型号，下次加油录入时默认自动带出，也可手动修改"
			}
		]
	}

	from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
	create_custom_fields(custom_fields, ignore_validate=True)

	# 初始化现有车辆数据
	vehicles = frappe.get_all("Vehicle", fields=["name", "fuel_type", "custom_vehicle_status", "custom_default_fuel_grade", "custom_primary_driver"])
	for v in vehicles:
		v_doc = frappe.get_doc("Vehicle", v.name)
		changed = False
		if not v_doc.custom_vehicle_status:
			v_doc.custom_vehicle_status = "正常在用"
			changed = True
		if not v_doc.custom_default_fuel_grade:
			f_type = (v_doc.fuel_type or "").lower()
			if "diesel" in f_type or "柴油" in f_type:
				v_doc.custom_default_fuel_grade = "0# 柴油"
			elif "petrol" in f_type or "汽油" in f_type:
				v_doc.custom_default_fuel_grade = "92# 汽油"
			elif "electric" in f_type or "纯电" in f_type:
				v_doc.custom_default_fuel_grade = "纯电动"
			elif "gas" in f_type or "天然气" in f_type:
				v_doc.custom_default_fuel_grade = "天然气"
			else:
				v_doc.custom_default_fuel_grade = "0# 柴油"
			changed = True
		# 从 Vehicle Toll Config 同步现有主要驾驶员与备注用途
		if frappe.db.exists("Vehicle Toll Config", v.name):
			t_cfg = frappe.get_doc("Vehicle Toll Config", v.name)
			if not v_doc.custom_primary_driver and t_cfg.primary_user:
				v_doc.custom_primary_driver = t_cfg.primary_user
				changed = True
			if not getattr(v_doc, "custom_vehicle_remark", None):
				d_name = t_cfg.display_name or ""
				if "(" in d_name and ")" in d_name:
					remark_extracted = d_name.split("(")[-1].split(")")[0].strip()
					if remark_extracted:
						v_doc.custom_vehicle_remark = remark_extracted
						changed = True
				elif "（" in d_name and "）" in d_name:
					remark_extracted = d_name.split("（")[-1].split("）")[0].strip()
					if remark_extracted:
						v_doc.custom_vehicle_remark = remark_extracted
						changed = True
		if changed:
			v_doc.save(ignore_permissions=True)

	frappe.db.commit()



def cleanup_deprecated_roles():
	"""
	删除已废弃的业务授权人角色（管理员自身原生拥有全部授权与审核权限）
	"""
	for deprecated_role in ["Authorizer", "业务授权人", "油卡管理员", "油卡操作员"]:
		if frappe.db.exists("Role", deprecated_role):
			try:
				frappe.delete_doc("Role", deprecated_role, ignore_permissions=True, force=True)
				frappe.logger("setup").info(f"Removed Deprecated Role: {deprecated_role}")
			except Exception as e:
				frappe.logger("setup").error(f"Failed to remove role {deprecated_role}: {e}")

def create_custom_roles():
	"""
	自动创建业务拓展专用的管理员与操作员角色
	"""
	roles = [
		{
			"role_name": "Oil Card Manager",
			"description": "油卡综合台账管理员：具备月度核定与直接解锁权限，可查看百公里油耗、行驶里程与开票状态，具备单据删除与调整特权授权。"
		},
		{
			"role_name": "Oil Card Operator",
			"description": "油卡操作员：具备加油录入、充值录入、新建车辆、本月核定与申请取消核定权限。"
		},
		{
			"role_name": "Property Manager",
			"description": "物业与租赁管理员：负责租赁档案、水电月结与反审核。"
		},
		{
			"role_name": "Property Operator",
			"description": "物业与租赁操作员：负责抄表、草稿维护和提交月结资料。"
		},
		{
			"role_name": "Compliance Manager",
			"description": "企业合规管理员：负责环保、特种设备与证照核验。"
		},
		{
			"role_name": "Compliance Operator",
			"description": "企业合规操作员：负责环保、设备与证照资料维护。"
		},
		{
			"role_name": "Tax Invoice Manager",
			"description": "税局发票管理员：负责发票规则、公司映射、作废清理与最终复核。"
		},
		{
			"role_name": "Tax Invoice Operator",
			"description": "税局发票操作员：负责日常导入、匹配、复核和台账维护。"
		},
		{
			"role_name": "Payroll Manager",
			"description": "薪酬管理员：负责封账、凭证核验、解锁审批和敏感薪酬配置。"
		},
		{
			"role_name": "Payroll Operator",
			"description": "薪酬操作员：负责日常资料维护、计算、导入导出和解锁申请。"
		}
	]

	for r in roles:
		if not frappe.db.exists("Role", r["role_name"]):
			doc = frappe.new_doc("Role")
			doc.role_name = r["role_name"]
			doc.description = r["description"]
			doc.desk_access = 1
			doc.insert(ignore_permissions=True)
			frappe.logger("setup").info(f"Created Role: {r['role_name']}")

	frappe.db.commit()


def migrate_legacy_module_role_assignments():
	"""Move the small, known legacy role set into the canonical role pairs.

	Chinese oil-card aliases are true duplicates, so their holders are migrated
	and the aliases can be retired.  HR roles are mapped only into the payroll
	pair to avoid interrupting the existing payroll team.  Broad ERP roles such
	as Accounts, Purchase and Stock are intentionally not auto-mapped: doing so
	would silently grant a custom-module role to dozens of unrelated users.
	"""
	role_mapping = {
		"油卡管理员": "Oil Card Manager",
		"油卡操作员": "Oil Card Operator",
		"HR Manager": "Payroll Manager",
		"HR User": "Payroll Operator",
	}
	for legacy_role, target_role in role_mapping.items():
		if not frappe.db.exists("Role", target_role):
			continue
		assignments = frappe.get_all(
			"Has Role",
			filters={"role": legacy_role, "parenttype": "User"},
			fields=["name", "parent"],
			order_by="parent asc",
		)
		for assignment in assignments:
			user_name = assignment.parent
			if not frappe.db.exists("Has Role", {"parent": user_name, "role": target_role}):
				user_doc = frappe.get_doc("User", user_name)
				user_doc.append("roles", {"role": target_role})
				user_doc.save(ignore_permissions=True)
			if legacy_role in {"油卡管理员", "油卡操作员"}:
				frappe.delete_doc("Has Role", assignment.name, ignore_permissions=True, force=True)

	frappe.db.commit()

def setup_doctype_and_page_permissions():
	"""
	为所有前台角色配置核心 UI 单据（Page、Workspace、Sidebar）以及油卡模块 DocType 与 Page 权限
	"""
	# 1. 核心前台 UI 渲染所必需的基础单据读取权限
	core_ui_doctypes = [
		"Page",
		"Workspace",
		"Workspace Sidebar",
		"Workspace Sidebar Item",
		"Dashboard Chart",
		"Number Card"
	]
	module_roles = {
		role
		for role_pair in MODULE_ACCESS_MODEL.values()
		for role in (role_pair["manager_role"], role_pair["operator_role"])
	}
	ui_roles = ["System Manager", "Desk User", "All", *sorted(module_roles)]
	for udt in core_ui_doctypes:
		if not frappe.db.exists("DocType", udt):
			continue
		for role in ui_roles:
			existing = frappe.db.get_value("Custom DocPerm", {"parent": udt, "role": role, "permlevel": 0}, "name")
			if existing:
				dp = frappe.get_doc("Custom DocPerm", existing)
			else:
				dp = frappe.new_doc("Custom DocPerm")
				dp.parent = udt
				dp.parenttype = "DocType"
				dp.parentfield = "permissions"
				dp.role = role
				dp.permlevel = 0
			dp.read = 1
			dp.select = 1
			dp.export = 1
			if role == "System Manager":
				dp.write = 1
				dp.create = 1
				dp.delete = 1
			dp.save(ignore_permissions=True)

	# 2. Custom business objects always use their module's canonical two-role
	#    model.  Generic Finance/Purchase/Stock roles must not become accidental
	#    grants to unrelated workbenches merely because a migration is rerun.
	def permission_row(role, *, writable=True, deletable=False):
		return {
			"role": role,
			"permlevel": 0,
			"select": 1,
			"read": 1,
			"report": 1,
			"export": 1,
			"create": 1 if writable else 0,
			"write": 1 if writable else 0,
			"delete": 1 if deletable else 0,
		}

	def set_module_permissions(doctypes, module_key, operator_readonly_doctypes=None):
		"""Replace a custom DocType's permissions with one manager/operator pair."""
		role_pair = MODULE_ACCESS_MODEL[module_key]
		operator_readonly_doctypes = set(operator_readonly_doctypes or [])
		for dt in doctypes:
			if not frappe.db.exists("DocType", dt):
				continue
			# These are standard DocTypes in a production site, so ``DocType.save``
			# is intentionally prohibited.  Rebuild only their permission child rows
			# directly during migrate; the DocType schema itself is never altered.
			frappe.db.delete("Custom DocPerm", {"parent": dt})
			frappe.db.delete(
				"DocPerm", {"parent": dt, "parenttype": "DocType", "parentfield": "permissions"}
			)
			permission_rows = [
				permission_row("System Manager", writable=True, deletable=True),
				permission_row(role_pair["manager_role"], writable=True, deletable=True),
				permission_row(
					role_pair["operator_role"],
					writable=dt not in operator_readonly_doctypes,
					deletable=False,
				),
			]
			for idx, row in enumerate(permission_rows, start=1):
				permission_doc = frappe.get_doc(
					{
						"doctype": "DocPerm",
						"parent": dt,
						"parenttype": "DocType",
						"parentfield": "permissions",
						"idx": idx,
						**row,
					}
				)
				permission_doc.db_insert()
			frappe.clear_cache(doctype=dt)

	set_module_permissions(
		{
			"Oil Card", "Oil Card Recharge", "Oil Card Refuel Log", "Oil Card Invoice Batch",
			"Oil Card Invoice Batch Item", "Oil Card Monthly Closing", "Vehicle Toll Config",
			"Vehicle Toll Monthly Sheet", "Vehicle Toll Deposit", "Vehicle", "Vehicle Fuel Settings",
		},
		"oil_card",
		operator_readonly_doctypes={"Oil Card", "Vehicle Toll Config", "Vehicle Fuel Settings"},
	)
	set_module_permissions(
		{
			"Environmental Compliance Item", "Special Equipment", "Special Equipment Inspection",
			"Special Equipment Annual Inspection", "Employee Certificate Item", "Compliance Equipment Item",
		},
		"compliance",
	)
	set_module_permissions(
		{
			"Property Lease", "Property Lease Charge", "Property Charge Rate", "Property Meter Reading",
			"Utility Meter", "Property Monthly Settlement", "Property Settlement Adjustment",
			"Property Company Settlement Summary",
		},
		"property",
		operator_readonly_doctypes={"Property Charge Rate"},
	)
	set_module_permissions(
		{
			"Tax Invoice", "Tax Invoice Item", "Tax Invoice Import Batch", "Tax Invoice Settings",
			"Tax Invoice Company Mapping",
		},
		"tax_invoice",
		operator_readonly_doctypes={"Tax Invoice Settings", "Tax Invoice Company Mapping"},
	)
	set_module_permissions(
		{
			"Ashan Employee Salary Profile", "Ashan Payroll Settlement", "Ashan Payroll Item",
			"Ashan Monthly Payroll Settlement", "Ashan Monthly Payroll Item", "Ashan Monthly Attendance",
			"Jizhong Monthly Attendance", "Jizhong Employee Salary Profile", "Ashan Housing Fund Monthly Override", "Ashan Insurance Setting",
			"Ashan Social Insurance Adjustment", "Ashan Payroll Recalculation Task",
		},
		"payroll",
		operator_readonly_doctypes={"Ashan Insurance Setting"},
	)

	def upsert_custom_docperms(doctype_name, role_specs, *, remove_roles=()):
		if not frappe.db.exists("DocType", doctype_name):
			return
		if not frappe.db.exists("Custom DocPerm", {"parent": doctype_name}):
			setup_custom_perms(doctype_name)
		for del_role in remove_roles:
			frappe.db.delete("Custom DocPerm", {"parent": doctype_name, "role": del_role})
		for role_name, perm_vals in role_specs.items():
			existing = frappe.db.get_value(
				"Custom DocPerm",
				{"parent": doctype_name, "role": role_name, "permlevel": 0},
				"name",
			)
			if existing:
				dp = frappe.get_doc("Custom DocPerm", existing)
			else:
				dp = frappe.new_doc("Custom DocPerm")
				dp.parent = doctype_name
				dp.parenttype = "DocType"
				dp.parentfield = "permissions"
				dp.role = role_name
				dp.permlevel = 0
			dp.update(perm_vals)
			dp.save()
		frappe.clear_cache(doctype=doctype_name)

	upsert_custom_docperms(
		"Ashan Monthly Meal Settlement",
		{
			"Payroll Manager": {
				"select": 1, "read": 1, "write": 1, "create": 1, "delete": 1,
				"submit": 1, "cancel": 1, "amend": 1, "export": 1, "report": 1, "print": 1,
			},
			"Payroll Operator": {
				"select": 1, "read": 1, "write": 1, "create": 1, "delete": 0,
				"submit": 0, "cancel": 0, "amend": 0, "export": 1, "report": 1, "print": 1,
			},
		},
	)
	upsert_custom_docperms(
		"Ashan Holiday Calendar",
		{
			"System Manager": {
				"select": 1, "read": 1, "write": 1, "create": 1, "delete": 1,
				"export": 1, "report": 1, "print": 1,
			},
			"HR Manager": {
				"select": 1, "read": 1, "write": 1, "create": 1, "delete": 1,
				"export": 1, "report": 1, "print": 1,
			},
			"Payroll Manager": {
				"select": 1, "read": 1, "write": 1, "create": 1, "delete": 1,
				"export": 1, "report": 1, "print": 1,
			},
			"HR User": {
				"select": 1, "read": 1, "write": 0, "create": 0, "delete": 0,
				"export": 1, "report": 1, "print": 1,
			},
			"Payroll Operator": {
				"select": 1, "read": 1, "write": 0, "create": 0, "delete": 0,
				"export": 1, "report": 1, "print": 1,
			},
		},
		remove_roles=("All",),
	)

	# 3. 页面入口同样遵循角色边界；清除旧迁移遗留的 All / Desk User 页面放行。
	def page_role_pair(module_key):
		role_pair = MODULE_ACCESS_MODEL[module_key]
		return {"System Manager", role_pair["manager_role"], role_pair["operator_role"]}

	page_roles = {
		"oil-card-ledger": page_role_pair("oil_card"),
		"vehicle-toll-ledger": page_role_pair("oil_card"),
		"environmental-management": page_role_pair("compliance"),
		"special-equipment-center": page_role_pair("compliance"),
		"property-settlement-workbench": page_role_pair("property"),
		"lease-settlement-workbench": page_role_pair("property"),
		"tax-invoice-center": page_role_pair("tax_invoice"),
		"employee-salary-workbench": page_role_pair("payroll"),
		"payroll-settlement-workbench": page_role_pair("payroll"),
		"qifu-hr-salary-workbench": page_role_pair("payroll"),
		"jizhong-hr-salary-workbench": page_role_pair("payroll"),
		"meal-settlement-workbench": {"System Manager", "Payroll Manager", "Payroll Operator", "HR Manager", "HR User", "Accounts Manager"},
		"contract-workbench": {"System Manager", "Purchase Manager", "Stock Manager", "Accounts Manager"},
		"purchase-invoice-center": {"System Manager", "Purchase Manager", "Purchase User", "Accounts Manager", "Accounts User"},
		"print-template-studio": {"System Manager", "Accounts Manager"},
		"qifu-billing-workbench": {"System Manager", "Accounts Manager", "Accounts User"},
		"jizhong-billing-workbench": {"System Manager", "Accounts Manager", "Accounts User"},
		"reimbursement-picker": {"System Manager", "Accounts Manager", "Accounts User"},
		"wire-transfer-picker": {"System Manager", "Accounts Manager", "Accounts User"},
		"stock-ledger-workbench": {"System Manager", "Stock Manager", "Stock User", "Accounts Manager", "Accounts User"},
		"permission-center": {"System Manager"},
	}
	for page_name, roles in page_roles.items():
		if not frappe.db.exists("Page", page_name):
			continue
		page_doc = frappe.get_doc("Page", page_name)
		page_doc.set("roles", [{"role": role} for role in sorted(roles)])
		page_doc.save(ignore_permissions=True)

	resync_all_active_permission_groups()
	frappe.db.commit()

def setup_no_invoice_supplier_and_fields():
	"""
	确保标准「无票供应商」「其他供应商」主数据与 Purchase Receipt 的「无票供应商」勾选字段存在
	"""
	try:
		default_group = (
			"All Supplier Groups"
			if frappe.db.exists("Supplier Group", "All Supplier Groups")
			else (frappe.db.get_value("Supplier Group", {}, "name") or "All Supplier Groups")
		)
		for canon_supp in ("无票供应商", "其他供应商"):
			if not frappe.db.exists("Supplier", canon_supp) and not frappe.db.get_value(
				"Supplier", {"supplier_name": canon_supp}, "name"
			):
				supp = frappe.new_doc("Supplier")
				supp.supplier_name = canon_supp
				supp.supplier_group = default_group
				supp.supplier_type = "Company"
				supp.insert()

		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
		create_custom_fields(
			{
				"Purchase Receipt": [
					{
						"fieldname": "custom_no_invoice_supplier",
						"label": "无票供应商",
						"fieldtype": "Check",
						"insert_after": "supplier_name",
						"default": "0",
						"allow_on_submit": 1,
						"no_copy": 1,
						"in_list_view": 0,
						"in_standard_filter": 1,
						"description": "勾选后自动生成入库日期相同、供应商为「无票供应商」的无票采购发票",
					}
				]
			},
			ignore_validate=True,
		)
	except Exception as e:
		frappe.logger("setup").warning(f"Setup no invoice supplier and fields failed: {e}")


def setup_mode_of_payment_defaults():
	"""
	确保常用结算方式（银行、现金-孟祥山、现金-其他、无票支出、电汇、银行转账）存在并绑定公司对应科目
	"""
	try:
		companies = frappe.get_all("Company", fields=["name", "default_bank_account", "default_cash_account"])
		account_specs = [
			("银行", "Bank", "银行"),
			("电汇", "Bank", "银行"),
			("银行转账", "Bank", "银行"),
			("现金-孟祥山", "Cash", "现金-孟祥山"),
			("现金-其他", "Cash", "现金-其他"),
			("无票支出", "Cash", "无票支出"),
		]
		for mop_name, mop_type, target_acc_name in account_specs:
			if not frappe.db.exists("Mode of Payment", mop_name):
				mop = frappe.new_doc("Mode of Payment")
				mop.mode_of_payment = mop_name
				mop.type = mop_type
				mop.enabled = 1
				for comp in companies:
					acc = frappe.db.get_value(
						"Account",
						{"company": comp.name, "account_name": target_acc_name, "is_group": 0, "disabled": 0},
						"name",
					) or (comp.default_bank_account if mop_type == "Bank" else comp.default_cash_account)
					if acc:
						mop.append("accounts", {"company": comp.name, "default_account": acc})
				mop.flags.ignore_permissions = True
				mop.insert()
			else:
				mop = frappe.get_doc("Mode of Payment", mop_name)
				existing_comps = [a.company for a in mop.accounts]
				changed = False
				for comp in companies:
					if comp.name not in existing_comps:
						acc = frappe.db.get_value(
							"Account",
							{"company": comp.name, "account_name": target_acc_name, "is_group": 0, "disabled": 0},
							"name",
						) or (comp.default_bank_account if mop_type == "Bank" else comp.default_cash_account)
						if acc:
							mop.append("accounts", {"company": comp.name, "default_account": acc})
							changed = True
				if changed:
					mop.flags.ignore_permissions = True
					mop.save()
		frappe.db.commit()
	except Exception as e:
		frappe.logger("setup").warning(f"Setup mode of payment defaults failed: {e}")


def setup_procurement_line_remark_metadata():
	"""Ensure Item spec and MR/PO/PR/PI Item custom_line_remark metadata and readonly rules exist."""
	try:
		from frappe.custom.doctype.custom_field.custom_field import create_custom_fields
		from frappe.custom.doctype.property_setter.property_setter import make_property_setter

		custom_fields = {
			"Item": [
				{
					"fieldname": "custom_guige_xinghao",
					"label": "规格型号",
					"fieldtype": "Data",
					"insert_after": "item_name",
					"in_list_view": 1,
					"reqd": 0,
				}
			],
			"Material Request Item": [
				{
					"fieldname": "custom_line_remark",
					"label": "备注",
					"fieldtype": "Data",
					"insert_after": "custom_gross_amount",
					"in_list_view": 0,
					"reqd": 1,
					"read_only": 0,
				}
			],
			"Purchase Order Item": [
				{
					"fieldname": "custom_line_remark",
					"label": "备注",
					"fieldtype": "Data",
					"insert_after": "custom_gross_amount",
					"in_list_view": 0,
					"reqd": 1,
					"read_only": 0,
					"read_only_depends_on": "eval:doc.material_request || doc.material_request_item",
				}
			],
			"Purchase Receipt Item": [
				{
					"fieldname": "custom_line_remark",
					"label": "备注",
					"fieldtype": "Data",
					"insert_after": "custom_gross_amount",
					"in_list_view": 0,
					"reqd": 1,
					"read_only": 0,
					"read_only_depends_on": "eval:doc.material_request || doc.material_request_item",
				}
			],
			"Purchase Invoice Item": [
				{
					"fieldname": "custom_line_remark",
					"label": "备注",
					"fieldtype": "Data",
					"insert_after": "custom_gross_amount",
					"in_list_view": 1,
					"columns": 2,
					"reqd": 1,
					"read_only": 0,
					"read_only_depends_on": "eval:doc.material_request || doc.material_request_item",
				}
			],
			"Stock Entry Detail": [
				{
					"fieldname": "custom_line_remark",
					"label": "备注",
					"fieldtype": "Data",
					"insert_after": "description",
					"in_list_view": 0,
					"reqd": 0,
					"read_only": 0,
					"read_only_depends_on": "eval:doc.material_request || doc.material_request_item",
				}
			],
			"Reimbursement Invoice Item": [
				{
					"fieldname": "is_free_item",
					"label": "赠品",
					"fieldtype": "Check",
					"default": "0",
					"insert_after": "amount",
					"in_list_view": 0,
					"read_only": 0,
				}
			],
		}
		create_custom_fields(custom_fields, update=True)

		for dt in (
			"Item",
			"Material Request Item",
			"Purchase Order Item",
			"Purchase Receipt Item",
			"Purchase Invoice Item",
		):
			if not frappe.db.table_exists(dt):
				continue
			make_property_setter(dt, "description", "fieldtype", "Data", "Data", for_doctype=False, validate_fields_for_doctype=False)
			make_property_setter(dt, "description", "label", "规格", "Data", for_doctype=False, validate_fields_for_doctype=False)
	except Exception as e:
		frappe.logger("setup").warning(f"Setup procurement line remark metadata failed: {e}")


def setup_item_chinese_naming_series():
	"""
	统一物料新建编码规则为 WL-.#####，并将 item_code 保持可见、只读、默认显示 WL-######。
	"""
	try:
		row = frappe.db.sql(
			"""
			SELECT COALESCE(MAX(CAST(SUBSTRING(name, 4) AS UNSIGNED)), 0) AS max_num
			FROM `tabItem`
			WHERE name REGEXP '^WL-[0-9]+$'
			""",
			as_dict=True,
		)
		max_num = int((row[0].get("max_num") if row else 0) or 0)
		current_row = frappe.db.sql(
			"SELECT `current` FROM `tabSeries` WHERE `name` = %s FOR UPDATE",
			("WL-",),
			as_dict=True,
		)
		if not current_row:
			frappe.db.sql(
				"INSERT INTO `tabSeries` (`name`, `current`) VALUES (%s, %s)",
				("WL-", max_num),
			)
		elif int(current_row[0].get("current") or 0) < max_num:
			frappe.db.sql(
				"UPDATE `tabSeries` SET `current` = %s WHERE `name` = %s AND `current` < %s",
				(max_num, "WL-", max_num),
			)

		if frappe.db.get_single_value("Stock Settings", "item_naming_by") != "Naming Series":
			stock_settings = frappe.get_single("Stock Settings")
			stock_settings.item_naming_by = "Naming Series"
			stock_settings.save()
		frappe.db.set_default("item_naming_by", "Naming Series")

		property_specs = [
			("naming_series", "options", "WL-.#####", "Text"),
			("naming_series", "default", "WL-.#####", "Text"),
			("naming_series", "hidden", "1", "Check"),
			("naming_series", "reqd", "0", "Check"),
			("item_code", "hidden", "0", "Check"),
			("item_code", "reqd", "0", "Check"),
			("item_code", "read_only", "0", "Check"),
			("item_code", "default", "WL-######", "Text"),
		]
		for fieldname, prop, val, prop_type in property_specs:
			frappe.make_property_setter(
				{
					"doctype": "Item",
					"fieldname": fieldname,
					"property": prop,
					"value": val,
					"property_type": prop_type,
				},
				validate_fields_for_doctype=False,
			)
		frappe.clear_cache(doctype="Item")
	except Exception as e:
		frappe.logger("setup").warning(f"Setup item chinese naming series failed: {e}")


def setup_rate_precision_property_setters():
	"""
	确保所有采购与报销单据子表单价/汇率字段保留最高 9 位小数精度，避免低于 0.01 元单价被四舍五入清零
	"""
	try:
		target_fields = [
			("Reimbursement Invoice Item", "rate"),
			("Tax Invoice Item", "unit_price"),
			("Material Request Item", "rate"),
			("Purchase Order Item", "rate"),
			("Purchase Receipt Item", "rate"),
			("Purchase Invoice Item", "rate"),
			("Purchase Invoice Item", "net_rate"),
		]
		for doctype_name, fieldname in target_fields:
			if not frappe.db.exists("DocType", doctype_name):
				continue
			meta = frappe.get_meta(doctype_name)
			if not meta.has_field(fieldname):
				continue
			frappe.make_property_setter(
				{
					"doctype": doctype_name,
					"fieldname": fieldname,
					"property": "precision",
					"value": "9",
					"property_type": "Select",
				},
				validate_fields_for_doctype=False,
			)
			frappe.clear_cache(doctype=doctype_name)
	except Exception as e:
		frappe.logger("setup").warning(f"Setup rate precision property setters failed: {e}")


def setup_material_request_commercial_permlevel():
	"""Protect Material Request Item rate/amount with permlevel=1 for commercial roles only."""
	try:
		if not frappe.db.exists("DocType", "Material Request Item") or not frappe.db.exists("DocType", "Material Request"):
			return

		for fieldname in ("rate", "amount"):
			frappe.make_property_setter(
				{
					"doctype": "Material Request Item",
					"fieldname": fieldname,
					"property": "permlevel",
					"value": "1",
					"property_type": "Int",
				},
				validate_fields_for_doctype=False,
			)

		if not frappe.db.exists("Custom DocPerm", {"parent": "Material Request"}):
			setup_custom_perms("Material Request")

		commercial_roles = (
			"System Manager",
			"Purchase Manager",
			"Purchase User",
			"Accounts Manager",
			"Accounts User",
		)
		for role_name in commercial_roles:
			existing_name = frappe.db.get_value(
				"Custom DocPerm",
				{"parent": "Material Request", "role": role_name, "permlevel": 1},
				"name",
			)
			if existing_name:
				dp = frappe.get_doc("Custom DocPerm", existing_name)
				if int(dp.read or 0) != 1 or int(dp.write or 0) != 1:
					dp.read = 1
					dp.write = 1
					dp.save()
			else:
				dp = frappe.new_doc("Custom DocPerm")
				dp.parent = "Material Request"
				dp.parenttype = "DocType"
				dp.parentfield = "permissions"
				dp.role = role_name
				dp.permlevel = 1
				dp.read = 1
				dp.write = 1
				dp.insert()

		frappe.clear_cache(doctype="Material Request")
		frappe.clear_cache(doctype="Material Request Item")
	except Exception as e:
		frappe.logger("setup").warning(f"Setup Material Request commercial permlevel failed: {e}")


def setup_default_print_templates():
	"""
	迁移后确保出厂默认 17 列等宽整算单 JSON 打印模板在库中就绪
	"""
	try:
		from ashan_cn_procurement.services.print_template_service import ensure_factory_print_templates

		ensure_factory_print_templates()
	except Exception as e:
		frappe.logger("setup").warning(f"Setup default print templates failed: {e}")
