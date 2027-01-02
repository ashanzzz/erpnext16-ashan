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


class TestGate2LifecycleAndUiRegressions(unittest.TestCase):
    """Automated Node VM runtime and contract checks for Gate 2 fixes (a-h)."""

    def test_gate2_a_ui_kit_infer_columns_read_layout_and_runtime_destroy(self):
        ui_kit_path = PUB_JS / "ashan_ui_kit.js"
        node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(ui_kit_path))}, "utf8");
const storageMap = new Map();
const winListeners = [];
const docListeners = [];
const jqDocOffs = [];
const jqSelOffs = [];
let observerDisconnected = false;

function makeClassList(initial = "") {{
  const set = new Set(String(initial).split(/\\s+/).filter(Boolean));
  return {{
    add: (...args) => args.forEach((c) => set.add(c)),
    remove: (...args) => args.forEach((c) => set.delete(c)),
    toggle: (c, force) => {{ if (force === undefined) {{ if (set.has(c)) set.delete(c); else set.add(c); }} else if (force) set.add(c); else set.delete(c); }},
    contains: (c) => set.has(c),
  }};
}}

function makeJQuery(sel) {{
  return {{
    jquery: true,
    length: 1,
    0: {{}},
    on: () => makeJQuery(sel),
    off: (ev, fn) => {{
      if (sel === sandbox.document) jqDocOffs.push(ev);
      if (typeof sel === "string") jqSelOffs.push({{ sel, ev }});
      return makeJQuery(sel);
    }},
    val: () => "All",
    find: () => makeJQuery(sel),
    remove: () => makeJQuery(sel),
    closest: () => makeJQuery(sel),
  }};
}}
makeJQuery.fn = {{}};

const th1 = {{ innerText: "#", textContent: "#", className: "picker-col-sticky-1", classList: makeClassList("picker-col-sticky-1"), setAttribute: () => {{}}, dataset: {{}}, querySelector: () => null, getAttribute: () => null }};
const th2 = {{ innerText: "单据编号", textContent: "单据编号", className: "picker-col-sticky-2 col-w-docname", classList: makeClassList("picker-col-sticky-2 col-w-docname"), setAttribute: () => {{}}, dataset: {{}}, querySelector: () => null, getAttribute: () => null }};
const table = {{
  id: "contract-data-table",
  dataset: {{}},
  tHead: {{ rows: [{{ cells: [th1, th2] }}] }},
  tBodies: [],
  tFoot: null,
  firstChild: null,
  classList: makeClassList(),
  style: {{ removeProperty: () => {{}}, setProperty: () => {{}} }},
  matches: (s) => s === "#contract-data-table",
  closest: () => null,
  querySelector: () => null,
  querySelectorAll: () => [],
  insertBefore: () => {{}},
}};

const docObj = {{
  documentElement: {{ dataset: {{}}, contains: () => true, style: {{ setProperty: () => {{}} }}, setAttribute: () => {{}}, removeAttribute: () => {{}} }},
  body: {{ contains: () => true }},
  createElement: (tag) => {{
    const el = {{
      tagName: String(tag || "div").toUpperCase(),
      style: {{}},
      dataset: {{}},
      classList: makeClassList(),
      setAttribute: () => {{}},
      removeAttribute: () => {{}},
      querySelector: () => null,
      querySelectorAll: () => [],
      children: [],
      get lastElementChild() {{ return el.children[el.children.length - 1] || null; }},
      remove: () => {{}},
    }};
    el.appendChild = (child) => {{
      if (child) {{
        child.remove = () => {{
          const idx = el.children.indexOf(child);
          if (idx >= 0) el.children.splice(idx, 1);
        }};
        el.children.push(child);
      }}
      return child;
    }};
    return el;
  }},
  addEventListener: (ev, fn) => docListeners.push({{ ev, fn }}),
  removeEventListener: (ev, fn) => {{
    const idx = docListeners.findIndex((x) => x.ev === ev && x.fn === fn);
    if (idx >= 0) docListeners.splice(idx, 1);
  }},
  querySelector: () => null,
  querySelectorAll: () => [],
}};

const winObj = {{
  location: {{ pathname: "/desk/contract-workbench" }},
  localStorage: {{
    getItem: (k) => (storageMap.has(k) ? storageMap.get(k) : null),
    setItem: (k, v) => storageMap.set(k, String(v)),
    removeItem: (k) => storageMap.delete(k),
  }},
  addEventListener: (ev, fn) => winListeners.push({{ ev, fn }}),
  removeEventListener: (ev, fn) => {{
    const idx = winListeners.findIndex((x) => x.ev === ev && x.fn === fn);
    if (idx >= 0) winListeners.splice(idx, 1);
  }},
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  getComputedStyle: () => ({{ display: "none" }}),
  queueMicrotask: (fn) => fn(),
  jQuery: makeJQuery,
  $: makeJQuery,
  frappe: {{
    get_route: () => ["contract-workbench"],
    session: {{ user: "Administrator" }},
    utils: {{ escape_html: (s) => String(s || "") }},
    router: {{ on: () => {{}} }},
  }},
}};
winObj.window = winObj;

const sandbox = {{
  document: docObj,
  localStorage: winObj.localStorage,
  frappe: winObj.frappe,
  jQuery: makeJQuery,
  $: makeJQuery,
  location: winObj.location,
  addEventListener: winObj.addEventListener,
  removeEventListener: winObj.removeEventListener,
  getComputedStyle: winObj.getComputedStyle,
  HTMLElement: class {{}},
  MutationObserver: class {{ observe() {{}} disconnect() {{}} }},
  requestAnimationFrame: winObj.requestAnimationFrame,
  cancelAnimationFrame: winObj.cancelAnimationFrame,
  queueMicrotask: winObj.queueMicrotask,
  setTimeout,
  clearTimeout,
}};
const vm = require("vm");
vm.createContext(sandbox);
vm.runInContext("var window = globalThis;", sandbox);
vm.runInContext(code, sandbox);

const AshanUI = sandbox.AshanUI;
AshanUI._syncTableCustomLayout(table);
const inst = table._ashanTableLayoutInstance;
const freshCol2 = inst.defaults[1];

// Now seed stale localStorage with isFixedSticky: true and verify readLayout restores semantic fixedPx=135 & isFixedSticky=false
storageMap.set(inst.key, JSON.stringify({{
  version: "1.3.0",
  density: "standard",
  wrap: true,
  columns: [
    {{ key: "seq", visible: true, width: 44, isFixedSticky: true, fixedPx: 44 }},
    {{ key: freshCol2.key, visible: false, width: 15, isFixedSticky: true, fixedPx: 40 }},
  ],
}}));
delete table._ashanTableLayoutInstance;
delete table.dataset.ashanLayoutEngineMounted;
AshanUI._syncTableCustomLayout(table);
const restoredCol2 = table._ashanTableLayoutInstance.layout.columns[1];

// Test AshanUI.createTableProfileRuntime().destroy()
const scrollEl = {{
  _ashanResizeObserver: {{ disconnect: () => {{ observerDisconnected = true; }} }},
  _ashanHeightRaf: 0,
  style: {{}},
}};
const rt = AshanUI.createTableProfileRuntime({{
  name: "test_rt",
  getSelectors: () => ({{ scrollEl }}),
}});
const winCountBefore = winListeners.length;
const docCountBefore = docListeners.length;
rt.bindResize();
rt.bindCompanySync({{ namespace: "testRt", selectEl: "#test-comp-sel" }});
const boundFlags = {{ resize: rt._resizeBound, ctx: rt._ctxBound }};
const winCountAfterBind = winListeners.length;
const docCountAfterBind = docListeners.length;
rt.destroy();
const afterDestroyFlags = {{ resize: rt._resizeBound, ctx: rt._ctxBound }};

