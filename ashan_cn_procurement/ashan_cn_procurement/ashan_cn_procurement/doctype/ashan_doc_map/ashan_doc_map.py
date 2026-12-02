# Copyright (c) 2026, Ashan and contributors
# For license information, please see license.txt

from frappe.model.document import Document

from ashan_cn_procurement.services.doc_mapping_service import make_key


class AshanDocMap(Document):
	def autoname(self):
		self.doc_key = make_key(self.target_doctype, self.v16_name)
		self.name = self.doc_key

	def validate(self):
		self.doc_key = make_key(self.target_doctype, self.v16_name)
		if self.status == "Removed" and not self.removed_on:
			from frappe.utils import now_datetime

			self.removed_on = now_datetime()
