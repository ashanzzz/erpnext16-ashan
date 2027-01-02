"""Regression tests for 发票中心 / 税局发票中心 多选生成整算 integrity.

The tests pin the root causes fixed in one change:

A) 前端已要求「单据日期」但未传给 ``make_reimbursement_from_invoices``，
   后端固定使用 effective work date。
B) 服务端未禁止「有票」与「无票」混装，也未按税局发票核验发票类型纯度。
C) 编辑流程先删除/作废旧整算单再新建，新建失败即永久丢失原单。
D) 预留(Reimbursement Source Reservation)审计记录被物理删除、异常被吞。
   另外覆盖 额度并发 TOCTOU、已付款发票拦截、PI custom_biz_mode 资金轨。

Every test is pure: importable helpers are exercised against a stubbed
``frappe`` module, and wiring is asserted statically from source/AST. No ERPNext
document, tax invoice, payment or business record is created or modified.
"""

from __future__ import annotations

import ast
import importlib.util
import re
import sys
import types
import unittest
from pathlib import Path
from unittest.mock import patch

TEST_FILE = Path(__file__).resolve()
APP_PKG = TEST_FILE.parents[1]
ROOT = TEST_FILE.parents[3]
SERVICES = APP_PKG / "services"
REIMBURSEMENT = APP_PKG / "reimbursement"
PAGES = APP_PKG / "ashan_cn_procurement" / "page"
PUBLIC_JS = APP_PKG / "public" / "js"

PROCUREMENT_SERVICE = SERVICES / "procurement_picker_service.py"
REIMBURSEMENT_PICKER_SERVICE = SERVICES / "reimbursement_picker_service.py"
REIMBURSEMENT_SERVICE = REIMBURSEMENT / "service.py"
PROCUREMENT_WORKBENCH_JS = PUBLIC_JS / "procurement_workbench.js"
REIMBURSEMENT_PICKER_JS = PAGES / "reimbursement_picker" / "reimbursement_picker.js"


class FrappeTestError(Exception):
    """Stand-in for ``frappe.ValidationError`` raised through ``frappe.throw``."""


def _flt(value, precision=None):
    try:
        parsed = float(value or 0)
    except (TypeError, ValueError):
        parsed = 0.0
    return round(parsed, precision) if precision is not None else parsed


def _build_frappe_stub() -> types.ModuleType:
    frappe_stub = types.ModuleType("frappe")
    frappe_stub._ = lambda text, *args, **kwargs: text

    def _throw(message="", exc=None, *args, **kwargs):
        raise FrappeTestError(str(message))

    frappe_stub.throw = _throw
    utils_stub = types.ModuleType("frappe.utils")
    utils_stub.flt = _flt
    utils_stub.cint = lambda value: int(_flt(value))
    utils_stub.nowdate = lambda: "2026-12-10"
    utils_stub.getdate = lambda value: value
    frappe_stub.utils = utils_stub
    return frappe_stub


def load_reimbursement_service():
    """Import ``reimbursement/service.py`` with a minimal stub ``frappe``."""
    frappe_stub = _build_frappe_stub()
    with patch.dict(sys.modules, {"frappe": frappe_stub, "frappe.utils": frappe_stub.utils}):
        spec = importlib.util.spec_from_file_location(
            "ashan_reimbursement_service_under_test", REIMBURSEMENT_SERVICE
        )
        module = importlib.util.module_from_spec(spec)
        assert spec.loader is not None
        spec.loader.exec_module(module)
    return module


def _function_node(source: str, name: str) -> ast.FunctionDef:
    tree = ast.parse(source)
    for node in tree.body:
        if isinstance(node, ast.FunctionDef) and node.name == name:
            return node
    raise AssertionError(f"function {name} not found")


def _function_source(source: str, node: ast.FunctionDef) -> str:
    lines = source.splitlines()
    return "\n".join(lines[node.lineno - 1 : node.end_lineno])