console.log(JSON.stringify({{
  freshCol2,
  restoredCol2,
  boundFlags,
  afterDestroyFlags,
  winDeltaBind: winCountAfterBind - winCountBefore,
  docDeltaBind: docCountAfterBind - docCountBefore,
  winRemaining: winListeners.length - winCountBefore,
  docRemaining: docListeners.length - docCountBefore,
  observerDisconnected,
  jqDocOffs,
  jqSelOffs,
}}));
"""
        res = _run_node(node_script)
        self.assertFalse(res["freshCol2"]["isFixedSticky"], "picker-col-sticky-2 col-w-docname must not be marked isFixedSticky")
        self.assertEqual(res["freshCol2"]["fixedPx"], 135, "col-w-docname must resolve fixedPx=135")
        self.assertFalse(res["restoredCol2"]["isFixedSticky"], "readLayout must keep semantic col-w-docname non-sticky")
        self.assertEqual(res["restoredCol2"]["fixedPx"], 135, "readLayout must preserve fixedPx=135")
        self.assertFalse(res["restoredCol2"]["visible"], "readLayout must still restore non-sticky column visibility")

        self.assertTrue(res["boundFlags"]["resize"])
        self.assertTrue(res["boundFlags"]["ctx"])
        self.assertEqual(res["winDeltaBind"], 1)
        self.assertEqual(res["docDeltaBind"], 2)
        self.assertFalse(res["afterDestroyFlags"]["resize"], "destroy() must reset _resizeBound to false")
        self.assertFalse(res["afterDestroyFlags"]["ctx"], "destroy() must reset _ctxBound to false")
        self.assertEqual(res["winRemaining"], 0, "destroy() must remove window resize listener")
        self.assertEqual(res["docRemaining"], 0, "destroy() must remove document listeners")
        self.assertTrue(res["observerDisconnected"], "destroy() must disconnect ResizeObserver")
        self.assertIn("sidebar-expand", res["jqDocOffs"])
        self.assertTrue(any(x.get("sel") == "#test-comp-sel" and x.get("ev") == "change.testRtComp" for x in res["jqSelOffs"]))

    def test_gate2_b_ui_kit_css_status_red_and_slate_defined(self):
        css_src = _read(PUB_CSS / "ashan_ui_kit.css")
        m_slate = re.search(r"\.ashan-status-slate\s*\{([^}]*)\}", css_src)
        m_red = re.search(r"\.ashan-status-red\s*\{([^}]*)\}", css_src)
        self.assertIsNotNone(m_slate, "ashan_ui_kit.css must define .ashan-status-slate")
        self.assertIsNotNone(m_red, "ashan_ui_kit.css must define .ashan-status-red")
        self.assertIn("background", m_slate.group(1))
        self.assertIn("color", m_slate.group(1))
        self.assertIn("background", m_red.group(1))
        self.assertIn("color", m_red.group(1))

    def test_fulfilment_selection_requires_one_company_and_current_open_rows(self):
        """Header and selection actions share eligibility in both fulfilment stages."""
        js_path = PUB_JS / "procurement_workbench.js"
        result = _run_node("""
const vm = require("vm"), fs = require("fs"), assert = require("node:assert/strict");
const code = fs.readFileSync(SOURCE_PATH, "utf8");
const sandbox = { window: {}, frappe: { pages: {} }, flt: v => Number(v || 0) };
vm.runInNewContext(code.replace("class ProcurementOrderPickerCenter", "globalThis.Picker = class ProcurementOrderPickerCenter"), sandbox);
const Picker = sandbox.Picker;
const header = {};
for (const stage of ["mr_to_po", "po_to_pr"]) {
    const row = (name, company, qty) => ({ mr_name: name, po_name: name, company, pending_qty: qty, docstatus: 1 });
    const picker = Object.assign(Object.create(Picker.prototype), {
        active_stage: stage, active_company: "All", filters: { [stage]: {match_status: "pending"} },
        capabilities: { [stage]: { can_create: true } }, view_modes: { [stage]: "doc" }, selected_map: new Map(),
        table_data: [row("done", "A", 0), row("open", "A", 2), row("other", "B", 8)],
        $body: {find: () => [header]}, render_table_rows() {}, update_table_visibility_by_lock() {},
        update_action_summary() {}, update_company_lock_ui() {},
    });
    picker.update_header_checkbox_state();
    assert.equal(header.disabled, true);
    picker.select_all_visible();
    assert.equal(picker.selected_map.size, 0);
    picker.locked_company = "A";
    picker.select_all_visible();
    picker.update_header_checkbox_state();
    assert.equal(header.checked, true);
    assert.deepEqual(Array.from(picker.selected_map.keys()), ["open"]);
    picker.filters[stage].match_status = "all";
    assert.equal(picker.can_select_row(picker.table_data[1]), false);
    picker.filters[stage].match_status = "pending";
    picker.capabilities[stage].can_create = false;
    assert.equal(picker.can_select_row(picker.table_data[1]), false);
}
console.log(JSON.stringify({ok: true}));
""".replace("SOURCE_PATH", json.dumps(str(js_path))))
        self.assertTrue(result["ok"])

    def test_gate2_c_procurement_workbench_show_create_mr_and_zero_tax(self):
        js_path = PUB_JS / "procurement_workbench.js"
        src = _read(js_path)
        self.assertNotRegex(src, r'flt\([^)]*data-tax[^)]*\)\s*\|\|\s*13(?:\.0)?\b', "data-tax='0' must not fall back to 13.0")

        # Verify both suggest-item click handlers preserve data-tax="0" -> 0
        tax_matches = re.findall(
            r'const taxAttr = \$\(this\)\.attr\("data-tax"\);\s*\n\s*(const tax = [^\n]+;)',
            src,
        )
        self.assertGreaterEqual(len(tax_matches), 2, "Expected at least 2 suggest-item taxAttr handlers in procurement_workbench.js")
        tax_eval_js = "\n".join(
            [
                "const flt = (v) => Number(v || 0);",
                "const out = [];",
                *[
                    f"(() => {{ const $ = () => ({{ attr: () => '0' }}); const taxAttr = '0'; {stmt} out.push(tax); }})();"
                    for stmt in tax_matches
                ],
                "console.log(JSON.stringify({ out }));",
            ]
        )
        tax_res = _run_node(tax_eval_js)
        self.assertEqual(tax_res["out"], [0] * len(tax_matches), "data-tax='0' must evaluate to 0 in all handlers")

        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let barHtml = "";
let bindCalled = 0;
function makeJQ(sel) {{
  return {{
    length: 1,
    find: (s) => makeJQ(s),
    html: (h) => {{ if (sel === "#picker-action-bar") barHtml = h; return makeJQ(sel); }},
    val: () => "All",
    empty: () => makeJQ(sel),
    append: () => makeJQ(sel),
    attr: () => "",
    on: () => makeJQ(sel),
    off: () => makeJQ(sel),
  }};
}}
const sandbox = {{
  frappe: {{
    pages: new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }}),
    __: (s) => s,
    utils: {{ escape_html: (s) => String(s || "") }},
    get_route: () => ["material-request-workbench"],
  }},
  $: makeJQ,
  flt: (v) => Number(v || 0),
  AshanUI: {{}},
  window: {{ AshanWorkContext: {{ getCompany: () => "All" }} }},
}};
code = code.replace(/class ProcurementOrderPickerCenter/, "globalThis.ProcurementOrderPickerCenter = class ProcurementOrderPickerCenter");
require("vm").runInNewContext(code, sandbox);

const inst = Object.create(sandbox.ProcurementOrderPickerCenter.prototype);
inst.$body = makeJQ("body");
inst.companies = ["All"];
inst.active_company = "All";
inst.table_data = [];
inst.selected_map = new Map();
inst.allowed_stages = ["item_to_mr"];
inst.active_stage = "item_to_mr";
inst.view_modes = {{ item_to_mr: "doc" }};
inst.filters = {{ item_to_mr: {{ match_status: "all" }} }};
inst.stages_config = {{ item_to_mr: {{ btn_label: "" }} }};
inst.bind_global_events = () => {{ bindCalled++; }};
inst.reset_user_selected_match_status = () => {{}};
inst.sync_route_params = () => {{}};
inst.render_company_select = () => {{}};
inst.adjust_table_viewport_height = () => {{}};
inst.refresh_all = () => {{}};
inst.load_kpis = () => Promise.resolve();
inst.render_kpis = () => {{}};
inst.load_table_data = () => Promise.resolve();
inst.capabilities = {{ item_to_mr: {{ can_create: true, can_cancel: true, can_delete: true }} }};
inst.sync_table_layout_controls = () => {{}};
inst.update_header_checkbox_state = () => {{}};
inst.fmt_money = (v) => "¥ " + Number(v || 0).toFixed(2);

inst.show();
const earlyBinds = bindCalled;
inst._initialized = true;
inst.show();
inst.update_action_summary();

const actions = () => {{
  inst.update_action_summary();
  return ["create", "cancel", "delete"].filter(a => barHtml.includes(`id="picker-${{a}}-mr-btn"`));
}};
inst.auto_adapt_default_match_status();
const initial = inst.filters.item_to_mr.match_status;
inst.filters.item_to_mr = {{match_status: "draft", _user_selected_match_status: true}};
inst.auto_adapt_default_match_status();
const preserved = inst.filters.item_to_mr.match_status;
const progress = ["Pending", "Partially Ordered", "Ordered", "Partially Received", "Received", "Stopped"].map(
    status => inst.format_doc_status("Material Request", status, 1, {{}})
);
const idle = actions();
const clean = !barHtml.includes("mr-clear-filters") && !barHtml.includes("点击申请单号");
inst.filters.item_to_mr.item_code = "QA";
actions();
const filtered = barHtml.includes("mr-clear-filters");
inst.selected_map.set("MR-1", {{ docstatus: 0, status: "Draft" }});
const draft = actions();
inst.selected_map.set("MR-2", {{ docstatus: 1 }});
const mixed = actions();
inst.capabilities.item_to_mr = {{ can_create: true }};
const limited = actions();
inst.capabilities.item_to_mr = {{ can_create: false }};
const readonly = actions();
const readonlyClear = barHtml.includes("mr-clear-filters");
console.log(JSON.stringify({{bindCalled, earlyBinds, idle, draft, mixed, limited, readonly, initial, preserved, progress, clean, filtered, readonlyClear}}));
"""
        res = _run_node(node_script)
        self.assertTrue(res["clean"] and res["filtered"] and res["readonlyClear"])
        self.assertEqual(res["initial"], "submitted")
        self.assertEqual(res["preserved"], "draft")
        for html, label in zip(res["progress"], ("未下单", "部分下单", "已下单", "部分收货", "已收货", "已停止"), strict=True):
            self.assertIn(f">{label}<", html)
        self.assertEqual(res["earlyBinds"], 0)
        self.assertEqual(res["bindCalled"], 1, "ProcurementOrderPickerCenter.show() must call bind_global_events()")
        self.assertEqual(res["idle"], ["create"])
        self.assertEqual(res["draft"], ["create", "delete"])
        self.assertEqual(res["mixed"], ["create", "cancel", "delete"])
        self.assertEqual(res["limited"], ["create"])
        self.assertEqual(res["readonly"], [])

    def test_gate2_d_contract_workbench_refresh_and_skip_initial_show(self):
        js_path = PAGE_DIR / "contract_workbench" / "contract_workbench.js"
        node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
