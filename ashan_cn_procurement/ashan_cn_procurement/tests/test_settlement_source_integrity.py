"""Executable behaviour tests for the settlement integrity owner.

These tests run the real ``reimbursement/service.py`` (and the real picker
replacement/type helpers) against an in-memory Frappe stand-in, so they assert
decisions, amounts and raised errors — not source spelling. No ERPNext site,
document, invoice, tax invoice or payment is created, submitted or modified.

Covered defect classes (PR #101 rework):
  * authoritative invoice type — placeholders never default to 有票
  * 有票 / 无票 purity at the single backend gate
  * fund rail immutability, including cross-settlement (cross-RR) evidence
  * quota reads happen under row locks (locking read, not a stale snapshot)
  * paid-PI detection joins the Payment Entry parent, not the child docstatus
  * reservations are released with an audit trail, never deleted, never swallowed
  * invalid replacement targets fail loudly and the old->new link is recorded
"""

from __future__ import annotations

import sys
import unittest
from types import SimpleNamespace
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[2]
if str(APP_ROOT) not in sys.path:
    sys.path.insert(0, str(APP_ROOT))

from ashan_cn_procurement.tests.settlement_fake_site import (  # noqa: E402
    FakeFrappeError,
    FakeSite,
    Row,
    load_module,
)

SERVICE_MODULE = "ashan_cn_procurement.reimbursement.service"
PICKER_MODULE = "ashan_cn_procurement.services.reimbursement_picker_service"
COMPANY = "祺富"


def load_service(site: FakeSite):
    return load_module(SERVICE_MODULE, SERVICE_MODULE, site)


def load_picker(site: FakeSite):
    return load_module(PICKER_MODULE, PICKER_MODULE, site)


class SettlementTestCase(unittest.TestCase):
    """Base case: fresh fake site + freshly imported real service module."""

    def setUp(self):
        self.site = FakeSite()
        self.service = load_service(self.site)

    def assert_throws(self, callable_, *fragments, args=(), kwargs=None):
        with self.assertRaises(FakeFrappeError) as ctx:
            callable_(*args, **(kwargs or {}))
        message = str(ctx.exception)
        for fragment in fragments:
            self.assertIn(fragment, message)
        return message


class TestSettlementCandidateLines(SettlementTestCase):
    def test_paid_and_free_lines_keep_exact_quota(self):
        """Paid and zero-value lines survive selection without double counting."""
        common = dict(item_name="Item", description="Spec", qty=2, uom="Kg")
        paid = SimpleNamespace(name="L1", amount=50, custom_tax_amount=6.50, **common)
        free = SimpleNamespace(name="L2", amount=0, is_free_item="1", **common)
        invoice = SimpleNamespace(name="PI1", bill_no="B1", supplier="S1", outstanding_amount=56.50,
                                  items=[paid, free])
        quota = {"available_amount": 56.50}
        rows = self.service._make_candidates(invoice, invoice.items, set(), quota)
        self.assertEqual([(r["row"]["is_free_item"], r["row"]["amount"]) for r in rows], [(0, 56.50), (1, 0)])
        self.assertEqual(rows[1]["row"]["rate"], 0)
        self.assertEqual(self.service._make_candidates(invoice, invoice.items, {"L1", "L2"}, quota), [])


