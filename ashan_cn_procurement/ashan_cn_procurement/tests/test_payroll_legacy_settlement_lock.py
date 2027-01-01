"""Regression tests for immutable states in the retired payroll settlement workbench."""

from __future__ import annotations

import importlib.util
from pathlib import Path
import sys
from types import ModuleType, SimpleNamespace
import unittest
from unittest.mock import Mock, patch

ROOT = Path(__file__).resolve().parents[3]
PAGE_MODULE = (
    ROOT
    / "ashan_cn_procurement"
    / "ashan_cn_procurement"
    / "ashan_cn_procurement"
    / "page"
    / "payroll_settlement_workbench"
    / "payroll_settlement_workbench.py"
)


class ValidationError(Exception):
    pass


class FakeSettlement:
    def __init__(self, status="草稿"):
        self.name = "天津吉众科技有限公司-薪资月结-2026-12"
        self.status = status
        self.company = "天津吉众科技有限公司"
        self.period_month = "2026-12"
        self.set_calls = []
        self.append_calls = []
        self.save = Mock()

    def get(self, fieldname, default=None):
        return getattr(self, fieldname, default)

    def set(self, fieldname, value):
        self.set_calls.append((fieldname, value))

    def append(self, fieldname, value):
        self.append_calls.append((fieldname, value))


def load_page_module(settlement):
    """Load the existing Page module with narrow Frappe/service stubs."""
    frappe = ModuleType("frappe")
    frappe.ValidationError = ValidationError
    frappe._ = lambda value: value
    frappe.throw = lambda message, exc=None: (_ for _ in ()).throw((exc or ValidationError)(message))
    frappe.whitelist = lambda **_kwargs: lambda fn: fn
    frappe.db = SimpleNamespace(exists=Mock(return_value=True))
    frappe.get_doc = Mock(return_value=settlement)
    frappe.new_doc = Mock(return_value=settlement)

    payroll_service = ModuleType("ashan_cn_procurement.services.payroll_settlement_service")
    payroll_service.check_payroll_workbench_permission = Mock()
    authorization = ModuleType("ashan_cn_procurement.services.authorization_service")
    authorization.get_allowed_companies = Mock(return_value=None)
    authorization.assert_payroll_access = Mock()
    engine = ModuleType("ashan_cn_procurement.ashan_cn_procurement.payroll_engine")
    engine.AshanPayrollCalculator = object
    stubs = {
        "frappe": frappe,
        "ashan_cn_procurement.services.payroll_settlement_service": payroll_service,
        "ashan_cn_procurement.services.authorization_service": authorization,
        "ashan_cn_procurement.ashan_cn_procurement.payroll_engine": engine,
    }
    spec = importlib.util.spec_from_file_location("payroll_settlement_workbench_lock_test", PAGE_MODULE)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
        frappe.db.get_table_columns = Mock(return_value=module._PROFILE_FIELDS)
        return module, frappe


def load_doctype_controller():
    """Load the legacy DocType controller with narrow Frappe stubs."""
    frappe = ModuleType("frappe")
    frappe.ValidationError = ValidationError
    frappe.throw = lambda message, exc=None: (_ for _ in ()).throw((exc or ValidationError)(message))
    model = ModuleType("frappe.model")
    document_module = ModuleType("frappe.model.document")
    document_module.Document = type("Document", (), {})
    stubs = {
        "frappe": frappe,
        "frappe.model": model,
        "frappe.model.document": document_module,
    }
    controller_path = PAGE_MODULE.parents[2] / "doctype" / "ashan_payroll_settlement" / "ashan_payroll_settlement.py"
    spec = importlib.util.spec_from_file_location("ashan_legacy_payroll_controller_test", controller_path)
    module = importlib.util.module_from_spec(spec)
    assert spec and spec.loader
    with patch.dict(sys.modules, stubs):
        spec.loader.exec_module(module)
    return module


