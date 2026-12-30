"""Contract and Node.js runtime tests for M3 native P2P shared UI primitives."""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[3]
PKG = ROOT / "ashan_cn_procurement" / "ashan_cn_procurement"
PUBLIC_JS = PKG / "public" / "js"
PUBLIC_CSS = PKG / "public" / "css"

UI_KIT_JS = PUBLIC_JS / "ashan_ui_kit.js"
UI_KIT_CSS = PUBLIC_CSS / "ashan_ui_kit.css"
DOC_DETAILS_JS = PUBLIC_JS / "doc_details_list.js"

INLINE_ATTR_RE = re.compile(r"\bsty" + r"le\s*=\s*[\"']", re.IGNORECASE)
EMOJI_RE = re.compile(r"[\U0001F300-\U0001FAFF\u2600-\u27BF]")


class TestP2PNativeUIStaticContracts(unittest.TestCase):
    """Static governance, CSS baseline, and API presence checks for M3 files."""

    def test_required_ashan_ui_methods_and_css_classes_present(self):
        js_src = UI_KIT_JS.read_text(encoding="utf-8")
        css_src = UI_KIT_CSS.read_text(encoding="utf-8")
        details_src = DOC_DETAILS_JS.read_text(encoding="utf-8")

        for symbol in (
            "AshanUI.getProcurementP2PFlags",
            "AshanUI.resolveProcurementRoute",
            "AshanUI.mountP2PDocumentTimeline",
            "AshanUI.openP2PUpstreamPicker",
            "AshanUI.syncListViewWithWorkContext",
            "get_document_p2p_timeline",
            "get_p2p_doctype_list_stats",
        ):
            self.assertIn(symbol, js_src)

        m3_js_start = js_src.find("function parse_p2p_flag")
        self.assertNotEqual(m3_js_start, -1)
        m3_js_block = js_src[m3_js_start:]
        self.assertIsNone(INLINE_ATTR_RE.search(m3_js_block))
        self.assertIsNone(EMOJI_RE.search(m3_js_block))
        self.assertNotIn("backdrop-filter", m3_js_block)

        self.assertIsNone(INLINE_ATTR_RE.search(details_src))
        self.assertIsNone(EMOJI_RE.search(details_src))
        self.assertIn("ashan_can_view_commercial", details_src)

        for css_cls in (
            ".ashan-p2p-timeline-host",
            ".ashan-p2p-timeline-card",
            ".ashan-p2p-redacted-badge",
            ".ashan-p2p-lifecycle-strip",
            ".ashan-p2p-stages-strip",
            ".ashan-p2p-list-stats-strip",
            ".ashan-p2p-picker-dialog",
            ".ashan-p2p-picker-table",
        ):
            self.assertIn(css_cls, css_src)

        m3_css_start = css_src.find(".ashan-p2p-timeline-host")
        self.assertNotEqual(m3_css_start, -1)
        m3_css_block = css_src[m3_css_start:]
        self.assertNotIn("backdrop-filter", m3_css_block)
        self.assertNotIn("@keyframes", m3_css_block)
        self.assertNotIn("box-shadow", m3_css_block)


