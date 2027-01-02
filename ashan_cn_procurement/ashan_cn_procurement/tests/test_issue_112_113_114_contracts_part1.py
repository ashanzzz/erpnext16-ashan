# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Comprehensive behavioral, runtime, and contract tests for Issues #113, #114, and #112."""

from __future__ import annotations

import ast
import importlib.util
import json
import re
import subprocess
import sys
import types
import unittest
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
PAGE_DIR = PKG / "ashan_cn_procurement" / "page"
SVC_DIR = PKG / "services"
PUB_JS = PKG / "public" / "js"
PUB_CSS = PKG / "public" / "css"

if str(ROOT / "ashan_cn_procurement") not in sys.path:
    sys.path.insert(0, str(ROOT / "ashan_cn_procurement"))


def _read(path: Path) -> str:
    return path.read_text(encoding="utf-8")


def _run_node(script: str) -> dict:
    proc = subprocess.run(
        ["node", "-e", script],
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        raise AssertionError(
            f"Node harness failed (exit {proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}"
        )
    stdout = proc.stdout.strip()
    if not stdout:
        return {}
    return json.loads(stdout.splitlines()[-1])


def _count_html_table_cells(row_html: str, tag: str) -> int:
    total = 0
    for m in re.finditer(rf"<{tag}\b([^>]*)>", row_html, flags=re.IGNORECASE):
        attrs = m.group(1)
        cm = re.search(r'\bcolspan\s*=\s*["\']?(\d+)', attrs, flags=re.IGNORECASE)
        total += int(cm.group(1)) if cm else 1
    return total


class _DeadlockError(Exception):
    pass


def _install_mock_frappe():
    mock_frappe = types.ModuleType("frappe")
    mock_frappe.__path__ = []
    mock_frappe._ = lambda msg: msg
    mock_frappe.whitelist = lambda *a, **kw: (lambda fn: fn)
    mock_frappe.ValidationError = type("ValidationError", (Exception,), {})
    mock_frappe.PermissionError = type("PermissionError", (Exception,), {})
    mock_frappe.QueryDeadlockError = _DeadlockError

    def _throw(msg, exc=None):
        if exc:
            raise exc(msg)
        raise mock_frappe.ValidationError(msg)

    mock_frappe.throw = _throw
    mock_frappe.msgprint = lambda *a, **kw: None
    mock_frappe.log_error = lambda *a, **kw: None
    mock_frappe.logger = lambda *a, **kw: types.SimpleNamespace(
        info=lambda *x, **y: None,
        warning=lambda *x, **y: None,
        error=lambda *x, **y: None,
        debug=lambda *x, **y: None,
    )
    mock_frappe.session = types.SimpleNamespace(user="Administrator")
    mock_frappe.flags = types.SimpleNamespace(in_test=True)
    mock_frappe.get_roles = lambda *a, **kw: ["System Manager", "Accounts Manager"]
    mock_frappe.has_permission = lambda *a, **kw: True

    mock_utils = types.ModuleType("frappe.utils")
    mock_utils.flt = lambda v=0, precision=None: (
        round(float(v or 0), int(precision)) if precision is not None else float(v or 0)
    )
    mock_utils.cint = lambda v=0: int(float(v or 0))
    mock_utils.getdate = lambda v=None: types.SimpleNamespace(day=int(str(v or "2026-10-01").split("-")[-1]))
    mock_utils.now_datetime = lambda: datetime(2026, 10, 15, 10, 0, 0)
    mock_utils.today = lambda: "2026-10-15"
    mock_utils.nowdate = lambda: "2026-10-15"
    mock_utils.escape_html = lambda s: str(s or "")

    mock_core = types.ModuleType("frappe.core")
    mock_core.__path__ = []
    mock_core_dt = types.ModuleType("frappe.core.doctype")
    mock_core_dt.__path__ = []
    mock_al_pkg = types.ModuleType("frappe.core.doctype.access_log")
    mock_al_pkg.__path__ = []
    mock_al = types.ModuleType("frappe.core.doctype.access_log.access_log")
    mock_al.make_access_log = lambda *a, **kw: None

    mock_model = types.ModuleType("frappe.model")
    mock_model.__path__ = []
    mock_naming = types.ModuleType("frappe.model.naming")
    mock_naming.make_autoname = lambda *a, **kw: "RR-TEST-001"
    mock_document = types.ModuleType("frappe.model.document")
    mock_document.Document = type("Document", (), {})

    mock_erpnext = types.ModuleType("erpnext")
    mock_erpnext.__path__ = []
    mock_erp_acc = types.ModuleType("erpnext.accounts")
    mock_erp_acc.__path__ = []
    mock_erp_dt = types.ModuleType("erpnext.accounts.doctype")
    mock_erp_dt.__path__ = []
    mock_erp_pi_pkg = types.ModuleType("erpnext.accounts.doctype.purchase_invoice")
    mock_erp_pi_pkg.__path__ = []
    mock_erp_pi = types.ModuleType("erpnext.accounts.doctype.purchase_invoice.purchase_invoice")
    mock_erp_pi.PurchaseInvoice = type("PurchaseInvoice", (), {})

    mock_frappe.utils = mock_utils
    mock_frappe.core = mock_core
    mock_frappe.model = mock_model

    extra_mods = {
        "frappe": mock_frappe,
        "frappe.utils": mock_utils,
        "frappe.core": mock_core,
        "frappe.core.doctype": mock_core_dt,
        "frappe.core.doctype.access_log": mock_al_pkg,
        "frappe.core.doctype.access_log.access_log": mock_al,
        "frappe.model": mock_model,
        "frappe.model.naming": mock_naming,
        "frappe.model.document": mock_document,
        "erpnext": mock_erpnext,
        "erpnext.accounts": mock_erp_acc,
        "erpnext.accounts.doctype": mock_erp_dt,
        "erpnext.accounts.doctype.purchase_invoice": mock_erp_pi_pkg,
        "erpnext.accounts.doctype.purchase_invoice.purchase_invoice": mock_erp_pi,
    }
    return mock_frappe, extra_mods


def _make_ashan_pkg_proxy():
    pkg_mod = types.ModuleType("ashan_cn_procurement")
    pkg_mod.__path__ = [str(PKG)]
    pkg_mod.__file__ = str(PKG / "__init__.py")
    return pkg_mod


class TestIssue113BackendBehavior(unittest.TestCase):
    """Behavioral Python runtime tests for #113 BUG-4 and BUG-7."""

    def test_bug4_vehicle_toll_save_sheet_signature_and_opening_balance_roundtrip(self):
        toll_py = PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.py"
        src = _read(toll_py)
        tree = ast.parse(src, str(toll_py))

        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "save_vehicle_toll_sheet"),
            None,
        )
        self.assertIsNotNone(fn_node)
        arg_names = [a.arg for a in fn_node.args.args]
        self.assertEqual(
            arg_names,
            ["vehicle_config", "year", "month", "daily_records", "remark"],
            "save_vehicle_toll_sheet signature must remain untouched for AI guard compliance",
        )
        self.assertTrue(
            any("whitelist" in ast.unparse(d) for d in fn_node.decorator_list),
            "save_vehicle_toll_sheet must retain @frappe.whitelist decorator",
        )

        # Runtime execution with mocked frappe
        mock_frappe, extra_mods = _install_mock_frappe()

        class _Doc(dict):
            def __getattr__(self, key):
                return self.get(key)

            def __setattr__(self, key, val):
                self[key] = val

            def save(self, ignore_permissions=False):
                docs[self["name"]] = self

        docs: dict[str, _Doc] = {}
        existing = _Doc(
            {
                "name": "TOLL-VEH-01-2026-10",
                "vehicle_config": "VEH-01",
                "fiscal_year": 2026,
                "fiscal_month": 10,
                "opening_balance": 500.0,
                "closing_balance": 500.0,
                "is_locked": 0,
            }
        )
        docs[existing["name"]] = existing

        mock_frappe.db = types.SimpleNamespace(
            exists=lambda dt, name: name in docs,
            get_value=lambda dt, name, field: 500.0 if field == "opening_balance_default" else None,
        )
        mock_frappe.get_doc = lambda dt, name=None: docs[name] if name else _Doc()
        mock_frappe.new_doc = lambda dt: _Doc({"__islocal": True, "name": "TOLL-NEW"})
        mock_frappe.get_list = lambda *a, **kw: []

        extra_mods["ashan_cn_procurement"] = _make_ashan_pkg_proxy()
        saved_modules = {k: sys.modules.get(k) for k in (*extra_mods.keys(), "toll_test_mod")}
        stale_submods = {k: sys.modules.pop(k) for k in list(sys.modules) if k.startswith("ashan_cn_procurement.services")}
        try:
            sys.modules.update(extra_mods)
            spec = importlib.util.spec_from_file_location("toll_test_mod", str(toll_py))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)
            mod._get_toll_config_with_access = lambda vc, perm="read": _Doc({"name": vc, "company": "天津吉众科技有限公司"})
            mod.is_toll_manager = lambda: True

            # 1. Backward-compatible plain list input
            res_list = mod.save_vehicle_toll_sheet(
                "VEH-01",
                2026,
                10,
                json.dumps([{"day": 1, "date": "2026/10/01", "routes": {"r1": 40}, "remark": "list-mode"}]),
            )
            self.assertTrue(res_list.get("success"))
            self.assertAlmostEqual(docs["TOLL-VEH-01-2026-10"].opening_balance, 500.0, places=2)
            self.assertAlmostEqual(docs["TOLL-VEH-01-2026-10"].closing_balance, 460.0, places=2)

            # 2. Dict wrapper carrying user-edited opening_balance + rows
            res_dict = mod.save_vehicle_toll_sheet(
                "VEH-01",
                2026,
                10,
                json.dumps(
                    {
                        "opening_balance": 1234.56,
                        "rows": [{"day": 1, "date": "2026/10/01", "routes": {"r1": 100.0}, "remark": "dict-mode"}],
                    }
                ),
            )
            self.assertTrue(res_dict.get("success"))
            self.assertAlmostEqual(
                docs["TOLL-VEH-01-2026-10"].opening_balance,
                1234.56,
                places=2,
                msg="save_vehicle_toll_sheet must persist updated opening_balance from payload",
            )
            self.assertAlmostEqual(
                docs["TOLL-VEH-01-2026-10"].closing_balance,
                1134.56,
                places=2,
                msg="closing_balance must cascade from updated opening_balance",
            )
        finally:
            for k in list(sys.modules):
                if k.startswith("ashan_cn_procurement.services"):
                    sys.modules.pop(k, None)
            sys.modules.update(stale_submods)
            for k, old in saved_modules.items():
                if old is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = old

    def test_bug7_reimbursement_edit_save_atomic_savepoint_and_deadlock_handling(self):
        svc_py = SVC_DIR / "reimbursement_picker_service.py"
        src = _read(svc_py)
        tree = ast.parse(src, str(svc_py))

        fn_node = next(
            (n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name == "create_manual_multi_invoice_reimbursement"),
            None,
        )
        self.assertIsNotNone(fn_node)
        self.assertEqual(
            [a.arg for a in fn_node.args.args],
            [
                "company",
                "posting_date",
                "title",
                "auto_receive_stock",
                "auto_issue_stock",
                "is_draft",
                "invoices",
                "collapse_in_bill",
                "fold_remark",
                "expense_mode",
                "reimbursement_payee",
                "replace_rr_name",
            ],
            "create_manual_multi_invoice_reimbursement signature must include replace_rr_name (#109)",
        )

        mock_frappe, extra_mods = _install_mock_frappe()
        savepoint_calls: list[str] = []
        rollback_calls: list[str | None] = []
        delete_calls: list[str] = []

        def _mock_get_value(doctype, filters=None, fieldname=None, as_dict=False, **kw):
            if doctype == "Item":
                name_val = filters.get("name") or filters.get("item_name") or "X" if isinstance(filters, dict) else str(filters or "X")
                row = {"name": name_val, "item_name": name_val, "stock_uom": "个", "is_stock_item": 0}
                return row if as_dict else row.get(fieldname or "name")
            if doctype in ("Warehouse", "Stock Settings"):
                return "仓库A"
            return None

        mock_frappe.db = types.SimpleNamespace(
            savepoint=lambda name: savepoint_calls.append(name),
            rollback=lambda save_point=None, **kw: rollback_calls.append(save_point),
            get_value=_mock_get_value,
            get_all=lambda *a, **kw: [],
            exists=lambda *a, **kw: True,
        )
        mock_frappe.get_meta = lambda dt: types.SimpleNamespace(has_field=lambda f: False)
        mock_frappe.get_doc = lambda dt, nm=None: types.SimpleNamespace(company="天津吉众科技有限公司", docstatus=0, total_amount=10, outstanding_amount=10, paid_amount=0)
        mock_frappe.new_doc = lambda dt: types.SimpleNamespace(
            flags=types.SimpleNamespace(),
            append=lambda *a, **kw: None,
            insert=lambda *a, **kw: None,
            submit=lambda *a, **kw: None,
        )

        extra_mods["ashan_cn_procurement"] = _make_ashan_pkg_proxy()
        saved_modules = {k: sys.modules.get(k) for k in (*extra_mods.keys(), "reim_svc_test_mod")}
        stale_submods = {
            k: sys.modules.pop(k)
            for k in list(sys.modules)
            if k.startswith(("ashan_cn_procurement.services", "ashan_cn_procurement.overrides", "ashan_cn_procurement.reimbursement"))
        }
        try:
            sys.modules.update(extra_mods)

            spec = importlib.util.spec_from_file_location("reim_svc_test_mod", str(svc_py))
            mod = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(mod)

            mod.assert_company_access = lambda c: None
            mod.assert_standard_lifecycle_permissions = lambda *a, **kw: None
            mod.assert_doctype_permission = lambda *a, **kw: None
            mod.get_effective_work_date = lambda d=None: "2026-10-15"
            mod.resolve_valid_reimbursement_payee = lambda p, required=False: p or "张三"
            mod.delete_reimbursement_bundle = lambda rr_name: delete_calls.append(rr_name) or {"success": True}

            # Case 1: Mixed invoiced + non-invoiced fails validation BEFORE deleting replace_rr_name
            with self.assertRaises(mock_frappe.ValidationError):
                mod._create_manual_multi_invoice_reimbursement_inner(
                    company="天津吉众科技有限公司",
                    invoices=json.dumps(
                        {
                            "replace_rr_name": "RR-OLD-001",
                            "items": [
                                {"invoice_type": "专用发票", "supplier": "S1", "items": [{"item_name": "X", "qty": 1, "rate": 10}]},
                                {"invoice_type": "无发票", "supplier": "S2", "items": [{"item_name": "Y", "qty": 1, "rate": 10}]},
                            ],
                        }
                    ),
                )
            self.assertEqual(delete_calls, [], "Validation failure must occur BEFORE deleting replace_rr_name")

            # Case 2: Non-deadlock error after savepoint must rollback to savepoint
            savepoint_calls.clear()
            rollback_calls.clear()
            delete_calls.clear()

            def _fail_non_deadlock(*a, **kw):
                raise RuntimeError("boom mid-create")

            mod._find_exact_supplier = _fail_non_deadlock
            with self.assertRaises(RuntimeError):
                mod._create_manual_multi_invoice_reimbursement_inner(
                    company="天津吉众科技有限公司",
                    invoices=json.dumps(
                        {
                            "replace_rr_name": "RR-OLD-001",
                            "items": [
                                {
                                    "invoice_type": "专用发票",
                                    "invoice_no": "INV-001",
                                    "supplier": "S1",
                                    "items": [{"item_name": "X", "qty": 1, "rate": 10}],
                                }
                            ],
                        }
                    ),
                )
            self.assertIn("replace_reimbursement_bundle", savepoint_calls)
            self.assertIn("replace_reimbursement_bundle", rollback_calls)

            # Case 3: QueryDeadlockError must NOT call rollback(save_point=...)
            savepoint_calls.clear()
            rollback_calls.clear()
            delete_calls.clear()

            def _fail_deadlock(*a, **kw):
                raise _DeadlockError("deadlock")

            mod._find_exact_supplier = _fail_deadlock
            with self.assertRaises(_DeadlockError):
                mod._create_manual_multi_invoice_reimbursement_inner(
                    company="天津吉众科技有限公司",
                    invoices=json.dumps(
                        {
                            "replace_rr_name": "RR-OLD-001",
                            "items": [
                                {
                                    "invoice_type": "专用发票",
                                    "invoice_no": "INV-001",
                                    "supplier": "S1",
                                    "items": [{"item_name": "X", "qty": 1, "rate": 10}],
                                }
                            ],
                        }
                    ),
                )
            self.assertEqual(
                rollback_calls,
                [],
                "QueryDeadlockError must NOT rollback to savepoint (MariaDB removes savepoints on deadlock)",
            )
        finally:
            for k in list(sys.modules):
                if k.startswith(("ashan_cn_procurement.services", "ashan_cn_procurement.overrides", "ashan_cn_procurement.reimbursement")):
                    sys.modules.pop(k, None)
            sys.modules.update(stale_submods)
            for k, old in saved_modules.items():
                if old is None:
                    sys.modules.pop(k, None)
                else:
                    sys.modules[k] = old


