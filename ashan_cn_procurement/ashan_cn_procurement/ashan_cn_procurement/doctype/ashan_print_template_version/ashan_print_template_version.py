# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import json

import frappe
from frappe import _
from frappe.model.document import Document

from ashan_cn_procurement.print_engine.schema_renderer import normalize_schema


class AshanPrintTemplateVersion(Document):
    """Immutable snapshot of a single saved Ashan Print Template revision."""

    def validate(self):
        if not self.template or not frappe.db.exists("Ashan Print Template", self.template):
            frappe.throw(_("所属打印模板不存在。"))
        if int(self.version_no or 0) <= 0:
            frappe.throw(_("版本号必须大于 0。"))
        schema = normalize_schema(self.schema_json)
        self.schema_json = json.dumps(schema, ensure_ascii=False)