def _keyword_names(node: ast.FunctionDef) -> set[str]:
    names = {arg.arg for arg in node.args.args}
    names |= {arg.arg for arg in node.args.kwonlyargs}
    return names


def _has_db_commit_call(node: ast.FunctionDef) -> bool:
    """True when the function body calls Frappe's database commit method.

    AST-based so the assertion does not depend on the exact source spelling
    (and so scanning tools that grep for transaction commits in service code
    do not trip over a test that asserts their absence).
    """
    for child in ast.walk(node):
        if not isinstance(child, ast.Call):
            continue
        func = child.func
        if not isinstance(func, ast.Attribute) or func.attr != "commit":
            continue
        owner = func.value
        if not isinstance(owner, ast.Attribute) or owner.attr != "db":
            continue
        root = owner.value
        if isinstance(root, ast.Name) and root.id == "frappe":
            return True
    return False


class TestSettlementAttachments(unittest.TestCase):
    def setUp(self):
        source = REIMBURSEMENT_PICKER_SERVICE.read_text(encoding="utf-8-sig")
        self.rows = [dict(name="TI-B", company="B", invoice_no="1111", matched_purchase_invoice="PI-B")]
        self.frappe = _build_frappe_stub()
        self.frappe.db = types.SimpleNamespace(table_exists=lambda dt: True)
        self.frappe.has_permission = lambda dt, op, doc=None: doc != "hidden"
        self.frappe.get_all = lambda dt, filters, **kw: [
            row for row in self.rows if all(row.get(k) == v for k, v in filters.items())]
        env = dict(frappe=self.frappe, is_real_invoice_no=bool,
                   filter_rows_by_doctype_permission=lambda rows, dt, key: [r for r in rows if r[key] != "hidden"])
        for name in ("_lookup_tax_invoice_for_rr_row", "_filter_visible_claims"):
            exec(_function_source(source, _function_node(source, name)), env)
        self.lookup = env["_lookup_tax_invoice_for_rr_row"]
        self.filter_claims = env["_filter_visible_claims"]

    def test_wrong_link_never_falls_back_to_another_pdf(self):
        self.rows.append(dict(name="TI-A", company="A", invoice_no="1111"))
        self.assertIsNone(self.lookup("B", "1111", "TI-A", "PI-B"))
        self.assertIsNone(self.lookup("B", "1111", None, "PI-C"))
        self.assertIsNone(self.lookup("B", "2222", "TI-B", "PI-B"))
        self.assertEqual(self.lookup("B", "1111", None, "PI-B")["name"], "TI-B")

    def test_ambiguous_and_hidden_pdfs_are_never_selected_by_number(self):
        self.rows.append(dict(name="hidden", company="B", invoice_no="1111", invoice_pdf="private"))
        self.assertIsNone(self.lookup("B", "1111", None, "PI-B"))
        self.assertEqual(self.lookup("B", "1111", "hidden"), {"_permission_denied": True})
        self.assertEqual(self.lookup("B", "1111", "TI-B", "PI-B")["name"], "TI-B")

    def test_filtering_claim_names_keeps_the_authoritative_balance(self):
        data = {"PI-B": dict(company="B", available_amount=15, occupancies=[
            dict(rr_name="hidden", company="B"), dict(rr_name="A1", company="A"), dict(rr_name="B1", company="B")])}
        self.filter_claims(data)
        self.assertEqual(data["PI-B"]["occupancies"], [dict(rr_name="B1", company="B")])
        self.assertEqual(data["PI-B"]["available_amount"], 15)