let bindCount = 0;
let refreshCalls = 0;
let loadContextCount = 0;
let loadContractsCount = 0;
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
function makeJQ() {{
  return {{
    find: () => makeJQ(),
    hide: () => makeJQ(),
    html: () => makeJQ(),
    off: () => makeJQ(),
    on: () => makeJQ(),
    empty: () => makeJQ(),
    append: () => makeJQ(),
    removeClass: () => makeJQ(),
    addClass: () => makeJQ(),
  }};
}}
const sandbox = {{
  __: (s) => s,
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{ wrapper: {{}}, main: makeJQ() }}) }},
    call: () => Promise.resolve({{ message: {{}} }}),
    utils: {{ escape_html: (s) => String(s || "") }},
  }},
  $: makeJQ,
  document: {{ addEventListener: () => {{}}, removeEventListener: () => {{}} }},
  window: {{}},
}};
require("vm").runInNewContext(code, sandbox);

const wrapper = {{}};
pages["contract-workbench"].on_page_load(wrapper);
const wb = wrapper.contract_workbench;
const initialSkip = wb._skipInitialShow;
const origBind = wb.bind_events.bind(wb);
const origRefresh = wb.refresh.bind(wb);
wb.bind_events = () => {{ bindCount++; return origBind(); }};
wb.load_context = () => {{ loadContextCount++; return Promise.resolve(); }};
wb.load_contracts = () => {{ loadContractsCount++; return Promise.resolve(); }};
wb.refresh = () => {{ refreshCalls++; return origRefresh(); }};

pages["contract-workbench"].on_page_show(wrapper);
const skipAfterFirstShow = wb._skipInitialShow;
const refreshAfterFirstShow = refreshCalls;

pages["contract-workbench"].on_page_hide(wrapper);
const skipAfterHide = wb._skipInitialShow;

