"""Unit tests for permission-aware reimbursement reminder KPIs and filter purity."""

from unittest.mock import patch

import frappe
from frappe.tests.utils import FrappeTestCase

from ashan_cn_procurement.services import (
    procurement_picker_service,
    reimbursement_picker_service,
)


class _Row(dict):
    """Minimal frappe._dict-compatible helper for mocked SQL rows."""

    def __getattr__(self, key):
        try:
            return self[key]
        except KeyError as exc:
            raise AttributeError(key) from exc


class TestReimbursementReminderKpis(FrappeTestCase):
    """Verify sidebar/page reminder counts, permission gating, and pending tab purity."""

    def test_invoice_links_respect_company_duplicates_and_visible_requests(self):
        """A bill number is never a cross-company or ambiguous invoice identity."""
        service = reimbursement_picker_service
        rows = [dict(company=company, source_pi="PI-B", invoice_no="12345678") for company in ("A", "B", "C")]
        candidates = [_Row(company=c, name=name, bill_no="12345678") for c, name in
                      (("A", "PI-A1"), ("A", "PI-A2"), ("B", "PI-B"), ("C", "PI-C"))]
        snapshots = {"PI-B": {"is_overclaimed": True, "occupancies": [{"rr_name": "visible"}, {"rr_name": "private"}]}}
        with (
            patch.object(service.frappe, "has_permission", return_value=True),
            patch.object(service.frappe.db, "sql", return_value=candidates),
            patch.object(service, "filter_rows_by_doctype_permission", side_effect=[candidates[:3], [{"rr_name": "visible"}]]),
            patch.object(service, "get_purchase_invoices_quota_map", return_value=snapshots) as quota,
        ):
            mapped, result = service._visible_reimbursement_invoices(rows, "source_pi", "invoice_no")
        quota.assert_called_once_with(["PI-B"])
        self.assertEqual(mapped, {("B", "12345678"): "PI-B"})
        self.assertEqual([r["source_pi"] for r in rows], ["-", "PI-B", "-"])
        self.assertEqual(result["PI-B"]["occupancies"], [{"rr_name": "visible"}])

    def test_request_scope_and_outstanding_are_per_submitted_document(self):
        """A matched item never represents an additional payable balance."""
        service = reimbursement_picker_service
        with patch.object(service, "can_view_all_rr", return_value=False):
            self.assertEqual(service._reimbursement_scope("authorized")["request_scope"], "mine")
        with patch.object(service, "can_view_all_rr", return_value=True):
            self.assertEqual(service._reimbursement_scope("mine")["request_scope"], "mine")
            self.assertEqual(service._reimbursement_scope("authorized")["request_scope"], "authorized")
        rows = [dict(rr_name="RR-1", docstatus=1, outstanding_amount=31.05, amount=100),
                dict(rr_name="RR-1", docstatus=1, outstanding_amount=31.05, amount=20),
                dict(rr_name="RR-2", docstatus=0, outstanding_amount=200, amount=200),
                dict(rr_name="RR-3", docstatus=1, outstanding_amount=0.01, amount=3.75)]
        self.assertEqual(service._reimbursement_balance(rows), 31.06)
        self.assertEqual(service._reimbursement_balance(rows[:1]), 31.05)

    def test_payer_gets_submitted_unpaid_count_excluding_drafts(self):
        """Users with Payment Entry create+submit see submitted unpaid count in sidebar."""
        unpaid_rows = [
            _Row(rr_name="RR-001", outstanding_amount=120.50),
            _Row(rr_name="RR-002", outstanding_amount=80.00),
        ]
        draft_rows = [
            _Row(rr_name="RR-D1", owner="preparer@example.com"),
            _Row(rr_name="RR-D2", owner="payer@example.com"),
        ]

        def fake_has_perm(doctype, ptype="read", *args, **kwargs):
            if doctype == "Reimbursement Request" and ptype == "read":
                return True
            if doctype == "Payment Entry" and ptype in ("create", "submit"):
                return True
            return False

        with (
            patch.object(reimbursement_picker_service.frappe, "has_permission", side_effect=fake_has_perm),
            patch.object(reimbursement_picker_service.frappe, "session", _Row(user="payer@example.com")),
            patch.object(
                reimbursement_picker_service.frappe.db,
                "sql",
                side_effect=[unpaid_rows, draft_rows],
            ),
            patch.object(
                reimbursement_picker_service,
                "filter_rows_by_doctype_permission",
                side_effect=lambda rows, dt, field: rows,
            ),
        ):
            summary = reimbursement_picker_service.get_reimbursement_reminder_summary(["TestCo"])

        self.assertTrue(summary["can_pay"])
        self.assertEqual(summary["unpaid_rr_count"], 2)
        self.assertEqual(summary["draft_rr_count"], 2)
        self.assertEqual(summary["own_draft_rr_count"], 1)
        self.assertEqual(summary["sidebar_badge_count"], 2)
        self.assertAlmostEqual(summary["rr_outstanding"], 200.50, places=2)

    def test_preparer_without_pay_perm_gets_own_draft_count(self):
        """Users without Payment Entry create+submit see only their own draft count in sidebar."""
        unpaid_rows = [_Row(rr_name="RR-001", outstanding_amount=500.00)]
        draft_rows = [
            _Row(rr_name="RR-D1", owner="preparer@example.com"),
            _Row(rr_name="RR-D2", owner="other@example.com"),
            _Row(rr_name="RR-D3", owner="preparer@example.com"),
        ]

        def fake_has_perm(doctype, ptype="read", *args, **kwargs):
            if doctype == "Reimbursement Request" and ptype == "read":
                return True
            return False

        with (
            patch.object(reimbursement_picker_service.frappe, "has_permission", side_effect=fake_has_perm),
            patch.object(reimbursement_picker_service.frappe, "session", _Row(user="preparer@example.com")),
            patch.object(
                reimbursement_picker_service.frappe.db,
                "sql",
                side_effect=[unpaid_rows, draft_rows],
            ),
            patch.object(
                reimbursement_picker_service,
                "filter_rows_by_doctype_permission",
                side_effect=lambda rows, dt, field: rows,
            ),
        ):
            summary = reimbursement_picker_service.get_reimbursement_reminder_summary(["TestCo"])

        self.assertFalse(summary["can_pay"])
        self.assertEqual(summary["unpaid_rr_count"], 1)
        self.assertEqual(summary["draft_rr_count"], 3)
        self.assertEqual(summary["own_draft_rr_count"], 2)
        self.assertEqual(summary["sidebar_badge_count"], 2)

    def test_row_permission_filtering_applies_to_counts_and_outstanding(self):
        """Row-level access filtering must constrain both counts and unpaid total."""
        unpaid_rows = [
            _Row(rr_name="RR-ALLOWED", outstanding_amount=100.00),
            _Row(rr_name="RR-RESTRICTED", outstanding_amount=900.00),
        ]
        draft_rows = [
            _Row(rr_name="RR-D-ALLOWED", owner="preparer@example.com"),
            _Row(rr_name="RR-D-RESTRICTED", owner="preparer@example.com"),
        ]

        def fake_filter(rows, doctype, field):
            return [r for r in rows if "RESTRICTED" not in r[field]]

        with (
            patch.object(reimbursement_picker_service.frappe, "has_permission", return_value=True),
            patch.object(reimbursement_picker_service.frappe, "session", _Row(user="preparer@example.com")),
            patch.object(
                reimbursement_picker_service.frappe.db,
                "sql",
                side_effect=[unpaid_rows, draft_rows],
            ),
            patch.object(
                reimbursement_picker_service,
                "filter_rows_by_doctype_permission",
                side_effect=fake_filter,
            ),
        ):
            summary = reimbursement_picker_service.get_reimbursement_reminder_summary(["TestCo"])

        self.assertEqual(summary["unpaid_rr_count"], 1)
        self.assertAlmostEqual(summary["rr_outstanding"], 100.00, places=2)
        self.assertEqual(summary["draft_rr_count"], 1)
        self.assertEqual(summary["own_draft_rr_count"], 1)

    def test_no_rr_read_permission_returns_zero(self):
        """Users lacking Reimbursement Request read permission must get zero counts."""
        with patch.object(reimbursement_picker_service.frappe, "has_permission", return_value=False):
            summary = reimbursement_picker_service.get_reimbursement_reminder_summary(["TestCo"])

        self.assertEqual(summary["sidebar_badge_count"], 0)
        self.assertEqual(summary["unpaid_rr_count"], 0)
        self.assertEqual(summary["draft_rr_count"], 0)
        self.assertEqual(summary["rr_outstanding"], 0.0)

    def test_pending_filter_excludes_drafts_in_doc_and_item_views(self):
        """Both doc summary and detail views must filter pending strictly to submitted unpaid."""
        captured_sql = []

        def fake_sql(sql, params=None, as_dict=False):
            captured_sql.append(sql)
            return []

        with (
            patch.object(reimbursement_picker_service, "assert_doctype_permission", return_value=True),
            patch.object(reimbursement_picker_service, "_get_target_companies", return_value=["TestCo"]),
            patch.object(reimbursement_picker_service.frappe.db, "sql", side_effect=fake_sql),
            patch.object(
                reimbursement_picker_service,
                "filter_rows_by_doctype_permission",
                side_effect=lambda rows, dt, field: rows,
            ),
            patch.object(reimbursement_picker_service, "attach_full_doc_details"),
            patch.object(reimbursement_picker_service.frappe, "has_permission", return_value=True),
        ):
            reimbursement_picker_service.get_reimbursement_picker_doc_summary_rows(
                company="TestCo", filters={"match_status": "pending"}
            )
            reimbursement_picker_service.get_reimbursement_picker_rows(
                company="TestCo", filters={"match_status": "pending"}
            )

        self.assertEqual(len(captured_sql), 2)
        for query in captured_sql:
            self.assertIn("rr.docstatus = 1 AND rr.outstanding_amount > 0.0001", query)
            self.assertNotIn("OR rr.docstatus = 0", query)

    def test_sidebar_notification_kpis_includes_reimbursement_picker(self):
        """Sidebar KPI endpoint must expose permission-scoped reimbursement-picker count."""
        with (
            patch.object(procurement_picker_service, "_resolve_companies", return_value=["TestCo"]),
            patch.object(procurement_picker_service.frappe, "has_permission", return_value=False),
            patch.object(procurement_picker_service.frappe.db, "exists", return_value=False),
            patch.object(
                reimbursement_picker_service,
                "get_reimbursement_reminder_summary",
                return_value={"sidebar_badge_count": 4},
            ) as mock_summary,
        ):
            kpis = procurement_picker_service.get_sidebar_notification_kpis(company="TestCo")

        mock_summary.assert_called_once_with(("TestCo",))
        self.assertEqual(kpis.get("reimbursement-picker"), 4)