@unittest.skipUnless(shutil.which("node"), "Node.js is required to execute JS runtime contract tests")
class TestP2PNativeUIRuntime(unittest.TestCase):
    """Execute actual JS modules in Node.js vm to verify behavior and redaction."""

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
            const attrStr = Object.entries(attrs).map(([k, v]) => ` ${{k}}="${{String(v)}}"`) .join("");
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
            if (newNode && newNode.parentNode && newNode.parentNode.children) {{
                const prevIdx = newNode.parentNode.children.indexOf(newNode);
                if (prevIdx >= 0) newNode.parentNode.children.splice(prevIdx, 1);
            }}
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
        dispatchEvent(ev) {{
            const list = listeners[ev.type] || [];
            list.forEach((fn) => fn(ev));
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
        let leaf = segs[segs.length - 1];
        const notMatch = leaf.match(/:not\\(([^)]+)\\)/);
        if (notMatch) {{
            const excluded = notMatch[1].trim();
            leaf = leaf.replace(/:not\\([^)]+\\)/g, "");
            if (excluded.startsWith(".") && el.classList && el.classList.contains(excluded.slice(1))) {{
                return false;
            }}
        }}
        if (leaf.includes(":")) return false;
        if (leaf.startsWith(".")) {{
            return el.classList && el.classList.contains(leaf.slice(1));
        }}
        if (leaf.startsWith("#")) {{
            return el.getAttribute && el.getAttribute("id") === leaf.slice(1);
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
        closest(sel) {{
            const found = arr.map((el) => el.closest && el.closest(sel)).filter(Boolean);
            return wrapJQ(found);
        }},
        parent() {{ return wrapJQ(arr.map((el) => el.parentNode).filter(Boolean)); }},
        children(sel) {{
            const found = [];
            arr.forEach((el) => {{
                (el.children || []).forEach((c) => {{
                    if (!sel || matchesSelector(c, sel)) found.push(c);
                }});
            }});
            return wrapJQ(found);
        }},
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
            if (v === undefined) return arr[0] && arr[0]._data ? arr[0]._data[k] : undefined;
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
            arr.forEach((el) => {{
                docEvents.push({{ target: el, event: ev, selector, fn }});
                if (el.addEventListener) el.addEventListener(ev, fn);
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
                        rec.fn.call(originEl, {{ type: name, target: originEl, detail: extra }});
                    }} else if (rec.selector && rec.target.contains && rec.target.contains(originEl)) {{
                        const matched = originEl.closest ? originEl.closest(rec.selector) : null;
                        if (matched && rec.target.contains(matched)) {{
                            rec.fn.call(matched, {{ type: name, target: originEl, detail: extra }});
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
const routes = [];

class FakeDialog {{
    constructor(opts) {{
        this.opts = opts || {{}};
        this.$wrapper = wrapJQ([makeNode("div", "modal fade")]);
        const closeBtn = makeNode("button", "btn-modal-close");
        this.$wrapper[0].appendChild(closeBtn);
        this.$primaryBtn = wrapJQ([makeNode("button", "btn btn-primary")]);
        this.fields_dict = {{}};
        (this.opts.fields || []).forEach((df) => {{
            const host = makeNode("div", "dialog-field-host");
            bodyNode.appendChild(host);
            this.fields_dict[df.fieldname] = {{ df, $wrapper: wrapJQ([host]) }};
        }});
        this.shown = false;
    }}
    show() {{ this.shown = true; }}
    hide() {{ this.shown = false; }}
    get_primary_btn() {{ return this.$primaryBtn; }}
    triggerPrimary() {{ return this.opts.primary_action && this.opts.primary_action(); }}
    triggerSecondary() {{ return this.opts.secondary_action && this.opts.secondary_action(); }}
}}

const frappe = {{
    boot: {{ ashan_procurement_p2p_flags: {{}}, ashan_can_view_commercial: false }},
    listview_settings: {{}},
    route_options: null,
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
        form: {{ on() {{}} }},
    }},
    model: {{ can_read() {{ return false; }} }},
    show_alert(a) {{ alerts.push(a); }},
    msgprint(m) {{ msgprints.push(m); }},
    set_route(...args) {{ routes.push(args); }},
    ready(fn) {{ fn && fn(); }},
    call(opts) {{
        calls.push(opts);
        if (frappe._mockCall) return frappe._mockCall(opts);
    }},
}};

globalThis.window = globalThis;
globalThis.document = docNode;
globalThis.location = {{ pathname: "/desk/List/Material%20Request", href: "http://localhost/desk/List/Material%20Request", search: "", hash: "" }};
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

    def test_p2p_flags_and_route_resolution(self):
        self._run_node_harness("""
            const dflt = AshanUI.getProcurementP2PFlags();
            assert.deepStrictEqual(dflt, {
                overview_readonly_v2: false,
                stage_po_workbench: false,
                stage_gr_return: false,
                stage_pi_center_split: false,
                stage_rr_pay_split: false,
                native_mr: false,
                native_po: false,
                native_pr: false,
                native_pi: false,
                native_rr: false,
                native_pe: false,
            });

            // All flags false -> v2.1.0 workbench fallback
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("mr"), ["material-request-workbench"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("po"), ["procurement-execution-workbench", "mr_to_po"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pr"), ["material-receipt-workbench"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi"), ["procurement-execution-workbench", "pr_to_pi"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("rr"), ["procurement-execution-workbench", "pi_to_rr"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pe"), ["procurement-execution-workbench", "pi_to_pay"]);

            // v2.1.0 split flags on, native_* off
            frappe.boot.ashan_procurement_p2p_flags = {
                stage_po_workbench: true,
                stage_pi_center_split: true,
                stage_rr_pay_split: true,
            };
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("mr_to_po"), ["purchase-order-workbench"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pr_to_pi"), ["purchase-invoice-center"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi_to_rr"), ["reimbursement-picker"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi_to_pay"), ["payment-entry-workbench"]);

            // native_* flags on -> native List routes
            frappe.boot.ashan_procurement_p2p_flags = {
                native_mr: true,
                native_po: true,
                native_pr: true,
                native_pi: true,
                native_rr: true,
                native_pe: true,
            };
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("mr"), ["List", "Material Request"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("item_to_mr"), ["List", "Material Request"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("po"), ["List", "Purchase Order"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("mr_to_po"), ["List", "Purchase Order"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pr"), ["List", "Purchase Receipt"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("po_to_pr"), ["List", "Purchase Receipt"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi"), ["List", "Purchase Invoice"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pr_to_pi"), ["List", "Purchase Invoice"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("rr"), ["List", "Reimbursement Request"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi_to_rr"), ["List", "Reimbursement Request"]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pe"), ["List", "Payment Entry", { payment_type: "Pay" }]);
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("pi_to_pay"), ["List", "Payment Entry", { payment_type: "Pay" }]);

            // Fallback route when stageKey is unknown
            assert.deepStrictEqual(AshanUI.resolveProcurementRoute("unknown_stage", ["custom-fallback"]), ["custom-fallback"]);
        """)

    def test_timeline_placeholder_redaction_and_stale_guard(self):
        self._run_node_harness("""
            const layoutEl = makeNode("div", "form-layout");
            const dashEl = makeNode("div", "form-dashboard");
            layoutEl.appendChild(dashEl);
            bodyNode.appendChild(layoutEl);

            const frm = {
                doctype: "Material Request",
                docname: "NEW-MR-1",
                doc: { status: "Draft", docstatus: 0 },
                is_new: () => true,
                layout: { wrapper: wrapJQ([layoutEl]) },
            };

            // 1. New doc placeholder
            AshanUI.mountP2PDocumentTimeline(frm);
            assert.strictEqual(calls.length, 0);
            assert.strictEqual(layoutEl.children[0].classList.contains("ashan-p2p-timeline-host"), true);
            assert.ok(layoutEl.children[0].innerHTML.includes("保存单据后生成专属流转时间线"));

            // 2. Saved doc with redacted=true MUST NOT leak supplier/rate/amount even if present
            frm.is_new = () => false;
            frm.docname = "MAT-MR-2026-0001";
            frm.doc = { status: "Ordered", docstatus: 1 };

            const pendingCallbacks = [];
            frappe._mockCall = (opts) => {
                pendingCallbacks.push(opts);
            };
            AshanUI.mountP2PDocumentTimeline(frm);
            assert.strictEqual(calls.length, 1);
            assert.strictEqual(calls[0].method, "ashan_cn_procurement.services.procurement_picker_service.get_document_p2p_timeline");

            // Simulate user navigating to another doc before response returns -> stale response ignored
            frm.docname = "MAT-MR-2026-0002";
            pendingCallbacks[0].callback({
                message: {
                    redacted: true,
                    doc_lifecycle: [{ label: "已过期节点", user_fullname: "张三", timestamp: "2026-12-01" }],
                    p2p_stages: [],
                },
            });
            assert.ok(!layoutEl.children[0].innerHTML.includes("已过期节点"));

            // Now mount for MR-0002 with redacted=true
            AshanUI.mountP2PDocumentTimeline(frm);
            pendingCallbacks[1].callback({
                message: {
                    redacted: true,
                    can_view_commercial: false,
                    doc_lifecycle: [
                        { label: "创建申请", user_fullname: "李四", timestamp: "2026-12-29 09:00", state: "done" },
                        { label: "审批提交", user_fullname: "王五", timestamp: "2026-12-29 10:00", state: "done" },
                    ],
                    p2p_stages: [
                        {
                            stage_key: "mr", label: "物料申请", status_label: "已提交", state: "done",
                            qty_summary: "10.00 个", timestamp: "2026-12-29",
                            docs: [{ doctype: "Material Request", name: "MAT-MR-2026-0002", clickable: true, supplier: "SECRET_SUPP", amount: 9999 }],
                        },
                        {
                            stage_key: "po", label: "采购订单", status_label: "已订购", state: "done",
                            qty_summary: "10.00 个", timestamp: "2026-12-29",
                            docs: [{ doctype: "Purchase Order", name: "PUR-ORD-2026-0009", clickable: false, supplier_name: "SECRET_SUPP_2", grand_total: 8888 }],
                        },
                    ],
                },
            });
            const redactedHtml = layoutEl.children[0].innerHTML;
            assert.ok(redactedHtml.includes("仅展示流转进度与数量，单价、金额与供应商已脱敏"));
            assert.ok(redactedHtml.includes("10.00 个"));
            assert.ok(redactedHtml.includes("PUR-ORD-2026-0009"));
            assert.ok(!redactedHtml.includes("SECRET_SUPP"));
            assert.ok(!redactedHtml.includes("9,999"));
            assert.ok(!redactedHtml.includes("8,888"));
            assert.ok(!redactedHtml.includes("¥"));

            // 3. Non-redacted view shows clickable links & formatted money
            AshanUI.mountP2PDocumentTimeline(frm);
            pendingCallbacks[2].callback({
                message: {
                    redacted: false,
                    can_view_commercial: true,
                    doc_lifecycle: [{ label: "审批提交", user_fullname: "王五", timestamp: "2026-12-29 10:00", state: "done" }],
                    p2p_stages: [
                        {
                            stage_key: "po", label: "采购订单", status_label: "已订购", state: "done",
                            qty_summary: "10.00 个", timestamp: "2026-12-29",
                            docs: [{ doctype: "Purchase Order", name: "PUR-ORD-2026-0009", clickable: true, supplier_name: "测试供应商A", grand_total: 1234.5 }],
                        },
                    ],
                },
            });
            const fullHtml = layoutEl.children[0].innerHTML;
            assert.ok(!fullHtml.includes("已脱敏"));
            assert.ok(fullHtml.includes("测试供应商A"));
            assert.ok(fullHtml.includes("1,234.50"));
            assert.ok(fullHtml.includes("ashan-p2p-doc-link"));
        """)

    def test_upstream_picker_single_supplier_and_selection(self):
        self._run_node_harness("""
            frappe._mockCall = (opts) => {
                opts.callback && opts.callback({
                    message: {
                        rows: [
                            { poi_name: "POI-1", po_name: "PO-001", item_name: "螺丝", supplier: "供应商甲", pending_qty: 5, uom: "个", amount: 50 },
                            { poi_name: "POI-2", po_name: "PO-002", item_name: "螺母", supplier: "供应商乙", pending_qty: 3, uom: "个", amount: 30 },
                            { poi_name: "POI-3", po_name: "PO-003", item_name: "垫片", supplier: "供应商甲", pending_qty: 2, uom: "个", amount: 20 },
                        ],
                    },
                });
            };
            const picked = [];
            const frm = { doc: { company: "天津吉众科技有限公司", supplier: "" } };
            const dlg = AshanUI.openP2PUpstreamPicker(frm, {
                title: "从采购订单选单",
                method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_order_items",
                enforceSingleSupplier: true,
                autoClose: true,
                onSelect: (rows) => { picked.push(rows); },
            });
            assert.strictEqual(dlg.shown, true);
            assert.strictEqual(dlg.opts.static, true);
            assert.strictEqual(dlg.opts.secondary_action_label, "取消");

            const $host = dlg.fields_dict.picker_host.$wrapper;
            // Select POI-1 and POI-2 (different suppliers) -> blocked!
            const checks = $host.find(".ashan-p2p-picker-check");
            assert.strictEqual(checks.length, 3);
            checks[0].checked = true;
            wrapJQ([checks[0]]).trigger("change");
            checks[1].checked = true;
            wrapJQ([checks[1]]).trigger("change");
            assert.strictEqual($host.find(".ashan-p2p-picker-selected-count").text(), "2");

            dlg.triggerPrimary();
            assert.strictEqual(picked.length, 0);
            assert.strictEqual(msgprints.length, 1);
            assert.strictEqual(dlg.shown, true);

            // Unselect POI-2, select POI-3 (same supplier 供应商甲) -> succeeds!
            const checks2 = $host.find(".ashan-p2p-picker-check");
            checks2[1].checked = false;
            wrapJQ([checks2[1]]).trigger("change");
            checks2[2].checked = true;
            wrapJQ([checks2[2]]).trigger("change");
            dlg.triggerPrimary();
            assert.strictEqual(picked.length, 1);
            assert.strictEqual(picked[0].length, 2);
            assert.strictEqual(dlg.shown, false);
        """)

    def test_listview_sync_preserves_non_company_filters_and_avoids_double_fetch(self):
        self._run_node_harness("""
            let currentCompany = "天津吉众科技有限公司";
            globalThis.AshanWorkContext = { getCompany: () => currentCompany };

            let filters = [
                ["Payment Entry", "payment_type", "=", "Pay"],
                ["Payment Entry", "company", "=", "天津吉众科技有限公司"],
            ];
            let refreshCount = 0;

            const mainNode = makeNode("div", "page-main");
            const resultNode = makeNode("div", "result");
            mainNode.appendChild(resultNode);
            bodyNode.appendChild(mainNode);

            const listview = {
                doctype: "Payment Entry",
                page: { main: wrapJQ([mainNode]), wrapper: wrapJQ([mainNode]) },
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
                            total_count: 12,
                            draft_count: 2,
                            pending_count: 4,
                            redacted: true,
                            total_amount: 99999,
                        },
                    });
                }
            };

            // 1. Onload when filter_area ALREADY matches company -> ZERO double fetch!
            AshanUI.syncListViewWithWorkContext(listview, "Payment Entry");
            await new Promise((r) => setTimeout(r, 10));
            assert.strictEqual(refreshCount, 0);
            assert.strictEqual(filters.length, 2);
            const stripHtml = mainNode.querySelector(".ashan-p2p-list-stats-strip").innerHTML;
            assert.ok(stripHtml.includes("12 笔"));
            assert.ok(!stripHtml.includes("99,999"));

            // 2. Context change to "" (All Companies) -> removes ONLY company, keeps payment_type=Pay, refreshes once
            currentCompany = "";
            $(docNode).trigger("ashan-work-context-changed");
            await new Promise((r) => setTimeout(r, 10));
            assert.strictEqual(refreshCount, 1);
            assert.deepStrictEqual(filters, [["Payment Entry", "payment_type", "=", "Pay"]]);

            // 3. Re-calling onload does NOT bind duplicate listeners; switching to another company updates once
            AshanUI.syncListViewWithWorkContext(listview, "Payment Entry");
            await new Promise((r) => setTimeout(r, 10));
            assert.strictEqual(refreshCount, 1); // still 1 because "" already matches

            currentCompany = "天津市祺富汽车配件有限公司";
            $(docNode).trigger("ashan-work-context-changed");
            await new Promise((r) => setTimeout(r, 10));
            assert.strictEqual(refreshCount, 2);
            assert.deepStrictEqual(filters, [
                ["Payment Entry", "payment_type", "=", "Pay"],
                ["Payment Entry", "company", "=", "天津市祺富汽车配件有限公司"],
            ]);
        """)

    def test_listview_sync_frappe_v16_filter_list_and_fields_dict_cleanup(self):
        self._run_node_harness("""
            let currentCompany = "天津吉众科技有限公司";
            globalThis.AshanWorkContext = { getCompany: () => currentCompany };

            let stdCompanyVal = "天津吉众科技有限公司";
            let inputVal = "天津吉众科技有限公司";
            let updateFiltersCalled = 0;
            let updateBtnCalled = 0;
            let refreshCount = 0;
            let triggerRefreshSeenDuringSet = null;

            const makeFilterObj = (dt, fn, op, val) => {
                const obj = {
                    field: { df: { fieldname: fn } },
                    get_value: () => [dt, fn, op, val],
                    remove: () => { obj.field = null; },
                };
                return obj;
            };
            let flObjects = [
                makeFilterObj("Payment Entry", "payment_type", "=", "Pay"),
                makeFilterObj("Payment Entry", "company", "=", "天津吉众科技有限公司"),
            ];

            const mainNode = makeNode("div", "page-main");
            const resultNode = makeNode("div", "result");
            mainNode.appendChild(resultNode);
            bodyNode.appendChild(mainNode);

            const filterArea = {
                trigger_refresh: true,
                filter_list: {
                    applied_filters: "[]",
                    get_filter: (fn) => flObjects.find((f) => f.field && f.field.df.fieldname === fn),
                    get_filters: () => flObjects.filter((f) => Boolean(f.field)).map((f) => f.get_value()),
                    update_filters: () => {
                        updateFiltersCalled += 1;
                        flObjects = flObjects.filter((f) => Boolean(f.field));
                    },
                    update_filter_button: () => { updateBtnCalled += 1; },
                },
                get: () => {
                    const out = filterArea.filter_list.get_filters();
                    if (stdCompanyVal && !out.some((f) => f[1] === "company")) {
                        out.push(["Payment Entry", "company", "=", stdCompanyVal]);
                    }
                    return out;
                },
                add: (newFilters) => {
                    newFilters.forEach(([dt, fn, op, val]) => {
                        if (fn === "company") stdCompanyVal = val;
                        flObjects.push(makeFilterObj(dt, fn, op, val));
                    });
                },
            };

            const listview = {
                doctype: "Payment Entry",
                page: {
                    main: wrapJQ([mainNode]),
                    wrapper: wrapJQ([mainNode]),
                    fields_dict: {
                        company: {
                            get_value: () => stdCompanyVal,
                            set_value: (v) => {
                                triggerRefreshSeenDuringSet = filterArea.trigger_refresh;
                                stdCompanyVal = v;
                            },
                            $input: { val: (v) => { inputVal = v; } },
                        },
                    },
                },
                $result: wrapJQ([resultNode]),
                filter_area: filterArea,
                refresh: () => { refreshCount += 1; },
            };

            frappe._mockCall = (opts) => {
                if (opts.method.includes("get_p2p_doctype_list_stats")) {
                    opts.callback && opts.callback({ message: { total_count: 5, draft_count: 1, pending_count: 2 } });
                }
            };

            AshanUI.syncListViewWithWorkContext(listview, "Payment Entry");
            await new Promise((r) => setTimeout(r, 10));
            assert.strictEqual(refreshCount, 0);

            // Switch to "" (All Companies) -> must clear fields_dict.company, remove from filter_list, keep Pay, restore trigger_refresh
            currentCompany = "";
            $(docNode).trigger("ashan-work-context-changed");
            await new Promise((r) => setTimeout(r, 10));

            assert.strictEqual(stdCompanyVal, "");
            assert.strictEqual(inputVal, "");
            assert.strictEqual(triggerRefreshSeenDuringSet, false);
            assert.strictEqual(filterArea.trigger_refresh, true);
            assert.strictEqual(updateFiltersCalled, 1);
            assert.strictEqual(updateBtnCalled, 1);
            assert.strictEqual(refreshCount, 1);
            assert.deepStrictEqual(filterArea.get(), [["Payment Entry", "payment_type", "=", "Pay"]]);
            assert.deepStrictEqual(JSON.parse(filterArea.filter_list.applied_filters), [["Payment Entry", "payment_type", "=", "Pay"]]);
        """)

    def test_doc_details_list_redacted_material_request_safety(self):
        self._run_node_harness("""
            frappe.boot.ashan_can_view_commercial = false;
            const mrFmt = frappe.listview_settings["Material Request"].formatters.custom_doc_details;

            // Null/empty and currency-only safety
            const emptyHtml = mrFmt(null, {}, {});
            assert.ok(emptyHtml.includes("ashan-doc-detail-empty"));
            assert.ok(mrFmt("¥1,250.00", {}, {}).includes("ashan-doc-detail-empty"));
            assert.ok(mrFmt("RMB 1,234.56", {}, {}).includes("ashan-doc-detail-empty"));
            assert.ok(mrFmt("1,234.56元", {}, {}).includes("ashan-doc-detail-empty"));

            // Redacted MR must strip price/amount metadata while keeping qty/uom
            const mrHtml = mrFmt("M6螺栓 (¥1,250.00)、M8螺母 (20 个)", {}, {});
            assert.ok(mrHtml.includes("M6螺栓"));
            assert.ok(mrHtml.includes("M8螺母"));
            assert.ok(mrHtml.includes("(20 个)"));
            assert.ok(!mrHtml.includes("1,250.00"));
            assert.ok(!mrHtml.includes("¥"));

            // Trailing summary suffix ("等N项") with ¥ / ￥ / RMB / CNY / 元 must be stripped while keeping summary
            const suffixCases = [
                ["M6螺栓 (¥1,250.00) 等2项", "M6螺栓", "等2项", ["1,250.00", "¥"]],
                ["螺丝 (￥1,250.00) 等2项", "螺丝", "等2项", ["1,250.00", "￥"]],
                ["螺丝 (RMB 1,234.56) 等3项", "螺丝", "等3项", ["1,234.56", "RMB"]],
                ["螺丝 (CNY 1,234.56) 等4项", "螺丝", "等4项", ["1,234.56", "CNY"]],
                ["螺丝 (1,234.56元) 等2项", "螺丝", "等2项", ["1,234.56", "元"]],
            ];
            suffixCases.forEach(([raw, itemName, suffix, forbidden]) => {
                const html = mrFmt(raw, {}, {});
                assert.ok(html.includes(itemName), `Expected ${itemName} in ${html}`);
                assert.ok(html.includes(suffix), `Expected ${suffix} in ${html}`);
                forbidden.forEach((tok) => {
                    assert.ok(!html.includes(tok), `Forbidden token ${tok} leaked in ${html}`);
                });
            });

            // Bare currency text without parentheses must be stripped cleanly
            const bareCases = [
                ["M6螺栓 ¥1,250.00", "M6螺栓", ["1,250.00", "¥"]],
                ["M6螺栓 ￥1,250.00", "M6螺栓", ["1,250.00", "￥"]],
                ["M6螺栓 RMB 1,234.56", "M6螺栓", ["1,234.56", "RMB"]],
                ["M6螺栓 CNY 1,234.56", "M6螺栓", ["1,234.56", "CNY"]],
                ["M6螺栓 1,234.56元", "M6螺栓", ["1,234.56", "元"]],
                ["M6螺栓 1,234.56 元 等2项", "M6螺栓", ["1,234.56", "元"]],
            ];
            bareCases.forEach(([raw, itemName, forbidden]) => {
                const html = mrFmt(raw, {}, {});
                assert.ok(html.includes(itemName), `Expected ${itemName} in ${html}`);
                forbidden.forEach((tok) => {
                    assert.ok(!html.includes(tok), `Forbidden token ${tok} leaked in ${html}`);
                });
            });

            // Mixed parenthetical metadata must strip only currency portion while preserving qty/unit
            const mixed1 = mrFmt("螺丝 (10个, ¥1,234.56)", {}, {});
            assert.ok(mixed1.includes("螺丝"));
            assert.ok(mixed1.includes("(10个)"));
            assert.ok(!mixed1.includes("1,234.56"));
            assert.ok(!mixed1.includes("¥"));

            const mixed2 = mrFmt("螺丝 (10个，RMB 1,234.56) 等2项", {}, {});
            assert.ok(mixed2.includes("螺丝"));
            assert.ok(mixed2.includes("(10个)"));
            assert.ok(mixed2.includes("等2项"));
            assert.ok(!mixed2.includes("1,234.56"));
            assert.ok(!mixed2.includes("RMB"));

            const mixed3 = mrFmt("螺丝 (10个 / 1,234.56元)", {}, {});
            assert.ok(mixed3.includes("螺丝"));
            assert.ok(mixed3.includes("(10个)"));
            assert.ok(!mixed3.includes("1,234.56"));
            assert.ok(!mixed3.includes("元"));

            // Non-currency Chinese "元" in material name must remain intact
            const safeNameHtml = mrFmt("三元乙丙密封条 (5米)", {}, {});
            assert.ok(safeNameHtml.includes("三元乙丙密封条"));
            assert.ok(safeNameHtml.includes("(5米)"));

            // Detail store / open() inspector must also hold only sanitized value (zero leak)
            const keyMatch = mixed2.match(/data-ashan-detail-key="([^"]+)"/);
            assert.ok(keyMatch);
            msgprints.length = 0;
            ashan.doc_details.open(keyMatch[1]);
            assert.strictEqual(msgprints.length, 1);
            assert.ok(msgprints[0].message.includes("螺丝 (10个) 等2项"));
            assert.ok(!msgprints[0].message.includes("1,234.56"));
            assert.ok(!msgprints[0].message.includes("RMB"));

            // Fallback to cur_list.doctype when opts is omitted
            globalThis.cur_list = { doctype: "Material Request" };
            const curListHtml = ashan.doc_details.render_badges("螺丝 (10个, ¥888.00) 等2项");
            assert.ok(curListHtml.includes("螺丝"));
            assert.ok(curListHtml.includes("(10个)"));
            assert.ok(!curListHtml.includes("888.00"));
            assert.ok(!curListHtml.includes("¥"));
            delete globalThis.cur_list;

            // Purchase Order and commercial-enabled MR retain commercial amounts
            const poFmt = frappe.listview_settings["Purchase Order"].formatters.custom_doc_details;
            const poHtml = poFmt("M6螺栓 (¥1,250.00) 等2项", {}, {});
            assert.ok(poHtml.includes("1,250.00"));
            assert.ok(poHtml.includes("¥"));

            frappe.boot.ashan_can_view_commercial = true;
            const mrCommercialHtml = mrFmt("M6螺栓 (¥1,250.00) 等2项", {}, {});
            assert.ok(mrCommercialHtml.includes("1,250.00"));
            assert.ok(mrCommercialHtml.includes("¥"));
        """)

    def test_timeline_mounts_at_visible_form_top_not_hidden_tab_dashboard(self):
        self._run_node_harness("""
            // Case 1: Frappe 16 multi-tab form where .form-dashboard lives inside inactive connections_tab
            const layout1 = makeNode("div", "form-layout");
            const formPage1 = makeNode("div", "form-page");
            const tabsList1 = makeNode("div", "form-tabs-list");
            const tabContent1 = makeNode("div", "form-tab-content tab-content");
            const activePane1 = makeNode("div", "tab-pane fade show active");
            const activeSec1 = makeNode("div", "form-section");
            activePane1.appendChild(activeSec1);
            const connPane1 = makeNode("div", "tab-pane fade");
            connPane1.setAttribute("id", "connections_tab");
            const dashInHiddenTab1 = makeNode("div", "form-dashboard");
            const connSec1 = makeNode("div", "form-section");
            connPane1.appendChild(dashInHiddenTab1);
            connPane1.appendChild(connSec1);
            tabContent1.appendChild(activePane1);
            tabContent1.appendChild(connPane1);
            formPage1.appendChild(tabsList1);
            formPage1.appendChild(tabContent1);
            layout1.appendChild(formPage1);
            bodyNode.appendChild(layout1);

            const frm1 = {
                doctype: "Material Request",
                docname: "NEW-MR-TOP-1",
                doc: { status: "Draft", docstatus: 0 },
                is_new: () => true,
                layout: { wrapper: wrapJQ([layout1]) },
            };
            AshanUI.mountP2PDocumentTimeline(frm1);

            // Must be mounted inside .form-page immediately BEFORE .form-tabs-list, NOT inside .tab-pane or .form-dashboard
            assert.strictEqual(formPage1.children[0].classList.contains("ashan-p2p-timeline-host"), true);
            assert.strictEqual(formPage1.children[1], tabsList1);
            assert.strictEqual(dashInHiddenTab1.children.length, 0);
            assert.strictEqual(connPane1.querySelectorAll(".ashan-p2p-timeline-host").length, 0);
            assert.strictEqual(formPage1.children[0].getAttribute("data-doc-key"), "Material Request::new");

            // Case 2: Existing .ashan-p2p-timeline-host trapped inside inactive .tab-pane must be relocated to visible top
            const staleHost = formPage1.children[0];
            dashInHiddenTab1.appendChild(staleHost);
            assert.strictEqual(connPane1.querySelectorAll(".ashan-p2p-timeline-host").length, 1);
            AshanUI.mountP2PDocumentTimeline(frm1);
            assert.strictEqual(connPane1.querySelectorAll(".ashan-p2p-timeline-host").length, 0);
            assert.strictEqual(formPage1.children[0], staleHost);
            assert.strictEqual(formPage1.children[1], tabsList1);

            // Case 3: Form without .form-tabs-list but with .form-page prepends to .form-page (above hidden tab dashboard)
            const layout2 = makeNode("div", "form-layout");
            const formPage2 = makeNode("div", "form-page");
            const connPane2 = makeNode("div", "tab-pane fade");
            const dashInHiddenTab2 = makeNode("div", "form-dashboard");
            connPane2.appendChild(dashInHiddenTab2);
            formPage2.appendChild(connPane2);
            layout2.appendChild(formPage2);
            bodyNode.appendChild(layout2);

            const frm2 = {
                doctype: "Purchase Invoice",
                docname: "NEW-PI-TOP-1",
                doc: { status: "Draft", docstatus: 0 },
                is_new: () => true,
                layout: { wrapper: wrapJQ([layout2]) },
            };
            AshanUI.mountP2PDocumentTimeline(frm2);
            assert.strictEqual(formPage2.children[0].classList.contains("ashan-p2p-timeline-host"), true);
            assert.strictEqual(connPane2.querySelectorAll(".ashan-p2p-timeline-host").length, 0);

            // Case 4: Form without .form-tabs-list or .form-page skips hidden-tab .form-section and mounts before visible .form-section
            const layout3 = makeNode("div", "form-layout");
            const hiddenPane3 = makeNode("div", "tab-pane");
            const hiddenDash3 = makeNode("div", "form-dashboard");
            const hiddenSec3 = makeNode("div", "form-section");
            hiddenPane3.appendChild(hiddenDash3);
            hiddenPane3.appendChild(hiddenSec3);
            const visibleSec3 = makeNode("div", "form-section");
            layout3.appendChild(hiddenPane3);
            layout3.appendChild(visibleSec3);
            bodyNode.appendChild(layout3);

            const frm3 = {
                doctype: "Purchase Order",
                docname: "NEW-PO-TOP-1",
                doc: { status: "Draft", docstatus: 0 },
                is_new: () => true,
                layout: { wrapper: wrapJQ([layout3]) },
            };
            AshanUI.mountP2PDocumentTimeline(frm3);
            assert.strictEqual(hiddenPane3.querySelectorAll(".ashan-p2p-timeline-host").length, 0);
            assert.strictEqual(layout3.children[1].classList.contains("ashan-p2p-timeline-host"), true);
            assert.strictEqual(layout3.children[2], visibleSec3);
        """)