pages["contract-workbench"].on_page_show(wrapper);
console.log(JSON.stringify({{
  initialSkip,
  skipAfterFirstShow,
  refreshAfterFirstShow,
  skipAfterHide,
  refreshAfterReentry: refreshCalls,
  bindAfterReentry: bindCount,
}}));
"""
        res = _run_node(node_script)
        self.assertTrue(res["initialSkip"])
        self.assertFalse(res["skipAfterFirstShow"])
        self.assertEqual(res["refreshAfterFirstShow"], 0, "First on_page_show should skip redundant refresh")
        self.assertFalse(res["skipAfterHide"])
        self.assertEqual(res["refreshAfterReentry"], 1, "Re-entry on_page_show must call refresh()")
        self.assertEqual(res["bindAfterReentry"], 1, "refresh() must call this.bind_events()")

    def test_gate2_e_billing_workbenches_recreate_period_selector_preserving_months(self):
        for page_name in ("qifu_billing_workbench", "jizhong_billing_workbench"):
            route_name = page_name.replace("_", "-")
            js_path = PAGE_DIR / page_name / f"{page_name}.js"
            node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const renderCalls = [];
let destroyedCount = 0;
function makeJQ() {{
  return {{
    length: 1,
    find: () => makeJQ(),
    empty: () => makeJQ(),
    html: () => makeJQ(),
    on: () => makeJQ(),
    off: () => makeJQ(),
    val: () => "",
  }};
}}
const winObj = {{
  AshanUI: {{
    renderPeriodSelector: ($el, opts) => {{
      renderCalls.push(opts);
      return {{
        setRange: () => {{}},
        destroy: () => {{ destroyedCount++; }},
      }};
    }},
    cleanupScopedListeners: () => {{}},
  }},
}};
const sandbox = {{
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{}}) }},
    datetime: {{ now_date: () => "2026-10-15" }},
    utils: {{ escape_html: (s) => String(s || "") }},
    call: () => {{}},
  }},
  $: makeJQ,
  window: winObj,
}};
require("vm").runInNewContext(code, sandbox);

const wrapper = {{}};
pages[{json.dumps(route_name)}].on_page_load(wrapper);
// Simulate user selecting a custom range
renderCalls[0].onChange(2026, 8, "2026-08", {{ startMonth: "2026-08", endMonth: "2026-09", isRange: true }});
// Initial show skipped
pages[{json.dumps(route_name)}].on_page_show(wrapper);
// Hide destroys period selector
pages[{json.dumps(route_name)}].on_page_hide(wrapper);
// Re-entry show recreates period selector preserving current_month/end_month
pages[{json.dumps(route_name)}].on_page_show(wrapper);

console.log(JSON.stringify({{
  destroyedCount,
  renderCount: renderCalls.length,
  recreatedOpts: renderCalls[1] ? {{
    period: renderCalls[1].period,
    startPeriod: renderCalls[1].startPeriod,
    endPeriod: renderCalls[1].endPeriod,
  }} : null,
}}));
"""
            res = _run_node(node_script)
            self.assertEqual(res["destroyedCount"], 1, f"{page_name} must destroy period selector on hide")
            self.assertEqual(res["renderCount"], 2, f"{page_name} must recreate period selector when null in refresh_billing")
            self.assertEqual(
                res["recreatedOpts"],
                {"period": "2026-08~2026-09", "startPeriod": "2026-08", "endPeriod": "2026-09"},
                f"{page_name} must preserve current_month/end_month on recreation",
            )

    def test_gate2_f_spa_reentry_rebinds_events_on_pic_stock_issue_stock_ledger(self):
        # 1. purchase_invoice_center.js: show() calls bind_events() and sync_scrollbars()
        pic_path = PAGE_DIR / "purchase_invoice_center" / "purchase_invoice_center.js"
        pic_node = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(pic_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
let bindCount = 0;
let syncCount = 0;
function makeJQ() {{
  return {{
    length: 0,
    find: () => makeJQ(),
    empty: () => makeJQ(),
    append: () => makeJQ(),
    hide: () => makeJQ(),
    off: () => makeJQ(),
    on: () => makeJQ(),
    remove: () => makeJQ(),
    prop: () => makeJQ(),
    text: () => makeJQ(),
    html: () => makeJQ(),
    val: () => "",
    toggleClass: () => makeJQ(),
    addClass: () => makeJQ(),
    removeClass: () => makeJQ(),
  }};
}}
const sandbox = {{
  __: (s) => s,
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{ wrapper: {{}}, main: makeJQ() }}) }},
    datetime: {{ get_today: () => "2026-10-15" }},
    utils: {{ escape_html: (s) => String(s || "") }},
    call: () => Promise.resolve({{ message: {{ rows: [], kpis: {{}}, totals: {{}} }} }}),
  }},
  $: makeJQ,
  AshanWorkContext: {{ getCompany: () => "All", getWorkDate: () => "2026-10-15" }},
  AshanUI: {{ createTableProfileRuntime: () => ({{ bindWheel: () => {{}}, bindResize: () => {{}}, bindCompanySync: () => {{}}, adjustHeight: () => {{}}, destroy: () => {{}} }}), cleanupScopedListeners: () => {{}} }},
  window: {{ AshanWorkContext: {{ getCompany: () => "All", getWorkDate: () => "2026-10-15" }}, AshanUI: {{ cleanupScopedListeners: () => {{}} }} }},
}};
require("vm").runInNewContext(code, sandbox);
const wrapper = {{}};
pages["purchase-invoice-center"].on_page_load(wrapper);
const inst = wrapper.purchase_invoice_center;
inst.bind_events = () => {{ bindCount++; }};
inst.sync_scrollbars = () => {{ syncCount++; }};
inst.load_data = () => {{}};
pages["purchase-invoice-center"].on_page_show(wrapper);
pages["purchase-invoice-center"].on_page_hide(wrapper);
pages["purchase-invoice-center"].on_page_show(wrapper);
console.log(JSON.stringify({{ bindCount, syncCount }}));
"""
        pic_res = _run_node(pic_node)
        self.assertEqual(pic_res["bindCount"], 2)
        self.assertEqual(pic_res["syncCount"], 2)

        # 2. stock_issue_workbench.js: show() rebinds events & context listener after destroy()
        si_path = PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js"
        si_node = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(si_path))}, "utf8");
const docListeners = [];
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
function makeJQ() {{
  return {{
    length: 0,
    find: () => makeJQ(),
    html: () => makeJQ(),
    on: () => makeJQ(),
    off: () => makeJQ(),
    val: () => "",
    remove: () => makeJQ(),
  }};
}}
const sandbox = {{
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{}}) }},
    require: () => Promise.resolve(),
    call: () => Promise.resolve({{ message: {{}} }}),
    utils: {{ escape_html: (s) => String(s || "") }},
  }},
  $: makeJQ,
  document: {{
    addEventListener: (ev, fn) => docListeners.push({{ ev, fn }}),
    removeEventListener: (ev, fn) => {{
      const i = docListeners.findIndex((x) => x.ev === ev && x.fn === fn);
      if (i >= 0) docListeners.splice(i, 1);
    }},
  }},
  window: {{ AshanWorkContext: {{ getCompany: () => "天津吉众科技有限公司" }} }},
}};
code = code.replace(/class AshanStockIssueWorkbench/, "globalThis.AshanStockIssueWorkbench = class AshanStockIssueWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.AshanStockIssueWorkbench.prototype);
inst.$body = makeJQ();
inst.$company_select = makeJQ();
inst.$warehouse_select = makeJQ();
inst.$search_input = makeJQ();
inst.page = {{ main: makeJQ() }};
inst.company = "天津吉众科技有限公司";
inst.selected_inventory_items = new Map();
inst.refresh_all = () => {{}};
inst.ensure_kpi_dom = () => {{}};
inst.bind_events();
const countAfterBind = docListeners.filter((x) => x.ev === "ashan-work-context-changed").length;
inst.destroy();
const countAfterDestroy = docListeners.filter((x) => x.ev === "ashan-work-context-changed").length;
inst.show();
const countAfterShow = docListeners.filter((x) => x.ev === "ashan-work-context-changed").length;
console.log(JSON.stringify({{ countAfterBind, countAfterDestroy, countAfterShow }}));
"""
        si_res = _run_node(si_node)
        self.assertEqual(si_res["countAfterBind"], 1)
        self.assertEqual(si_res["countAfterDestroy"], 0)
        self.assertEqual(si_res["countAfterShow"], 1, "stock_issue_workbench.show() must rebind context listener")

        # 3. stock_ledger_workbench.js: on_show() calls bind_events() and bind_scroll_hints()
        sl_path = PAGE_DIR / "stock_ledger_workbench" / "stock_ledger_workbench.js"
        sl_node = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(sl_path))}, "utf8");
let bindEventsCalled = 0;
let bindHintsCalled = 0;
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const sandbox = {{
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{}}) }},
  }},
  $: () => ({{ find: () => ({{}}), off: () => ({{}}) }}),
}};
code = code.replace(/class StockLedgerWorkbench/, "globalThis.StockLedgerWorkbench = class StockLedgerWorkbench");
require("vm").runInNewContext(code, sandbox);
const inst = Object.create(sandbox.StockLedgerWorkbench.prototype);
inst.bind_events = () => {{ bindEventsCalled++; }};
inst.bind_scroll_hints = () => {{ bindHintsCalled++; }};
inst.adjust_table_height = () => {{}};
inst.sync_freeze_offsets = () => {{}};
const wrapper = {{ stock_ledger_wb: inst }};
pages["stock-ledger-workbench"].on_page_show(wrapper);
console.log(JSON.stringify({{ bindEventsCalled, bindHintsCalled }}));
"""
        sl_res = _run_node(sl_node)
        self.assertEqual(sl_res["bindEventsCalled"], 1)
        self.assertEqual(sl_res["bindHintsCalled"], 1)

    def test_gate2_g_on_page_show_rebinds_hotkeys_dropdown_and_document_events(self):
        # 1. Node VM re-entry test for meal_settlement_workbench.js Ctrl+S across load -> hide -> show
        ui_kit_path = PUB_JS / "ashan_ui_kit.js"
        meal_path = PAGE_DIR / "meal_settlement_workbench" / "meal_settlement_workbench.js"
        meal_node = f"""