class TestPayrollLegacySettlementLock(unittest.TestCase):
    def test_direct_doctype_save_rejects_locked_and_issued_records(self):
        module = load_doctype_controller()
        for status in ("已核定锁定", "已发放", "已归档发放"):
            with self.subTest(status=status):
                doc = module.AshanPayrollSettlement()
                doc.get_doc_before_save = Mock(return_value=SimpleNamespace(status=status))
                with self.assertRaisesRegex(ValidationError, status):
                    doc.validate()

    def test_direct_doctype_save_keeps_drafts_editable(self):
        module = load_doctype_controller()
        doc = module.AshanPayrollSettlement()
        doc.get_doc_before_save = Mock(return_value=SimpleNamespace(status="草稿"))
        self.assertIsNone(doc.validate())

    def test_locked_doctype_form_is_read_only(self):
        script = PAGE_MODULE.parents[2].joinpath(
            "doctype", "ashan_payroll_settlement", "ashan_payroll_settlement.js"
        ).read_text(encoding="utf-8")
        self.assertIn("frm.disable_save()", script)
        self.assertIn("'已核定锁定', '已发放', '已归档发放'", script)

    def test_locked_settlement_cannot_be_reset_or_have_items_replaced(self):
        settlement = FakeSettlement(status="已核定锁定")
        module, frappe = load_page_module(settlement)

        with patch.object(module, "check_payroll_workbench_permission"):
            with self.assertRaisesRegex(ValidationError, "已核定锁定"):
                module.save_payroll_settlement(
                    {
                        "company": settlement.company,
                        "period_month": "2026-12",
                        "items": [{"employee_no": "SHOULD-NOT-REPLACE"}],
                    }
                )

        self.assertEqual(settlement.status, "已核定锁定")
        self.assertEqual(settlement.set_calls, [])
        self.assertEqual(settlement.append_calls, [])
        settlement.save.assert_not_called()
        frappe.get_doc.assert_called_once_with("Ashan Payroll Settlement", settlement.name)

    def test_import_rejects_locked_period_before_parsing_or_writing(self):
        settlement = FakeSettlement(status="已核定锁定")
        module, frappe = load_page_module(settlement)
        company_permission = Mock()

        with patch.object(module, "check_payroll_workbench_permission", company_permission), patch.object(
            module.openpyxl, "load_workbook"
        ) as load_workbook:
            with self.assertRaisesRegex(ValidationError, "已核定锁定"):
                module.upload_boss_payroll_file(
                    filedata="not-a-workbook",
                    filename="工资表.xlsx",
                    period_month="2026-12",
                    company=settlement.company,
                )

        company_permission.assert_called_once_with("write", settlement.company)
        load_workbook.assert_not_called()
        settlement.save.assert_not_called()
        frappe.get_doc.assert_called_once_with("Ashan Payroll Settlement", settlement.name)

    def test_issued_state_is_treated_as_read_only_for_snapshot_and_actions(self):
        settlement = FakeSettlement(status="已发放")
        module, _frappe = load_page_module(settlement)

        self.assertTrue(module._is_legacy_settlement_locked(settlement))
        source = PAGE_MODULE.read_text(encoding="utf-8")
        self.assertIn("if _is_legacy_settlement_locked(settle_doc):", source)

        script = PAGE_MODULE.with_suffix(".js").read_text(encoding="utf-8")
        self.assertIn("['已核定锁定', '已发放', '已归档发放']", script)
        self.assertIn("sync_settlement_action_states", script)
        self.assertIn("if (this.is_settlement_locked())", script)
        self.assertNotIn('id="btn-finalize"', script)

    def test_incompatible_profile_does_not_calculate_or_output_zero_payslips(self):
        settlement = FakeSettlement()
        module, frappe = load_page_module(settlement)
        frappe.db.exists.return_value = False
        frappe.db.get_table_columns.return_value = ["name", "employee_no"]
        frappe.get_all = Mock(return_value=[])
        args = (settlement.period_month, settlement.company)
        state = module.get_payroll_workbench_data(*args)
        self.assertTrue(state["legacy_unavailable"])
        self.assertNotIn("summary", state)
        self.assertNotIn("items", state)
        for fn in (module.get_payslip_print_data, module.export_payroll_excel):
            with self.assertRaisesRegex(ValidationError, "档案字段"):
                fn(*args)
        with self.assertRaisesRegex(ValidationError, "档案字段"):
            module.save_payroll_settlement({"company": settlement.company, "period_month": settlement.period_month})
        with self.assertRaisesRegex(ValidationError, "档案字段"):
            module.upload_boss_payroll_file("invalid", "test.xlsx", *args)
        settlement.save.assert_not_called()
        self.assertTrue(all(call.args[0] == "Ashan Holiday Calendar" for call in frappe.get_all.call_args_list))

    def test_locked_snapshot_works_without_current_profile_columns(self):
        settlement = FakeSettlement(status="已发放")
        settlement.check_permission = Mock()
        settlement.full_work_days, settlement.full_work_hours, settlement.fixed_work_hours = 20, 160, 172
        settlement.tax_cycle_start_month = "2025-12"
        settlement.settlement_items = [SimpleNamespace(as_dict=lambda: {"net_pay": 1.05})]
        module, frappe = load_page_module(settlement)
        frappe.get_all = Mock(return_value=[])
        args = (settlement.period_month, settlement.company)
        data = module.get_payroll_workbench_data(*args)
        self.assertEqual(data["summary"]["total_net_pay"], 1.05)
        self.assertEqual(data["full_work_days"], 20)
        self.assertTrue(data["locked"])
        settlement.check_permission.assert_called_once_with("read")
        self.assertEqual(module.get_payslip_print_data(*args)["items"], data["items"])
        frappe.db.get_table_columns.assert_not_called()

    def test_unlocked_draft_is_not_marked_locked(self):
        module, _frappe = load_page_module(FakeSettlement(status="草稿"))
        self.assertFalse(module._is_legacy_settlement_locked(FakeSettlement(status="草稿")))

    def test_issued_settlement_is_also_immutable(self):
        settlement = FakeSettlement(status="已发放")
        module, _frappe = load_page_module(settlement)

        with patch.object(module, "check_payroll_workbench_permission"):
            with self.assertRaisesRegex(ValidationError, "已发放"):
                module.save_payroll_settlement(
                    {"company": settlement.company, "period_month": "2026-12"}
                )

        settlement.save.assert_not_called()

    def test_draft_settlement_remains_editable_through_existing_endpoint(self):
        settlement = FakeSettlement(status="草稿")
        module, _frappe = load_page_module(settlement)

        with patch.object(module, "check_payroll_workbench_permission"):
            result = module.save_payroll_settlement(
                {
                    "company": settlement.company,
                    "period_month": "2026-12",
                    "summary": {"total_net_pay": 100},
                    "items": [{"employee_no": "EMP-1"}],
                }
            )

        self.assertTrue(result["success"])
        self.assertEqual(settlement.status, "草稿")
        self.assertEqual(settlement.get("total_net_pay"), 100)
        self.assertEqual(settlement.set_calls, [("settlement_items", [])])
        self.assertEqual(settlement.append_calls, [("settlement_items", {"employee_no": "EMP-1"})])
        settlement.save.assert_called_once()
        self.assertIs(settlement.save.call_args.kwargs.get("ignore_permissions"), True)

    def test_client_removes_retired_finalize_action_and_disables_locked_edits(self):
        script = PAGE_MODULE.with_suffix(".js").read_text(encoding="utf-8")
        self.assertNotIn('id="btn-finalize"', script)
        self.assertIn("sync_settlement_action_states", script)
        self.assertIn("this.is_settlement_locked()", script)
        self.assertIn("prop('disabled', isLocked)", script)
        self.assertIn("if (this.is_settlement_locked())", script)


if __name__ == "__main__":
    unittest.main()
