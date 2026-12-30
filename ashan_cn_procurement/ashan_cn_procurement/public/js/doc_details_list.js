/* Unified document-detail summary renderer for procurement and finance lists. */
frappe.provide("ashan.doc_details");

(function () {
    "use strict";

    const store = new Map();
    const MAX_VISIBLE = 2;
    const TARGET_DOCTYPES = [
        "Material Request",
        "Purchase Order",
        "Purchase Receipt",
        "Purchase Invoice",
        "Reimbursement Request",
    ];

    function escapeHtml(value) {
        const str = String(value ?? "");
        if (window.frappe && frappe.utils && typeof frappe.utils.escape_html === "function") {
            return frappe.utils.escape_html(str);
        }
        return str
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function canViewCommercial() {
        return Boolean(window.frappe && frappe.boot && frappe.boot.ashan_can_view_commercial);
    }

    const CURRENCY_TOKEN_SOURCE =
        "(?:(?:单价|总价|小计|合计|含税金额|未税金额|金额|税额|含税|未税|约)\\s*[:：]?\\s*)?" +
        "(?:" +
            "(?:[-+]\\s*)?(?:[¥￥]|(?<![A-Za-z])(?:RMB|CNY))\\s*[:：]?\\s*(?:[-+]\\s*)?\\d[\\d,]*(?:\\.\\d+)?(?:\\s*万?元)?" +
            "|" +
            "(?:[-+]\\s*)?\\d[\\d,]*(?:\\.\\d+)?\\s*(?:万?元|(?<![A-Za-z])(?:RMB|CNY)(?![A-Za-z]))" +
        ")";

    function hasCurrencyToken(text) {
        const re = new RegExp(CURRENCY_TOKEN_SOURCE, "i");
        return re.test(String(text || ""));
    }

    function stripCurrencyText(text) {
        const source = String(text || "");
        if (!hasCurrencyToken(source)) {
            return source.replace(/\s{2,}/g, " ").trim();
        }
        const re = new RegExp(CURRENCY_TOKEN_SOURCE, "gi");
        return source
            .replace(re, "")
            .replace(/\s*[,，/|·•;；:：\-–—]+\s*(等共?\d+[项条张种笔])/g, " $1")
            .replace(/([,，/|·•;；])(?:\s*[,，/|·•;；])+/g, "$1")
            .replace(/\s{2,}/g, " ")
            .replace(/^\s*[,，/|·•;；:：\-–—]+\s*/g, "")
            .replace(/\s*[,，/|·•;；:：\-–—]+\s*$/g, "")
            .trim();
    }

    function sanitizeParentheticals(text) {
        return String(text || "").replace(/([(\（])([^()\（）]*)([)\）])/g, (_, openParen, inner, closeParen) => {
            if (!hasCurrencyToken(inner)) {
                return `${openParen}${inner}${closeParen}`;
            }
            const cleaned = stripCurrencyText(inner);
            if (!cleaned) {
                return "";
            }
            return `${openParen}${cleaned}${closeParen}`;
        });
    }

    function sanitizeItemForDocType(item, doctype) {
        const text = String(item || "").trim();
        if (!text) return "";
        if (doctype === "Material Request" && !canViewCommercial()) {
            const withoutCurrencyParens = sanitizeParentheticals(text)
                .replace(/\s{2,}/g, " ")
                .trim();
            return stripCurrencyText(withoutCurrencyParens);
        }
        return text;
    }

    function splitItems(value, doctype) {
        return String(value ?? "")
            .split(/[、;；]/)
            .map((item) => sanitizeItemForDocType(item, doctype))
            .filter(Boolean);
    }

    function detailKey(value) {
        let hash = 5381;
        const text = String(value || "");
        for (let index = 0; index < text.length; index += 1) {
            hash = ((hash << 5) + hash) ^ text.charCodeAt(index);
        }
        return `ashan-detail-${(hash >>> 0).toString(36)}`;
    }

    function itemParts(item) {
        const match = item.match(/^(.*?)\s*([(\（][^()\（）]*[)\）])$/);
        return match
            ? { name: match[1].trim(), meta: match[2].trim() }
            : { name: item, meta: "" };
    }

    function resolveDoctype(opts) {
        if (opts && opts.doctype) return String(opts.doctype);
        if (window.cur_list && cur_list.doctype) return String(cur_list.doctype);
        return "";
    }

    function renderChip(item) {
        const parts = itemParts(item);
        if (/等共|项|张/.test(item) && !parts.meta) {
            return `<span class="ashan-doc-detail-chip ashan-doc-detail-chip-summary">${escapeHtml(item)}</span>`;
        }
        const meta = parts.meta
            ? `<span class="ashan-doc-detail-chip-meta">${escapeHtml(parts.meta)}</span>`
            : "";
        return (
            `<span class="ashan-doc-detail-chip">` +
                `<span class="ashan-doc-detail-chip-name">${escapeHtml(parts.name)}</span>` +
                meta +
            `</span>`
        );
    }

    function renderBadges(value, opts) {
        const doctype = resolveDoctype(opts);
        const items = splitItems(value, doctype);
        if (!items.length) {
            return `<span class="ashan-doc-detail-empty">—</span>`;
        }

        const sanitizedJoined = items.join("、");
        const commercialFlag = canViewCommercial() ? "1" : "0";
        const key = detailKey(`${doctype}:${commercialFlag}:${sanitizedJoined}`);
        store.set(key, { value: sanitizedJoined, items });

        const visible = items.slice(0, MAX_VISIBLE).map(renderChip).join("");
        const remaining = items.length - MAX_VISIBLE;
        const more = remaining > 0
            ? `<button type="button" class="ashan-doc-detail-more" data-ashan-detail-key="${key}" ` +
              `aria-label="查看其余 ${remaining} 项单据明细">+${remaining}</button>`
            : "";

        return (
            `<div class="ashan-doc-details" data-ashan-detail-key="${key}" ` +
            `role="button" tabindex="0" aria-label="查看单据明细，共 ${items.length} 项">` +
            visible + more +
            `</div>`
        );
    }

    function inspectorBody(items) {
        const list = document.createElement("div");
        list.className = "ashan-detail-inspector-list";

        items.forEach((item, index) => {
            const parts = itemParts(item);
            const row = document.createElement("div");
            row.className = "ashan-detail-inspector-row";

            const seq = document.createElement("span");
            seq.className = "ashan-detail-inspector-seq";
            seq.textContent = String(index + 1);

            const main = document.createElement("div");
            main.className = "ashan-detail-inspector-main";

            const name = document.createElement("div");
            name.className = "ashan-detail-inspector-name";
            name.textContent = parts.name;
            main.appendChild(name);

            if (parts.meta) {
                const meta = document.createElement("div");
                meta.className = "ashan-detail-inspector-meta";
                meta.textContent = parts.meta;
                main.appendChild(meta);
            }

            row.appendChild(seq);
            row.appendChild(main);
            list.appendChild(row);
        });

        return list;
    }

    function openDetail(key) {
        const entry = store.get(key);
        if (!entry) return;

        if (window.AshanUI?.openInspector) {
            AshanUI.openInspector({
                title: "单据明细",
                subtitle: `共 ${entry.items.length} 项`,
                body: inspectorBody(entry.items),
            });
            return;
        }

        frappe.msgprint({
            title: "单据明细",
            message: `<div>${entry.items.map((item) => `<div>${escapeHtml(item)}</div>`).join("")}</div>`,
        });
    }

    function bindInspector() {
        if (window.__ashanDocDetailInspectorBound) return;

        document.addEventListener("click", (event) => {
            const target = event.target instanceof Element
                ? event.target.closest("[data-ashan-detail-key]")
                : null;
            if (!target) return;
            const wrapper = target.closest(".ashan-doc-details") || target;
            const key = wrapper.getAttribute("data-ashan-detail-key");
            if (!key) return;
            event.preventDefault();
            event.stopPropagation();
            openDetail(key);
        });

        document.addEventListener("keydown", (event) => {
            if (!["Enter", " "].includes(event.key)) return;
            const target = event.target instanceof Element
                ? event.target.closest(".ashan-doc-details")
                : null;
            if (!target) return;
            event.preventDefault();
            openDetail(target.getAttribute("data-ashan-detail-key"));
        });

        window.__ashanDocDetailInspectorBound = true;
    }

    function registerFormatter(doctype) {
        if (!window.frappe) return;
        frappe.listview_settings = frappe.listview_settings || {};
        frappe.listview_settings[doctype] = frappe.listview_settings[doctype] || {};
        const settings = frappe.listview_settings[doctype];
        settings.formatters = settings.formatters || {};
        settings.formatters.custom_doc_details = function (value, df, doc) {
            const raw = value != null && value !== "" ? value : (doc && doc.custom_doc_details) || "";
            return renderBadges(raw, { doctype });
        };
    }

    function registerPurchaseInvoiceFields() {
        if (!window.frappe) return;
        registerFormatter("Purchase Invoice");
        const settings = frappe.listview_settings["Purchase Invoice"];
        settings.add_fields = Array.from(new Set([
            ...(settings.add_fields || []),
            "custom_doc_details",
            "supplier",
            "bill_no",
            "bill_date",
            "grand_total",
            "status",
        ]));
    }

    ashan.doc_details.render_badges = renderBadges;
    ashan.doc_details.open = openDetail;
    ashan.doc_details.register = registerFormatter;

    TARGET_DOCTYPES.forEach(registerFormatter);
    registerPurchaseInvoiceFields();
    bindInspector();

    if (typeof $ !== "undefined") {
        $(document).on("page-change.ashanDocDetails", function () {
            TARGET_DOCTYPES.forEach(registerFormatter);
            registerPurchaseInvoiceFields();
        });
    }
})();