const fs = require("fs");
const uiCode = fs.readFileSync({json.dumps(str(ui_kit_path))}, "utf8");
const mealCode = fs.readFileSync({json.dumps(str(meal_path))}, "utf8");

const docHandlers = new Map();
function makeJQ(sel) {{
  return {{
    jquery: true,
    length: 1,
    0: sel === docObj ? docObj : (sel && sel[0] ? sel[0] : {{}}),
    find: () => makeJQ(),
    append: () => makeJQ(),
    html: () => makeJQ(),
    on: (ev, handlerOrSel, maybeHandler) => {{
      const fn = typeof handlerOrSel === "function" ? handlerOrSel : maybeHandler;
      if (sel === docObj && typeof fn === "function") {{
        String(ev).split(/\\s+/).filter(Boolean).forEach((name) => docHandlers.set(name, fn));
      }}
      return makeJQ(sel);
    }},
    off: (ev) => {{
      if (sel === docObj && ev) {{
        String(ev).split(/\\s+/).filter(Boolean).forEach((pattern) => {{
          for (const k of Array.from(docHandlers.keys())) {{
            if (k === pattern || (pattern.startsWith(".") && k.endsWith(pattern))) {{
              docHandlers.delete(k);
            }}
          }}
        }});
      }}
      return makeJQ(sel);
    }},
    val: () => "15.0",
    prop: () => makeJQ(),
    text: () => makeJQ(),
  }};
}}
makeJQ.fn = {{}};

const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const wrapperEl = {{ offsetParent: {{}} }};
const docObj = {{
  documentElement: {{ dataset: {{}}, contains: () => true, style: {{ setProperty: () => {{}} }}, setAttribute: () => {{}}, removeAttribute: () => {{}} }},
  body: {{ contains: (el) => el === wrapperEl }},
  createElement: (tag) => ({{
    tagName: String(tag || "div").toUpperCase(),
    style: {{}},
    dataset: {{}},
    setAttribute: () => {{}},
    removeAttribute: () => {{}},
    appendChild: () => {{}},
    querySelector: () => null,
    querySelectorAll: () => [],
    children: [],
  }}),
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  querySelector: () => null,
  querySelectorAll: () => [],
}};
const winObj = {{
  location: {{ pathname: "/desk/meal-settlement-workbench" }},
  localStorage: {{ getItem: () => null, setItem: () => {{}}, removeItem: () => {{}} }},
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  getComputedStyle: () => ({{ display: "none" }}),
  queueMicrotask: (fn) => fn(),
  jQuery: makeJQ,
  $: makeJQ,
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{ wrapper: [wrapperEl], main: makeJQ() }}) }},
    session: {{ user: "Administrator" }},
    utils: {{ escape_html: (s) => String(s || "") }},
    router: {{ on: () => {{}} }},
    call: () => {{}},
  }},
}};
winObj.window = winObj;

const sandbox = {{
  document: docObj,
  localStorage: winObj.localStorage,
  frappe: winObj.frappe,
  jQuery: makeJQ,
  $: makeJQ,
  location: winObj.location,
  addEventListener: winObj.addEventListener,
  removeEventListener: winObj.removeEventListener,
  getComputedStyle: winObj.getComputedStyle,
  __: (s) => s,
  MutationObserver: class {{ observe() {{}} disconnect() {{}} }},
  requestAnimationFrame: winObj.requestAnimationFrame,
  cancelAnimationFrame: winObj.cancelAnimationFrame,
  queueMicrotask: winObj.queueMicrotask,
  setTimeout,
  clearTimeout,
}};
const vm = require("vm");
vm.createContext(sandbox);
vm.runInContext("var window = globalThis;", sandbox);
vm.runInContext(uiCode, sandbox);
sandbox.AshanUI.createSaveIndicator = () => ({{ setState: () => {{}} }});
sandbox.AshanUI.renderPeriodSelector = () => ({{ setRange: () => {{}} }});
vm.runInContext(mealCode, sandbox);

const wrapper = {{ 0: wrapperEl }};
pages["meal-settlement-workbench"].on_page_load(wrapper);
const wb = wrapper.meal_settlement_wb;
let saveCount = 0;
wb.save_data_explicit = () => {{ saveCount++; }};
wb.load_data = () => {{}};

function fireCtrlS() {{
  let prevented = false;
  for (const [k, fn] of docHandlers.entries()) {{
    if (k.startsWith("keydown")) {{
      fn({{ ctrlKey: true, key: "s", preventDefault: () => {{ prevented = true; }} }});
    }}
  }}
  return prevented;
}}

// 1. After load (and initial show)
pages["meal-settlement-workbench"].on_page_show(wrapper);
fireCtrlS();
const afterLoad = saveCount;

// 2. After hide -> hotkey must be unbound
pages["meal-settlement-workbench"].on_page_hide(wrapper);
fireCtrlS();
const afterHide = saveCount;

// 3. Re-entry show -> hotkey must be rebound and trigger Ctrl+S again
pages["meal-settlement-workbench"].on_page_show(wrapper);
fireCtrlS();
const afterShow = saveCount;