class TestAuthoritativeInvoiceType(SettlementTestCase):
    def test_placeholder_bill_numbers_never_count_as_has_invoice(self):
        placeholders = ["", "0", "00000000", "--", "无", "无发票", "无票", "未开票", "暂未收票", "N/A", "null", "None", "没有"]
        for index, placeholder in enumerate(placeholders):
            with self.subTest(placeholder=placeholder):
                site = FakeSite()
                service = load_service(site)
                name = f"PI-{index}"
                site.add_purchase_invoice(name, bill_no=placeholder, custom_invoice_type="")
                snapshot = service.get_settlement_source_snapshot(COMPANY, [name])
                self.assertEqual(snapshot[name]["invoice_group"], "无票", placeholder)
                self.assertEqual(snapshot[name]["invoice_type"], "无发票", placeholder)

    def test_real_tax_invoice_overrides_declared_no_invoice(self):
        self.site.add_purchase_invoice("PI-1", bill_no="", custom_invoice_type="无发票")
        self.site.tax_invoices["TI-1"] = {
            "name": "TI-1",
            "matched_purchase_invoice": "PI-1",
            "invoice_no": "26122000001098981511",
            "invoice_type": "专用发票",
            "company": COMPANY,
        }
        snapshot = self.service.get_settlement_source_snapshot(COMPANY, ["PI-1"])
        self.assertEqual(snapshot["PI-1"]["invoice_group"], "有票")
        self.assertEqual(snapshot["PI-1"]["invoice_type"], "专用发票")
        self.assertEqual(snapshot["PI-1"]["tax_invoice"], "TI-1")
        self.assertFalse(snapshot["PI-1"]["invoice_type_declared_conflict"])

    def test_declared_has_invoice_without_evidence_is_rejected(self):
        self.site.add_purchase_invoice("PI-1", bill_no="", custom_invoice_type="专用发票")
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "无法证明已取得发票",
            args=(COMPANY, ["PI-1"], "报销"),
        )

    def test_mixed_has_and_without_invoice_is_rejected(self):
        self.site.add_purchase_invoice("PI-1", bill_no="12345678", custom_invoice_type="专用发票")
        self.site.add_purchase_invoice("PI-2", bill_no="", custom_invoice_type="无发票")
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "严禁同时混入",
            args=(COMPANY, ["PI-1", "PI-2"], "报销"),
        )

    def test_client_declared_type_cannot_override_authoritative_type(self):
        self.site.add_purchase_invoice("PI-1", bill_no="", custom_invoice_type="无发票")
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "发票类型",
            args=(COMPANY, ["PI-1"], "报销"),
            kwargs={"declared_types": {"PI-1": "专用发票"}},
        )


class TestFundRail(SettlementTestCase):
    def test_invoice_bound_to_wire_rail_rejects_cash_settlement(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="自办电汇")
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "资金轨冲突",
            args=(COMPANY, ["PI-1"], "报销"),
        )
        # Same invoice, same rail -> allowed.
        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "电汇申请")

    def test_unconstrained_invoice_accepts_first_rail_then_binds_it(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="", grand_total=1000, outstanding_amount=1000)
        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")

        # A submitted settlement on the wire rail now binds the invoice.
        self.site.add_reimbursement_request("RR-1", total_amount=400, outstanding_amount=400, custom_biz_mode="电汇申请")
        self.site.add_claim("RR-1", "PI-1", 400)
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "资金轨冲突",
            args=(COMPANY, ["PI-1"], "报销"),
        )
        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "电汇申请")

    def test_draft_settlement_does_not_bind_the_rail(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="", grand_total=1000, outstanding_amount=1000)
        self.site.add_reimbursement_request("RR-1", docstatus=0, total_amount=400, custom_biz_mode="电汇申请")
        self.site.add_claim("RR-1", "PI-1", 400)
        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")

    def test_history_already_on_two_rails_is_reported_loudly(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="", grand_total=1000, outstanding_amount=1000)
        self.site.add_reimbursement_request("RR-1", total_amount=100, outstanding_amount=100, custom_biz_mode="电汇申请")
        self.site.add_reimbursement_request("RR-2", total_amount=100, outstanding_amount=100, custom_biz_mode="报销")
        self.site.add_claim("RR-1", "PI-1", 100)
        self.site.add_claim("RR-2", "PI-1", 100)
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "不同资金轨",
            args=(COMPANY, ["PI-1"], "报销"),
        )

    def test_cash_and_reimbursement_share_one_family(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="报销")
        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "现金")


