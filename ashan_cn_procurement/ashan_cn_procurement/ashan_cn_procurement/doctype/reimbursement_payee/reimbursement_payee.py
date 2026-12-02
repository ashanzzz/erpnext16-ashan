# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt

from __future__ import annotations

import frappe
from frappe import _
from frappe.model.document import Document

INVALID_PAYEE_NAMES = frozenset({"-", "--", "无", "无报销人", "空"})


class ReimbursementPayee(Document):
    """Global reimbursement payee directory storing normalized payee names."""

    def validate(self) -> None:
        clean_name = " ".join(str(self.payee_name or "").split()).strip()
        if not clean_name or clean_name in INVALID_PAYEE_NAMES:
            frappe.throw(_("请输入有效的报销人姓名。"))
        self.payee_name = clean_name

        duplicate = frappe.db.get_value(
            "Reimbursement Payee",
            {"payee_name": clean_name, "name": ["!=", self.name or ""]},
            "name",
        )
        if duplicate:
            frappe.throw(_("报销人【{0}】已在名录中，请勿重复添加。").format(clean_name))