console.log(JSON.stringify({{ afterLoad, afterHide, afterShow }}));
"""
        meal_res = _run_node(meal_node)
        self.assertEqual(meal_res["afterLoad"], 1, "Ctrl+S must save after load")
        self.assertEqual(meal_res["afterHide"], 1, "Ctrl+S must NOT fire after on_page_hide")
        self.assertEqual(meal_res["afterShow"], 2, "Ctrl+S must re-bind on on_page_show after SPA hide")

        # 2. oil_card_ledger.js: on_page_show calls bindDocumentDropdownEvents()
        oil_path = PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js"
        oil_node = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(oil_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const sandbox = {{
  frappe: {{ pages, __: (s) => s, utils: {{ escape_html: (s) => String(s || "") }} }},
  $: () => ({{ off: () => ({{}}), hide: () => {{}} }}),
  document: {{}},
  window: {{}},
}};
require("vm").runInNewContext(code, sandbox);
let dropdownBound = 0;
let ledgerLoaded = 0;
const wrapper = {{
  oil_card_console: {{
    _skipInitialShow: false,
    bindDocumentDropdownEvents: () => {{ dropdownBound++; }},
    loadLedgerData: () => {{ ledgerLoaded++; }},
  }},
}};
pages["oil-card-ledger"].on_page_hide(wrapper);
pages["oil-card-ledger"].on_page_show(wrapper);
console.log(JSON.stringify({{ dropdownBound, ledgerLoaded }}));
"""
        oil_res = _run_node(oil_node)
        self.assertEqual(oil_res["dropdownBound"], 1)
        self.assertEqual(oil_res["ledgerLoaded"], 1)

        # 3. property_settlement_workbench.js: on_page_show calls bind_document_events()
        prop_path = PAGE_DIR / "property_settlement_workbench" / "property_settlement_workbench.js"
        prop_node = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(prop_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const sandbox = {{
  frappe: {{ pages, __: (s) => s, utils: {{ escape_html: (s) => String(s || "") }} }},
  $: () => ({{ off: () => ({{}}) }}),
  document: {{}},
  window: {{}},
}};
require("vm").runInNewContext(code, sandbox);
let docEventsBound = 0;
let refreshed = 0;
const wrapper = {{
  property_settlement_workbench: {{
    _skipInitialShow: false,
    bind_document_events: () => {{ docEventsBound++; }},
    refresh: () => {{ refreshed++; }},
  }},
}};
pages["property-settlement-workbench"].on_page_hide(wrapper);
pages["property-settlement-workbench"].on_page_show(wrapper);
console.log(JSON.stringify({{ docEventsBound, refreshed }}));
"""
        prop_res = _run_node(prop_node)
        self.assertEqual(prop_res["docEventsBound"], 1)
        self.assertEqual(prop_res["refreshed"], 1)

    def test_gate2_h_qifu_hr_retry_recalc_esc_html_and_error_callbacks(self):
        src = _read(PAGE_DIR / "qifu_hr_salary_workbench" / "qifu_hr_salary_workbench.js")

        # 1. .btn-retry-recalc bound inside bind_qifu_document_events() & refresh_workbench calls bind_qifu_document_events()
        m_bind = re.search(r"function bind_qifu_document_events\(\)\s*\{([\s\S]*?)\n    \}", src)
        self.assertIsNotNone(m_bind, "bind_qifu_document_events() not found")
        self.assertIn(".btn-retry-recalc", m_bind.group(1), ".btn-retry-recalc must be bound inside bind_qifu_document_events()")

        m_refresh = re.search(r"wrapper\.refresh_workbench\s*=\s*function\(\)\s*\{([\s\S]*?)\n    \};", src)
        self.assertIsNotNone(m_refresh)
        self.assertIn("bind_qifu_document_events()", m_refresh.group(1), "refresh_workbench must re-invoke bind_qifu_document_events()")

        # 2. escHtml applied on #qifu-file-input-tab2 & #btn-wf-lock-action messages
        m_file = re.search(r'\$container\.on\("change",\s*"#qifu-file-input-tab2"[\s\S]*?reader\.readAsDataURL\(file\);\s*\}\);', src)
        self.assertIsNotNone(m_file, "#qifu-file-input-tab2 handler not found")
        file_blk = m_file.group(0)
        self.assertIn("escHtml(file.name)", file_blk)
        self.assertIn("escHtml(m.mismatch_message", file_blk)
        self.assertIn("escHtml(err)", file_blk)
        self.assertIn("escHtml(res.exc", file_blk)

        m_lock = re.search(r'\$container\.on\("click",\s*"#btn-wf-lock-action"[\s\S]*?unlock_monthly_settlement[\s\S]*?always:\s*function\(\)[\s\S]*?\}\);', src)
        self.assertIsNotNone(m_lock, "#btn-wf-lock-action unlock handler not found")
        lock_blk = m_lock.group(0)
        self.assertIn("escHtml(COMPANY)", lock_blk)
        self.assertIn("escHtml(cur_m)", lock_blk)
        self.assertIn("escHtml(res.message.message)", lock_blk)
        self.assertRegex(lock_blk, r"\berror\s*:\s*function", "unlock_monthly_settlement must have error: callback")

        # 3. error: callback on set_qifu_social_security_batch
        m_ss = re.search(r"set_qifu_social_security_batch[\s\S]{0,1800}always:\s*function\(\)", src)
        self.assertIsNotNone(m_ss, "set_qifu_social_security_batch frappe.call not found")
        self.assertRegex(m_ss.group(0), r"\berror\s*:\s*function", "set_qifu_social_security_batch must have error: callback")

    def test_gate2_i_oil_card_ledger_this_period_in_render_dashboard_and_period_selector_lifecycle(self):
        js_path = PAGE_DIR / "oil_card_ledger" / "oil_card_ledger.js"
        src = _read(js_path)

        m_rd = re.search(r"\brenderDashboard\(data\)\s*\{([\s\S]*?)\n\t\}", src)
        self.assertIsNotNone(m_rd, "renderDashboard(data) not found in oil_card_ledger.js")
        self.assertNotIn("self.selectedYear", m_rd.group(1), "renderDashboard must not use undeclared self.selectedYear")
        self.assertNotIn("self.selectedMonth", m_rd.group(1), "renderDashboard must not use undeclared self.selectedMonth")
        self.assertIn("this.selectedYear", m_rd.group(1))
        self.assertIn("this.selectedMonth", m_rd.group(1))

        node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const htmlStore = {{}};
const renderCalls = [];
let destroyCount = 0;

function makeJQ(sel) {{
  return {{
    length: 1,
    find: (s) => makeJQ(s),
    html: (h) => {{ if (h === undefined) return htmlStore[sel] || ""; htmlStore[sel] = String(h); return makeJQ(sel); }},
    text: (t) => {{ if (t === undefined) return ""; htmlStore[sel + ":text"] = String(t); return makeJQ(sel); }},
    empty: () => makeJQ(sel),
    show: () => makeJQ(sel),
    hide: () => makeJQ(sel),
    addClass: () => makeJQ(sel),
    removeClass: () => makeJQ(sel),
    prop: () => makeJQ(sel),
    attr: () => makeJQ(sel),
    removeAttr: () => makeJQ(sel),
    scrollLeft: () => makeJQ(sel),
    on: () => makeJQ(sel),
    off: () => makeJQ(sel),
    val: () => "",
    remove: () => makeJQ(sel),
  }};
}}

const sandbox = {{
  __: (s) => s,
  flt: (v) => Number(v || 0),
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{ body: {{}}, page_actions: {{}} }}) }},
    utils: {{ escape_html: (s) => String(s || "") }},
    call: () => {{}},
    format: (v) => String(v || 0),
  }},
  $: makeJQ,
  document: {{}},
  window: {{
    AshanUI: {{
      formatMoney: (v) => "¥ " + Number(v || 0).toFixed(2),
      escapeHtml: (s) => String(s == null ? "" : s),
      cleanupScopedListeners: () => {{}},
      renderPeriodSelector: ($el, opts) => {{
        renderCalls.push({{ currentYear: opts.currentYear, currentMonth: opts.currentMonth, onChange: opts.onChange }});
        return {{
          setPeriod: () => {{}},
          destroy: () => {{ destroyCount++; }},
        }};
      }},
    }},
  }},
}};
require("vm").runInNewContext(code, sandbox);

const wrapper = {{}};
pages["oil-card-ledger"].on_page_load(wrapper);
const inst = wrapper.oil_card_console;
inst.loadLedgerData = () => {{}};
inst.renderUnifiedTable = () => {{}};

// Simulate user switching period to 2026-11 and rendering locked unlock-request dashboard
renderCalls[0].onChange(2026, 11);
inst.renderDashboard({{
  is_manager: true,
  is_locked: true,
  kpis: {{ opening_balance: 100, period_recharge_total: 0, period_refuel_total: 0, ending_balance: 100 }},
  transactions: [],
  locked_info: {{ unlock_requested: true, unlock_requested_by: "tester", unlock_request_reason: "核对" }},
}});
const bannerHtml = htmlStore["#locked-banner"] || "";

// Initial show skipped, hide destroys periodSelector, re-entry show recreates with 2026-11
pages["oil-card-ledger"].on_page_show(wrapper);
const psAfterFirstShow = Boolean(inst.periodSelector);
pages["oil-card-ledger"].on_page_hide(wrapper);
const psAfterHide = inst.periodSelector;
pages["oil-card-ledger"].on_page_show(wrapper);
const psAfterReentry = Boolean(inst.periodSelector);

console.log(JSON.stringify({{
  bannerHtml,
  destroyCount,
  renderCount: renderCalls.length,
  psAfterFirstShow,
  psAfterHide,
  psAfterReentry,
  recreatedPeriod: renderCalls[1] ? {{ year: renderCalls[1].currentYear, month: renderCalls[1].currentMonth }} : null,
}}));
"""
        res = _run_node(node_script)
        self.assertIn("2026年11月", res["bannerHtml"], "renderDashboard must render selectedYear/selectedMonth without ReferenceError")
        self.assertTrue(res["psAfterFirstShow"])
        self.assertIsNone(res["psAfterHide"], "on_page_hide must destroy and null out periodSelector")
        self.assertEqual(res["destroyCount"], 1)
        self.assertTrue(res["psAfterReentry"], "on_page_show must recreate periodSelector")
        self.assertEqual(res["renderCount"], 2)
        self.assertEqual(res["recreatedPeriod"], {"year": 2026, "month": 11})

    def test_gate2_j_period_selector_destroy_and_remount_on_pic_meal_prop_toll(self):
        cases = [
            ("purchase_invoice_center", "purchase-invoice-center", "_periodSelector"),
            ("meal_settlement_workbench", "meal-settlement-workbench", "periodSelector"),
            ("property_settlement_workbench", "property-settlement-workbench", "periodSelector"),
            ("vehicle_toll_ledger", "vehicle-toll-ledger", "periodSelector"),
        ]
        for page_name, route_name, prop_name in cases:
            js_path = PAGE_DIR / page_name / f"{page_name}.js"
            node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(js_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
const activeDocEvents = new Set();
const mountCalls = [];
const setRangeCalls = [];
let destroyCalls = 0;

function makeJQ() {{
  return {{
    length: 1,
    find: () => makeJQ(),
    empty: () => makeJQ(),
    append: () => makeJQ(),
    html: () => makeJQ(),
    text: () => makeJQ(),
    val: () => "",
    css: () => makeJQ(),
    hide: () => makeJQ(),
    show: () => makeJQ(),
    on: () => makeJQ(),
    off: () => makeJQ(),
    prop: () => makeJQ(),
    addClass: () => makeJQ(),
    removeClass: () => makeJQ(),
    toggleClass: () => makeJQ(),
    remove: () => makeJQ(),
  }};
}}

const winObj = {{
  AshanWorkContext: {{ getCompany: () => "All", getWorkDate: () => "2026-10-15" }},
  AshanUI: {{
    formatMoney: (v) => "¥ " + Number(v || 0).toFixed(2),
    escapeHtml: (s) => String(s == null ? "" : s),
    createSaveIndicator: () => ({{ setState: () => {{}} }}),
    createTableProfileRuntime: () => ({{ bindWheel: () => {{}}, bindResize: () => {{}}, bindCompanySync: () => {{}}, adjustHeight: () => {{}}, destroy: () => {{}} }}),
    bindHoverTooltip: () => {{}},
    bindGlobalHotkeys: () => {{}},
    unbindGlobalHotkeys: () => {{}},
    cleanupScopedListeners: () => {{}},
    renderPeriodSelector: ($el, opts) => {{
      mountCalls.push({{
        period: opts.period || null,
        currentYear: opts.currentYear || null,
        currentMonth: opts.currentMonth || null,
        onChange: opts.onChange,
      }});
      activeDocEvents.add("keydown.ashanPeriodNav");
      activeDocEvents.add("click.ashanPeriodPopover");
      return {{
        setRange: (s, e) => setRangeCalls.push({{ s, e }}),
        setPeriod: () => {{}},
        destroy: () => {{
          destroyCalls++;
          activeDocEvents.delete("keydown.ashanPeriodNav");
          activeDocEvents.delete("click.ashanPeriodPopover");
        }},
      }};
    }},
  }},
}};

const sandbox = {{
  __: (s) => s,
  flt: (v) => Number(v || 0),
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{ wrapper: {{}}, main: makeJQ(), page_actions: {{}} }}) }},
    datetime: {{ get_today: () => "2026-10-15", now_date: () => "2026-10-15" }},
    utils: {{ escape_html: (s) => String(s || "") }},
    call: () => Promise.resolve({{ message: {{}} }}),
  }},
  $: makeJQ,
  AshanWorkContext: winObj.AshanWorkContext,
  AshanUI: winObj.AshanUI,
  document: {{}},
  window: winObj,
}};
require("vm").runInNewContext(code, sandbox);

