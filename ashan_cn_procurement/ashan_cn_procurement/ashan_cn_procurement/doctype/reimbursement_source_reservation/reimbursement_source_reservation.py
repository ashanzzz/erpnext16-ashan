"""Auditable draft reservation for one Purchase Invoice item."""

from frappe.model.document import Document


class ReimbursementSourceReservation(Document):
    def validate(self):
        if self.status == "Released":
            self.active_source_key = None
        elif getattr(self, "source_kind", None) == "Tax Invoice" and self.source_tax_invoice:
            self.active_source_key = f"TAXINV::{self.reimbursement_request}::{self.source_tax_invoice}"
        elif self.source_purchase_invoice_item:
            self.active_source_key = f"{self.reimbursement_request}::{self.source_purchase_invoice_item}"
        elif self.source_purchase_invoice:
            self.active_source_key = f"PI::{self.reimbursement_request}::{self.source_purchase_invoice}"
