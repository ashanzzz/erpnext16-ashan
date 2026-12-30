// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

(function () {
    "use strict";

    const IMPORT_METHOD = "ashan_cn_procurement.reimbursement.api.import_unpaid_purchase_invoices";
    const PREVIEW_METHOD = "ashan_cn_procurement.reimbursement.api.preview_unpaid_purchase_invoice_items";
    const FILTER_OPTIONS_METHOD = "ashan_cn_procurement.reimbursement.api.get_unpaid_purchase_invoice_filter_options";
    const PICKER_ROWS_METHOD = "ashan_cn_procurement.reimbursement.api.get_unpaid_purchase_invoice_picker_rows";
    const BUTTON_LABEL = __("获取未付款发票");
    const PRINT_BUTTON_LABEL = __("打印整算凭证");
    const MODE_STORAGE_KEY = "ashan_cn_procurement.reimbursement_picker_mode";

    frappe.ui.form.on("Reimbursement Request", {
        onload(frm) {
            sync_company_from_work_context(frm);
        },
        refresh(frm) {
            sync_company_from_work_context(frm);
            if (window.AshanUI && typeof AshanUI.mountP2PDocumentTimeline === "function") {
                AshanUI.mountP2PDocumentTimeline(frm);
            }
            lock_invoice_item_grid(frm);
            lock_source_line_remarks(frm);
            recompute_totals_from_items(frm);
            add_unpaid_invoice_action(frm);
            add_print_voucher_action(frm);
            add_quick_pay_action(frm);
        },
        validate(frm) {
            recompute_totals_from_items(frm);
        },
    });

    frappe.ui.form.on("Reimbursement Invoice Item", {
        form_render(frm) {
            lock_source_line_remarks(frm);
        },
        qty(frm, cdt, cdn) {
            recompute_row_amount(frm, cdt, cdn);
        },
        rate(frm, cdt, cdn) {
            recompute_row_amount(frm, cdt, cdn);
        },
        amount(frm) {
            recompute_totals_from_items(frm);
        },
        invoice_items_remove(frm) {
            recompute_totals_from_items(frm);
        },
    });

    // The app bundle can load after a directly-opened form has refreshed.
    // A form custom button survives form refresh/save; page secondary actions do not.
    frappe.router.on("change", () => {
        window.requestAnimationFrame(() => {
            add_unpaid_invoice_action(window.cur_frm);
            add_print_voucher_action(window.cur_frm);
            add_quick_pay_action(window.cur_frm);
        });
    });

    function sync_company_from_work_context(frm) {
        if (!frm || !frm.doc) return;
        const isNew = typeof frm.is_new === "function" ? frm.is_new() : Boolean(frm.doc.__islocal);
        if (!isNew) return;

        const ctxCompany = String(
            window.AshanWorkContext && typeof window.AshanWorkContext.getCompany === "function"
                ? (AshanWorkContext.getCompany() || "")
                : ""
        ).trim();
        if (!frm.doc.company && ctxCompany && typeof frm.set_value === "function") {
            frm.set_value("company", ctxCompany);
        }
        if (frm.fields_dict && frm.fields_dict.company) {
            if (typeof frm.toggle_display === "function") {
                frm.toggle_display("company", true);
            }
            if (typeof frm.set_df_property === "function") {
                frm.set_df_property("company", "hidden", 0);
                frm.set_df_property("company", "read_only", 0);
            }
        }
    }

    function is_source_locked_row(row) {
        return Boolean(
            row && (
                row.source_pi
                || row.source_pi_item
                || row.material_request
                || row.material_request_item
            )
        );
    }

    function lock_source_line_remarks(frm) {
        const field = frm && frm.get_field ? frm.get_field("invoice_items") : frm?.fields_dict?.invoice_items;
        const grid = field && field.grid;
        if (!grid) return;
        (grid.grid_rows || []).forEach((gridRow) => {
            if (!gridRow || !gridRow.doc) return;
            const locked = is_source_locked_row(gridRow.doc);
            if (typeof gridRow.toggle_editable === "function") {
                gridRow.toggle_editable("custom_line_remark", !locked);
            }
        });
    }

    function recompute_row_amount(frm, cdt, cdn) {
        if (!frm || !frm.doc || Number(frm.doc.docstatus || 0) !== 0) return;
        const row = window.locals && locals[cdt] && locals[cdt][cdn];
        if (!row) return;
        const qty = flt(row.qty);
        const rate = flt(row.rate);
        if (qty && rate) {
            const nextAmt = flt(qty * rate, 2);
            if (Math.abs(flt(row.amount, 2) - nextAmt) > 0.005) {
                frappe.model.set_value(cdt, cdn, "amount", nextAmt);
            }
        }
        recompute_totals_from_items(frm);
    }

    function recompute_totals_from_items(frm) {
        if (!frm || !frm.doc || Number(frm.doc.docstatus || 0) !== 0) return;
        const rows = frm.doc.invoice_items || [];
        const total = flt(
            rows.reduce((sum, row) => sum + flt(row && row.amount), 0),
            2
        );
        const paid = flt(frm.doc.paid_amount || 0, 2);
        const outstanding = flt(Math.max(0, total - paid), 2);
        if (Math.abs(flt(frm.doc.total_amount, 2) - total) > 0.005 && typeof frm.set_value === "function") {
            frm.set_value("total_amount", total);
        }
        if (Math.abs(flt(frm.doc.outstanding_amount, 2) - outstanding) > 0.005 && typeof frm.set_value === "function") {
            frm.set_value("outstanding_amount", outstanding);
        }
    }

    function add_print_voucher_action(frm) {
        if (!frm || frm.doctype !== "Reimbursement Request" || !frm.page || frm.is_new()) return;
        frm.remove_custom_button(PRINT_BUTTON_LABEL);
        frm.add_custom_button(PRINT_BUTTON_LABEL, () => {
            if (window.AshanUI && typeof AshanUI.openReimbursementPrintPreview === "function") {
                AshanUI.openReimbursementPrintPreview(frm.doc.name, {
                    onPrinted: () => frm.reload_doc(),
                });
            }
        });
    }

    function add_unpaid_invoice_action(frm) {
        if (!frm || frm.doctype !== "Reimbursement Request" || !frm.page) return;
        frm.remove_custom_button(BUTTON_LABEL);
        frm.add_custom_button(BUTTON_LABEL, () => open_unpaid_invoice_picker(frm));
    }

    // Frappe v16's Customize Form only persists DocField schema properties.
    // These are native Grid runtime flags, so keep them beside the picker that
    // is the only supported way to create reimbursement detail rows.
    function lock_invoice_item_grid(frm) {
        const field = frm.get_field("invoice_items");
        if (!field || !field.grid) return;
        field.df.cannot_add_rows = 1;
        field.df.cannot_delete_rows = 1;
        field.grid.cannot_add_rows = true;
        field.grid.refresh();
    }

    function open_unpaid_invoice_picker(frm) {
        if (!frm.doc.company) {
            frappe.msgprint(__("请先填写公司。"));
            return;
        }
        frappe.call({
            method: FILTER_OPTIONS_METHOD,
            args: { company: frm.doc.company },
            callback(response) {
                show_unpaid_invoice_picker(frm, (response.message || {}).invoice_types || []);
            },
        });
    }

    function show_unpaid_invoice_picker(frm, invoiceTypes) {
        let mode = load_mode();
        let rows = [];
        let refreshTimer;
        let latestRequest = 0;
        const pendingSources = new Map();
        const invoiceRequestedAmounts = new Map();
        const confirmedImportedSources = new Set();
        const invoiceTypeOptions = ["<option value=\"\">全部类型</option>"]
            .concat(invoiceTypes.map((value) => `<option value="${escapeHtml(value)}">${escapeHtml(value)}</option>`))
            .join("");
        const html = `
            <style>
                .rr-picker-modal .modal-dialog { width: 94vw; max-width: 1540px; }
                .rr-picker-modal .modal-body { max-height: calc(100vh - 170px); overflow: hidden; }
                .rr-picker-tabs { display: flex; gap: 6px; margin-bottom: 12px; }
                .rr-picker-mode { min-width: 94px; }
                .rr-picker-mode.active { background: var(--primary); border-color: var(--primary); color: #fff; }
                .rr-picker-help { color: var(--text-muted); font-size: 12px; margin: -4px 0 12px; }
                .rr-picker-filters { display: grid; grid-template-columns: repeat(4, minmax(150px, 1fr)); gap: 10px; align-items: end; }
                .rr-picker-filters label { color: var(--text-muted); font-size: 12px; margin-bottom: 4px; }
                .rr-picker-toolbar { display: flex; align-items: center; gap: 8px; margin: 12px 0 8px; }
                .rr-picker-status { color: var(--text-muted); font-size: 12px; flex: 1; }
                .rr-picker-scroll { max-height: 480px; overflow: auto; border: 1px solid var(--border-color); border-radius: var(--border-radius-md); }
                .rr-picker-table { width: 100%; border-collapse: separate; border-spacing: 0; font-size: 12px; }
                .rr-picker-table th, .rr-picker-table td { padding: 9px 8px; border-bottom: 1px solid var(--border-color); vertical-align: top; }
                .rr-picker-table th { position: sticky; top: 0; z-index: 1; background: var(--fg-color); color: var(--text-muted); font-weight: 600; white-space: nowrap; }
                .rr-picker-table tr.rr-picker-row { cursor: pointer; }
                .rr-picker-table tr.rr-picker-row:hover { background: var(--subtle-fg); }
                .rr-picker-table tr.rr-picker-row.is-selected { background: color-mix(in srgb, var(--primary) 8%, transparent); }
                .rr-picker-item-summary { color: var(--text-muted); line-height: 1.45; }
                .rr-picker-amount { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
                .rr-picker-summary { margin-top: 10px; padding: 10px 12px; background: var(--subtle-fg); border-radius: var(--border-radius-md); text-align: right; }
                .rr-picker-empty { color: var(--text-muted); padding: 28px; text-align: center; }
                @media (max-width: 900px) { .rr-picker-filters { grid-template-columns: repeat(2, minmax(150px, 1fr)); } }
            </style>
            <div class="rr-picker-tabs">
                <button type="button" class="btn btn-default btn-sm rr-picker-mode" data-mode="invoice">发票选单</button>
                <button type="button" class="btn btn-default btn-sm rr-picker-mode" data-mode="item">明细选单</button>
            </div>
            <div class="rr-picker-help">发票选单按整张发票选择；明细选单按物料行选择。两种模式共享已选内容，已导入来源会自动排除。</div>
            <div class="rr-picker-filters">
                <div><label>发票号</label><input class="form-control rr-picker-filter" data-filter="bill_no" placeholder="包含匹配"></div>
                <div><label>发票日期（起）</label><input type="date" class="form-control rr-picker-filter" data-filter="bill_date_from"></div>
                <div><label>发票日期（止）</label><input type="date" class="form-control rr-picker-filter" data-filter="bill_date_to"></div>
                <div><label>发票类型</label><select class="form-control rr-picker-filter" data-filter="custom_invoice_type">${invoiceTypeOptions}</select></div>
                <div><label>供应商</label><input class="form-control rr-picker-filter" data-filter="supplier" placeholder="包含匹配"></div>
                <div><label>物料名</label><input class="form-control rr-picker-filter" data-filter="item_name" placeholder="包含匹配"></div>
                <div><label>待付金额（最小）</label><input type="number" min="0" step="0.01" class="form-control rr-picker-filter" data-filter="min_outstanding_amount"></div>
                <div><label>待付金额（最大）</label><input type="number" min="0" step="0.01" class="form-control rr-picker-filter" data-filter="max_outstanding_amount"></div>
            </div>
            <div class="rr-picker-toolbar">
                <span class="rr-picker-status">正在加载未付款采购发票…</span>
                <button type="button" class="btn btn-default btn-sm rr-picker-refresh">刷新</button>
                <button type="button" class="btn btn-default btn-sm rr-picker-select-page">全选当前结果</button>
                <button type="button" class="btn btn-default btn-sm rr-picker-clear">清空选择</button>
            </div>
            <div class="rr-picker-scroll"><table class="rr-picker-table"><thead class="rr-picker-head"></thead><tbody class="rr-picker-body"></tbody></table></div>
            <div class="rr-picker-summary">已选 <strong class="rr-picker-count">0</strong> 项，可导入合计 <strong class="rr-picker-total">0.00 元</strong></div>
        `;
        const dialog = new frappe.ui.Dialog({
            title: __("选择未付款采购发票"),
            size: "extra-large",
            fields: [{ fieldtype: "HTML", fieldname: "picker", options: html }],
            primary_action_label: __("确认导入"),
            primary_action() {
                import_selected_sources(frm, pendingSources, confirmedImportedSources, dialog);
            },
        });
        dialog.show();
        dialog.$wrapper.addClass("rr-picker-modal");
        const $root = dialog.$wrapper;

        $root.on("input change", ".rr-picker-filter", () => {
            window.clearTimeout(refreshTimer);
            refreshTimer = window.setTimeout(refresh_rows, 250);
        });
        $root.on("click", ".rr-picker-refresh", refresh_rows);
        $root.on("click", ".rr-picker-mode", function () {
            mode = $(this).data("mode");
            save_mode(mode);
            refresh_rows();
        });
        $root.on("click", ".rr-picker-select-page", () => {
            rows.forEach((row) => select_row_sources(row, true));
            render_rows();
        });
        $root.on("click", ".rr-picker-clear", () => {
            pendingSources.clear();
            invoiceRequestedAmounts.clear();
            render_rows();
        });
        $root.on("change", ".rr-picker-select-all", function () {
            rows.forEach((row) => select_row_sources(row, this.checked));
            render_rows();
        });
        $root.on("change", ".rr-picker-row-check", function () {
            const row = rows.find((candidate) => candidate.name === String($(this).data("key")));
            if (row) select_row_sources(row, this.checked);
            render_rows();
        });
        $root.on("click", ".rr-picker-row", function (event) {
            if ($(event.target).closest("input, button, select, a, label, .ashan-quota-occupied-link").length) return;
            const row = rows.find((candidate) => candidate.name === String($(this).data("key")));
            if (!row) return;
            select_row_sources(row, !is_row_fully_selected(row));
            render_rows();
        });
        $root.on("click", ".ashan-quota-occupied-link", function (event) {
            event.stopPropagation();
            const key = String($(this).data("key"));
            const row = rows.find((candidate) => candidate.name === key);
            if (!row) return;
            const snap = {
                pi_name: mode === "invoice" ? row.name : row.source_pi,
                bill_no: row.bill_no,
                grand_total: row.grand_total,
                occupied_amount: row.occupied_amount,
                available_amount: row.available_amount,
                is_overclaimed: row.is_overclaimed,
                occupancies: row.occupancies || [],
            };
            AshanUI.showInvoiceQuotaOccupancyModal(snap);
        });
        $root.on("input change", ".rr-picker-split-input", function (event) {
            event.stopPropagation();
            const key = String($(this).data("key"));
            const row = rows.find((candidate) => candidate.name === key);
            if (!row) return;
            const maxAvail = Number(row.available_amount) || 0;
            let val = flt($(this).val());
            if (val > maxAvail + 0.01) {
                val = maxAvail;
                $(this).val(val.toFixed(2));
                frappe.show_alert({ message: __("本次金额不能超过剩余可用额度 {0}", [format_rr_yuan(maxAvail)]), indicator: "orange" }, 3);
            }
            if (val > 0) {
                if (mode === "invoice") {
                    invoiceRequestedAmounts.set(row.name, val);
                    select_row_sources(row, true);
                } else {
                    pendingSources.set(row.source_pi_item, val);
                }
            } else {
                if (mode === "invoice") {
                    invoiceRequestedAmounts.delete(row.name);
                }
                select_row_sources(row, false);
            }
            const $tr = $(this).closest("tr");
            const isSel = is_row_fully_selected(row);
            $tr.toggleClass("is-selected", isSel);
            $tr.find(".rr-picker-row-check").prop("checked", isSel);
            render_summary();
        });

        function get_filters() {
            const filters = {};
            $root.find(".rr-picker-filter").each(function () {
                filters[$(this).data("filter")] = $(this).val();
            });
            return filters;
        }

        function get_imported_sources() {
            const sources = new Set(confirmedImportedSources);
            (frm.doc.invoice_items || []).forEach((row) => {
                if (row.source_pi_item) sources.add(row.source_pi_item);
            });
            return sources;
        }

        function select_row_sources(row, shouldSelect) {
            if (mode === "invoice") {
                if (!shouldSelect) {
                    invoiceRequestedAmounts.delete(row.name);
                } else if (!invoiceRequestedAmounts.has(row.name)) {
                    invoiceRequestedAmounts.set(row.name, Number(row.available_amount) || 0);
                }
            }
            source_amounts_for_row(row).forEach(({ name, amount }) => {
                if (shouldSelect) {
                    if (!pendingSources.has(name)) pendingSources.set(name, amount);
                } else {
                    pendingSources.delete(name);
                }
            });
        }

        function source_amounts_for_row(row) {
            if (mode === "item") {
                return [{ name: row.source_pi_item, amount: Number(row.available_amount) || 0 }];
            }
            return Object.entries(row.source_item_amounts || {}).map(([name, amount]) => ({ name, amount: Number(amount) || 0 }));
        }

        function is_row_fully_selected(row) {
            const sources = source_amounts_for_row(row);
            return sources.length > 0 && sources.every(({ name }) => pendingSources.has(name));
        }

        function get_row_requested_amount(row) {
            if (mode === "invoice") {
                return invoiceRequestedAmounts.has(row.name) ? invoiceRequestedAmounts.get(row.name) : (Number(row.available_amount) || 0);
            }
            return pendingSources.has(row.source_pi_item) ? pendingSources.get(row.source_pi_item) : (Number(row.available_amount) || 0);
        }

        function refresh_rows() {
            const requestNumber = ++latestRequest;
            $root.find(".rr-picker-status").text(__("正在筛选…"));
            frappe.call({
                method: PICKER_ROWS_METHOD,
                args: {
                    company: frm.doc.company,
                    filters: get_filters(),
                    mode,
                    reimbursement_request_name: frm.is_new() ? null : frm.doc.name,
                    excluded_purchase_invoice_item_names: [...get_imported_sources()],
                },
                callback(response) {
                    if (requestNumber !== latestRequest) return;
                    rows = (response.message || {}).rows || [];
                    $root.find(".rr-picker-status").text(__("共 {0} 条可导入来源", [rows.length]));
                    render_rows();
                },
                error() {
                    if (requestNumber === latestRequest) $root.find(".rr-picker-status").text(__("加载失败，请刷新后重试。"));
                },
            });
        }

        function render_rows() {
            const imported = get_imported_sources();
            imported.forEach((name) => pendingSources.delete(name));
            $root.find(".rr-picker-mode").removeClass("active").filter(`[data-mode="${mode}"]`).addClass("active");
            $root.find(".rr-picker-head").html(render_header());
            const columnCount = mode === "item" ? 13 : 11;
            const content = rows.length ? rows.map((row) => render_row(row)).join("") :
                `<tr><td colspan="${columnCount}" class="rr-picker-empty">没有符合条件的可导入来源。</td></tr>`;
            $root.find(".rr-picker-body").html(content);
            $root.find(".rr-picker-row-check").each(function () {
                if ($(this).data("partial")) $(this).prop("indeterminate", true);
            });
            $root.find(".rr-picker-select-all").prop("checked", rows.length > 0 && rows.every((row) => is_row_fully_selected(row)));
            render_summary();
        }

        function render_header() {
            if (mode === "item") {
                return `<tr><th class="col-w-check"><input type="checkbox" class="rr-picker-select-all" title="全选当前结果"></th><th>单据日期</th><th>发票号</th><th>发票日期</th><th>供应商</th><th>物料名称</th><th>规格</th><th class="rr-picker-amount">数量</th><th>单位</th><th class="rr-picker-amount">发票总额</th><th class="rr-picker-amount">已占额度</th><th class="rr-picker-amount">剩余可用</th><th class="rr-picker-amount">本次金额</th></tr>`;
            }
            return `<tr><th class="col-w-check"><input type="checkbox" class="rr-picker-select-all" title="全选当前结果"></th><th>单据日期</th><th>发票号</th><th>发票日期</th><th>发票类型</th><th>供应商</th><th>可导入物料</th><th class="rr-picker-amount">发票总额</th><th class="rr-picker-amount">已占额度</th><th class="rr-picker-amount">剩余可用</th><th class="rr-picker-amount">本次金额</th></tr>`;
        }

        function render_row(row) {
            const sources = source_amounts_for_row(row);
            const selectedCount = sources.filter(({ name }) => pendingSources.has(name)).length;
            const selected = selectedCount > 0;
            const checked = selectedCount === sources.length && sources.length > 0;
            const check = `<input type="checkbox" class="rr-picker-row-check" data-key="${escapeHtml(row.name)}" data-partial="${selected && !checked}" ${checked ? "checked" : ""}>`;
            const occAmt = Number(row.occupied_amount) || 0;
            const occHtml = occAmt > 0
                ? `<span class="ashan-quota-occupied-link" data-key="${escapeHtml(row.name)}" title="点击查看已占用单据明细">${format_rr_yuan(occAmt)} (${(row.occupancies || []).length}单)</span>`
                : format_rr_yuan(0);
            const splitVal = get_row_requested_amount(row);
            const splitInput = `<input type="number" class="ashan-quota-split-input rr-picker-split-input" data-key="${escapeHtml(row.name)}" value="${flt(splitVal).toFixed(2)}" min="0.01" max="${flt(row.available_amount).toFixed(2)}" step="0.01">`;
            if (mode === "item") {
                const qtyText = (window.AshanUI && typeof AshanUI.formatMoney === "function")
                    ? AshanUI.formatMoney(Number(row.qty) || 0, false)
                    : flt(row.qty, 2).toFixed(2);
                return `<tr class="rr-picker-row ${selected ? "is-selected" : ""}" data-key="${escapeHtml(row.name)}"><td>${check}</td><td>${escapeHtml(row.posting_date || "")}</td><td>${escapeHtml(row.bill_no || row.source_pi)}</td><td>${escapeHtml(row.bill_date || "")}</td><td>${escapeHtml(row.supplier || "")}</td><td>${escapeHtml(row.item_name || "")}</td><td class="rr-picker-item-summary">${escapeHtml(row.description || "")}</td><td class="rr-picker-amount">${qtyText}</td><td>${escapeHtml(row.uom || "")}</td><td class="rr-picker-amount">${format_rr_yuan(row.grand_total)}</td><td class="rr-picker-amount">${occHtml}</td><td class="rr-picker-amount">${format_rr_yuan(row.available_amount)}</td><td class="rr-picker-amount">${splitInput}</td></tr>`;
            }
            return `<tr class="rr-picker-row ${selected ? "is-selected" : ""}" data-key="${escapeHtml(row.name)}"><td>${check}</td><td>${escapeHtml(row.posting_date || "")}</td><td>${escapeHtml(row.bill_no || row.name)}</td><td>${escapeHtml(row.bill_date || "")}</td><td>${escapeHtml(row.custom_invoice_type || "")}</td><td>${escapeHtml(row.supplier || "")}</td><td class="rr-picker-item-summary">${escapeHtml(row.item_summary || "—")}</td><td class="rr-picker-amount">${format_rr_yuan(row.grand_total)}</td><td class="rr-picker-amount">${occHtml}</td><td class="rr-picker-amount">${format_rr_yuan(row.available_amount)}</td><td class="rr-picker-amount">${splitInput}</td></tr>`;
        }

        function render_summary() {
            let amount = 0;
            if (mode === "invoice") {
                rows.forEach((row) => {
                    if (is_row_fully_selected(row)) {
                        amount += Number(get_row_requested_amount(row)) || 0;
                    }
                });
            } else {
                amount = [...pendingSources.values()].reduce((total, value) => total + value, 0);
            }
            $root.find(".rr-picker-count").text(pendingSources.size);
            $root.find(".rr-picker-total").text(format_rr_yuan(amount));
        }

        function get_requested_amounts_payload() {
            const payload = {};
            if (mode === "invoice") {
                rows.forEach((row) => {
                    if (is_row_fully_selected(row)) {
                        payload[row.name] = Number(get_row_requested_amount(row)) || 0;
                    }
                });
            } else {
                pendingSources.forEach((amt, itemName) => {
                    payload[itemName] = Number(amt) || 0;
                });
            }
            return payload;
        }

        refresh_rows();
        dialog._get_requested_amounts_payload = get_requested_amounts_payload;
    }

    function import_selected_sources(frm, pendingSources, confirmedImportedSources, dialog) {
        const sourceItemNames = [...pendingSources.keys()];
        if (!sourceItemNames.length) {
            frappe.show_alert({ message: __("请选择至少一项可导入来源。"), indicator: "orange" }, 4);
            return;
        }
        const isNew = frm.is_new();
        const existingSources = (frm.doc.invoice_items || []).map((row) => row.source_pi_item).filter(Boolean);
        const requestedAmounts = typeof dialog._get_requested_amounts_payload === "function"
            ? dialog._get_requested_amounts_payload()
            : {};
        frappe.call({
            method: isNew ? PREVIEW_METHOD : IMPORT_METHOD,
            args: {
                ...(isNew ? {
                    company: frm.doc.company,
                    excluded_purchase_invoice_item_names: existingSources,
                } : { reimbursement_request_name: frm.doc.name }),
                purchase_invoice_item_names: sourceItemNames,
                requested_amounts: requestedAmounts,
            },
            freeze: true,
            freeze_message: __("正在核验并导入来源明细…"),
            callback(response) {
                const result = response.message || {};
                const importedSources = result.imported_source_items || (result.items || []).map((item) => item.source_pi_item);
                importedSources.forEach((name) => {
                    pendingSources.delete(name);
                    confirmedImportedSources.add(name);
                });
                if (isNew) {
                    const importedItems = result.items || [];
                    if (importedItems.length) remove_empty_invoice_item_rows(frm);
                    importedItems.forEach((item) => frm.add_child("invoice_items", item));
                    frm.refresh_field("invoice_items");
                    lock_source_line_remarks(frm);
                    recompute_totals_from_items(frm);
                    dialog.hide();
                    add_unpaid_invoice_action(frm);
                } else {
                    Promise.resolve(frm.reload_doc()).then(() => {
                        lock_source_line_remarks(frm);
                        add_unpaid_invoice_action(frm);
                    });
                    dialog.hide();
                }
                frappe.show_alert({
                    message: __("已导入 {0} 行，可报销合计 {1}。", [result.imported_count || 0, format_rr_yuan(result.imported_amount || 0)]),
                    indicator: "green",
                }, 6);
            },
            error(err) {
                if (window.AshanUI && typeof AshanUI.tryShowQuotaErrorModal === "function") {
                    AshanUI.tryShowQuotaErrorModal(err);
                }
            },
        });
    }

    function remove_empty_invoice_item_rows(frm) {
        const rows = frm.doc.invoice_items || [];
        const keptRows = rows.filter((row) => !is_empty_invoice_item_row(row));
        if (keptRows.length !== rows.length) frm.doc.invoice_items = keptRows;
    }

    function is_empty_invoice_item_row(row) {
        return !row.source_pi_item
            && !row.source_pi
            && !row.item_name
            && !row.description
            && !row.invoice_no
            && !row.supplier
            && !row.custom_line_remark
            && !Number(row.rate)
            && !Number(row.amount);
    }

    function load_mode() {
        try {
            const mode = window.localStorage.getItem(MODE_STORAGE_KEY);
            return mode === "item" ? "item" : "invoice";
        } catch (error) {
            return "invoice";
        }
    }

    function save_mode(mode) {
        try {
            window.localStorage.setItem(MODE_STORAGE_KEY, mode);
        } catch (error) {
            // Mode preference is only an enhancement; private browsing may reject storage.
        }
    }

    function format_rr_yuan(value) {
        const num = Number(value) || 0;
        if (window.AshanUI && typeof AshanUI.formatMoney === "function") {
            return AshanUI.formatMoney(num, false, "元");
        }
        return `${flt(num, 2).toFixed(2)} 元`;
    }

    function escapeHtml(value) {
        if (window.AshanUI && typeof AshanUI.escapeHtml === "function") {
            return AshanUI.escapeHtml(value);
        }
        return $("<div>").text(value == null ? "" : String(value)).html();
    }

    function add_quick_pay_action(frm) {
        if (!frm || frm.doctype !== "Reimbursement Request" || !frm.page) return;
        const isPaid = frm.doc.payment_status === "Paid" || frm.doc.payment_status === "已付款" || flt(frm.doc.outstanding_amount) <= 0.0001;
        if (frm.doc.docstatus !== 1 || isPaid || !frm.doc.company) return;

        const group_label = __("创建付款（快捷）");
        frm.remove_custom_button(group_label);

        frappe.call({
            method: "ashan_cn_procurement.reimbursement.api.get_quick_pay_accounts",
            args: { company: frm.doc.company },
            callback(r) {
                const accounts = (r.message || {}).accounts || [];
                if (!accounts.length) return;

                accounts.forEach((acc) => {
                    frm.add_custom_button(
                        acc.label,
                        () => execute_quick_pay(frm, acc),
                        group_label
                    );
                });

                window.requestAnimationFrame(() => {
                    const $groupBtn = frm.page.wrapper.find(`.custom-actions .btn-group:contains("${group_label}")`).find(".btn");
                    if ($groupBtn && $groupBtn.length) {
                        $groupBtn.addClass("btn-primary");
                    }
                });
            },
        });
    }

    function execute_quick_pay(frm, acc) {
        frappe.confirm(
            __(
                "将按报销明细金额自动创建付款单并提交。<br><br>" +
                "所属公司：<b>{0}</b><br>" +
                "出资账户：<b>{1}</b><br><br>" +
                "是否确认执行付款？",
                [frm.doc.company, acc.label]
            ),
            () => {
                frappe.call({
                    method: "ashan_cn_procurement.reimbursement.api.quick_pay_submit",
                    args: {
                        doc_name: frm.doc.name,
                        paid_from_account: acc.paid_from_account,
                    },
                    freeze: true,
                    freeze_message: __("正在创建并提交付款单…"),
                    callback(r) {
                        const res = r.message || {};
                        if (res.status === "success") {
                            frappe.show_alert({
                                message: __("付款成功！已生成付款单：{0}", [(res.payment_entries || []).join(", ")]),
                                indicator: "green",
                            }, 8);
                            window.AshanUI?.refreshSidebarBadges?.();
                            frm.reload_doc();
                        } else if (res.status === "partial") {
                            frappe.show_alert({
                                message: __("部分成功：{0}", [(res.payment_entries || []).join(", ")]),
                                indicator: "orange",
                            }, 8);
                            window.AshanUI?.refreshSidebarBadges?.();
                            frm.reload_doc();
                        } else {
                            frappe.msgprint({
                                title: __("付款失败"),
                                indicator: "red",
                                message: (res.errors || []).join("<br>") || __("未知错误"),
                            });
                        }
                    },
                });
            }
        );
    }
})();