class TestIssue113FrontendBehaviorAndContracts(unittest.TestCase):
    """Runtime Node & contract tests for #113 BUG-1..BUG-11."""

    def test_bug1_meal_settlement_rpc_response_and_lifecycle(self):
        src = _read(PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js")
        self.assertTrue(
            "ashan_cn_procurement.services.meal_settlement.export_meal_settlement_excel" in src,
            "meal_settlement_workbench.js must call export_meal_settlement_excel",
        )
        self.assertFalse("export_meal_excel?" in src, "meal_settlement_workbench.js still calls non-existent export_meal_excel")
        self.assertTrue("r.message.ok" in src, "meal_settlement_workbench.js must handle r.message.ok")
        self.assertTrue("r.message.workbench_data" in src, "meal_settlement_workbench.js must read r.message.workbench_data")
        self.assertTrue("on_page_hide" in src, "meal_settlement_workbench.js missing on_page_hide cleanup")
        self.assertTrue("error:" in src, "meal_settlement_workbench.js missing error: callback")

    def test_bug2_stock_issue_available_vs_actual_qty_and_preserved_marker(self):
        src = _read(PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js")
        # Preserved marker required by test_page_lifecycle_and_polish.py
        self.assertTrue("Promise.resolve(\n        frappe.require(" in src, "Must preserve frappe.require multiline marker")
        # Reconciled actual_qty / available_qty on single-issue click and prefill
        self.assertTrue(bool(re.search(r"\.si-single-issue-btn[\s\S]{0,400}actual_qty\s*:", src)), "si-single-issue-btn must pass actual_qty")
        self.assertTrue(
            bool(re.search(r"add_item_row\([^)]*(?:actual_qty\s*\?\?\s*it\.available_qty|available_qty\s*\?\?\s*it\.actual_qty)", src)),
            "add_item_row must reconcile actual_qty and available_qty",
        )

    def test_bug3_oil_card_ledger_load_method_odo_input_and_zero_duplicate_class(self):
        src = _read(PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js")
        # Preserved markers required by test_page_lifecycle_and_polish.py
        self.assertTrue('class="empty-placeholder empty-placeholder-lg" id="main-empty-placeholder"' in src)
        self.assertTrue('class="locked-alert-banner hide" id="locked-banner"' in src)

        self.assertFalse(".loadLedger()" in src, "oil_card_ledger.js still calls non-existent loadLedger()")
        self.assertTrue("loadLedgerData" in src, "oil_card_ledger.js must call loadLedgerData()")
        # Inline refuel form must include #inline-refuel-odo
        m_form = re.search(r'if\s*\(\s*type\s*===\s*["\']refuel["\']\s*\)\s*\{([\s\S]*?)\}\s*else\s*\{', src)
        self.assertIsNotNone(m_form)
        self.assertIn('id="inline-refuel-odo"', m_form.group(1))

        # No HTML tag may contain duplicate class="..." attributes
        dup_tags: list[str] = []
        for tag_m in re.finditer(r"<[a-zA-Z][^>]*>", src):
            tag = tag_m.group(0)
            if len(re.findall(r'\bclass\s*=\s*["\']', tag)) > 1:
                dup_tags.append(tag[:100])
        self.assertEqual(dup_tags, [], f"Duplicate class attributes found in oil_card_ledger.js: {dup_tags}")

    def test_bug4_vehicle_toll_js_opening_balance_and_nonempty_delete_btn(self):
        src = _read(PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.js")
        self.assertTrue(
            bool(re.search(r"collect_data\s*\(\s*\)\s*\{[\s\S]*?#input-opening[\s\S]*?opening_balance", src)),
            "vehicle_toll_ledger.js collect_data() must capture #input-opening opening_balance",
        )
        # Delete button must have non-empty label/text
        del_btns = re.findall(r"<button\b[^>]*toll-btn-del-dep[^>]*>(.*?)</button>", src, flags=re.DOTALL)
        self.assertTrue(del_btns, "Expected .toll-btn-del-dep button in vehicle_toll_ledger.js")
        for inner in del_btns:
            self.assertTrue(inner.strip(), f"Empty .toll-btn-del-dep button found: {inner!r}")

    def test_bug5_property_settlement_delete_filtered_adjustment_runtime(self):
        js_path = PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js"
        src = _read(js_path)

        # Must not contain duplicate auto_save_settlement method definitions
        self.assertEqual(len(re.findall(r"^\s*auto_save_settlement\s*\(", src, flags=re.MULTILINE)), 1)
        # Delete button must not be empty
        del_btns = re.findall(r"<button\b[^>]*prop-btn-del-adj[^>]*>(.*?)</button>", src, flags=re.DOTALL)
        self.assertTrue(del_btns)
        for inner in del_btns:
            self.assertTrue(inner.strip(), "Empty .prop-btn-del-adj button found")

        # Execute render_adjustments_table + delete click in Node
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const elements = [];
function makeEl(html) {{
  const el = {{
    _html: html || "",
    _attrs: {{}},
    _handlers: {{}},
    _children: [],
    empty() {{ this._children = []; this._html = ""; return this; }},
    html(h) {{ if (h === undefined) return this._html; this._html = String(h); return this; }},
    append(child) {{ this._children.push(child); return this; }},
    children() {{ return {{ length: this._children.length }}; }},
    find(sel) {{
      if (sel === ".prop-btn-del-adj") {{
        if (!this._cachedBtns) {{
          const btns = [];
          const re = /<button\\b([^>]*prop-btn-del-adj[^>]*)>/g;
          let m;
          while ((m = re.exec(this._html)) !== null) {{
            const attrs = {{}};
            const are = /([a-zA-Z0-9_-]+)\\s*=\\s*"([^"]*)"/g;
            let am;
            while ((am = are.exec(m[1])) !== null) attrs[am[1]] = am[2];
            const b = {{
              _attrs: attrs,
              attr(k) {{ return this._attrs[k]; }},
              on(ev, fn) {{ this._click = fn; }},
              trigger(ev) {{ if (ev === "click" && this._click) this._click.call(this); }},
            }};
            btns.push(b);
          }}
          this._cachedBtns = btns;
        }}
        const btns = this._cachedBtns;
        return {{
          _btns: btns,
          on(ev, fn) {{ btns.forEach(b => b.on(ev, fn)); }},
          first() {{ return btns[0]; }},
        }};
      }}
      return makeEl("");
    }},
  }};
  return el;
}}
const tbody = makeEl("");
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    utils: {{ escape_html: s => String(s || "") }},
    ui: {{ make_app_page: () => ({{}}) }},
    call: () => {{}},
    confirm: (msg, cb) => cb && cb(),
  }},
  $: (arg) => {{
    if (typeof arg === "string" && arg.trim().startsWith("<")) return makeEl(arg);
    return {{ find: (sel) => sel === "#tbody-adjustments" ? tbody : makeEl("") }};
  }},
  format_currency: v => Number(v || 0).toFixed(2),
  format_number: v => Number(v || 0).toFixed(2),
  window: {{ AshanUI: {{}} }},
}};
code = code.replace(/class PropertySettlementWorkbench/, "globalThis.PropertySettlementWorkbench = class PropertySettlementWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.PropertySettlementWorkbench.prototype);
inst.$container = sandbox.$();
inst.data = {{
  status: "草稿",
  adjustments: [
    {{ id: "adj-other", utility_type: "其他", amount_adjustment: 999 }},
    {{ id: "adj-elec", utility_type: "电费", amount_adjustment: 100 }},
    {{ id: "adj-water", utility_type: "水费", amount_adjustment: 200 }},
  ],
}};
let recals = 0, saves = 0;
inst.recalculate = () => {{ recals++; }};
inst.auto_save_settlement = () => {{ saves++; }};
inst.render_adjustments_table();
const firstRow = tbody._children[0];
firstRow.find(".prop-btn-del-adj").first().trigger("click");
console.log(JSON.stringify({{
  remainingTypes: inst.data.adjustments.map(a => a.utility_type),
  recals,
  saves
}}));
"""
        res = _run_node(node_script)
        self.assertEqual(
            res.get("remainingTypes"),
            ["其他", "水费"],
            "Deleting first filtered utility row must remove '电费' at raw index 1, NOT '其他' at raw index 0",
        )
        self.assertGreaterEqual(res.get("saves", 0), 1, "Deleting adjustment must trigger auto_save_settlement()")

    def test_bug6_lease_settlement_spreadsheetml_export_runtime(self):
        js_path = PAGE_DIR / "lease_settlement_workbench" / "lease_settlement_workbench.js"
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let capturedBlobText = null;
let downloadTriggered = false;
let msgprintCalled = false;
const listeners = {{}};
function makeEl(sel) {{
  return {{
    empty() {{ return this; }},
    html() {{ return this; }},
    find(s) {{ return makeEl(s); }},
    on(ev, fn, fn2) {{ listeners[sel + ":" + ev] = fn2 || fn; return this; }},
    val() {{ return "2026"; }},
    removeClass() {{ return this; }},
    addClass() {{ return this; }},
    attr() {{ return ""; }},
  }};
}}
const MockBlob = class {{ constructor(parts) {{ capturedBlobText = parts.join(""); }} }};
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    utils: {{ escape_html: s => String(s || "") }},
    ui: {{ make_app_page: () => ({{}}) }},
    msgprint: () => {{ msgprintCalled = true; }},
    call: () => {{}},
    datetime: {{ get_today: () => "2026-10-15" }},
  }},
  $: (arg) => makeEl(typeof arg === "string" ? arg : "wrapper"),
  Blob: MockBlob,
  URL: {{ createObjectURL: () => "blob:mock-url", revokeObjectURL: () => {{}} }},
  document: {{
    body: {{ appendChild: () => {{}}, removeChild: () => {{}} }},
    createElement: (tag) => ({{
      tagName: tag,
      click() {{ downloadTriggered = true; }},
      setAttribute() {{}},
      style: {{}},
    }}),
  }},
  window: {{ Blob: MockBlob, URL: {{ createObjectURL: () => "blob:mock-url", revokeObjectURL: () => {{}} }} }},
}};
code = code.replace(/class AnnualLeaseSettlementWorkbench/, "globalThis.AnnualLeaseSettlementWorkbench = class AnnualLeaseSettlementWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.AnnualLeaseSettlementWorkbench.prototype);
inst.$container = sandbox.$("wrapper");
inst.currentYear = 2026;
inst.data = {{
  year: 2026,
  company_summaries: [
    {{ company: "天津吉众科技有限公司 & 测试", total_area: 1200, annual_rent: 120000, annual_property_fee: 12000, deposit: 10000, discount: 0, total_cost_incl_tax: 132000, vat_input: 6400, cost_excl_tax: 125600, reconcile_status: "已核销" }},
  ],
  leases: [
    {{ company: "天津吉众科技有限公司", property_name: "A厂房<1号>", area: 1200, deposit: 10000, start_date: "2026-01-01", end_date: "2026-12-31", annual_rent: 120000, annual_property_fee: 12000, annual_total: 132000, tax_amount: 6400, cost_excl_tax: 125600, status: "已开票" }},
  ],
}};
inst.bind_global_events();
const exportHandler = listeners["#btn-export-excel:click"];
if (!exportHandler) throw new Error("Missing #btn-export-excel click handler");
exportHandler();
console.log(JSON.stringify({{
  downloadTriggered,
  msgprintCalled,
  xml: capturedBlobText || ""
}}));
"""
        res = _run_node(node_script)
        xml = res.get("xml", "")
        self.assertTrue(res.get("downloadTriggered"), "Export must trigger a file download, not a stub msgprint")
        self.assertIn("<?xml", xml)
        self.assertIn("Workbook", xml)
        self.assertIn("公司年度汇算总表", xml)
        self.assertIn("场地租赁年度明细", xml)
        self.assertIn("&amp;", xml, "SpreadsheetML export must XML-escape '&'")
        self.assertIn("&lt;1号&gt;", xml, "SpreadsheetML export must XML-escape '<' and '>'")

    def test_bug7_reimbursement_picker_atomic_replace_and_colspan_and_markers(self):
        src = _read(PAGE_DIR / "reimbursement_picker" / "reimbursement_picker.js")
        # Preserved markers required by test_rpc_and_import_contracts.py
        for marker in (
            'default: "WL-######"',
            "is_row_fuel_locked",
            "line_total: lineTotal",
            "flt(initItem.rate, 9)",
            "source_tax_invoice",
            "source_tax_item",
        ):
            self.assertIn(marker, src)

        # Must pass replace_rr_name inside create_manual payload, NOT call delete_bundle before create_manual
        m_save = re.search(r"async\s+save_reimbursement_submission[\s\S]{0,6000}", src) or re.search(
            r"\$submitBtn\.prop\(\"disabled\",\s*true\)[\s\S]{0,2500}", src
        )
        self.assertIsNotNone(m_save)
        block = m_save.group(0)
        self.assertFalse("REIM_API.delete_bundle" in block, "Must not call destructive delete_bundle before create_manual")
        self.assertTrue("replace_rr_name" in block, "save_reimbursement_submission must pass replace_rr_name")

        # Empty-row colspan must match doc view column count (16, not 17)
        self.assertFalse('<td colspan="17" class="picker-empty-box' in src, "reimbursement_picker.js still has colspan=17")
        self.assertTrue('<td colspan="16" class="picker-empty-box' in src, "reimbursement_picker.js must have colspan=16")

    def test_bug8_wire_transfer_picker_filter_submit_autoreceive_and_colspan(self):
        src = _read(PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js")
        self.assertTrue(".picker-filter-input" in src, "wire_transfer_picker.js missing .picker-filter-input")
        self.assertTrue(
            bool(re.search(r'\.on\(["\']input\s+change["\']\s*,\s*["\'][^"\']*\.picker-filter-input', src)),
            "wire_transfer_picker.js filter handler must bind .picker-filter-input",
        )
        self.assertTrue("wire-action-submit-btn" in src)
        self.assertTrue("submit_draft_wire_transfer" in src, "wire_transfer_picker.js must call submit_draft_wire_transfer")
        self.assertTrue(
            bool(re.search(r'\.on\(["\']click["\']\s*,\s*["\']\.wire-action-submit-btn["\']', src)),
            "wire_transfer_picker.js missing click handler for .wire-action-submit-btn",
        )
        self.assertTrue('id="modal-wire-auto-receive"' in src, "wire_transfer_picker.js modal missing #modal-wire-auto-receive")
        self.assertFalse('<td colspan="16" class="picker-empty-box' in src, "wire_transfer_picker.js still has colspan=16")
        self.assertTrue('<td colspan="19" class="picker-empty-box' in src, "wire_transfer_picker.js must have colspan=19")

    def test_bug9_jizhong_hr_history_table_alignment_runtime_and_housing_fund_enums(self):
        js_path = PAGE_DIR / "jizhong_hr_salary_workbench" / "jizhong_hr_salary_workbench.js"
        src = _read(js_path)

        # Preserved markers required by test_salary_workbench_ui_contract.py
        self.assertIn("动态基数(税前工资5%)", src)
        self.assertIn("动态基数(税前工资20%)", src)

        # No misleading prompt referencing nonexistent right-side confirm button
        self.assertFalse("点击右侧【确认现金发放】" in src, "Misleading cash confirm prompt still present")
        self.assertFalse("点击右侧【确认个人所得税台账】" in src, "Misleading tax confirm prompt still present")

        # Housing fund enum alignment & batch reset fix
        self.assertIn("['最低基数', '最低缴费基数', '不缴纳'].includes", src)
        m_hf = re.search(r"field:\s*'housing_fund_policy'[^}]+options:\s*\[([^\]]+)\]", src)
        self.assertIsNotNone(m_hf)
        self.assertIn("季度初规则", m_hf.group(1))
        self.assertIn("每月正常缴纳", m_hf.group(1))

        # Parse render_history_comprehensive_view HTML structure via Node
        m_fn = re.search(r"(    function render_history_comprehensive_view\(items\) \{[\s\S]*?\n    \})", src)
        self.assertIsNotNone(m_fn)
        fn_code = m_fn.group(1)

        node_script = f"""
const htmlStore = {{}};
function makeEl(id) {{
  return {{
    html(h) {{ if (h === undefined) return htmlStore[id] || ""; htmlStore[id] = String(h); return this; }},
    empty() {{ htmlStore[id] = ""; return this; }},
    0: {{ id }},
  }};
}}
const $ = (sel) => makeEl(typeof sel === "string" ? sel : "obj");
const COMPANY = "天津吉众科技有限公司";
const current_month = "2026-10";
const esc = (s) => String(s ?? "");
const flt = (v) => Number(v || 0);
const cint = (v) => parseInt(v || 0, 10) || 0;
const format_jizhong_employee_type = (v) => v || "正式工";
const jizhong_salary_mode_label = (v) => v || "税前动态工资";
const window = {{
  AshanUI: {{
    formatMoney: (v) => "¥ " + Number(v || 0).toFixed(2),
    enableMousewheelHorizontalScroll: () => {{}},
  }},
}};
{fn_code}
render_history_comprehensive_view([]);
const emptyTbody = htmlStore["#tbody-jz-hist-comp"];
const tableHtml = htmlStore["#box-jz-history"];
render_history_comprehensive_view([{{
  employee_no: "JZ001", employee_name: "测试", period_month: "2026-10",
  tax_threshold: 5000, taxable_income: 1000, tax_rate: 3, quick_deduction: 0,
  cum_tax_amount: 444, paid_tax_prior: 111, tax_amount: 333, net_salary: 6000
}}]);
const rowTbody = htmlStore["#tbody-jz-hist-comp"];
const tfoot = htmlStore["#tfoot-jz-hist-comp"];
console.log(JSON.stringify({{ tableHtml, emptyTbody, rowTbody, tfoot }}));
"""
        out = _run_node(node_script)
        thead_m = re.search(r"<thead>([\s\S]*?)</thead>", out["tableHtml"])
        self.assertIsNotNone(thead_m)
        tr_matches = re.findall(r"<tr[^>]*>([\s\S]*?)</tr>", thead_m.group(1))
        self.assertEqual(len(tr_matches), 2)

        group_cols = _count_html_table_cells(tr_matches[0], "th")
        leaf_cols = _count_html_table_cells(tr_matches[1], "th")
        empty_cols = _count_html_table_cells(out["emptyTbody"], "td")
        row_cols = _count_html_table_cells(out["rowTbody"], "td")
        foot_cols = _count_html_table_cells(out["tfoot"], "td")

        self.assertEqual(leaf_cols, 65)
        self.assertEqual(group_cols, leaf_cols, "Group header colspan sum must equal leaf header column count")
        self.assertEqual(empty_cols, leaf_cols, "Empty state colspan must equal leaf header column count")
        self.assertEqual(row_cols, leaf_cols, "Data row td count must equal leaf header column count")
        self.assertEqual(foot_cols, leaf_cols, "Footer td count (with colspans) must equal leaf header column count")

        # Verify tax column alignment in footer
        leaf_headers = re.findall(r"<th\b[^>]*>(.*?)</th>", tr_matches[1])
        tax_idx = leaf_headers.index("当月代扣个税")
        rate_idx = leaf_headers.index("适用税率")
        quick_idx = leaf_headers.index("速算扣除数")
        foot_cells: list[str] = []
        for m in re.finditer(r"<td\b([^>]*)>([\s\S]*?)</td>", out["tfoot"]):
            cm = re.search(r'\bcolspan\s*=\s*["\']?(\d+)', m.group(1))
            span = int(cm.group(1)) if cm else 1
            for _ in range(span):
                foot_cells.append(m.group(2).strip())
        self.assertEqual(foot_cells[rate_idx], "-", "适用税率 footer cell must be '-'")
        self.assertEqual(foot_cells[quick_idx], "-", "速算扣除数 footer cell must be '-'")
        self.assertIn("333.00", foot_cells[tax_idx], "当月代扣个税 footer cell must align under 当月代扣个税 header")

    def test_bug10_qifu_hr_emp_args_regex_reload_and_isolation(self):
        js_path = PAGE_DIR / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js"
        src = _read(js_path)

        # Preserved markers required by test_salary_workbench_ui_contract.py
        self.assertIn("动态基数(税前工资5%)", src)
        self.assertIn("动态基数(税前工资20%)", src)

        self.assertFalse("load_qifu_payroll_data(" in src, "qifu_hr_salary_workbench.js still calls undefined load_qifu_payroll_data()")
        self.assertTrue(
            bool(re.search(r"get_qifu_employees[\s\S]{0,200}args\s*:\s*\{[^}]*company\s*:", src)),
            "get_qifu_employees call must pass company in args",
        )
        # No non-Qifu fallback when qifu_companies is empty
        self.assertNotIn("if (qifu_companies.length) {\n                    companies = qifu_companies;", src)
        self.assertNotIn("if (qifu_companies.length) { companies = qifu_companies;", src)

        # Runtime test for get_suggested_next_emp_no regex escaping
        m_fn = re.search(r"(    function get_suggested_next_emp_no\(list, prefix\) \{[\s\S]*?\n    \})", src)
        self.assertIsNotNone(m_fn)
        res = _run_node(
            m_fn.group(1)
            + '\nconsole.log(JSON.stringify({ next: get_suggested_next_emp_no([{employee_no:"QF001"},{employee_no:"QF012"}], "QF") }));'
        )
        self.assertEqual(res.get("next"), "QF013", "get_suggested_next_emp_no regex must match numeric suffixes")

    def test_bug11_payroll_settlement_company_guard_and_retired_finalize(self):
        js_path = PAGE_DIR / "payroll_settlement_workbench" / "payroll_settlement_workbench.js"
        src = _read(js_path)

        # Preserved markers required by test_payroll_billing_lifecycle.py
        self.assertIn("frappe.payroll_workbench.load_data()", src)
        self.assertNotIn("load_payroll", src)

        # Non-blank title (#112 Batch A)
        self.assertFalse(bool(re.search(r"make_app_page\s*\(\s*\{[^}]*title\s*:\s*['\"]\s*['\"]", src)), "payroll_settlement_workbench.js must have non-blank title")

        # Must not invoke retired finalize_payroll_settlement
        self.assertFalse("finalize_payroll_settlement" in src, "payroll_settlement_workbench.js must not invoke retired finalize_payroll_settlement")

        # Runtime test: load_data() with empty currentCompany must NOT call frappe.call
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let callCount = 0;
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    ui: {{ make_app_page: () => ({{}}) }},
    call: () => {{ callCount++; }},
  }},
  $: () => ({{ find: () => ({{ html: () => {{}}, on: () => {{}} }}), on: () => {{}} }}),
  window: {{ setTimeout: (fn) => fn() }},
}};
code = code.replace(/class AshanPayrollWorkbench/, "globalThis.AshanPayrollWorkbench = class AshanPayrollWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.AshanPayrollWorkbench.prototype);
inst.currentCompany = "";
inst.load_data();
console.log(JSON.stringify({{ callCount }}));
"""
        res = _run_node(node_script)
        self.assertEqual(res.get("callCount"), 0, "load_data() must guard against empty currentCompany")


class TestIssue114BehaviorAndContracts(unittest.TestCase):
    """Runtime & contract tests for #114 P1-1..P1-4 and P2-1..P2-3."""

    def test_p1_1_procurement_workbench_all_thead_tfoot_colspan_parity_runtime(self):
        js_path = PUB_JS / "procurement_workbench.js"
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let lastHeaderHtml = "";
let lastFooterHtml = "";
const theadObj = {{ _ashanHeaderKey: "", children: [], closest: () => ({{}}) }};
const tfootObj = {{}};
function makeJQuery(sel) {{
  return {{
    0: sel === "#picker-table-thead" ? theadObj : (sel === "#picker-table-tfoot" ? tfootObj : {{}}),
    find: (s) => makeJQuery(s),
    html: (h) => {{ if (sel === "#picker-table-thead") lastHeaderHtml = h; return makeJQuery(sel); }},
  }};
}}
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    __: (s) => s,
    utils: {{ escape_html: (s) => String(s || "") }},
  }},
  $: makeJQuery,
  flt: (v) => Number(v || 0),
  AshanUI: {{
    keyedTable: {{
      syncHeader: (el, key, html) => {{ el._ashanHeaderKey = key; lastHeaderHtml = html; }},
      syncFooter: (el, key, html) => {{ lastFooterHtml = html; }},
      syncCanonicalColgroup: () => {{}},
      bindWheelScroll: () => {{}},
    }},
  }},
  window: {{ setTimeout: (fn) => fn() }},
}};
code = code.replace(/class ProcurementOrderPickerCenter/, "globalThis.ProcurementOrderPickerCenter = class ProcurementOrderPickerCenter");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.ProcurementOrderPickerCenter.prototype);
inst.$body = makeJQuery("body");
inst.can_process_active_stage = () => true;
inst.fmt_money = (v) => "¥ " + Number(v || 0).toFixed(2);
inst.active_company = "All";
inst.locked_company = "";
inst.table_data = [{{ qty: 2, amount: 100, tax_amount: 13, grand_total: 113, paid_amount: 0, ordered_qty: 2, received_qty: 1 }}];

