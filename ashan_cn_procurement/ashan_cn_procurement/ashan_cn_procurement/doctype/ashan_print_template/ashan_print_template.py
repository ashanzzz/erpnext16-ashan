# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import json
import re

import frappe
from frappe import _
from frappe.model.document import Document
from frappe.utils import cint

from ashan_cn_procurement.print_engine.schema_renderer import (
    build_blank_doctype_schema,
    normalize_schema,
)
from ashan_cn_procurement.services.authorization_service import assert_company_access


class AshanPrintTemplate(Document):
    """Stores authoritative WYSIWYG A4 print layout JSON schemas."""

    def _ensure_template_code(self) -> None:
        if not (self.template_code or "").strip():
            raw_dt = (self.target_doctype or "TPL").upper()
            prefix = re.sub(r"[^A-Z0-9]+", "", raw_dt)[:8] or "TPL"
            self.template_code = f"{prefix}-{frappe.generate_hash(length=6).upper()}"
        else:
            self.template_code = re.sub(r"[^A-Za-z0-9_.-]+", "-", self.template_code.strip()).strip("-")

    def autoname(self):
        self._ensure_template_code()
        self.name = self.template_code

    def before_validate(self):
        if not (self.template_title or "").strip():
            frappe.throw(_("模板名称不能为空。"))
        if not (self.target_doctype or "").strip():
            frappe.throw(_("适用单据类型不能为空。"))

        self._ensure_template_code()

        raw_schema = (self.schema_json or "").strip()
        if not raw_schema:
            schema = build_blank_doctype_schema(self.target_doctype)
        else:
            try:
                schema = normalize_schema(raw_schema)
            except Exception as exc:
                frappe.throw(_("打印模板 JSON 格式非法：{0}").format(exc))

        self.schema_json = json.dumps(schema, ensure_ascii=False)
        self.pagination_mode = schema["pagination_mode"]
        self.paper_size = schema["paper_size"]
        self.orientation = schema["orientation"]
        if cint(self.current_version or 0) <= 0:
            self.current_version = 1

        if not (self.factory_schema_json or "").strip():
            self.factory_schema_json = self.schema_json

    def validate(self):
        if self.company:
            if not frappe.db.exists("Company", self.company):
                frappe.throw(_("公司【{0}】不存在。").format(self.company))
            if frappe.session.user and frappe.session.user != "Guest":
                assert_company_access(self.company)

    def on_update(self):
        if cint(self.is_default) == 1 and cint(self.is_active) == 1:
            filters = {
                "target_doctype": self.target_doctype,
                "name": ["!=", self.name],
                "is_default": 1,
            }
            if self.company:
                filters["company"] = self.company
            else:
                filters["company"] = ["in", ["", None]]

            others = frappe.get_all(
                "Ashan Print Template",
                filters=filters,
                pluck="name",
                order_by="name asc",
            )
            for other_name in others:
                frappe.db.set_value("Ashan Print Template", other_name, "is_default", 0)