class TestPaidAndUnsubmittedSources(SettlementTestCase):
    def test_fully_paid_invoice_is_rejected(self):
        self.site.add_purchase_invoice("PI-1", outstanding_amount=0.0)
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "已付清",
            args=(COMPANY, ["PI-1"], "报销"),
        )

    def test_partially_paid_invoice_keeps_its_remaining_amount(self):
        self.site.add_purchase_invoice("PI-1", grand_total=1000, outstanding_amount=400)
        snapshot = self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")
        self.assertAlmostEqual(snapshot["PI-1"]["outstanding_amount"], 400.0)
        self.assertAlmostEqual(snapshot["PI-1"]["available_amount"], 400.0)

    def test_paid_sources_can_be_allowed_for_historical_backfill(self):
        self.site.add_purchase_invoice("PI-1", outstanding_amount=0.0)
        snapshot = self.service.prepare_settlement_sources(
            COMPANY, ["PI-1"], "报销", allow_paid_sources=True
        )
        self.assertIn("PI-1", snapshot)

    def test_unsubmitted_invoice_is_rejected(self):
        self.site.add_purchase_invoice("PI-1", docstatus=0)
        self.assert_throws(
            self.service.prepare_settlement_sources,
            "尚未提交",
            args=(COMPANY, ["PI-1"], "报销"),
        )