const wrapper = {{}};
pages[{json.dumps(route_name)}].on_page_load(wrapper);
const inst = wrapper.purchase_invoice_center || wrapper.meal_settlement_wb || wrapper.property_settlement_workbench || wrapper.vehicle_toll_ledger;
if (inst) {{
  inst.load_data = () => {{}};
  inst.load_month_settlement = () => {{}};
  inst.load_sheet = () => {{}};
  inst.refresh = () => {{}};
  inst.sync_scrollbars = () => {{}};
}}

// Select custom period / range before hiding
if (mountCalls[0] && typeof mountCalls[0].onChange === "function") {{
  if ({json.dumps(page_name)} === "purchase_invoice_center") {{
    mountCalls[0].onChange(2026, 8, "2026-08", {{ startMonth: "2026-08", endMonth: "2026-10", isRange: true }});
  }} else {{
    mountCalls[0].onChange(2026, 8);
  }}
}}

const eventsAfterLoad = Array.from(activeDocEvents).sort();
pages[{json.dumps(route_name)}].on_page_show(wrapper);
pages[{json.dumps(route_name)}].on_page_hide(wrapper);
const eventsWhileHidden = Array.from(activeDocEvents).sort();
const propWhileHidden = inst[{json.dumps(prop_name)}];
pages[{json.dumps(route_name)}].on_page_show(wrapper);
const eventsAfterReentry = Array.from(activeDocEvents).sort();
const propAfterReentry = Boolean(inst[{json.dumps(prop_name)}]);

console.log(JSON.stringify({{
  eventsAfterLoad,
  eventsWhileHidden,
  propWhileHidden,
  eventsAfterReentry,
  propAfterReentry,
  destroyCalls,
  mountCount: mountCalls.length,
  remountOpts: mountCalls[1] ? {{
    period: mountCalls[1].period,
    currentYear: mountCalls[1].currentYear,
    currentMonth: mountCalls[1].currentMonth,
  }} : null,
  setRangeCalls,
}}));
"""
            res = _run_node(node_script)
            self.assertEqual(
                res["eventsAfterLoad"],
                ["click.ashanPeriodPopover", "keydown.ashanPeriodNav"],
                f"{page_name} must mount periodSelector listeners on load",
            )
            self.assertEqual(
                res["eventsWhileHidden"],
                [],
                f"{page_name} must destroy periodSelector on hide so document listeners do not leak",
            )
            self.assertIsNone(res["propWhileHidden"], f"{page_name} must clear {prop_name} on hide")
            self.assertEqual(res["destroyCalls"], 1, f"{page_name} must call periodSelector.destroy() once on hide")
            self.assertTrue(res["propAfterReentry"], f"{page_name} must recreate {prop_name} on show")
            self.assertEqual(res["mountCount"], 2, f"{page_name} must re-mount periodSelector on show")
            self.assertEqual(
                res["eventsAfterReentry"],
                ["click.ashanPeriodPopover", "keydown.ashanPeriodNav"],
                f"{page_name} must restore periodSelector listeners on show",
            )
            if page_name == "purchase_invoice_center":
                self.assertEqual(res["remountOpts"]["period"], "2026-08")
                self.assertIn({"s": "2026-08", "e": "2026-10"}, res["setRangeCalls"])
            else:
                self.assertEqual(res["remountOpts"]["currentYear"], 2026, f"{page_name} lost selected year on remount")
                self.assertEqual(res["remountOpts"]["currentMonth"], 8, f"{page_name} lost selected month on remount")

    def test_gate2_k_stock_issue_skip_initial_show_prevents_double_fetch_and_resets_on_destroy(self):
        si_path = PAGE_DIR / "stock_issue_workbench" / "stock_issue_workbench.js"
        node_script = f"""
const fs = require("fs");
let code = fs.readFileSync({json.dumps(str(si_path))}, "utf8");
const pages = new Proxy({{}}, {{ get(t, p) {{ if (!t[p]) t[p] = {{}}; return t[p]; }} }});
let refreshCount = 0;
let loadMetaCount = 0;
let ctxCompany = "天津吉众科技有限公司";

function makeJQ() {{
  return {{
    length: 0,
    find: () => makeJQ(),
    html: () => makeJQ(),
    on: () => makeJQ(),
    off: () => makeJQ(),
    val: () => "",
    remove: () => makeJQ(),
  }};
}}