const stages = ["item_to_mr", "mr_to_po", "po_to_pr", "pr_to_pi", "pi_to_rr", "pi_to_pay"];
const statuses = ["pending", "all"];
const modes = ["doc", "detail"];
const results = [];
for (const stage of stages) {{
  for (const ms of statuses) {{
    for (const mode of modes) {{
      inst.active_stage = stage;
      inst.view_modes = {{ [stage]: mode }};
      inst.filters = {{ [stage]: {{ match_status: ms }} }};
      theadObj._ashanHeaderKey = "";
      lastHeaderHtml = "";
      lastFooterHtml = "";
      inst.render_table_header();
      inst.render_table_footer();
      results.push({{ key: stage + "|" + ms + "|" + mode, headerHtml: lastHeaderHtml, footerHtml: lastFooterHtml }});
    }}
  }}
}}
console.log(JSON.stringify({{ results }}));
"""
        res = _run_node(node_script)
        mismatches: list[str] = []
        for item in res.get("results", []):
            h_cols = _count_html_table_cells(item["headerHtml"], "th")
            f_cols = _count_html_table_cells(item["footerHtml"], "td")
            if h_cols != f_cols:
                mismatches.append(f"{item['key']}: thead={h_cols} vs tfoot={f_cols}")
        self.assertEqual(mismatches, [], f"Procurement workbench thead/tfoot column mismatches: {mismatches}")

    def test_fulfilment_sources_require_one_authorized_company_and_current_parent(self):
        source = _read(SVC_DIR / "procurement_picker_service.py")
        functions = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
        def reject(message, *args):
            raise ValueError(message)
        env = {"_": str, "frappe": types.SimpleNamespace(throw=reject, PermissionError=PermissionError),
               "assert_company_access": lambda company: self.assertEqual(company, "A"),
               "permitted_document_names": lambda dt, names: set(names) - {"private"}}
        exec(compile(ast.Module(body=[functions["_validate_fulfilment_sources"]], type_ignores=[]), "sources", "exec"), env)
        class Row(dict):
            __getattr__ = dict.__getitem__
        validate = env["_validate_fulfilment_sources"]
        for dt, line, parent in (("Material Request", "mri_name", "mr_name"), ("Purchase Order", "poi_name", "po_name")):
            row = Row(name="line", company="A", source_docstatus=1, source_status="Pending", **{parent: "source"})
            selection = [{line: "line"}]
            validate(dt, "A", selection, [row])
            for bad in ({"company": "B"}, {"source_docstatus": 0}, {"source_status": "Stopped"}, {parent: "private"}):
                with self.assertRaises(ValueError):
                    validate(dt, "A", selection, [Row(row, **bad)])
            for invalid in (selection * 2, [{line: "missing"}], [{line: "line", parent: "other"}]):
                with self.assertRaises(ValueError):
                    validate(dt, "A", invalid, [row])

    def test_request_creator_scope_precedes_limits_and_keeps_document_permissions(self):
        source = _read(SVC_DIR / "procurement_picker_service.py")
        functions = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
        for name in ("get_material_request_picker_rows", "get_material_request_doc_rows",
                     "get_pending_material_request_docs", "get_pending_material_request_items"):
            body = ast.get_source_segment(source, functions[name])
            self.assertLess(body.index("_request_scope("), body.index("where_clause ="))
            self.assertLess(body.index("filter_rows_by_doctype_permission"), body.index("_filter_request_order_links"))
        env = {"frappe": types.SimpleNamespace(session=types.SimpleNamespace(user="creator"))}
        exec(compile(ast.Module(body=[functions["_request_scope"]], type_ignores=[]), "scope", "exec"), env)
        for allow in (True, False):
            env["can_view_all_mr"] = lambda: allow
            for requested in ("mine", "authorized"):
                where, params = [], {}
                flags = env["_request_scope"]({"request_scope": requested, "owner": "another"}, where, params)
                mine = not allow or requested == "mine"
                self.assertEqual(flags["request_scope"], "mine" if mine else "authorized")
                self.assertEqual(params, {"request_owner": "creator"} if mine else {})
                self.assertEqual(bool(where), mine)

    def test_request_progress_filters_both_views_before_loading(self):
        source = _read(SVC_DIR / "procurement_picker_service.py")
        functions = {n.name: n for n in ast.parse(source).body if isinstance(n, ast.FunctionDef)}
        for name in ("get_material_request_picker_rows", "get_material_request_doc_rows"):
            body = ast.get_source_segment(source, functions[name])
            self.assertLess(body.index("_apply_request_progress("), body.index("where_clause ="))
            self.assertIn("filter_rows_by_doctype_permission", body)
        scope = {"frappe": types.SimpleNamespace(throw=lambda msg: self.fail(msg)), "_": str}
        exec(compile(ast.Module(body=[functions["_apply_request_progress"]], type_ignores=[]),
                     "request_progress", "exec"), scope)
        for status in ("Pending", "Partially Ordered", "Ordered", "Partially Received", "Received", "Stopped"):
            for mode in ("submitted", "draft", "all"):
                conditions, args = [], {}
                scope["_apply_request_progress"]({"match_status": mode, "request_progress": status}, conditions, args)
                if mode == "submitted":
                    self.assertEqual(conditions, ["mr.status = %(request_progress)s"])
                    self.assertEqual(args, {"request_progress": status})
                else:
                    self.assertFalse(conditions or args)

    def test_p1_1_no_hardcoded_13pct_tax_and_picker_colspans(self):
        proc_src = _read(PUB_JS / "procurement_workbench.js")
        contract_src = _read(PAGE_DIR / "contract_workbench" / "contract_workbench.js")

        self.assertFalse(bool(re.search(r"\*\s*0\.13\b", proc_src)), "procurement_workbench.js has hardcoded * 0.13")
        self.assertFalse(bool(re.search(r"\*\s*1\.13\b", proc_src)), "procurement_workbench.js has hardcoded * 1.13")
        self.assertFalse(bool(re.search(r"/\s*1\.13\b", contract_src)), "contract_workbench.js has hardcoded / 1.13")

        reim_src = _read(PAGE_DIR / "reimbursement_picker" / "reimbursement_picker.js")
        wire_src = _read(PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js")
        monthly_src = _read(PAGE_DIR / "monthly_settlement_picker" / "monthly_settlement_picker.js")
        self.assertTrue('<td colspan="16" class="picker-empty-box' in reim_src, "reimbursement_picker.js must use colspan=16")
        self.assertTrue('<td colspan="19" class="picker-empty-box' in wire_src, "wire_transfer_picker.js must use colspan=19")
        self.assertTrue('<td colspan="14" class="picker-empty-box' in monthly_src, "monthly_settlement_picker.js must use colspan=14")
        self.assertIn("3 + 8 + (can_invoice ? 3 : 0)", monthly_src, "monthly_settlement_picker.js doc empty colspan formula must match 14/11 cols")
        self.assertIn("const middle_empty = can_invoice ? 4 : 3;", monthly_src, "monthly_settlement_picker.js doc footer middle_empty must match 14/11 cols")

        # Runtime parity check for monthly_settlement_picker.js doc/detail views (can_invoice true & false)
        monthly_node = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(PAGE_DIR / "monthly_settlement_picker" / "monthly_settlement_picker.js"))}, "utf8");
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    __: (s) => s,
    utils: {{ escape_html: (s) => String(s == null ? "" : s) }},
    model: {{ can_create: () => true }},
  }},
  $: () => ({{ find: () => ({{}}), html: () => {{}} }}),
  flt: (v) => Number(v || 0),
  AshanUI: {{
    formatCompanyShort: () => ({{ html: "<span>JF</span>" }}),
    formatDocDetailsCell: () => ({{ attrs: "", html: "<span>明细</span>" }}),
    formatCompactSummary: () => ({{ attrs: "", html: "<span>PI-1</span>" }}),
    formatUser: (u) => u || "-",
  }},
  window: {{}},
}};
sandbox.window.AshanUI = sandbox.AshanUI;
code = code.replace(/class MonthlySettlementPicker/, "globalThis.MonthlySettlementPicker = class MonthlySettlementPicker");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.MonthlySettlementPicker.prototype);
inst.selected_items = new Set();
inst.fmt_money = (v) => "¥ " + Number(v || 0).toFixed(2);
inst.page = {{ body: {{}} }};
const out = [];
for (const canInv of [true, false]) {{
  inst.kpis = {{ can_invoice: canInv, receipt_only: false }};
  for (const mode of ["doc", "detail"]) {{
    inst.view_mode = mode;
    const hdr = inst.build_header_html();
    const row = mode === "doc"
      ? inst.build_doc_row_html({{ pr_name: "PR-1", company: "C1", item_count: 2, total_amount: 100, unbilled_amount: 50 }}, 0)
      : inst.build_detail_row_html({{ pr_name: "PR-1", pri_name: "PRI-1", company: "C1", item_code: "I1", qty: 2, rate: 50, amount: 100, unbilled_amount: 50 }}, 0);
    const foot = inst.build_footer_spec([{{ pr_name: "PR-1", pri_name: "PRI-1", qty: 2, amount: 100, total_amount: 100, unbilled_amount: 50, item_count: 2 }}]).html;
    const emptyTotal = mode === "detail" ? (3 + 13 + (canInv ? 3 : 0)) : (3 + 8 + (canInv ? 3 : 0));
    const text = {{}};
    sandbox.$ = selector => ({{
      text: value => {{ text[selector] = value; }},
      find: sandbox.$, toggleClass: () => {{}}, prop: () => {{}},
    }});
    inst.cached_rows = [0, 25.50, 100].map((due, i) => ({{
      pr_name: "PR-" + i, pri_name: "PRI-" + i, unbilled_amount: due, amount: 65, total_amount: 100,
    }}));
    const prefix = mode === "doc" ? "PR-" : "PRI-";
    inst.selected_items = new Set([prefix + 0, prefix + 1, "stale"]);
    inst.update_selection_summary();
    out.push({{ key: mode + "|" + canInv, hdr, row, foot, emptyTotal, text, canInv, mode }});
  }}
}}
inst.kpis = {{ receipt_only: true, can_invoice: true, can_create_receipt: true }};
inst.view_mode = "detail";
const stock = {{hdr: inst.build_header_html(), row: inst.build_detail_row_html({{
    company: "A", pr_name: "PR-1", item_code: "S1", item_name: "Steel", warehouse: "WH1", qty: 8.25,
    supplier: "NotForReceipt", amount: 150, rate: 18.18, linked_pi_names: "PI-99", remarks: "Sensitive",
}}, 0), foot: inst.build_footer_spec([{{qty: 8.25, amount: 150}}]).html, create: inst.can_create_receipt()}};
console.log(JSON.stringify({{ out, stock }}));
"""
        mres = _run_node(monthly_node)
        stock = mres["stock"]
        self.assertFalse(stock["create"])
        self.assertEqual(_count_html_table_cells(stock["hdr"], "th"), 8)
        self.assertEqual(_count_html_table_cells(stock["row"], "td"), 8)
        self.assertEqual(_count_html_table_cells(stock["foot"], "td"), 8)
        self.assertIn("WH1", stock["row"])
        self.assertIn("8.25", stock["row"])
        for text in ("NotForReceipt", "金额", "单价", "开票", "¥", "PI-99", "Sensitive", "data-doctype"):
            self.assertNotIn(text, str(stock))
        for item in mres["out"]:
            self.assertEqual(item["canInv"], "未开票金额" in item["hdr"])
            self.assertNotIn("待付金额", item["hdr"])
            if item["mode"] == "doc":
                self.assertLess(item["hdr"].index("入库金额"), item["hdr"].index("单据明细"))
                self.assertLess(item["row"].index("¥ 100.00"), item["row"].index("明细"))
            self.assertEqual(item["text"]["#monthly-selected-count"], 2)
            self.assertEqual(item["text"]["#monthly-selected-amount"],
                             "¥ 200.00" if item["mode"] == "doc" else "¥ 130.00")
            self.assertEqual(item["text"]["#monthly-selected-unbilled"], "¥ 25.50" if item["canInv"] else "")
            h_cols = _count_html_table_cells(item["hdr"], "th")
            r_cols = _count_html_table_cells(item["row"], "td")
            f_cols = _count_html_table_cells(item["foot"], "td")
            self.assertEqual(h_cols, item["emptyTotal"], f"{item['key']}: header={h_cols} vs empty={item['emptyTotal']}")
            self.assertEqual(r_cols, h_cols, f"{item['key']}: row={r_cols} vs header={h_cols}")
            self.assertEqual(f_cols, h_cols, f"{item['key']}: footer={f_cols} vs header={h_cols}")

    def test_p1_2_purchase_invoice_center_prune_status_and_uom_class(self):
        src = _read(PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.js")
        # Must not map both branches to identical ashan-status-amber
        self.assertFalse('? "ashan-status-amber" : "ashan-status-amber"' in src, "purchase_invoice_center.js maps distinct statuses to identical amber class")
        # 购买方式 and 支付方式 must NOT use col-w-uom
        self.assertFalse(bool(re.search(r'col-w-uom[^>]*>\s*(?:购买方式|支付方式)', src)), "purchase_invoice_center.js misuses col-w-uom on header")
        self.assertFalse(bool(re.search(r'col-w-uom[^"]*">\$\{esc\(row\.(?:purchase_mode|payment_mode)', src)), "purchase_invoice_center.js misuses col-w-uom on cell")
        # Must prune selected_pis against live rendered PI names
        self.assertTrue(bool(re.search(r"selected_pis\.forEach|new Set\([^)]*rows|liveNames", src)), "purchase_invoice_center.js must prune selected_pis")

    def test_p1_3_stock_ledger_csv_balance_qty_neg_zero_and_purpose_runtime(self):
        js_path = PAGE_DIR / "stock_ledger_workbench" / "stock_ledger_workbench.js"
        src = _read(js_path)
        self.assertTrue(bool(re.search(r"purpose\s*:\s*values\.purpose\b", src)), "stock_ledger_workbench.js must pass values.purpose")
        self.assertFalse(bool(re.search(r"purpose\s*:\s*['\"]Material Issue['\"]\s*,", src)), "stock_ledger_workbench.js must not hardcode purpose: 'Material Issue'")

        # Runtime test for export_modal_ledger_csv using balance_qty & -0 normalization
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let exportedCsv = "";
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    __: (s) => s,
    utils: {{ escape_html: (s) => String(s || "") }},
  }},
  $: () => ({{}}),
  flt: (v) => Number(v || 0),
  Blob: class {{ constructor(parts) {{ exportedCsv = parts.join(""); }} }},
  URL: {{ createObjectURL: () => "blob:csv", revokeObjectURL: () => {{}} }},
  document: {{
    body: {{ appendChild: () => {{}}, removeChild: () => {{}} }},
    createElement: () => ({{ click() {{}}, setAttribute() {{}}, style: {{}} }}),
  }},
  window: {{ setTimeout: (fn) => fn() }},
}};
code = code.replace(/class StockLedgerWorkbench/, "globalThis.StockLedgerWorkbench = class StockLedgerWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.StockLedgerWorkbench.prototype);
inst.filters = {{ company: "天津吉众科技有限公司" }};
inst.modal_context = {{ from_date: "2026-10-01", to_date: "2026-10-31", warehouse: "主仓" }};
inst.modal_ledger_data = {{
  item_info: {{ item_code: "ITEM-1", item_name: "螺母", stock_uom: "Nos" }},
  opening: {{ qty: 10 }},
  closing: {{ qty: 0 }},
  current_in: {{ qty: 0 }},
  current_out: {{ qty: 10 }},
  movements: [
    {{ posting_date: "2026-10-02", posting_time: "09:00:00", voucher_type_label: "领料出库", voucher_no: "SE-1", warehouse: "主仓", is_in: false, actual_qty: -10, balance_qty: -0 }}
  ]
}};
inst.export_modal_ledger_csv();
console.log(JSON.stringify({{ exportedCsv }}));
"""
        res = _run_node(node_script)
        csv_text = res.get("exportedCsv", "")
        self.assertNotIn("undefined", csv_text)
        self.assertNotIn("-0 Nos", csv_text, "Negative zero must be normalized to 0")
        self.assertIn("0 Nos", csv_text)

    def test_p1_4_sidebar_v2_and_ui_kit_runtime_fixes(self):
        sidebar_src = _read(PUB_JS / "ashan_cn_sidebar_v2.js")
        # hideFlyout must not reference undeclared `section`
        m_hide = re.search(r"function hideFlyout\(\)\s*\{([\s\S]*?)\n    \}", sidebar_src)
        self.assertIsNotNone(m_hide)
        self.assertNotIn("jQuery(section)", m_hide.group(1))

        ui_kit_src = _read(PUB_JS / "ashan_ui_kit.js")
        self.assertNotIn("ashan_ui_kit.cleanOrphanedBackdrops", ui_kit_src)
        self.assertNotIn("inst.applyLayout()", ui_kit_src)
        self.assertIn("#ashan-schema-print-preview-overlay", ui_kit_src)

    def test_p2_1_page_hide_cleanup_and_double_fetch_guards(self):
        page_hide_targets = [
            PUB_JS / "procurement_workbench.js",
            PAGE_DIR / "contract_workbench" / "contract_workbench.js",
            PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.js",
            PAGE_DIR / "reimbursement_picker" / "reimbursement_picker.js",
            PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js",
            PAGE_DIR / "monthly_settlement_picker" / "monthly_settlement_picker.js",
            PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js",
            PAGE_DIR / "stock_ledger_workbench" / "stock_ledger_workbench.js",
            PAGE_DIR / "qifu_billing_workbench" / "qifu_billing_workbench.js",
            PAGE_DIR / "jizhong_billing_workbench" / "jizhong_billing_workbench.js",
            PAGE_DIR / "tax_invoice_center" / "tax_invoice_center.js",
            PAGE_DIR / "monthly_closing_center" / "monthly_closing_center.js",
            PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js",
            PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js",
            PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.js",
            PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js",
            PAGE_DIR / "lease_settlement_workbench" / "lease_settlement_workbench.js",
            PAGE_DIR / "jizhong_hr_salary_workbench" / "jizhong_hr_salary_workbench.js",
            PAGE_DIR / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js",
            PAGE_DIR / "payroll_settlement_workbench" / "payroll_settlement_workbench.js",
            PAGE_DIR / "employee_salary_workbench" / "employee_salary_workbench.js",
        ]
        missing_hide = [str(p.relative_to(PKG)) for p in page_hide_targets if "on_page_hide" not in _read(p)]
        self.assertEqual(missing_hide, [], f"Pages missing on_page_hide cleanup: {missing_hide}")

        # 6 double-fetch pages must guard initial on_page_show after on_page_load
        double_fetch_pages = [
            PAGE_DIR / "qifu_billing_workbench" / "qifu_billing_workbench.js",
            PAGE_DIR / "jizhong_billing_workbench" / "jizhong_billing_workbench.js",
            PAGE_DIR / "employee_salary_workbench" / "employee_salary_workbench.js",
            PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.js",
            PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js",
            PAGE_DIR / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js",
        ]
        for p in double_fetch_pages:
            src = _read(p)
            self.assertRegex(
                src,
                r"_initialLoadDone|_skipInitialShow|_isLoading|_loadingPromise|__skipNextShow|_loadedOnce|_initialized",
                f"{p.name} must guard against redundant initial on_page_load + on_page_show double fetch",
            )

    def test_p2_2_escape_html_on_dynamic_templates(self):
        targets = [
            PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js",
            PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.js",
            PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js",
            PAGE_DIR / "lease_settlement_workbench" / "lease_settlement_workbench.js",
            PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js",
            PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js",
            PAGE_DIR / "monthly_settlement_picker" / "monthly_settlement_picker.js",
            PAGE_DIR / "qifu_billing_workbench" / "qifu_billing_workbench.js",
            PAGE_DIR / "jizhong_billing_workbench" / "jizhong_billing_workbench.js",
            PAGE_DIR / "payroll_settlement_workbench" / "payroll_settlement_workbench.js",
        ]
        for p in targets:
            src = _read(p)
            self.assertTrue(
                bool(re.search(r"escape_html|escapeHtml", src)),
                f"{p.name} must sanitize interpolated dynamic values with escape_html/escapeHtml",
            )

    def test_p2_3_error_recovery_and_button_locks(self):
        for name in ("qifu_billing_workbench", "jizhong_billing_workbench"):
            src = _read(PAGE_DIR / name / f"{name}.js")
            call_count = len(re.findall(r"frappe\.call\s*\(", src))
            err_count = len(re.findall(r"\berror\s*(?::|\()", src))
            self.assertGreaterEqual(
                err_count,
                call_count,
                f"{name}.js must attach error recovery handlers to all {call_count} frappe.call invocations (found {err_count})",
            )

        for p in (
            PAGE_DIR / "tax_invoice_center" / "tax_invoice_center.js",
            PAGE_DIR / "monthly_closing_center" / "monthly_closing_center.js",
            PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js",
            PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js",
            PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.js",
            PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js",
            PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js",
        ):
            src = _read(p)
            self.assertTrue(bool(re.search(r"\berror\s*(?::|\()", src)), f"{p.name} missing error: handler on frappe.call")
            self.assertTrue(
                bool(re.search(r"prop\(\s*['\"]disabled['\"]\s*,\s*true|_saving|_inFlight|_submitting|_isSubmitting|_isLoading", src)),
                f"{p.name} missing re-entrancy / button-disable lock",
            )


class TestIssue112ArchitectureAndLayoutContracts(unittest.TestCase):
    """Tests for #112 Batches A, B, C and JS syntax validation."""

    def test_batch_a_no_dual_header_or_blank_title(self):
        for p in (
            PUB_JS / "procurement_workbench.js",
            PAGE_DIR / "contract_workbench" / "contract_workbench.js",
            PAGE_DIR / "reimbursement_picker" / "reimbursement_picker.js",
        ):
            src = _read(p)
            has_hide = ".page-head" in src and ".hide()" in src
            has_page_mutations = ("set_title(" in src) or ("set_primary_action(" in src)
            self.assertFalse(
                has_hide and has_page_mutations,
                f"{p.name} must not combine .page-head.hide() with page.set_title/set_primary_action",
            )

        ps_src = _read(PAGE_DIR / "payroll_settlement_workbench" / "payroll_settlement_workbench.js")
        self.assertNotRegex(ps_src, r"make_app_page\s*\(\s*\{[^}]*title\s*:\s*['\"]\s*['\"]")

    def test_batch_b_no_global_stock_css_and_no_backdrop_blur(self):
        hooks_src = _read(PKG / "hooks.py")
        self.assertNotIn("stock_issue_workbench.css", hooks_src)
        self.assertNotIn("stock_ledger_workbench.css", hooks_src)

        si_js = _read(PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js")
        self.assertTrue("Promise.resolve(\n        frappe.require(" in si_js, "Must preserve frappe.require multiline marker")
        self.assertFalse("/assets/ashan_cn_procurement/css/stock_issue_workbench.css" in si_js, "stock_issue_workbench.js must not require stale public CSS")

        for css_p in (
            PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.css",
            PAGE_DIR / "stock_ledger_workbench" / "stock_ledger_workbench.css",
        ):
            css_src = _read(css_p)
            self.assertNotRegex(css_src, r"backdrop-filter\s*:\s*blur\(", f"{css_p.name} must not use backdrop-filter: blur")

    def test_batch_c_ui_kit_width_css_parity_and_sticky_precedence_runtime(self):
        css_src = _read(PUB_CSS / "ashan_ui_kit.css")
        js_src = _read(PUB_JS / "ashan_ui_kit.js")

        # Extract CANONICAL_CLASS_WIDTHS and resolveCanonicalColSpec from ashan_ui_kit.js and run in Node
        m_block = re.search(
            r"(const CANONICAL_CLASS_WIDTHS\s*=\s*\[[\s\S]*?\n        function resolveCanonicalColSpec\(th\)\s*\{[\s\S]*?\n        \})",
            js_src,
        )
        self.assertIsNotNone(m_block, "Could not locate CANONICAL_CLASS_WIDTHS / resolveCanonicalColSpec in ashan_ui_kit.js")

        node_script = f"""
{m_block.group(1)}
console.log(JSON.stringify({{
  widths: Object.fromEntries(CANONICAL_CLASS_WIDTHS),
  stickyWithDocname: resolveCanonicalColSpec({{ className: "picker-col-sticky-2 col-w-docname" }}),
  stickyWithBadge: resolveCanonicalColSpec({{ className: "picker-col-sticky-1 col-w-company-badge" }}),
  stickyOnly1: resolveCanonicalColSpec({{ className: "picker-col-sticky-1" }}),
  stickyOnly2: resolveCanonicalColSpec({{ className: "picker-col-sticky-2" }}),
  fluidWithSticky: resolveCanonicalColSpec({{ className: "picker-col-sticky-3 col-w-fluid" }})
}}));
"""
        res = _run_node(node_script)
        js_widths = res["widths"]

        # Parse single-class and grouped .col-w-* { width: Npx ... } from ashan_ui_kit.css
        css_widths: dict[str, int] = {}
        for m in re.finditer(r"((?:\.col-w-[a-z0-9-]+(?:\s*,\s*)?)+)\s*\{([^}]*)\}", css_src):
            sel_group, body = m.group(1), m.group(2)
            wm = re.search(r"\bwidth\s*:\s*(\d+)px", body)
            if not wm:
                continue
            px = int(wm.group(1))
            for cls in re.findall(r"\.(col-w-[a-z0-9-]+)", sel_group):
                css_widths.setdefault(cls, px)

        # Verify all 6 previously unregistered col-w-* classes exist in BOTH CSS and JS CANONICAL_CLASS_WIDTHS
        for req_cls in ("col-w-code", "col-w-company", "col-w-item-name", "col-w-name", "col-w-period", "col-w-total"):
            self.assertIn(req_cls, css_widths, f"{req_cls} missing width rule in ashan_ui_kit.css")
            self.assertIn(req_cls, js_widths, f"{req_cls} missing in CANONICAL_CLASS_WIDTHS")

        # Verify exact parity between CANONICAL_CLASS_WIDTHS and CSS for every col-w-* in JS
        mismatches = []
        for cls, js_px in js_widths.items():
            if cls.startswith("col-w-") and cls in css_widths and css_widths[cls] != js_px:
                mismatches.append(f"{cls}: JS={js_px}px vs CSS={css_widths[cls]}px")
        self.assertEqual(mismatches, [], f"CANONICAL_CLASS_WIDTHS vs CSS mismatches: {mismatches}")

        # Verify sticky precedence: semantic col-w-* MUST win over picker-col-sticky-*
        self.assertEqual(res["stickyWithDocname"].get("px"), js_widths["col-w-docname"])
        self.assertEqual(res["stickyWithBadge"].get("px"), js_widths["col-w-company-badge"])
        self.assertEqual(res["stickyOnly1"].get("px"), 44)
        self.assertEqual(res["stickyOnly2"].get("px"), 40)
        self.assertTrue(res["fluidWithSticky"].get("elastic"))

    def test_batch_c_list_extensions_preserve_prev_hooks_runtime(self):
        cases = [
            ("material_request_list.js", "Material Request"),
            ("purchase_order_list.js", "Purchase Order"),
            ("purchase_receipt_list.js", "Purchase Receipt"),
            ("reimbursement_request_list.js", "Reimbursement Request"),
        ]
        for fname, doctype in cases:
            js_path = PUB_JS / fname
            node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let prevCalled = false;
const addedButtons = [];
const frappe = {{
  __: (s) => s,
  set_route: () => {{}},
  listview_settings: {{
    {json.dumps(doctype)}: {{
      add_fields: ["existing_col", "custom_doc_details"],
      onload(lv) {{ prevCalled = true; }},
      formatters: {{ existing_fmt: () => "ok" }},
    }}
  }}
}};
const sandbox = {{ __: (s) => s, frappe, ashan: undefined }};
require("vm").runInNewContext(code, sandbox);
const cfg = sandbox.frappe.listview_settings[{json.dumps(doctype)}];
cfg.onload({{ page: {{ add_inner_button: (label) => addedButtons.push(label) }} }});
console.log(JSON.stringify({{
  add_fields: cfg.add_fields || [],
  prevCalled,
  addedButtons,
  hasExistingFmt: typeof (cfg.formatters && cfg.formatters.existing_fmt) === "function",
  hasDocDetailsFmt: typeof (cfg.formatters && cfg.formatters.custom_doc_details) === "function",
}}));
"""
            res = _run_node(node_script)
            self.assertIn("existing_col", res["add_fields"], f"{fname} clobbered prev.add_fields")
            self.assertIn("custom_doc_details", res["add_fields"], f"{fname} missing custom_doc_details")
            self.assertEqual(len(res["add_fields"]), len(set(res["add_fields"])), f"{fname} has duplicate add_fields")
            self.assertTrue(res["prevCalled"], f"{fname} did not chain prev.onload")
            self.assertGreaterEqual(len(res["addedButtons"]), 1, f"{fname} did not add inner buttons")
            self.assertTrue(res["hasExistingFmt"], f"{fname} clobbered prev.formatters")
            self.assertTrue(res["hasDocDetailsFmt"], f"{fname} missing custom_doc_details formatter")

    def test_all_modified_js_files_pass_node_syntax_check(self):
        js_files = [
            PUB_JS / "ashan_ui_kit.js",
            PUB_JS / "ashan_cn_sidebar_v2.js",
            PUB_JS / "material_request_list.js",
            PUB_JS / "purchase_order_list.js",
            PUB_JS / "purchase_receipt_list.js",
            PUB_JS / "reimbursement_request_list.js",
            PUB_JS / "procurement_workbench.js",
            PAGE_DIR / "contract_workbench" / "contract_workbench.js",
            PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.js",
            PAGE_DIR / "reimbursement_picker" / "reimbursement_picker.js",
            PAGE_DIR / "wire_transfer_picker" / "wire_transfer_picker.js",
            PAGE_DIR / "monthly_settlement_picker" / "monthly_settlement_picker.js",
            PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js",
            PAGE_DIR / "stock_ledger_workbench" / "stock_ledger_workbench.js",
            PAGE_DIR / "qifu_billing_workbench" / "qifu_billing_workbench.js",
            PAGE_DIR / "jizhong_billing_workbench" / "jizhong_billing_workbench.js",
            PAGE_DIR / "tax_invoice_center" / "tax_invoice_center.js",
            PAGE_DIR / "monthly_closing_center" / "monthly_closing_center.js",
            PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js",
            PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js",
            PAGE_DIR / "vehicle_toll_ledger" / "vehicle_toll_ledger.js",
            PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js",
            PAGE_DIR / "lease_settlement_workbench" / "lease_settlement_workbench.js",
            PAGE_DIR / "jizhong_hr_salary_workbench" / "jizhong_hr_salary_workbench.js",
            PAGE_DIR / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js",
            PAGE_DIR / "payroll_settlement_workbench" / "payroll_settlement_workbench.js",
            PAGE_DIR / "employee_salary_workbench" / "employee_salary_workbench.js",
        ]
        failures: list[str] = []
        for path in js_files:
            proc = subprocess.run(["node", "--check", str(path)], capture_output=True, text=True, encoding="utf-8")
            if proc.returncode != 0:
                failures.append(f"{path.name}: {proc.stderr.strip()}")
        self.assertEqual(failures, [], f"JS syntax failures: {failures}")




if __name__ == "__main__":
    unittest.main()