class TestCompanyQuota(SettlementTestCase):
    """RR02 must give the same answer for a single document and a batch."""

    def setUp(self):
        super().setUp()
        for key in ("A", "B"):
            self.site.add_purchase_invoice(key, company=key, bill_no="11112222",
                                           grand_total=100, outstanding_amount=100)
        self.site.add_reimbursement_request("RR-B", company="B", total_amount=30, outstanding_amount=30)
        self.site.add_claim("RR-B", None, 30, invoice_no=" 11112222 ")

    def quota(self, names, **opts):
        return self.service.get_purchase_invoices_quota_map(names, **opts)

    def test_unlinked_claim_never_crosses_company_or_depends_on_order(self):
        for source in (None, "", "B"):
            self.site.reimbursement_items[0]["source_pi"] = source
            for locked in (True, False):
                for names in (["A"], ["B"], ["B", "A"], ["A", "B"]):
                    result = self.quota(names, locked=locked)
                    for key in names:
                        self.assertEqual(result[key]["available_amount"], 70 if key == "B" else 100)
                        self.assertEqual(len(result[key]["occupancies"]), int(key == "B"))
                    self.assertEqual(self.site.reimbursement_items[0]["source_pi"], source)

    def test_ambiguous_claim_blocks_even_when_only_one_candidate_is_loaded(self):
        self.site.purchase_invoices["A"]["company"] = "B"
        for status in (0, 1):
            self.site.reimbursement_requests["RR-B"]["docstatus"] = status
            for key in ("A", "B"):
                row = self.quota([key])[key]
                self.assertEqual(row["available_amount"], 0)
                self.assertTrue(row["requires_finance_review"])
                self.assertFalse(row["occupancies"])
                self.assert_throws(self.service.prepare_settlement_sources, "财务", args=("B", [key], "报销"))
        self.site.reimbursement_items[0]["source_pi"] = "B"
        self.assertEqual(self.quota(["A"])["A"]["available_amount"], 100)
        self.assertEqual(self.quota(["B"])["B"]["available_amount"], 70)

    def test_excluded_cancelled_and_placeholder_claims_do_not_reserve(self):
        self.assertEqual(self.quota(["B"], exclude_rr_name="RR-B")["B"]["available_amount"], 100)
        self.site.reimbursement_requests["RR-B"]["docstatus"] = 2
        self.assertEqual(self.quota(["B"])["B"]["available_amount"], 100)
        self.site.reimbursement_requests["RR-B"]["docstatus"] = 1
        self.site.purchase_invoices["B"]["bill_no"] = self.site.reimbursement_items[0]["invoice_no"] = "无票"
        self.assertEqual(self.quota(["B"])["B"]["available_amount"], 100)

    def test_wrong_explicit_company_pauses_without_returning_foreign_claim(self):
        self.site.reimbursement_items[0]["source_pi"] = "A"
        row = self.quota(["A"])["A"]
        self.assertFalse(row["occupancies"])
        self.assertEqual(row["occupied_amount"], 0)
        self.assert_throws(self.service.prepare_settlement_sources, "财务", args=("A", ["A"], "报销"))

    def test_manual_unlinked_invoice_number_in_foreign_company_does_not_block(self):
        self.site.add_purchase_invoice("PI-OTHER", company="C", bill_no="99999999")
        self.site.add_reimbursement_request("RR-OTHER", company="C")
        self.site.add_claim("RR-OTHER", None, 10, invoice_no="99999999")
        item = Row(invoice_no="99999999", source_pi="", amount=10, source_pi_item="")
        request = Row(company="B", invoice_items=[item], docstatus=0, is_new=lambda: True)
        self.service.validate_reimbursement_request_quotas(request)
        self.assertFalse(item.source_pi)

    def test_same_company_legacy_manual_number_requires_finance_review(self):
        self.site.add_reimbursement_request("RR-LOCAL", company="B", total_amount=10)
        self.site.add_claim("RR-LOCAL", None, 10, invoice_no="77777777")
        item = Row(invoice_no="77777777", source_pi="", amount=10)
        request = Row(company="B", invoice_items=[item], docstatus=0, is_new=lambda: True)
        self.assert_throws(
            self.service.validate_reimbursement_request_quotas,
            "请财务核对",
            args=(request,),
        )
        self.assertFalse(item.source_pi)

    def test_foreign_unlinked_historical_claim_does_not_block_local_manual_save(self):
        self.site.add_reimbursement_request("RR-FOREIGN", company="C", total_amount=100)
        self.site.add_claim("RR-FOREIGN", None, 50, invoice_no="77778888")
        row = Row(invoice_no="77778888", source_pi="", amount=50)
        request = Row(company="B", invoice_items=[row], docstatus=0, is_new=lambda: True)
        self.service.validate_reimbursement_request_quotas(request)
        self.assertFalse(row.source_pi)

    def test_local_manual_invoice_number_without_purchase_source_remains_unlinked(self):
        item = Row(invoice_no="22222222", source_pi="", amount=10, source_pi_item="")
        request = Row(company="B", invoice_items=[item], docstatus=0, is_new=lambda: True)
        self.service.validate_reimbursement_request_quotas(request)
        self.assertFalse(item.source_pi)

    def test_save_links_only_the_unique_local_invoice_and_never_guesses(self):
        item = Row(invoice_no="11112222", source_pi="", amount=10, source_pi_item="")
        request = Row(company="B", invoice_items=[item], docstatus=0, is_new=lambda: True)
        self.service.validate_reimbursement_request_quotas(request)
        self.assertEqual(item.source_pi, "B")
        item.source_pi = ""
        self.site.purchase_invoices["A"]["company"] = "B"
        self.assert_throws(self.service.validate_reimbursement_request_quotas, "财务", args=(request,))
        self.assertEqual(item.source_pi, "")
        self.site.purchase_invoices["A"]["company"] = "A"
        item.update(invoice_no="99999999")
        self.service.validate_reimbursement_request_quotas(request)
        self.assertEqual(item.source_pi, "")
        item.update(invoice_no="11112222")
        self.service.validate_reimbursement_request_quotas(request)
        self.assertEqual(item.source_pi, "B")
        self.site.purchase_invoices["C"] = dict(self.site.purchase_invoices["B"], name="C", company="B")
        item.source_pi = ""
        self.assert_throws(self.service.validate_reimbursement_request_quotas, "财务", args=(request,))
        self.assertFalse(item.source_pi)

    def test_locked_resolution_detects_concurrent_second_candidate(self):
        with self.site.snapshot_isolation():
            self.assertEqual(self.quota(["B"])["B"]["available_amount"], 70)
            self.site.add_purchase_invoice("C", company="B", bill_no="11112222")
            self.assert_throws(self.service.prepare_settlement_sources, "财务", args=("B", ["B"], "报销"))


    def test_items_are_scoped_per_invoice(self):
        self.site.reimbursement_items[0].update(source_pi="B", source_pi_item="B-line")
        rows = self.quota(["A", "B"])
        self.assertEqual(rows["A"]["item_occupied"], {})
        self.assertEqual(rows["B"]["item_occupied"], {"B-line": 30})

    def test_wrong_bill_or_only_foreign_candidate_never_links(self):
        item = Row(invoice_no="11112222", source_pi="", amount=10)
        request = Row(company="C", invoice_items=[item], docstatus=0, is_new=lambda: True)
        self.service.validate_reimbursement_request_quotas(request)
        self.assertFalse(item.source_pi)
        request.company = "B"
        item.update(invoice_no="99998888")
        self.service.validate_reimbursement_request_quotas(request)
        self.assertFalse(item.source_pi)
        item.update(source_pi="B", invoice_no="11112222")
        self.service.validate_reimbursement_request_quotas(request)
        self.assertEqual(item.source_pi, "B")
        item.update(invoice_no="99998888")
        self.assert_throws(self.service.validate_reimbursement_request_quotas, "财务", args=(request,))

    def test_number_only_tax_invoice_does_not_attach_to_two_sources(self):
        self.site.reimbursement_items.clear()
        self.site.tax_invoices["TI"] = dict(name="TI", company="B", invoice_no="11112222",
                                            invoice_type="专用发票", matched_purchase_invoice="")
        self.assertEqual(self.quota(["B"])["B"]["tax_invoice"], "TI")
        self.site.purchase_invoices["A"]["company"] = "B"
        self.assertTrue(self.quota(["B"])["B"]["requires_finance_review"])
        self.site.tax_invoices["TI"]["matched_purchase_invoice"] = "A"
        self.assertFalse(self.quota(["B"])["B"]["tax_invoice"])
        self.assertEqual(self.quota(["A"])["A"]["tax_invoice"], "TI")

    def test_explicit_foreign_tax_invoice_is_not_attached(self):
        self.site.tax_invoices["TI"] = dict(name="TI", company="B", invoice_no="11112222",
                                            invoice_type="专用发票", matched_purchase_invoice="A")
        row = self.quota(["A"])["A"]
        self.assertTrue(row["requires_finance_review"])
        self.assertFalse(row["tax_invoice"])