const sandbox = {{
  __: (s) => s,
  frappe: {{
    pages,
    __: (s) => s,
    ui: {{ make_app_page: () => ({{}}) }},
    require: () => Promise.resolve(),
    call: () => Promise.resolve({{ message: {{}} }}),
    utils: {{ escape_html: (s) => String(s || "") }},
  }},
  $: makeJQ,
  document: {{
    addEventListener: () => {{}},
    removeEventListener: () => {{}},
  }},
  window: {{
    AshanWorkContext: {{ getCompany: () => ctxCompany }},
  }},
}};
code = code.replace(/class AshanStockIssueWorkbench/, "globalThis.AshanStockIssueWorkbench = class AshanStockIssueWorkbench");
require("vm").runInNewContext(code, sandbox);

// Stub prototype load_meta/refresh_all/bind_events/render_layout to observe constructor -> show -> destroy -> show synchronously
const proto = sandbox.AshanStockIssueWorkbench.prototype;
proto.render_layout = () => {{}};
proto.bind_events = () => {{}};
proto.ensure_kpi_dom = () => {{}};
proto.render_floating_cart = () => {{}};
proto.load_meta = () => {{ loadMetaCount++; return {{ then: (fn) => fn() }}; }};
proto.refresh_all = () => {{ refreshCount++; }};

const wrapper = {{ page: {{ main: makeJQ() }} }};
const inst = new sandbox.AshanStockIssueWorkbench(wrapper);
const skipAfterInit = inst._skipInitialShow;
const refreshAfterInit = refreshCount;

// 1. Immediate initial show must skip duplicate refresh
inst.show();
const skipAfterFirstShow = inst._skipInitialShow;
const refreshAfterFirstShow = refreshCount;

// 2. destroy() must reset _skipInitialShow to false
inst._skipInitialShow = true;
inst.destroy();
const skipAfterDestroy = inst._skipInitialShow;

// 3. Re-entry show() must trigger refresh_all()
inst.show();
const refreshAfterReentry = refreshCount;

// 4. Company change on initial show must NOT be skipped
inst._skipInitialShow = true;
ctxCompany = "天津市祺富汽车配件有限公司";
inst.show();
const skipAfterCompChange = inst._skipInitialShow;
const refreshAfterCompChange = refreshCount;

console.log(JSON.stringify({{
  skipAfterInit,
  refreshAfterInit,
  skipAfterFirstShow,
  refreshAfterFirstShow,
  skipAfterDestroy,
  refreshAfterReentry,
  skipAfterCompChange,
  refreshAfterCompChange,
}}));
"""
        res = _run_node(node_script)
        self.assertTrue(res["skipAfterInit"], "_skipInitialShow must be true right after constructor")
        self.assertEqual(res["refreshAfterInit"], 1)
        self.assertFalse(res["skipAfterFirstShow"], "first show() must consume _skipInitialShow")
        self.assertEqual(res["refreshAfterFirstShow"], 1, "first show() must NOT trigger duplicate refresh_all()")
        self.assertFalse(res["skipAfterDestroy"], "destroy() must reset _skipInitialShow to false")
        self.assertEqual(res["refreshAfterReentry"], 2, "re-entry show() must call refresh_all()")
        self.assertFalse(res["skipAfterCompChange"])
        self.assertEqual(res["refreshAfterCompChange"], 3, "company change on show() must reload even if _skipInitialShow was set")

    def test_gate2_l_ui_kit_table_profile_runtime_render_resolves_string_scroll_el_safely(self):
        ui_kit_path = PUB_JS / "ashan_ui_kit.js"
        node_script = f"""
const fs = require("fs");
const code = fs.readFileSync({json.dumps(str(ui_kit_path))}, "utf8");

function makeClassList() {{
  return {{ add: () => {{}}, remove: () => {{}}, toggle: () => {{}}, contains: () => false }};
}}
function makeJQ(arg) {{
  return {{
    jquery: true,
    length: 1,
    0: typeof arg === "object" && arg ? arg : {{}},
    on: () => makeJQ(arg),
    off: () => makeJQ(arg),
    find: () => makeJQ(arg),
    closest: () => makeJQ(arg),
    empty: () => makeJQ(arg),
    html: () => makeJQ(arg),
  }};
}}
makeJQ.fn = {{}};

const presentScrollNode = {{
  tagName: "DIV",
  style: {{}},
  dataset: {{}},
  classList: makeClassList(),
  getBoundingClientRect: () => ({{ top: 100 }}),
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
}};

const docObj = {{
  documentElement: {{ dataset: {{}}, contains: () => true, style: {{ setProperty: () => {{}} }}, setAttribute: () => {{}}, removeAttribute: () => {{}} }},
  body: {{ contains: () => true }},
  createElement: () => ({{ tagName: "DIV", style: {{}}, dataset: {{}}, classList: makeClassList(), setAttribute: () => {{}}, removeAttribute: () => {{}}, appendChild: () => {{}}, querySelector: () => null, querySelectorAll: () => [], children: [] }}),
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  querySelector: (sel) => (sel === "#present-scroll" ? presentScrollNode : null),
  querySelectorAll: () => [],
}};

const sandbox = {{
  document: docObj,
  localStorage: {{ getItem: () => null, setItem: () => {{}}, removeItem: () => {{}} }},
  frappe: {{ get_route: () => ["test"], session: {{ user: "Administrator" }}, utils: {{ escape_html: (s) => String(s || "") }}, router: {{ on: () => {{}} }} }},
  jQuery: makeJQ,
  $: makeJQ,
  location: {{ pathname: "/desk/test" }},
  addEventListener: () => {{}},
  removeEventListener: () => {{}},
  getComputedStyle: () => ({{ display: "none" }}),
  MutationObserver: class {{ observe() {{}} disconnect() {{}} }},
  requestAnimationFrame: () => 1,
  cancelAnimationFrame: () => {{}},
  queueMicrotask: (fn) => fn(),
  setTimeout,
  clearTimeout,
}};
const vm = require("vm");
vm.createContext(sandbox);
vm.runInContext("var window = globalThis;", sandbox);
vm.runInContext(code, sandbox);

const AshanUI = sandbox.AshanUI;
AshanUI.keyedTable = {{
  syncHeader: () => {{}},
  reconcileBody: () => ({{ mutated: true, reused: 0, patched: 0, inserted: 1, removed: 0 }}),
  syncFooter: () => {{}},
  bindWheelScroll: () => {{}},
  scheduleViewportHeight: () => {{}},
}};

let tooltipBindCount = 0;
AshanUI.bindHoverTooltip = ($root) => {{
  if ($root && $root[0] === presentScrollNode) tooltipBindCount++;
}};

const rtMissing = AshanUI.createTableProfileRuntime({{
  name: "missing_sel_rt",
  getSelectors: () => ({{ scrollEl: "#missing-scroll", thead: "#th", tbody: "#tb", tfoot: "#tf" }}),
  getRowKey: (r) => r.id,
  buildRowHtml: (r) => `<tr><td>${{r.id}}</td></tr>`,
}});
const missingStats = rtMissing.render([{{ id: "1" }}]);

const rtPresent = AshanUI.createTableProfileRuntime({{
  name: "present_sel_rt",
  getSelectors: () => ({{ scrollEl: "#present-scroll", thead: "#th", tbody: "#tb", tfoot: "#tf" }}),
  getRowKey: (r) => r.id,
  buildRowHtml: (r) => `<tr><td>${{r.id}}</td></tr>`,
}});
const presentStats = rtPresent.render([{{ id: "1" }}]);

console.log(JSON.stringify({{
  missingStats,
  presentStats,
  boundFlagOnNode: Boolean(presentScrollNode._ashanHoverTooltipBound),
  tooltipBindCount,
}}));
"""
        res = _run_node(node_script)
        self.assertEqual(res["missingStats"]["inserted"], 1)
        self.assertEqual(res["presentStats"]["inserted"], 1)
        self.assertTrue(res["boundFlagOnNode"], "String scrollEl selector resolving to DOM node must set _ashanHoverTooltipBound")
        self.assertEqual(res["tooltipBindCount"], 1)


if __name__ == "__main__":
    unittest.main()