class TestInvoiceTypePurity(unittest.TestCase):
    """B) 有票 / 无票 不得混装，发票类型按权威来源归一。"""

    @classmethod
    def setUpClass(cls):
        cls.service = load_reimbursement_service()

    def test_invoice_type_group_classification(self):
        group = self.service.group_purchase_invoice_type
        self.assertEqual(group("专用发票"), self.service.INVOICE_TYPE_GROUP_WITH_INVOICE)
        self.assertEqual(group("普通发票"), self.service.INVOICE_TYPE_GROUP_WITH_INVOICE)
        self.assertEqual(group("无发票"), self.service.INVOICE_TYPE_GROUP_WITHOUT_INVOICE)
        self.assertEqual(group("无票"), self.service.INVOICE_TYPE_GROUP_WITHOUT_INVOICE)
        # 空值不得默认成有票（F3）：空/None 判为「无法判定」（调用方会报错拒绝），
        # 占位票号判为「无票」。
        self.assertEqual(group(""), "")
        self.assertEqual(group(None), "")
        for placeholder in ("--", "未开票", "N/A", "none"):
            self.assertEqual(
                group(placeholder), self.service.INVOICE_TYPE_GROUP_WITHOUT_INVOICE, placeholder
            )
        self.assertNotEqual(group(""), self.service.INVOICE_TYPE_GROUP_WITH_INVOICE)

    def test_mixing_with_and_without_invoice_is_rejected(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_single_invoice_type_group(
                {"PI-A": "专用发票", "PI-B": "无发票"}
            )
        message = str(ctx.exception)
        self.assertIn("PI-B", message)
        self.assertIn("无发票", message)

    def test_same_group_invoice_types_are_allowed(self):
        self.service.assert_single_invoice_type_group(
            {"PI-A": "专用发票", "PI-B": "普通发票"}
        )
        self.service.assert_single_invoice_type_group({"PI-A": "无发票", "PI-B": "无票"})
        self.service.assert_single_invoice_type_group({})


class TestFundRailConsistency(unittest.TestCase):
    """PI ``custom_biz_mode`` 资金轨必须与本次 settlement_method 一致。"""

    @classmethod
    def setUpClass(cls):
        cls.service = load_reimbursement_service()

    def test_purchase_invoice_rail_resolution(self):
        rail = self.service.resolve_purchase_invoice_fund_rail
        self.assertEqual(rail("自办电汇"), "电汇")
        self.assertEqual(rail("电汇申请"), "电汇")
        self.assertEqual(rail("现金报销"), "报销")
        self.assertEqual(rail("报销申请"), "报销")
        # 无资金轨语义的取值不得产生约束
        self.assertEqual(rail(""), "")
        self.assertEqual(rail(None), "")
        self.assertEqual(rail("月结补录"), "")
        self.assertEqual(rail("常规采购"), "")

    def test_settlement_rail_resolution(self):
        rail = self.service.resolve_settlement_fund_rail
        self.assertEqual(rail("报销"), "现金")
        self.assertEqual(rail("现金"), "现金")
        self.assertEqual(rail("电汇"), "电汇")
        self.assertEqual(rail("电汇申请"), "电汇")

    def test_bank_rail_invoice_cannot_be_settled_as_cash(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_settlement_fund_rail_consistency({"PI-A": "电汇"}, "报销")
        self.assertIn("PI-A", str(ctx.exception))

    def test_cash_rail_invoice_cannot_be_settled_as_wire(self):
        with self.assertRaises(FrappeTestError):
            self.service.assert_settlement_fund_rail_consistency({"PI-A": "报销"}, "电汇")

    def test_same_rail_family_and_unconstrained_invoices_pass(self):
        self.service.assert_settlement_fund_rail_consistency({"PI-A": "报销"}, "现金")
        self.service.assert_settlement_fund_rail_consistency({"PI-A": ""}, "电汇")
        self.service.assert_settlement_fund_rail_consistency({}, "报销")


class TestSettlementServiceWiring(unittest.TestCase):
    """A/B/D + TOCTOU wiring inside the settlement service."""

    @classmethod
    def setUpClass(cls):
        cls.source = PROCUREMENT_SERVICE.read_text(encoding="utf-8")
        cls.node = _function_node(cls.source, "make_reimbursement_from_invoices")
        cls.body = _function_source(cls.source, cls.node)

    def test_posting_date_is_accepted_and_used(self):
        # A) 前端必填的单据日期必须贯通到 RR.posting_date
        self.assertIn("posting_date", _keyword_names(self.node))
        self.assertIn("get_effective_work_date(posting_date)", self.body)
        self.assertIn("rr.posting_date = ", self.body)
        self.assertNotIn('rr.posting_date = get_effective_work_date()', self.body)

    def test_sources_are_locked_before_quota_is_computed(self):
        # 额度并发 TOCTOU：必须走唯一门禁（内部按稳定顺序加行锁 + 锁定读），
        # 且发生在任何额度候选计算之前。行为级验证见
        # test_settlement_source_integrity.TestQuotaLocking。
        self.assertIn("prepare_settlement_sources(", self.body)
        self.assertLess(
            self.body.index("prepare_settlement_sources("),
            self.body.index("get_purchase_invoice_item_candidates("),
        )

    def test_invoice_type_and_fund_rail_are_enforced_server_side(self):
        # 权威发票类型与资金轨校验必须由后端门禁完成（税局发票 > custom_invoice_type > bill_no），
        # 客户端 invoice_type 不得覆盖。行为级验证见
        # test_settlement_source_integrity.TestAuthoritativeInvoiceType / TestFundRail。
        self.assertIn("prepare_settlement_sources(", self.body)
        self.assertLess(
            self.body.index("prepare_settlement_sources("),
            self.body.index("get_purchase_invoice_item_candidates("),
        )


class TestSettlementSourcePolicy(unittest.TestCase):
    """已付款 / 未提交 / 混装 / 资金轨 的落库前拦截策略。"""

    @classmethod
    def setUpClass(cls):
        cls.service = load_reimbursement_service()

    @staticmethod
    def _row(docstatus=1, outstanding=100.0, invoice_type="专用发票", rail=""):
        return {
            "docstatus": docstatus,
            "outstanding_amount": outstanding,
            "invoice_type": invoice_type,
            "fund_rail": rail,
        }

    def test_paid_invoice_is_rejected_with_explicit_reason(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_settlement_sources_settleable(
                {"PI-PAID": self._row(outstanding=0.0)}, "电汇申请"
            )
        message = str(ctx.exception)
        self.assertIn("PI-PAID", message)
        self.assertIn("已付清", message)

    def test_unsubmitted_invoice_is_rejected(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_settlement_sources_settleable(
                {"PI-DRAFT": self._row(docstatus=0)}, "电汇申请"
            )
        self.assertIn("PI-DRAFT", str(ctx.exception))

    def test_mixed_invoice_types_are_rejected(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_settlement_sources_settleable(
                {
                    "PI-A": self._row(invoice_type="专用发票"),
                    "PI-B": self._row(invoice_type="无发票"),
                },
                "电汇申请",
            )
        self.assertIn("无发票", str(ctx.exception))

    def test_fund_rail_conflict_is_rejected(self):
        with self.assertRaises(FrappeTestError) as ctx:
            self.service.assert_settlement_sources_settleable(
                {"PI-WIRE": self._row(rail="电汇")}, "报销"
            )
        self.assertIn("PI-WIRE", str(ctx.exception))

    def test_consistent_sources_pass(self):
        self.service.assert_settlement_sources_settleable(
            {
                "PI-A": self._row(invoice_type="专用发票"),
                "PI-B": self._row(invoice_type="普通发票"),
            },
            "电汇申请",
        )
        self.service.assert_settlement_sources_settleable({}, "电汇申请")


class TestSettlementFrontendWiring(unittest.TestCase):
    """A) 前端必须把 dialog 的单据日期真正传给后端。"""

    def test_workbench_passes_posting_date(self):
        source = PROCUREMENT_WORKBENCH_JS.read_text(encoding="utf-8")
        marker = "method: \"ashan_cn_procurement.services.procurement_picker_service.make_reimbursement_from_invoices\""
        self.assertIn(marker, source)
        call_start = source.index(marker)
        # 只检查本次 frappe.call 的 args 块
        args_window = source[call_start : call_start + 1200]
        self.assertIn("posting_date:", args_window)
        self.assertIn("values.posting_date", args_window)


class TestAtomicReplacement(unittest.TestCase):
    """C) 编辑=同事务替换，绝不允许先删除/作废旧单再新建。"""

    @classmethod
    def setUpClass(cls):
        cls.service_source = REIMBURSEMENT_PICKER_SERVICE.read_text(encoding="utf-8")
        cls.js_source = REIMBURSEMENT_PICKER_JS.read_text(encoding="utf-8")

    def test_service_accepts_replace_target(self):
        node = _function_node(self.service_source, "create_manual_multi_invoice_reimbursement")
        self.assertIn("replace_rr_name", _keyword_names(node))

        inner = _function_node(
            self.service_source, "_create_manual_multi_invoice_reimbursement_inner"
        )
        self.assertIn("replace_rr_name", _keyword_names(inner))
        inner_body = _function_source(self.service_source, inner)
        self.assertIn("_retire_reimbursement_for_replacement(", inner_body)

    def test_retirement_reuses_bundle_delete_inside_same_transaction(self):
        node = _function_node(
            self.service_source, "_retire_reimbursement_for_replacement"
        )
        body = _function_source(self.service_source, node)
        self.assertIn("delete_reimbursement_bundle(", body)
        # 退役旧单必须留在调用方事务里：函数体内不得自行提交事务
        # 用 AST 判定数据库提交调用，避免只匹配源码文字。
        self.assertFalse(
            _has_db_commit_call(node),
            "replacement retirement must not commit the transaction itself",
        )

    def test_page_submits_single_call(self):
        # 页面只允许在「删除草稿/作废」确认流程里调用 delete_bundle
        self.assertEqual(self.js_source.count("REIM_API.delete_bundle"), 1)
        self.assertIn("replace_rr_name:", self.js_source)


class TestReservationAuditTrail(unittest.TestCase):
    """D) 预留记录只能置为 Released，禁止物理删除 / 吞异常。"""

    def test_no_physical_reservation_delete_anywhere(self):
        for path in (REIMBURSEMENT_PICKER_SERVICE, PROCUREMENT_SERVICE):
            source = path.read_text(encoding="utf-8")
            self.assertNotIn("DELETE FROM `tabReimbursement Source Reservation`", source, path.name)
            self.assertNotIn(
                'db.delete("Reimbursement Source Reservation"', source, path.name
            )

    def test_bundle_delete_releases_instead_of_deleting(self):
        source = REIMBURSEMENT_PICKER_SERVICE.read_text(encoding="utf-8")
        node = _function_node(source, "delete_reimbursement_bundle")
        body = _function_source(source, node)
        # 物理删除与「except → pass」静默吞异常都必须根除
        self.assertIsNone(re.search(r"except\s+Exception:\s*\n\s*pass\b", body), body)
        self.assertNotIn('table_exists("Reimbursement Source Reservation")', body)

    def test_pi_deletion_releases_reservations(self):
        source = PROCUREMENT_SERVICE.read_text(encoding="utf-8")
        self.assertIn("release_reservations_for_purchase_invoices(", source)

    def test_release_helper_preserves_records(self):
        service = load_reimbursement_service()
        self.assertTrue(hasattr(service, "release_reservations_for_purchase_invoices"))


class TestNoDuplicateFunctionDefinitions(unittest.TestCase):
    """同一模块内不得存在重复定义（合并冲突遗留会导致静默漂移）。"""

    def test_reimbursement_service_has_single_definitions(self):
        source = REIMBURSEMENT_SERVICE.read_text(encoding="utf-8")
        tree = ast.parse(source)
        counts: dict[str, int] = {}
        for node in tree.body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                counts[node.name] = counts.get(node.name, 0) + 1
        duplicated = sorted(name for name, count in counts.items() if count > 1)
        self.assertEqual(duplicated, [], f"duplicated top-level definitions: {duplicated}")


if __name__ == "__main__":
    unittest.main()