class TestQuotaLocking(SettlementTestCase):
    def test_settlement_gate_locks_rows_and_claim_rows_before_reading(self):
        self.site.add_purchase_invoice("PI-1", custom_biz_mode="")
        self.site.add_reimbursement_request("RR-1", total_amount=100, custom_biz_mode="报销")
        self.site.add_claim("RR-1", "PI-1", 100)

        self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")

        locking = " || ".join(self.site.locking_reads)
        self.assertIn("`tabPurchase Invoice`", locking)
        self.assertIn("`tabReimbursement Invoice Item`", locking)

    def test_plain_quota_read_is_not_locking_and_locked_read_is(self):
        self.site.add_purchase_invoice("PI-1")
        self.service.get_purchase_invoices_quota_map(["PI-1"])
        self.assertEqual(self.site.locking_reads, [])

        self.service.get_purchase_invoices_quota_map(["PI-1"], locked=True)
        self.assertTrue(any("FOR UPDATE" in sql.upper() for sql in self.site.locking_reads))

    def test_locked_read_sees_claims_committed_after_the_caller_started(self):
        self.site.add_purchase_invoice("PI-1", grand_total=1000, outstanding_amount=1000)
        # One REPEATABLE READ transaction: the caller's first plain read freezes
        # the read view, and a competing settlement commits afterwards.
        with self.site.snapshot_isolation():
            self.service.get_purchase_invoices_quota_map(["PI-1"])
            self.site.add_reimbursement_request("RR-1", total_amount=600, custom_biz_mode="报销")
            self.site.add_claim("RR-1", "PI-1", 600)

            snapshot = self.service.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")

        self.assertAlmostEqual(snapshot["PI-1"]["occupied_amount"], 600.0)
        self.assertAlmostEqual(snapshot["PI-1"]["available_amount"], 400.0)

    def test_plain_quota_read_inside_the_read_view_stays_stale(self):
        # Control for the test above: proves the fake site really models the
        # snapshot, i.e. that a plain read would have missed the competing claim.
        self.site.add_purchase_invoice("PI-1", grand_total=1000, outstanding_amount=1000)
        with self.site.snapshot_isolation():
            self.service.get_purchase_invoices_quota_map(["PI-1"])
            self.site.add_reimbursement_request("RR-1", total_amount=600, custom_biz_mode="报销")
            self.site.add_claim("RR-1", "PI-1", 600)

            stale = self.service.get_purchase_invoices_quota_map(["PI-1"])

        self.assertAlmostEqual(stale["PI-1"]["occupied_amount"], 0.0)
        self.assertAlmostEqual(stale["PI-1"]["available_amount"], 1000.0)


