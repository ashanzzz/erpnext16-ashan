# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt

import frappe
from frappe.model.document import Document


LEGACY_TERMINAL_PAYROLL_STATES = {"已核定锁定", "已发放", "已归档发放"}


class AshanPayrollSettlement(Document):
    def validate(self):
        """Keep terminal legacy payroll snapshots immutable through every save path."""
        previous = self.get_doc_before_save()
        if previous and previous.status in LEGACY_TERMINAL_PAYROLL_STATES:
            frappe.throw(
                f"薪酬账期已处于【{previous.status}】状态，不能通过旧版月结单修改。",
                frappe.ValidationError,
            )
