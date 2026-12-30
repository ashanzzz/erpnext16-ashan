# -*- coding: utf-8 -*-
"""Contract and Node.js runtime tests for M5 Reimbursement Request native module alignment."""

from __future__ import annotations

import json
from pathlib import Path
import re
import shutil
import subprocess
import unittest

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
PUBLIC_JS = PKG / "public" / "js"

UI_KIT_JS = PUBLIC_JS / "ashan_ui_kit.js"
DOC_DETAILS_JS = PUBLIC_JS / "doc_details_list.js"
RR_FORM_JS = PUBLIC_JS / "reimbursement_request.js"
RR_LIST_JS = PUBLIC_JS / "reimbursement_request_list.js"

INLINE_ATTR_RE = re.compile(r"\bsty" + r"le\s*=\s*[\"']", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")
LOCAL_MONEY_FMT_RE = re.compile(
    r"^\s*(?:function\s+(?:formatMoney|format_yuan|format_number)\b|(?:const|let|var)\s+formatMoney\s*=)",
    re.MULTILINE,
)


class TestReimbursementNativeModuleStaticContracts(unittest.TestCase):
    """Static governance, API wiring, and preservation checks for M5 files."""

    def test_form_and_list_js_contracts_and_governance(self):
        form_src = RR_FORM_JS.read_text(encoding="utf-8")
        list_src = RR_LIST_JS.read_text(encoding="utf-8")

        for label, src in (("reimbursement_request.js", form_src), ("reimbursement_request_list.js", list_src)):
            self.assertIsNone(INLINE_ATTR_RE.search(src), f"Inline style found in {label}")
            self.assertIsNone(EMOJI_RE.search(src), f"Decorative emoji found in {label}")
            self.assertNotIn("backdrop-filter", src, f"backdrop-filter found in {label}")
            self.assertIsNone(LOCAL_MONEY_FMT_RE.search(src), f"Duplicate money formatter found in {label}")

        for symbol in (
            "AshanUI.mountP2PDocumentTimeline",
            "AshanWorkContext.getCompany",
            "AshanUI.formatMoney",
            "AshanUI.openReimbursementPrintPreview",
            "ashan_cn_procurement.reimbursement.api.import_unpaid_purchase_invoices",
            "ashan_cn_procurement.reimbursement.api.preview_unpaid_purchase_invoice_items",
            "ashan_cn_procurement.reimbursement.api.get_unpaid_purchase_invoice_picker_rows",
            "ashan_cn_procurement.reimbursement.api.get_quick_pay_accounts",
            "ashan_cn_procurement.reimbursement.api.quick_pay_submit",
            "lock_source_line_remarks",
            "recompute_totals_from_items",
            "border-collapse: separate; border-spacing: 0;",
        ):
            self.assertIn(symbol, form_src)

        for symbol in (
            "AshanUI.syncListViewWithWorkContext",
            "resolveProcurementRoute",
            "getProcurementP2PFlags",
            "ashan.doc_details.render_badges",
        ):
            self.assertIn(symbol, list_src)


@unittest.skipUnless(shutil.which("node"), "Node.js is required to execute JS runtime contract tests")
class TestReimbursementNativeModuleRuntime(unittest.TestCase):
    """Execute actual JS modules in Node.js vm to verify M5 native form & list behavior."""

    def test_node_syntax_check(self):
        for js_path in (RR_FORM_JS, RR_LIST_JS):
            proc = subprocess.run(
                ["node", "--check", str(js_path)],
                capture_output=True,
                text=True,
                encoding="utf-8",
                check=False,
            )
            self.assertEqual(proc.returncode, 0, f"node --check failed for {js_path}: {proc.stderr}")

    def _run_node_harness(self, script_body: str) -> dict:
        full_script = f"""
const fs = require("fs");
const vm = require("vm");
const assert = require("assert");

function makeNode(tag, cls) {{
    const children = [];
    const attrs = {{}};
    const listeners = {{}};
    const dataMap = {{}};
    const classSet = new Set(String(cls || "").split(/\\s+/).filter(Boolean));
    const node = {{
        tagName: String(tag || "DIV").toUpperCase(),
        children,
        parentNode: null,
        _html: "",
        _text: "",
        _val: "",
        checked: false,
        disabled: false,
        dataset: {{}},
        style: {{ setProperty() {{}} }},
        classList: {{
            add: (...names) => names.forEach((n) => n && classSet.add(n)),
            remove: (...names) => names.forEach((n) => classSet.delete(n)),
            toggle: (n, force) => {{
                if (force === undefined) {{
                    if (classSet.has(n)) classSet.delete(n); else classSet.add(n);
                }} else if (force) classSet.add(n); else classSet.delete(n);
            }},
            contains: (n) => classSet.has(n),
        }},
        get className() {{ return Array.from(classSet).join(" "); }},
        set className(v) {{ classSet.clear(); String(v || "").split(/\\s+/).filter(Boolean).forEach((x) => classSet.add(x)); }},
        get innerHTML() {{
            if (children.length) return children.map((c) => c.outerHTML || c._html || "").join("");
            return node._html || node._text || "";
        }},
        set innerHTML(v) {{
            node._html = String(v || "");
            node._text = "";
            children.length = 0;
            parseHtmlInto(node, node._html);
        }},
        get outerHTML() {{
            const attrStr = Object.entries(attrs).map(([k, v]) => ` ${{k}}="${{String(v)}}"`).join("");
            const clsStr = node.className ? ` class="${{node.className}}"` : "";
            return `<${{node.tagName.toLowerCase()}}${{clsStr}}${{attrStr}}>${{node.innerHTML}}</${{node.tagName.toLowerCase()}}>`;
        }},
        get textContent() {{
            if (children.length) return children.map((c) => c.textContent || "").join("");
            return node._text || node._html.replace(/<[^>]+>/g, "");
        }},
        set textContent(v) {{
            node._text = String(v == null ? "" : v);
            node._html = node._text;
        }},
        appendChild(child) {{
            if (!child) return child;
            if (child.parentNode && child.parentNode.children) {{
                const i = child.parentNode.children.indexOf(child);
                if (i >= 0) child.parentNode.children.splice(i, 1);
            }}
            child.parentNode = node;
            children.push(child);
            return child;
        }},
        insertBefore(newNode, refNode) {{
            if (!refNode) return node.appendChild(newNode);
            const idx = children.indexOf(refNode);
            if (idx < 0) return node.appendChild(newNode);
            newNode.parentNode = node;
            children.splice(idx, 0, newNode);
            return newNode;
        }},
        setAttribute(k, v) {{
            attrs[k] = String(v);
            if (k === "class") node.className = v;
        }},
        getAttribute(k) {{
            if (k === "class") return node.className;
            return Object.prototype.hasOwnProperty.call(attrs, k) ? attrs[k] : null;
        }},
        hasAttribute(k) {{ return Object.prototype.hasOwnProperty.call(attrs, k); }},
        remove() {{
            if (node.parentNode && node.parentNode.children) {{
                const i = node.parentNode.children.indexOf(node);
                if (i >= 0) node.parentNode.children.splice(i, 1);
                node.parentNode = null;
            }}
        }},
        contains(other) {{
            let cur = other;
            while (cur) {{
                if (cur === node) return true;
                cur = cur.parentNode;
            }}
            return false;
        }},
        addEventListener(ev, fn) {{
            (listeners[ev] = listeners[ev] || []).push(fn);
        }},
        querySelector(sel) {{ return node.querySelectorAll(sel)[0] || null; }},
        querySelectorAll(sel) {{
            const out = [];
            const walk = (cur) => {{
                (cur.children || []).forEach((ch) => {{
                    if (matchesSelector(ch, sel)) out.push(ch);
                    walk(ch);
                }});
            }};
            walk(node);
            return out;
        }},
        closest(sel) {{
            let cur = node;
            while (cur) {{
                if (matchesSelector(cur, sel)) return cur;
                cur = cur.parentNode;
            }}
            return null;
        }},
        _data: dataMap,
        _attrs: attrs,
        _listeners: listeners,
    }};
    return node;
}}

function parseHtmlInto(parent, htmlStr) {{
    const stack = [parent];
    const tokenRe = /<\\/?([a-zA-Z0-9-]+)([^>]*)>|([^<]+)/g;
    const voidTags = new Set(["input", "br", "hr", "img", "meta", "link"]);
    let m;
    while ((m = tokenRe.exec(htmlStr))) {{
        if (m[3]) {{
            const cur = stack[stack.length - 1];
            if (cur) cur._text = (cur._text || "") + m[3];
            continue;
        }}
        const full = m[0];
        const tag = m[1].toLowerCase();
        const attrStr = m[2] || "";
        if (full.startsWith("</")) {{
            if (stack.length > 1) stack.pop();
            continue;
        }}
        const el = makeNode(tag, "");
        const attrRe = /([a-zA-Z0-9_:-]+)(?:\\s*=\\s*(?:"([^"]*)"|'([^']*)'|([^\\s>]+)))?/g;
        let am;
        while ((am = attrRe.exec(attrStr))) {{
            const k = am[1];
            const val = am[2] !== undefined ? am[2] : (am[3] !== undefined ? am[3] : (am[4] !== undefined ? am[4] : ""));
            if (k === "checked") el.checked = true;
            el.setAttribute(k, val);
        }}
        const cur = stack[stack.length - 1];
        if (cur) cur.appendChild(el);
        if (!voidTags.has(tag) && !attrStr.trim().endsWith("/")) {{
            stack.push(el);
        }}
    }}
}}

function matchesSelector(el, sel) {{
    if (!el || !sel) return false;
    const parts = String(sel).split(",").map((s) => s.trim()).filter(Boolean);
    return parts.some((part) => {{
        const segs = part.split(/\\s+/).filter(Boolean);
        const leaf = segs[segs.length - 1];
        if (leaf.startsWith(".")) {{
            return el.classList && el.classList.contains(leaf.slice(1));
        }}
        if (leaf.startsWith("#")) {{
            return el.getAttribute && el.getAttribute("id") === leaf.slice(1);
        }}
        const attrMatch = leaf.match(/^\\[data-mode="([^"]+)"\\]$/);
        if (attrMatch) {{
            return el.getAttribute && el.getAttribute("data-mode") === attrMatch[1];
        }}
        return el.tagName === leaf.toUpperCase();
    }});
}}

const bodyNode = makeNode("body", "");
const headNode = makeNode("head", "");
const docNode = makeNode("document", "");
docNode.body = bodyNode;
docNode.head = headNode;
docNode.documentElement = makeNode("html", "");
docNode.createElement = (tag) => makeNode(tag, "");
docNode.querySelector = (sel) => bodyNode.querySelector(sel);
docNode.querySelectorAll = (sel) => bodyNode.querySelectorAll(sel);

const docEvents = [];
function wrapJQ(items) {{
    const arr = (items || []).filter(Boolean);
    const jq = Object.assign(arr, {{
        jquery: "3.7.1",
        find(sel) {{
            const found = [];
            arr.forEach((el) => {{
                if (el.querySelectorAll) found.push(...el.querySelectorAll(sel));
            }});
            return wrapJQ(found);
        }},
        first() {{ return wrapJQ(arr.slice(0, 1)); }},
        filter(sel) {{
            return wrapJQ(Array.prototype.filter.call(arr, (el) => matchesSelector(el, sel)));
        }},
        closest(sel) {{
            const found = arr.map((el) => el.closest && el.closest(sel)).filter(Boolean);
            return wrapJQ(found);
        }},
        parent() {{ return wrapJQ(arr.map((el) => el.parentNode).filter(Boolean)); }},
        append(child) {{
            const target = arr[0];
            if (!target) return jq;
            const nodes = typeof child === "string" ? [Object.assign(makeNode("div"), {{ _html: child }})] : (child.jquery ? child : [child]);
            nodes.forEach((n) => target.appendChild(n));
            return jq;
        }},
        prepend(child) {{
            const target = arr[0];
            if (!target) return jq;
            const nodes = child.jquery ? child : [child];
            nodes.forEach((n) => target.insertBefore(n, target.children[0] || null));
            return jq;
        }},
        insertBefore(target) {{
            const ref = target && target.jquery ? target[0] : target;
            if (ref && ref.parentNode && arr[0]) {{
                ref.parentNode.insertBefore(arr[0], ref);
            }}
            return jq;
        }},
        empty() {{ arr.forEach((el) => {{ el.innerHTML = ""; }}); return jq; }},
        remove() {{ arr.forEach((el) => el.remove && el.remove()); return jq; }},
        html(val) {{
            if (val === undefined) return arr[0] ? arr[0].innerHTML : "";
            arr.forEach((el) => {{ el.innerHTML = String(val); }});
            return jq;
        }},
        text(val) {{
            if (val === undefined) return arr[0] ? arr[0].textContent : "";
            arr.forEach((el) => {{ el.textContent = String(val); }});
            return jq;
        }},
        val(v) {{
            if (v === undefined) return arr[0] ? arr[0]._val : "";
            arr.forEach((el) => {{ el._val = String(v); }});
            return jq;
        }},
        attr(k, v) {{
            if (v === undefined) return arr[0] && arr[0].getAttribute ? arr[0].getAttribute(k) : undefined;
            arr.forEach((el) => el.setAttribute && el.setAttribute(k, v));
            return jq;
        }},
        data(k, v) {{
            if (v === undefined) {{
                if (!arr[0]) return undefined;
                if (arr[0]._data && k in arr[0]._data) return arr[0]._data[k];
                return arr[0].getAttribute ? arr[0].getAttribute("data-" + k) : undefined;
            }}
            arr.forEach((el) => {{ if (el._data) el._data[k] = v; }});
            return jq;
        }},
        prop(k, v) {{
            if (v === undefined) return arr[0] ? arr[0][k] : undefined;
            arr.forEach((el) => {{ el[k] = v; }});
            return jq;
        }},
        addClass(c) {{ arr.forEach((el) => el.classList && el.classList.add(...String(c).split(/\\s+/))); return jq; }},
        removeClass(c) {{ arr.forEach((el) => el.classList && el.classList.remove(...String(c).split(/\\s+/))); return jq; }},
        toggleClass(c, f) {{ arr.forEach((el) => el.classList && el.classList.toggle(c, f)); return jq; }},
        hasClass(c) {{ return Boolean(arr[0] && arr[0].classList && arr[0].classList.contains(c)); }},
        show() {{ return jq; }},
        hide() {{ return jq; }},
        is() {{ return false; }},
        each(fn) {{ arr.forEach((el, idx) => fn.call(el, idx, el)); return jq; }},
        on(ev, selOrFn, maybeFn) {{
            const fn = typeof selOrFn === "function" ? selOrFn : maybeFn;
            const selector = typeof selOrFn === "function" ? null : selOrFn;
            const events = String(ev).split(/\\s+/).filter(Boolean);
            arr.forEach((el) => {{
                events.forEach((evName) => {{
                    docEvents.push({{ target: el, event: evName, selector, fn }});
                }});
            }});
            return jq;
        }},
        off(ev) {{
            for (let i = docEvents.length - 1; i >= 0; i -= 1) {{
                const rec = docEvents[i];
                if (arr.includes(rec.target) && (!ev || rec.event === ev || (ev.startsWith(".") && rec.event.endsWith(ev)))) {{
                    docEvents.splice(i, 1);
                }}
            }}
            return jq;
        }},
        trigger(ev, extra) {{
            const name = typeof ev === "string" ? ev : ev.type;
            const baseName = name.split(".")[0];
            arr.forEach((originEl) => {{
                docEvents.slice().forEach((rec) => {{
                    if (rec.event.split(".")[0] !== baseName) return;
                    if (!rec.selector && rec.target === originEl) {{
                        rec.fn.call(originEl, {{ type: name, target: originEl, detail: extra, stopPropagation() {{}} }});
                    }} else if (rec.selector && rec.target.contains && rec.target.contains(originEl)) {{
                        const matched = originEl.closest ? originEl.closest(rec.selector) : null;
                        if (matched && rec.target.contains(matched)) {{
                            rec.fn.call(matched, {{ type: name, target: originEl, detail: extra, stopPropagation() {{}} }});
                        }}
                    }}
                }});
            }});
            return jq;
        }},
    }});
    return jq;
}}

const $ = (sel) => {{
    if (!sel) return wrapJQ([]);
    if (sel.jquery) return sel;
    if (typeof sel === "string") {{
        const trimmed = sel.trim();
        if (trimmed.startsWith("<")) {{
            const m = trimmed.match(/^<([a-z0-9-]+)([^>]*)>/i);
            const node = makeNode(m ? m[1] : "div");
            if (m && m[2]) {{
                const clsM = m[2].match(/class=["']([^"']+)["']/i);
                if (clsM) node.className = clsM[1];
                const idM = m[2].match(/id=["']([^"']+)["']/i);
                if (idM) node.setAttribute("id", idM[1]);
            }}
            const inner = trimmed.replace(/^<[^>]+>/, "").replace(/<\\/[^>]+>$/, "");
            node._html = inner;
            return wrapJQ([node]);
        }}
        return wrapJQ(bodyNode.querySelectorAll(trimmed));
    }}
    return wrapJQ([sel]);
}};

const calls = [];
const alerts = [];
const msgprints = [];
const confirms = [];
const routes = [];
const formHandlers = {{}};
const dialogs = [];

class FakeDialog {{
    constructor(opts) {{
        this.opts = opts || {{}};
        const root = makeNode("div", "modal fade");
        bodyNode.appendChild(root);
        this.$wrapper = wrapJQ([root]);
        const closeBtn = makeNode("button", "btn-modal-close");
        root.appendChild(closeBtn);
        this.$primaryBtn = wrapJQ([makeNode("button", "btn btn-primary")]);
        this.fields_dict = {{}};
        (this.opts.fields || []).forEach((df) => {{
            const host = makeNode("div", "dialog-field-host");
            if (df.fieldtype === "HTML" && df.options) {{
                host.innerHTML = df.options;
            }}
            root.appendChild(host);
            this.fields_dict[df.fieldname] = {{ df, $wrapper: wrapJQ([host]) }};
        }});
        this.shown = false;
        dialogs.push(this);
    }}
    show() {{ this.shown = true; }}
    hide() {{ this.shown = false; }}
    get_primary_btn() {{ return this.$primaryBtn; }}
    triggerPrimary() {{ return this.opts.primary_action && this.opts.primary_action(); }}
}}

const routerHandlers = [];
const frappe = {{
    boot: {{ ashan_procurement_p2p_flags: {{}}, ashan_can_view_commercial: true }},
    listview_settings: {{}},
    route_options: null,
    locals: {{}},
    provide(ns) {{
        const parts = ns.split(".");
        let cur = globalThis;
        parts.forEach((p) => {{ cur[p] = cur[p] || {{}}; cur = cur[p]; }});
    }},
    utils: {{
        escape_html(v) {{
            return String(v == null ? "" : v)
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        }},
    }},
    ui: {{
        Dialog: FakeDialog,
        form: {{
            on(doctype, handlers) {{
                formHandlers[doctype] = formHandlers[doctype] || [];
                formHandlers[doctype].push(handlers);
            }},
        }},
    }},
    model: {{
        can_read() {{ return false; }},
        set_value(cdt, cdn, fn, val) {{
            const row = frappe.locals[cdt] && frappe.locals[cdt][cdn];
            if (row) row[fn] = val;
        }},
    }},
    router: {{
        on(ev, fn) {{ routerHandlers.push({{ ev, fn }}); }},
    }},
    show_alert(a) {{ alerts.push(a); }},
    msgprint(m) {{ msgprints.push(m); }},
    confirm(msg, yesCb) {{ confirms.push({{ msg, yesCb }}); yesCb && yesCb(); }},
    set_route(...args) {{ routes.push(args); }},
    ready(fn) {{ fn && fn(); }},
    call(opts) {{
        calls.push(opts);
        if (frappe._mockCall) return frappe._mockCall(opts);
    }},
}};

globalThis.window = globalThis;
globalThis.document = docNode;
globalThis.location = {{ pathname: "/desk/List/Reimbursement%20Request", href: "http://localhost/desk/List/Reimbursement%20Request", search: "", hash: "" }};
globalThis.HTMLElement = function () {{}};
globalThis.Element = function () {{}};
globalThis.addEventListener = () => {{}};
globalThis.removeEventListener = () => {{}};
globalThis.MutationObserver = class {{ observe() {{}} disconnect() {{}} }};
globalThis.ResizeObserver = class {{ observe() {{}} disconnect() {{}} }};
globalThis.requestAnimationFrame = (fn) => setTimeout(fn, 0);
globalThis.$ = $;
globalThis.jQuery = $;
globalThis.frappe = frappe;
globalThis.locals = frappe.locals;
globalThis.flt = (v, precision) => {{
    const n = parseFloat(v) || 0;
    return precision !== undefined ? Number(n.toFixed(precision)) : n;
}};
globalThis.__ = (s, args) => {{
    let out = String(s);
    if (Array.isArray(args)) {{
        args.forEach((a, i) => {{ out = out.replace(`{{${{i}}}}`, String(a)); }});
    }}
    return out;
}};
globalThis.localStorage = {{ getItem: () => null, setItem: () => {{}} }};
globalThis.CustomEvent = function (type, init) {{ this.type = type; this.detail = init && init.detail; }};

vm.runInThisContext(fs.readFileSync({json.dumps(str(UI_KIT_JS))}, "utf8"), {{ filename: "ashan_ui_kit.js" }});
vm.runInThisContext(fs.readFileSync({json.dumps(str(DOC_DETAILS_JS))}, "utf8"), {{ filename: "doc_details_list.js" }});
vm.runInThisContext(fs.readFileSync({json.dumps(str(RR_FORM_JS))}, "utf8"), {{ filename: "reimbursement_request.js" }});
vm.runInThisContext(fs.readFileSync({json.dumps(str(RR_LIST_JS))}, "utf8"), {{ filename: "reimbursement_request_list.js" }});

(async () => {{
{script_body}
}})().then(() => {{
    console.log(JSON.stringify({{ ok: true }}));
}}).catch((err) => {{
    console.error(err && err.stack ? err.stack : String(err));
    process.exit(1);
}});
"""
        proc = subprocess.run(
            ["node", "-e", full_script],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )
        if proc.returncode != 0:
            self.fail(f"Node harness failed (exit={proc.returncode}):\nSTDOUT:\n{proc.stdout}\nSTDERR:\n{proc.stderr}")
        return json.loads(proc.stdout.strip().splitlines()[-1])

    def test_form_timeline_company_sync_and_preserved_actions(self):
        self._run_node_harness("""
            let currentCompany = "天津吉众科技有限公司";
            globalThis.AshanWorkContext = { getCompany: () => currentCompany };

            function makeMockFrm(opts = {}) {
                const layoutEl = makeNode("div", "form-layout");
                const dashEl = makeNode("div", "form-dashboard");
                layoutEl.appendChild(dashEl);
                bodyNode.appendChild(layoutEl);

                const buttons = {};
                const dfProps = { company: { hidden: 0, read_only: 0 } };
                const rowLocks = [];
                const doc = Object.assign({
                    doctype: "Reimbursement Request",
                    name: opts.isNew ? "new-rr-1" : (opts.name || "BX-2026-00001"),
                    __islocal: opts.isNew ? 1 : 0,
                    docstatus: opts.docstatus || 0,
                    company: opts.company || "",
                    total_amount: opts.total_amount || 0,
                    paid_amount: opts.paid_amount || 0,
                    outstanding_amount: opts.outstanding_amount || 0,
                    payment_status: opts.payment_status || "未付款",
                    invoice_items: opts.invoice_items || [],
                }, opts.doc || {});

                const grid = {
                    cannot_add_rows: false,
                    grid_rows: (doc.invoice_items || []).map((r) => ({
                        doc: r,
                        toggle_editable(fn, editable) {
                            rowLocks.push({ row: r, fn, editable });
                        },
                    })),
                    refresh() {
                        grid.grid_rows = (doc.invoice_items || []).map((r) => ({
                            doc: r,
                            toggle_editable(fn, editable) {
                                rowLocks.push({ row: r, fn, editable });
                            },
                        }));
                    },
                };

                const frm = {
                    doctype: "Reimbursement Request",
                    docname: doc.name,
                    doc,
                    __setValueCalls: [],
                    __buttons: buttons,
                    __dfProps: dfProps,
                    __rowLocks: rowLocks,
                    layout: { wrapper: wrapJQ([layoutEl]) },
                    page: { wrapper: wrapJQ([layoutEl]) },
                    fields_dict: {
                        company: { df: dfProps.company },
                        invoice_items: { df: {}, grid },
                    },
                    is_new: () => Boolean(opts.isNew),
                    get_field: (fn) => frm.fields_dict[fn],
                    set_value(fn, val) {
                        frm.__setValueCalls.push([fn, val]);
                        doc[fn] = val;
                    },
                    toggle_display(fn, show) {
                        dfProps[fn] = dfProps[fn] || {};
                        dfProps[fn].hidden = show ? 0 : 1;
                    },
                    set_df_property(fn, prop, val) {
                        dfProps[fn] = dfProps[fn] || {};
                        dfProps[fn][prop] = val;
                    },
                    add_custom_button(label, fn, group) {
                        const key = group ? `${group}::${label}` : label;
                        buttons[key] = fn;
                    },
                    remove_custom_button(label) {
                        Object.keys(buttons).forEach((k) => {
                            if (k === label || k.startsWith(`${label}::`)) delete buttons[k];
                        });
                    },
                    add_child(fieldname, item) {
                        const row = Object.assign({ doctype: "Reimbursement Invoice Item", name: "row-" + (doc[fieldname].length + 1) }, item);
                        doc[fieldname].push(row);
                        return row;
                    },
                    refresh_field(fieldname) {
                        if (fieldname === "invoice_items") grid.refresh();
                    },
                    reload_doc() { return Promise.resolve(); },
                };
                return { frm, layoutEl };
            }

            const rrHandlers = formHandlers["Reimbursement Request"];
            assert.ok(rrHandlers && rrHandlers.length >= 1);

            // 1. New unsaved form with specific WorkContext company -> auto-populates company + mounts timeline placeholder
            const newSpecific = makeMockFrm({ isNew: true, company: "" });
            rrHandlers.forEach((h) => h.refresh && h.refresh(newSpecific.frm));
            assert.strictEqual(newSpecific.frm.doc.company, "天津吉众科技有限公司");
            assert.strictEqual(newSpecific.frm.__dfProps.company.hidden, 0);
            assert.strictEqual(newSpecific.frm.__dfProps.company.read_only, 0);
            assert.strictEqual(newSpecific.layoutEl.children[0].classList.contains("ashan-p2p-timeline-host"), true);
            assert.ok(newSpecific.layoutEl.children[0].innerHTML.includes("保存单据后生成专属流转时间线"));
            assert.strictEqual(newSpecific.frm.fields_dict.invoice_items.grid.cannot_add_rows, true);
            assert.ok(typeof newSpecific.frm.__buttons["获取未付款发票"] === "function");

            // 2. New unsaved form in "全部公司" mode (empty string) -> keeps company empty AND editable
            currentCompany = "";
            const newAll = makeMockFrm({ isNew: true, company: "" });
            rrHandlers.forEach((h) => h.onload && h.onload(newAll.frm));
            rrHandlers.forEach((h) => h.refresh && h.refresh(newAll.frm));
            assert.strictEqual(newAll.frm.doc.company, "");
            assert.strictEqual(newAll.frm.__dfProps.company.hidden, 0);
            assert.strictEqual(newAll.frm.__dfProps.company.read_only, 0);

            // 3. Preserved "获取未付款发票" picker dialog + AshanUI.formatMoney + preview import + remark lock + totals
            frappe._mockCall = (opts) => {
                if (opts.method.includes("get_unpaid_purchase_invoice_filter_options")) {
                    opts.callback && opts.callback({ message: { invoice_types: ["专用发票"] } });
                } else if (opts.method.includes("get_unpaid_purchase_invoice_picker_rows")) {
                    opts.callback && opts.callback({
                        message: {
                            rows: [{
                                name: "PINV-001",
                                bill_no: "88001122",
                                posting_date: "2026-12-20",
                                bill_date: "2026-12-20",
                                custom_invoice_type: "专用发票",
                                supplier: "测试供应商",
                                item_summary: "标准件 x 2",
                                grand_total: 200,
                                occupied_amount: 0,
                                available_amount: 200,
                                source_item_amounts: { "PII-001": 200 },
                            }],
                        },
                    });
                } else if (opts.method.includes("preview_unpaid_purchase_invoice_items")) {
                    opts.callback && opts.callback({
                        message: {
                            imported_count: 1,
                            imported_amount: 200,
                            imported_source_items: ["PII-001"],
                            items: [{
                                item_name: "标准件",
                                qty: 2,
                                rate: 100,
                                amount: 200,
                                source_pi: "PINV-001",
                                source_pi_item: "PII-001",
                                custom_line_remark: "源头锁定备注",
                            }],
                        },
                    });
                }
            };
            newSpecific.frm.__buttons["获取未付款发票"]();
            const pickerDlg = dialogs[dialogs.length - 1];
            assert.strictEqual(pickerDlg.shown, true);
            const dlgWrap = pickerDlg.$wrapper;
            assert.ok(dlgWrap.find(".rr-picker-body").html().includes("200.00 元"));
            dlgWrap.find(".rr-picker-select-page").trigger("click");
            assert.ok(dlgWrap.find(".rr-picker-total").text().includes("200.00 元"));
            pickerDlg.triggerPrimary();
            assert.strictEqual(pickerDlg.shown, false);
            assert.strictEqual(newSpecific.frm.doc.invoice_items.length, 1);
            assert.strictEqual(newSpecific.frm.doc.total_amount, 200);
            assert.strictEqual(newSpecific.frm.doc.outstanding_amount, 200);
            assert.ok(newSpecific.frm.__rowLocks.some((l) => l.fn === "custom_line_remark" && l.editable === false));

            // 4. Saved submitted form -> timeline API + print preview + quick pay + source remark lock
            let printCalledWith = null;
            AshanUI.openReimbursementPrintPreview = (name) => { printCalledWith = name; };
            const savedSubmitted = makeMockFrm({
                isNew: false,
                name: "BX-2026-00088",
                docstatus: 1,
                company: "天津市祺富汽车配件有限公司",
                total_amount: 300,
                outstanding_amount: 300,
                payment_status: "未付款",
                invoice_items: [
                    { item_name: "螺丝", amount: 200, source_pi: "PINV-1", source_pi_item: "PII-1", custom_line_remark: "锁定" },
                    { item_name: "零星", amount: 100, source_pi: "", source_pi_item: "", custom_line_remark: "可改" },
                ],
            });
            let quickPaySubmitted = null;
            frappe._mockCall = (opts) => {
                if (opts.method.includes("get_document_p2p_timeline")) {
                    opts.callback && opts.callback({
                        message: {
                            redacted: false,
                            doc_lifecycle: [{ label: "已提交", user_fullname: "张三", timestamp: "2026-12-29" }],
                            p2p_stages: [{ stage_key: "rr", label: "整算", status_label: "已生效", state: "done", docs: [{ doctype: "Reimbursement Request", name: "BX-2026-00088", clickable: true, amount: 300 }] }],
                        },
                    });
                } else if (opts.method.includes("get_quick_pay_accounts")) {
                    opts.callback && opts.callback({
                        message: { accounts: [{ label: "银行-农行", paid_from_account: "银行-农行 - QF" }] },
                    });
                } else if (opts.method.includes("quick_pay_submit")) {
                    quickPaySubmitted = opts.args;
                    opts.callback && opts.callback({ message: { status: "success", payment_entries: ["ACC-PAY-0001"] } });
                }
            };
            rrHandlers.forEach((h) => h.refresh && h.refresh(savedSubmitted.frm));
            assert.strictEqual(savedSubmitted.frm.__setValueCalls.length, 0); // must not dirty saved doc
            assert.ok(savedSubmitted.layoutEl.children[0].innerHTML.includes("BX-2026-00088"));
            assert.ok(savedSubmitted.frm.__rowLocks.some((l) => l.row.item_name === "螺丝" && l.editable === false));
            assert.ok(savedSubmitted.frm.__rowLocks.some((l) => l.row.item_name === "零星" && l.editable === true));

            savedSubmitted.frm.__buttons["打印整算凭证"]();
            assert.strictEqual(printCalledWith, "BX-2026-00088");
            savedSubmitted.frm.__buttons["创建付款（快捷）::银行-农行"]();
            assert.deepStrictEqual(quickPaySubmitted, { doc_name: "BX-2026-00088", paid_from_account: "银行-农行 - QF" });
        """)

    def test_listview_work_context_sync_and_dynamic_routes(self):
        self._run_node_harness("""
            let currentCompany = "天津吉众科技有限公司";
            globalThis.AshanWorkContext = { getCompany: () => currentCompany };

            let filters = [["Reimbursement Request", "payment_status", "=", "未付款"]];
            let refreshCount = 0;

            const mainNode = makeNode("div", "page-main");
            const resultNode = makeNode("div", "result");
            mainNode.appendChild(resultNode);
            bodyNode.appendChild(mainNode);

            const buttons = {};
            const listview = {
                doctype: "Reimbursement Request",
                page: {
                    main: wrapJQ([mainNode]),
                    wrapper: wrapJQ([mainNode]),
                    add_inner_button(label, fn) { buttons[label] = fn; },
                },
                $result: wrapJQ([resultNode]),
                filter_area: {
                    get: () => filters.slice(),
                    remove: (fn) => { filters = filters.filter((f) => f[1] !== fn); },
                    add: (newFilters) => { filters = filters.concat(newFilters); },
                },
                refresh: () => { refreshCount += 1; },
            };

            frappe._mockCall = (opts) => {
                if (opts.method.includes("get_p2p_doctype_list_stats")) {
                    opts.callback && opts.callback({
                        message: {
                            total_count: 6,
                            draft_count: 1,
                            pending_count: 3,
                            total_amount: 1200,
                        },
                    });
                }
            };

            // 1. Default flags (native_rr=false, stage_rr_pay_split=false) -> sync + "采购执行" button
            const rrListSettings = frappe.listview_settings["Reimbursement Request"];
            assert.ok(rrListSettings.add_fields.includes("company"));
            rrListSettings.onload(listview);
            await new Promise((r) => setTimeout(r, 10));

            assert.strictEqual(refreshCount, 1);
            assert.deepStrictEqual(filters, [
                ["Reimbursement Request", "payment_status", "=", "未付款"],
                ["Reimbursement Request", "company", "=", "天津吉众科技有限公司"],
            ]);
            const strip = mainNode.querySelector(".ashan-p2p-list-stats-strip");
            assert.ok(strip && strip.innerHTML.includes("天津吉众科技有限公司"));
            assert.ok(strip.innerHTML.includes("6 笔"));

            buttons["采购执行"]();
            assert.deepStrictEqual(routes[routes.length - 1], ["procurement-execution-workbench", "pi_to_rr"]);

            // 2. Context change to "" (All Companies) preserves non-company filter and clears company filter
            currentCompany = "";
            $(docNode).trigger("ashan-work-context-changed");
            await new Promise((r) => setTimeout(r, 10));
            assert.deepStrictEqual(filters, [["Reimbursement Request", "payment_status", "=", "未付款"]]);
            assert.ok(mainNode.querySelector(".ashan-p2p-list-stats-strip").innerHTML.includes("全部公司"));

            // 3. native_rr=true + native_pe=true -> "付款凭证" & "整算工作台" dynamic buttons
            frappe.boot.ashan_procurement_p2p_flags = { native_rr: true, native_pe: true, stage_rr_pay_split: true };
            Object.keys(buttons).forEach((k) => delete buttons[k]);
            rrListSettings.onload(listview);
            await new Promise((r) => setTimeout(r, 10));
            buttons["付款凭证"]();
            assert.deepStrictEqual(routes[routes.length - 1], ["List", "Payment Entry", { payment_type: "Pay" }]);
            buttons["整算工作台"]();
            assert.deepStrictEqual(routes[routes.length - 1], ["reimbursement-picker"]);

            // 4. custom_doc_details formatter continues rendering badges
            const badgeHtml = rrListSettings.formatters.custom_doc_details("员工餐费 (100.00元)", {}, {});
            assert.ok(badgeHtml.includes("ashan-doc-details"));
            assert.ok(badgeHtml.includes("员工餐费"));
        """)