class TestSubmittedPaymentDetection(SettlementTestCase):
    def test_submitted_payment_is_detected_via_parent_docstatus(self):
        self.site.add_purchase_invoice("PI-1")
        self.site.add_payment("PE-1", "PI-1", 300, docstatus=1)
        payments = self.service.get_purchase_invoice_submitted_payments(["PI-1"])
        self.assertEqual(len(payments["submitted"]["PI-1"]), 1)
        self.assertEqual(payments["submitted"]["PI-1"][0]["payment_entry"], "PE-1")
        self.assertFalse(payments["draft"])

    def test_draft_payment_is_reported_separately_and_does_not_block(self):
        self.site.add_purchase_invoice("PI-1")
        self.site.add_payment("PE-1", "PI-1", 300, docstatus=0)
        payments = self.service.get_purchase_invoice_submitted_payments(["PI-1"])
        self.assertFalse(payments["submitted"])
        self.assertEqual(len(payments["draft"]["PI-1"]), 1)

    def test_cancelled_payment_is_ignored(self):
        self.site.add_purchase_invoice("PI-1")
        self.site.add_payment("PE-1", "PI-1", 300, docstatus=2)
        payments = self.service.get_purchase_invoice_submitted_payments(["PI-1"])
        self.assertFalse(payments["submitted"])
        self.assertFalse(payments["draft"])


class TestReservationRelease(SettlementTestCase):
    def _add_reservation(self, name, pi_name, status="Submitted"):
        self.site.reservations[name] = {
            "name": name,
            "source_purchase_invoice": pi_name,
            "status": status,
            "reimbursement_request": "RR-1",
        }

    def test_release_keeps_the_record_and_writes_an_audit_comment(self):
        self.site.add_purchase_invoice("PI-1")
        self._add_reservation("RES-1", "PI-1")

        result = self.service.release_reservations_for_purchase_invoices(
            ["PI-1"], reason="整算单作废"
        )

        self.assertEqual(result["released"], ["RES-1"])
        self.assertEqual(result["failed"], [])
        self.assertIn("RES-1", self.site.reservations)  # never physically deleted
        self.assertEqual(self.site.reservations["RES-1"]["status"], "Released")
        audit = [c for c in self.site.comments if "释放审计" in c["content"]]
        self.assertEqual(len(audit), 1)
        self.assertIn("整算单作废", audit[0]["content"])

    def test_already_released_reservation_is_left_alone(self):
        self.site.add_purchase_invoice("PI-1")
        self._add_reservation("RES-1", "PI-1", status="Released")
        result = self.service.release_reservations_for_purchase_invoices(["PI-1"])
        self.assertEqual(result, {"released": [], "failed": []})

    def test_one_failure_is_reported_without_hiding_the_rest(self):
        self.site.add_purchase_invoice("PI-1")
        self._add_reservation("RES-1", "PI-1")
        self._add_reservation("RES-2", "PI-1")

        original_set_value = self.site.db.set_value

        def _flaky_set_value(doctype, name, values, *args, **kwargs):
            if name == "RES-2":
                raise RuntimeError("row is locked")
            return original_set_value(doctype, name, values, *args, **kwargs)

        self.site.db.set_value = _flaky_set_value
        result = self.service.release_reservations_for_purchase_invoices(["PI-1"])

        self.assertEqual(result["released"], ["RES-1"])
        self.assertEqual([f["reservation"] for f in result["failed"]], ["RES-2"])
        self.assertIn("row is locked", result["failed"][0]["error"])
        self.assertTrue(self.site.logged_errors)


class TestReplacementRetirement(unittest.TestCase):
    def setUp(self):
        self.site = FakeSite()
        self.picker = load_picker(self.site)
        # Deleting the old bundle is exercised elsewhere; here we assert the guard
        # and the audit link, so the delete is a no-op recording the call.
        self.deleted = []
        self.picker.delete_reimbursement_bundle = lambda name: self.deleted.append(name)

    def test_missing_target_raises_instead_of_being_ignored(self):
        with self.assertRaises(FakeFrappeError) as ctx:
            self.picker._retire_reimbursement_for_replacement("RR-GONE", COMPANY)
        self.assertIn("不存在", str(ctx.exception))
        self.assertEqual(self.deleted, [])

    def test_cross_company_target_raises(self):
        self.site.add_reimbursement_request("RR-1", company="吉众")
        with self.assertRaises(FakeFrappeError) as ctx:
            self.picker._retire_reimbursement_for_replacement("RR-1", COMPANY)
        self.assertIn("禁止跨公司替换", str(ctx.exception))

    def test_cancelled_target_raises(self):
        self.site.add_reimbursement_request("RR-1", docstatus=2)
        with self.assertRaises(FakeFrappeError) as ctx:
            self.picker._retire_reimbursement_for_replacement("RR-1", COMPANY)
        self.assertIn("已作废", str(ctx.exception))

    def test_paid_target_cannot_be_replaced(self):
        self.site.add_reimbursement_request(
            "RR-1", total_amount=1000, outstanding_amount=400, paid_amount=600
        )
        with self.assertRaises(FakeFrappeError) as ctx:
            self.picker._retire_reimbursement_for_replacement("RR-1", COMPANY)
        self.assertIn("已发生付款", str(ctx.exception))
        self.assertEqual(self.deleted, [])

    def test_valid_target_is_retired_and_linked_to_the_new_document(self):
        self.site.add_reimbursement_request("RR-OLD", total_amount=1000, outstanding_amount=1000)
        self.site.add_reimbursement_request("RR-NEW", total_amount=1000, outstanding_amount=1000)

        retired = self.picker._retire_reimbursement_for_replacement("RR-OLD", COMPANY)
        self.assertEqual(retired, "RR-OLD")
        self.assertEqual(self.deleted, ["RR-OLD"])

        audit = self.picker._record_replacement_audit("RR-OLD", "RR-NEW")
        self.assertEqual(audit, {"new": True, "old": True})

        contents = [c["content"] for c in self.site.comments]
        self.assertTrue(
            any(self.picker.REPLACEMENT_AUDIT_REPLACED_BY in text and "RR-NEW" in text for text in contents)
        )
        self.assertTrue(
            any(self.picker.REPLACEMENT_AUDIT_REPLACED_FROM in text and "RR-OLD" in text for text in contents)
        )


class TestManualRowInvoiceType(unittest.TestCase):
    def setUp(self):
        self.site = FakeSite()
        self.picker = load_picker(self.site)

    def test_linked_row_uses_authoritative_type_and_rejects_client_override(self):
        self.site.add_purchase_invoice("PI-1", bill_no="", custom_invoice_type="无发票")
        snapshot = self.picker.prepare_settlement_sources(COMPANY, ["PI-1"], "报销")
        with self.assertRaises(FakeFrappeError):
            self.picker._resolve_manual_row_invoice_type(
                {"source_pi": "PI-1", "invoice_type": "专用发票"}, 1, snapshot
            )
        label, group = self.picker._resolve_manual_row_invoice_type(
            {"source_pi": "PI-1", "invoice_type": "无发票"}, 1, snapshot
        )
        self.assertEqual((label, group), ("无发票", "无票"))

    def test_new_row_without_a_type_is_rejected_instead_of_defaulting(self):
        with self.assertRaises(FakeFrappeError) as ctx:
            self.picker._resolve_manual_row_invoice_type({"invoice_type": ""}, 1, {})
        self.assertIn("发票类型", str(ctx.exception))

    def test_new_row_with_valid_type_maps_to_the_right_group(self):
        label, group = self.picker._resolve_manual_row_invoice_type(
            {"invoice_type": "普通发票"}, 2, {}
        )
        self.assertEqual((label, group), ("普通发票", "有票"))
        label, group = self.picker._resolve_manual_row_invoice_type(
            {"invoice_type": "无发票"}, 3, {}
        )
        self.assertEqual((label, group), ("无发票", "无票"))


if __name__ == "__main__":
    unittest.main()
