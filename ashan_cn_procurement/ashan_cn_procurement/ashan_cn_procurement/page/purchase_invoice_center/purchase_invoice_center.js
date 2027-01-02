// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.pages["purchase-invoice-center"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("采购发票"),
        single_column: true,
    });
    $(page.wrapper).find(".page-head").hide();
    wrapper.purchase_invoice_center = new PurchaseInvoiceCenter(page);
    wrapper.purchase_invoice_center._skipInitialShow = true;
};

frappe.pages["purchase-invoice-center"].on_page_show = function (wrapper) {
    if (wrapper.purchase_invoice_center) {
        wrapper.purchase_invoice_center.show();
    }
};

frappe.pages["purchase-invoice-center"].on_page_hide = function (wrapper) {
    if (wrapper.purchase_invoice_center) {
        wrapper.purchase_invoice_center.destroy();
    }
};

const PIC_API = {
    list: "ashan_cn_procurement.ashan_cn_procurement.page.purchase_invoice_center.purchase_invoice_center.get_monthly_purchase_invoices",
    exportExcel: "/api/method/ashan_cn_procurement.ashan_cn_procurement.page.purchase_invoice_center.purchase_invoice_center.export_monthly_purchase_invoices_excel",
};

class PurchaseInvoiceCenter {
    constructor(page) {
        this.page = page;
        const todayStr = (window.AshanWorkContext && AshanWorkContext.getWorkDate && AshanWorkContext.getWorkDate()) || frappe.datetime.get_today();
        this.active_company = (window.AshanWorkContext && AshanWorkContext.getCompany && AshanWorkContext.getCompany()) || "All";
        this.period_month = String(todayStr).slice(0, 7);
        this.end_month = this.period_month;
        this.is_range = false;
        this.settlement_scope = "settled";
        this.purchase_mode = "all";
        this.payment_mode = "all";
        this.filters = {
            supplier: "",
            search_text: "",
        };
        this.kpis = {};
        this.totals = {};
        this.rows = [];
        this._rowMap = new Map();
        this.selected_pis = new Set();
        this._periodSelector = null;
        this._tableRuntime = null;
        this._skipInitialShow = false;
        this._isLoading = false;
        this._searchTimer = null;

        this.init_dom();
        this.mount_period_selector();
        this.bind_events();
        this.load_data();
    }

    show() {
        if (!this._periodSelector) {
            this.mount_period_selector();
        }
        this.bind_events();
        this.sync_scrollbars();
        const globalComp = (window.AshanWorkContext && AshanWorkContext.getCompany && AshanWorkContext.getCompany()) || "All";
        const compChanged = this.active_company !== globalComp;
        if (compChanged) {
            this.active_company = globalComp;
        }
        if (this._skipInitialShow) {
            this._skipInitialShow = false;
            if (!compChanged) return;
        }
        this.load_data();
    }

    destroy() {
        if (this._searchTimer) {
            clearTimeout(this._searchTimer);
            this._searchTimer = null;
        }
        if (this._periodSelector && typeof this._periodSelector.destroy === "function") {
            this._periodSelector.destroy();
            this._periodSelector = null;
        }
        if (this.$wrapper) {
            this.$wrapper.off(".purchase_invoice_center");
            this.$wrapper.find("#pic-table-head, #tbody-monthly-pi").off(".purchase_invoice_center");
        }
        this._activeRequest = null;
        this._loadedFilters = null;
        this._isLoading = false;
        if (this._tableRuntime && typeof this._tableRuntime.destroy === "function") {
            this._tableRuntime.destroy();
        }
        if (window.AshanUI && typeof AshanUI.cleanupScopedListeners === "function") {
            AshanUI.cleanupScopedListeners(this.page && this.page.wrapper, "purchase_invoice_center");
        }
    }

    fmtMoney(val) {
        return AshanUI.formatMoney(val);
    }

    init_dom() {
        this.page.main.empty();
        this.$wrapper = $(`
            <div class="picker-page-container pic-center-wrapper">
                <div class="pic-controls pic-header">
                    <div class="picker-title-group">
                        <h2>
                            <span>采购发票</span>
                        </h2>
                    </div>
                    <div class="pic-top-context-group">
                        <div class="ashan-period-mount" id="pic-period-selector-mount"></div>
                    </div>
                    <div class="picker-btn-group">
                        <button type="button" class="picker-btn-secondary" id="pic-btn-native-list">标准列表</button>
                        <button type="button" class="picker-btn-secondary" id="pic-btn-print-list">打印清单</button>
                        <button type="button" class="picker-btn-secondary" id="pic-btn-export-excel">导出 Excel</button>
                        <button type="button" class="picker-btn-primary ashan-hidden" id="pic-btn-batch-settle">生成整算单 (<span id="pic-selected-cnt">0</span>)</button>
                    </div>
                </div>

                <div class="pic-controls pic-filters" id="pic-filter-bar">
                    <div class="picker-filter-group">

                        <div class="picker-status-btn-group" id="pic-scope-btn-group" role="group" aria-label="整算范围">
                            <button type="button" class="picker-status-btn active" data-scope="settled">
                                <span>已关联整算</span>
                                <span class="ashan-btn-count-badge" id="pic-count-settled">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-scope="unsettled">
                                <span>待整算</span>
                                <span class="ashan-btn-count-badge is-amber" id="pic-count-unsettled">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-scope="all">
                                <span>全部</span>
                                <span class="ashan-btn-count-badge" id="pic-count-all">0</span>
                            </button>
                        </div>
                    </div>
                    <div class="picker-filter-group pic-filter-search-group">
                        <input type="text" class="picker-filter-input pic-search-input" id="pic-filter-search" aria-label="搜索单号、供应商或发票项目" placeholder="单号、供应商或发票项目" />
                    </div>
                    <details id="pic-more">
                        <summary>更多筛选</summary>
                        <div class="pic-controls">
                    <div class="picker-filter-group">
                        <label>购买方式</label>
                        <div class="picker-status-btn-group" id="pic-purchase-mode-group">
                            <button type="button" class="picker-status-btn active" data-pmode="all">全部</button>
                            <button type="button" class="picker-status-btn" data-pmode="报销">报销</button>
                            <button type="button" class="picker-status-btn" data-pmode="现金">现金</button>
                            <button type="button" class="picker-status-btn" data-pmode="电汇">电汇</button>
                        </div>
                    </div>
                    <div class="picker-filter-group">
                        <label>付款</label>
                        <div class="picker-status-btn-group" id="pic-payment-mode-group">
                            <button type="button" class="picker-status-btn active" data-paymode="all">全部</button>
                            <button type="button" class="picker-status-btn" data-paymode="现金">现金</button>
                            <button type="button" class="picker-status-btn" data-paymode="电汇">电汇</button>
                            <button type="button" class="picker-status-btn" data-paymode="有未付余额">有未付余额</button>
                        </div>
                    </div>
                        </div>
                    </details>
                    <div class="picker-filter-group pic-filter-actions">
                        <button type="button" class="picker-btn-secondary" id="pic-btn-reset">重置</button>
                        <button type="button" class="picker-btn-secondary" id="pic-btn-refresh">刷新</button>
                    </div>
                </div>

                <div class="pic-controls pic-summary">
                    <div class="pic-controls">
                        <span>账期: <strong class="picker-summary-highlight" id="pic-period-display">${frappe.utils.escape_html(this.period_month)}</strong></span>
                        <span>共 <strong class="picker-summary-highlight" id="pic-total-cnt">0</strong> 张</span>
                        <span>不含税金额: <strong class="picker-summary-highlight" id="pic-sum-amt">¥ 0.00</strong></span>
                        <span>税额: <strong class="picker-summary-highlight" id="pic-sum-tax">¥ 0.00</strong></span>
                        <span>价税合计: <strong class="picker-summary-highlight" id="pic-sum-grand">¥ 0.00</strong></span>
                    </div>
                </div>

                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="pic-main-scroll">
                        <table class="picker-data-table ashan-data-table pic-center-table" id="table-monthly-pi">
                            <thead id="pic-table-head"></thead>
                            <tbody id="tbody-monthly-pi">
                                <tr>
                                    <td colspan="20" class="picker-empty-box ashan-empty-cell">正在加载采购发票台账...</td>
                                </tr>
                            </tbody>
                            <tfoot id="pic-table-foot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `);
        this.page.main.append(this.$wrapper);
        const picCaps = (frappe.boot && frappe.boot.ashan_page_capabilities && frappe.boot.ashan_page_capabilities["purchase-invoice-center"]) || null;
        if (picCaps) {
            if (!picCaps.export) this.$wrapper.find("#pic-btn-export-excel").hide();
            if (!picCaps.print) this.$wrapper.find("#pic-btn-print-list").hide();
            if (!picCaps.create && !picCaps.write) this.$wrapper.find("#pic-btn-batch-settle").hide();
        }

        this.$wrapper.find("#pic-more").on("toggle", () => this.sync_scrollbars());
    }

    mount_period_selector() {
        if (this._periodSelector && typeof this._periodSelector.destroy === "function") {
            this._periodSelector.destroy();
            this._periodSelector = null;
        }
        if (!window.AshanUI || typeof AshanUI.renderPeriodSelector !== "function") return;
        const $mount = this.$wrapper.find("#pic-period-selector-mount");
        if (!$mount.length) return;
        this._periodSelector = AshanUI.renderPeriodSelector($mount, {
            period: this.period_month,
            allowRange: true,
            align: "right",
            onChange: (y, m, periodStr, rangeInfo) => {
                this.period_month = (rangeInfo && rangeInfo.startMonth) || periodStr;
                this.end_month = (rangeInfo && rangeInfo.endMonth) || this.period_month;
                this.is_range = Boolean(rangeInfo && rangeInfo.isRange);
                const label = this.is_range ? `${this.period_month}~${this.end_month}` : this.period_month;
                this.$wrapper.find("#pic-period-display").text(label);
                this.selected_pis.clear();
                this.load_data();
            },
        });
        if (this.is_range && this._periodSelector && typeof this._periodSelector.setRange === "function") {
            this._periodSelector.setRange(this.period_month, this.end_month);
        }
    }

    get_table_runtime() {
        if (this._tableRuntime) return this._tableRuntime;
        const self = this;
        this._tableRuntime = AshanUI.createTableProfileRuntime({
            name: "purchase_invoice_center",
            bottomMargin: 24,
            minHeight: 200,
            getSelectors: () => ({
                scrollEl: document.getElementById("pic-main-scroll"),
                thead: "#pic-table-head",
                tbody: "#tbody-monthly-pi",
                tfoot: "#pic-table-foot",
            }),
            getRowKey: (row) => String(row.pi_name || ""),
            getHeaderSpec: () => ({
                key: "purchase_invoice_center_v2",
                html: self.build_header_html(),
            }),
            buildRowHtml: (row) => self.build_row_html(row),
            getEmptySpec: () => ({
                key: self._listState || "empty",
                html: `<tr><td colspan="20" role="status" class="picker-empty-box ashan-empty-cell">${self._listState || "暂无匹配的采购发票"}</td></tr>`,
            }),
            getFooterSpec: (rows) => self.build_footer_spec(rows),
        });
        return this._tableRuntime;
    }

    sync_scrollbars() {
        const runtime = this.get_table_runtime();
        runtime.bindWheel();
        runtime.bindResize();
        runtime.adjustHeight();
    }

    bind_events() {
        const self = this;

        this.$wrapper.off(".purchase_invoice_center");
        const $thead = this.$wrapper.find("#pic-table-head").off(".purchase_invoice_center");
        const $tbody = this.$wrapper.find("#tbody-monthly-pi").off(".purchase_invoice_center");

        this.$wrapper.on("click.purchase_invoice_center", "#pic-scope-btn-group .picker-status-btn", function () {
            const scope = $(this).attr("data-scope") || "settled";
            self.settlement_scope = scope;
            self.selected_pis.clear();
            self.sync_filter_buttons();
            self.load_data();
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-purchase-mode-group .picker-status-btn", function () {
            self.purchase_mode = $(this).attr("data-pmode") || "all";
            self.sync_filter_buttons();
            self.load_data();
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-payment-mode-group .picker-status-btn", function () {
            self.payment_mode = $(this).attr("data-paymode") || "all";
            self.sync_filter_buttons();
            self.load_data();
        });

        this.$wrapper.on("input.purchase_invoice_center", "#pic-filter-search", function () {
            clearTimeout(self._searchTimer);
            self.filters.search_text = ($(this).val() || "").trim();
            self._searchTimer = setTimeout(() => {
                self._searchTimer = null;
                self.load_data();
            }, 280);
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-reset", () => {
            self.settlement_scope = "settled";
            self.purchase_mode = "all";
            self.payment_mode = "all";
            clearTimeout(self._searchTimer);
            self._searchTimer = null;
            self.filters.search_text = "";
            self.selected_pis.clear();
            self.$wrapper.find("#pic-filter-search").val("");
            self.sync_filter_buttons();
            self.load_data();
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-refresh", () => self.load_data());

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-native-list", () => {
            frappe.set_route("List", "Purchase Invoice");
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-export-excel", () => {
            if (!self.output_ready()) return;
            const params = new URLSearchParams(self.current_filters());
            window.open(`${PIC_API.exportExcel}?${params.toString()}`, "_blank", "noopener");
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-print-list", () => {
            self.print_filtered_invoice_list();
        });

        this.$wrapper.on("click.purchase_invoice_center", "#pic-btn-batch-settle", () => {
            if (!self.output_ready()) return;
            const names = Array.from(self.selected_pis);
            if (!names.length) {
                frappe.show_alert({ message: __("请先勾选至少一张待整算采购发票"), indicator: "orange" });
                return;
            }
            self.launch_settlement_for_pis(names);
        });

        $thead.on("change.purchase_invoice_center", "#pic-check-all", function () {
            const checked = Boolean($(this).prop("checked"));
            (self.rows || []).forEach((r) => {
                if (!r.can_settle) return;
                if (checked) self.selected_pis.add(r.pi_name);
                else self.selected_pis.delete(r.pi_name);
            });
            self.$wrapper.find("#tbody-monthly-pi .pic-row-check").each(function () {
                const piName = $(this).attr("data-pi") || "";
                $(this).prop("checked", checked && self.selected_pis.has(piName));
            });
            self.sync_selection_ui();
        });

        $tbody.on("change.purchase_invoice_center", ".pic-row-check", function (e) {
            e.stopPropagation();
            const piName = $(this).attr("data-pi") || "";
            if (!piName) return;
            if ($(this).prop("checked")) self.selected_pis.add(piName);
            else self.selected_pis.delete(piName);
            self.sync_selection_ui();
        });

        $tbody.on("click.purchase_invoice_center", ".pic-link-pi", function (e) {
            e.stopPropagation();
            const piName = $(this).attr("data-pi") || "";
            if (piName) self.open_doc_in_drawer("Purchase Invoice", piName);
        });

        $tbody.on("click.purchase_invoice_center", ".pic-link-pe", function (e) {
            e.stopPropagation();
            self.open_doc_in_drawer("Payment Entry", this.dataset.pe);
        });
        $tbody.on("click.purchase_invoice_center", ".pic-link-rr", function (e) {
            e.stopPropagation();
            const rrName = $(this).attr("data-rr") || "";
            if (rrName) self.open_doc_in_drawer("Reimbursement Request", rrName);
        });

        $tbody.on("click.purchase_invoice_center", ".pic-link-tax-pdf", function (e) {
            e.stopPropagation();
            const url = $(this).attr("data-pdf") || "";
            const title = $(this).attr("data-title") || __("发票原件 PDF");
            if (url && window.AshanUI && typeof AshanUI.openPdfPreviewDialog === "function") {
                AshanUI.openPdfPreviewDialog(url, title);
            }
        });

        $tbody.on("click.purchase_invoice_center", ".pic-btn-print-rr", function (e) {
            e.stopPropagation();
            const rrName = $(this).attr("data-rr") || "";
            if (rrName && window.AshanUI && typeof AshanUI.openReimbursementPrintPreview === "function") {
                AshanUI.openReimbursementPrintPreview(rrName);
            }
        });

        $tbody.on("click.purchase_invoice_center", ".pic-btn-settle-pi", function (e) {
            e.stopPropagation();
            const piName = $(this).attr("data-pi") || "";
            if (piName) self.launch_settlement_for_pis([piName]);
        });

        $tbody.on("click.purchase_invoice_center", "tr.pic-data-row", function (e) {
            if ($(e.target).closest("a, button, input").length) return;
            const piName = $(this).attr("data-pi") || "";
            if (piName) self.open_doc_in_drawer("Purchase Invoice", piName);
        });

        const runtime = this.get_table_runtime();
        runtime.bindResize();
        runtime.bindCompanySync({
            namespace: "purchase_invoice_center",
            onContextChange: (selectedCompany) => {
                const nextComp = selectedCompany || "All";
                if (self.active_company !== nextComp) {
                    self.active_company = nextComp;
                    self.selected_pis.clear();
                    self.load_data();
                }
            },
        });
    }

    sync_filter_buttons() {
        const extra = [this.payment_mode, this.purchase_mode].filter(mode => mode !== "all").length;
        this.$wrapper.find("#pic-more summary").text(extra ? `更多筛选（${extra}）` : "更多筛选");
        this.$wrapper.find("#pic-scope-btn-group .picker-status-btn").removeClass("active");
        this.$wrapper.find(`#pic-scope-btn-group .picker-status-btn[data-scope="${this.settlement_scope}"]`).addClass("active");

        this.$wrapper.find("#pic-purchase-mode-group .picker-status-btn").removeClass("active");
        this.$wrapper.find(`#pic-purchase-mode-group .picker-status-btn[data-pmode="${this.purchase_mode}"]`).addClass("active");

        this.$wrapper.find("#pic-payment-mode-group .picker-status-btn").removeClass("active");
        this.$wrapper.find(`#pic-payment-mode-group .picker-status-btn[data-paymode="${this.payment_mode}"]`).addClass("active");
    }

    sync_selection_ui() {
        const cnt = this.selected_pis.size;
        this.$wrapper.find("#pic-selected-cnt").text(cnt);
        this.$wrapper.find("#pic-btn-batch-settle").toggleClass("ashan-hidden", cnt === 0);
        const settleable = (this.rows || []).filter((r) => Boolean(r.can_settle));
        const allChecked = settleable.length > 0 && settleable.every((r) => this.selected_pis.has(r.pi_name));
        const $check = this.$wrapper.find("#pic-table-head #pic-check-all");
        $check.prop("checked", allChecked);
        $check.prop("disabled", !settleable.length);
        $check.prop("indeterminate", cnt > 0 && !allChecked);
    }

    current_filters() {
        return {
            company: this.active_company && this.active_company !== "All" ? this.active_company : "",
            period_month: this.period_month,
            end_month: this.is_range ? this.end_month : this.period_month,
            settlement_scope: this.settlement_scope,
            purchase_mode: this.purchase_mode,
            payment_mode: this.payment_mode,
            search_text: this.filters.search_text || "",
        };
    }

    output_ready() {
        if (this._isLoading || this._loadedFilters !== JSON.stringify(this.current_filters())) {
            frappe.show_alert({ message: __("请等待当前筛选结果加载完成，加载失败请刷新。"), indicator: "orange" });
            return false;
        }
        return true;
    }

    load_data() {
        const self = this;
        const $refreshBtn = this.$wrapper.find("#pic-btn-refresh");
        this._listState = "加载中…";
        this.selected_pis.clear();
        this._rowMap.clear();
        this.rows = [];
        this.totals = {};
        this.$wrapper.find("#pic-count-all, #pic-count-settled, #pic-count-unsettled, #pic-total-cnt, #pic-sum-amt, #pic-sum-tax, #pic-sum-grand").text("—");
        this.get_table_runtime().render([]);
        this.sync_selection_ui();
        if (this._isLoading) return;
        clearTimeout(this._searchTimer);
        this._searchTimer = null;
        const args = this.current_filters();
        const key = JSON.stringify(args);
        this._activeRequest = args;
        this._loadedFilters = null;
        this._isLoading = true;
        $refreshBtn.prop("disabled", true);
        const accept = () => {
            if (self._activeRequest !== args) return false;
            self._activeRequest = null;
            self._isLoading = false;
            $refreshBtn.prop("disabled", false);
            if (key === JSON.stringify(self.current_filters())) return true;
            self.load_data();
            return false;
        };
        frappe.call({
            method: PIC_API.list,
            args,
            callback: (r) => {
                if (!accept()) return;
                const payload = r?.message;
                if (!Array.isArray(payload?.rows)) {
                    self._listState = "加载失败，请刷新";
                    self.get_table_runtime().render([]);
                    return;
                }
                self._listState = "";
                if (payload.period_month !== args.period_month || (payload.end_month || payload.period_month) !== args.end_month ||
                    payload.rows.some(row => args.company && row.company !== args.company)) {
                    self._listState = "单据范围不一致，请刷新";
                    self.get_table_runtime().render([]);
                    return;
                }
                self._loadedFilters = key;
                self._loadedPeriod = payload.is_range ? `${payload.period_month} 至 ${payload.end_month}` : payload.period_month;
                self.$wrapper.find("#pic-period-display").text(self._loadedPeriod);
                self.kpis = payload.kpis || {};
                self.totals = payload.totals || {};
                self.rows = Array.isArray(payload.rows) ? payload.rows : [];
                self._rowMap.clear();
                self.rows.forEach((row) => self._rowMap.set(row.pi_name, row));

                // Prune stale selections that are no longer present or settleable in the live dataset
                const liveNames = new Set(
                    self.rows.filter((row) => Boolean(row.can_settle) && row.pi_name).map((row) => row.pi_name)
                );
                self.selected_pis.forEach((piName) => {
                    if (!liveNames.has(piName)) {
                        self.selected_pis.delete(piName);
                    }
                });

                self.$wrapper.find("#pic-count-settled").text(cint(self.kpis.settled_count || 0));
                self.$wrapper.find("#pic-count-unsettled").text(cint(self.kpis.unsettled_count || 0));
                self.$wrapper.find("#pic-count-all").text(cint(self.kpis.all_count || 0));
                self.$wrapper.find("#pic-total-cnt").text(cint(self.totals.count || 0));
                self.$wrapper.find("#pic-sum-amt").text(self.fmtMoney(self.totals.amount || 0));
                self.$wrapper.find("#pic-sum-tax").text(self.fmtMoney(self.totals.tax_amount || 0));
                self.$wrapper.find("#pic-sum-grand").text(self.fmtMoney(self.totals.grand_total || 0));

                self.sync_filter_buttons();
                self.get_table_runtime().render(self.rows);
                self.sync_selection_ui();
            },
            error: () => {
                if (!accept()) return;
                self._listState = "加载失败，请刷新";
                self.get_table_runtime().render([]);
            },
        });
    }

    build_header_html() {
        return `
            <tr>
                <th class="picker-col-sticky-2 col-w-check"><input type="checkbox" id="pic-check-all" title="全选当前待整算发票" /></th>
                <th class="picker-col-sticky-1 col-w-seq">#</th>
                <th class="picker-col-company-sticky col-w-docname pic-col-invno">采购发票号</th>
                <th class="col-w-company-short">公司</th>
                <th class="col-w-invoice-no">发票号码</th>
                <th class="col-w-status">整算状态</th>
                <th class="col-w-total ashan-th-right">未付余额</th>
                <th class="col-w-linked-doc">关联付款单</th>
                <th class="col-w-date">发票日期</th>
                <th class="col-w-date">单据日期</th>
                <th class="col-w-supplier">供应商</th>
                <th class="col-w-tax-inv-type">发票类型</th>
                <th class="col-w-fluid">发票项目</th>
                <th class="col-w-money ashan-th-right">金额</th>
                <th class="col-w-tax-amount ashan-th-right">税额</th>
                <th class="col-w-amount ashan-th-right">合计</th>
                <th class="col-w-biz-mode">购买方式</th>
                <th class="col-w-biz-mode">支付方式</th>
                <th class="col-w-linked-doc">关联整算单</th>
                <th class="col-w-action">操作</th>
            </tr>
        `;
    }

    build_row_html(row) {
        const esc = frappe.utils.escape_html;
        const compHtml = row.company && AshanUI.formatCompanyShort
            ? AshanUI.formatCompanyShort(row.company).html
            : esc(row.company || "-");
        const statusCls = row.requires_finance_review ? "ashan-status-amber" : row.has_submitted_rr
            ? "ashan-status-green"
            : (row.is_settled
                ? "ashan-status-amber"
                : (row.is_overclaimed ? "ashan-status-red" : "ashan-status-gray ashan-status-slate"));
        const piNoHtml = `<button type="button" class="pic-link-pi font-mono" data-pi="${esc(row.pi_name)}" title="点击打开采购发票详情">${esc(row.pi_name)}</button>`;
        let billNoHtml;
        if (row.invoice_pdf) {
            billNoHtml = `<button type="button" class="pic-link-tax-pdf font-mono" data-pdf="${esc(row.invoice_pdf)}" data-title="发票原件 · ${esc(row.bill_no)}" title="点击预览发票PDF原件">${esc(row.bill_no)}</button>`;
        } else if (row.bill_no === "无发票" || row.bill_no === "-") {
            billNoHtml = `<span class="pic-muted-text">${esc(row.bill_no)}</span>`;
        } else {
            billNoHtml = `<span class="font-mono">${esc(row.bill_no)}</span>`;
        }
        const invTypeHtml = row.invoice_type === "无发票"
            ? '<span class="pic-muted-text">无发票</span>'
            : esc(row.invoice_type || "-");
        const rrLinksHtml = (row.linked_rr_names || []).length
            ? row.linked_rr_names.map((rr) => `<button type="button" class="pic-link-rr font-mono" data-rr="${esc(rr)}">${esc(rr)}</button>`).join(" ")
            : '<span class="pic-muted-text">-</span>';
        const paymentLinks = (row.linked_pe_names || []).map(name =>
            `<button type="button" class="btn btn-link pic-link-pe font-mono" data-pe="${esc(name)}">${esc(name)}</button>`
        ).join(" ");
        const balance = row.outstanding_amount == null ? "—" : (row.currency === "CNY"
            ? this.fmtMoney(row.outstanding_amount)
            : esc(frappe.format(row.outstanding_amount, { fieldtype: "Currency", options: "currency" }, {}, row)));
        const chkHtml = row.can_settle
            ? `<input type="checkbox" class="pic-row-check" data-pi="${esc(row.pi_name)}" ${this.selected_pis.has(row.pi_name) ? "checked" : ""} />`
            : "";

        const actionBtns = [];
        if (row.primary_rr_name) {
            actionBtns.push(`<button type="button" class="btn btn-xs btn-default pic-btn-print-rr" data-rr="${esc(row.primary_rr_name)}">打印整算</button>`);
        } else if (row.can_settle) {
            actionBtns.push(`<button type="button" class="btn btn-xs btn-default pic-btn-settle-pi" data-pi="${esc(row.pi_name)}">发起整算</button>`);
        }
        const supplierName = String(row.supplier_name || "-");

        return `
            <tr class="pic-data-row" data-pi="${esc(row.pi_name)}">
                <td class="picker-col-sticky-2 col-w-check ashan-cell-center">${chkHtml}</td>
                <td class="picker-col-sticky-1 col-w-seq ashan-cell-center">${row.seq}</td>
                <td class="picker-col-company-sticky col-w-docname pic-col-invno">${piNoHtml}
                    <small class="pic-mobile-balance">${row.requires_finance_review ? "待财务核对<br>" : ""}未付 ${balance}</small></td>
                <td class="col-w-company-short ashan-cell-center">${compHtml}</td>
                <td class="col-w-invoice-no">${billNoHtml}</td>
                <td class="col-w-status ashan-cell-center"><span class="ashan-status-badge ${statusCls}">${esc(row.settlement_status_label)}</span></td>
                <td class="col-w-total ashan-money-cell ashan-fw-700">${balance}</td>
                <td class="col-w-linked-doc">${paymentLinks || "—"}</td>
                <td class="col-w-date ashan-cell-center">${esc(row.bill_date || "-")}</td>
                <td class="col-w-date ashan-cell-center">${esc(row.posting_date || "-")}</td>
                <td class="col-w-supplier"><div class="ashan-compact-cell-primary" title="${esc(supplierName)}" aria-label="${esc(supplierName)}">${esc(supplierName)}</div></td>
                <td class="col-w-tax-inv-type ashan-cell-center">${invTypeHtml}</td>
                <td class="col-w-fluid"><div class="ashan-compact-cell-primary">${esc(row.item_summary || "-")}</div></td>
                <td class="col-w-money ashan-money-cell">${this.fmtMoney(row.amount)}</td>
                <td class="col-w-tax-amount ashan-money-cell">${this.fmtMoney(row.tax_amount)}</td>
                <td class="col-w-amount ashan-money-cell ashan-fw-700">${this.fmtMoney(row.grand_total)}</td>
                <td class="col-w-biz-mode ashan-cell-center">${esc(row.purchase_mode || "-")}</td>
                <td class="col-w-biz-mode ashan-cell-center">${esc(row.payment_mode || "-")}</td>
                <td class="col-w-linked-doc">${rrLinksHtml}</td>
                <td class="col-w-action ashan-cell-center"><div class="pic-row-actions">${actionBtns.join("")}</div></td>
            </tr>
        `;
    }

    build_footer_spec(rows) {
        if (!rows || !rows.length) {
            return { key: "empty", html: "" };
        }
        const t = this.totals || {};
        const key = `${rows.length}|${t.amount}|${t.tax_amount}|${t.grand_total}`;
        return {
            key,
            html: `
                <tr>
                    <td class="picker-col-sticky-2 col-w-check ashan-cell-center"></td>
                    <td class="picker-col-sticky-1 col-w-seq ashan-cell-center">—</td>
                    <td class="picker-col-company-sticky col-w-docname pic-col-invno ashan-fw-700">合计 · 共 ${rows.length} 张</td>
                    <td colspan="10"></td>
                    <td class="ashan-money-cell">${this.fmtMoney(t.amount)}</td>
                    <td class="ashan-money-cell">${this.fmtMoney(t.tax_amount)}</td>
                    <td class="ashan-money-cell ashan-fw-700">${this.fmtMoney(t.grand_total)}</td>
                    <td colspan="4"></td>
                </tr>
            `,
        };
    }

    open_doc_in_drawer(doctype, name, navStack = []) {
        if (!doctype || !name) return;
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack,
            onAfterMutate: () => this.load_data(),
            onNavigate: (nextDt, nextName, nextStack) => this.open_doc_in_drawer(nextDt, nextName, nextStack),
        });
    }

    launch_settlement_for_pis(piNames) {
        if (!this.output_ready()) return;
        const picked = (piNames || []).map((x) => String(x || "").trim()).filter(Boolean);
        if (!picked.length || picked.some(name => !this._rowMap.get(name)?.can_settle)) return;
        const comps = new Set(picked.map((n) => (this._rowMap.get(n) || {}).company).filter(Boolean));
        if (comps.size > 1) {
            frappe.msgprint(__("一次仅支持为同一家公司的待整算采购发票生成整算单，请按公司分别勾选。"));
            return;
        }
        const targetCompany = Array.from(comps)[0] || ((this.active_company && this.active_company !== "All") ? this.active_company : "");
        try {
            window.sessionStorage.setItem("ashan_pending_reimbursement_prefill", JSON.stringify({
                action: "create_from_purchase_invoices",
                company: targetCompany,
                purchase_invoice_names: picked,
                ts: Date.now(),
            }));
        } catch (e) { /* ignore storage errors */ }
        frappe.route_options = null;
        frappe.set_route("reimbursement-picker");
    }

    print_filtered_invoice_list() {
        if (!this.output_ready()) return;
        const rows = this.rows || [];
        if (!rows.length) {
            frappe.show_alert({ message: __("当前列表为空，无需打印"), indicator: "orange" });
            return;
        }
        const t = this.totals;
        const filters = this.current_filters();
        const amounts = ["amount", "tax_amount", "grand_total"];
        const valid = value => value != null && String(value).trim() !== "" && Number.isFinite(Number(value));
        if (!this._loadedPeriod || Number(t?.count) !== rows.length ||
            rows.some(row => !row.company || !row.pi_name || (filters.company && row.company !== filters.company)) ||
            new Set(rows.map(row => row.pi_name)).size !== rows.length ||
            amounts.some(field => !valid(t[field]) || rows.some(row => !valid(row[field])) ||
                rows.reduce((sum, row) => sum + Math.round(Number(row[field]) * 100), 0) !== Math.round(Number(t[field]) * 100))) {
            frappe.msgprint(__("发票范围、张数或金额与当前汇总不一致，请刷新后核对。"));
            return;
        }
        if (rows.some(row => row.currency !== "CNY")) {
            frappe.msgprint(__("清单包含非人民币或币种不明的发票，请按原单币种核对。"));
            return;
        }
        const esc = frappe.utils.escape_html;
        const scope = { settled: "已关联整算", unsettled: "待整算", all: "全部" }[filters.settlement_scope];
        const labels = [filters.company || "授权范围内的公司", scope,
            filters.purchase_mode === "all" ? "" : filters.purchase_mode,
            filters.payment_mode === "all" ? "" : filters.payment_mode,
            filters.search_text ? `搜索“${filters.search_text}”` : ""].filter(Boolean).join(" · ");
        AshanUI.printExcelPayload({
            css: `
                @page { size: A4 landscape; margin: 10mm; }
                table { width: 100%; border-collapse: collapse; font-size: 8pt; }
                th, td { border: 1px solid; padding: 0.4em; overflow-wrap: anywhere; }
                .num { font-variant-numeric: tabular-nums; text-align: right; white-space: nowrap; }
                .details { width: 18%; }
                .meta { text-align: left; border: 0; padding: 0 0 1em; font-weight: normal; }
                h2 { margin: 0 0 0.5em; }
                tr { break-inside: avoid; }
                .total { font-weight: bold; }
            `,
            html: `<table><thead>
                <tr><th class="meta" colspan="10">
                    <h2>${esc(this._loadedPeriod)} 采购发票清单</h2>
                    ${esc(labels)} · 共 ${rows.length} 张 · ${esc(frappe.session.user_fullname || frappe.session.user)} · ${esc(frappe.datetime.now_datetime())}
                </th></tr>
                <tr><th>序号</th><th class="details">采购发票号 / 发票号码</th><th>发票日期 / 类型</th>
                    <th class="details">所属公司 / 供应商</th><th class="details">发票项目</th>
                    <th>金额</th><th>税额</th><th>合计</th><th>购买 / 支付方式</th><th>整算状态 / 单号</th></tr>
                </thead><tbody>${rows.map((row, index) => `<tr>
                    <td>${index + 1}</td><td>${esc(row.pi_name)}<br>${esc(row.bill_no || "—")}</td>
                    <td>${esc(row.bill_date || "—")}<br>${esc(row.invoice_type || "—")}</td>
                    <td>${esc(row.company)}<br>${esc(row.supplier_name || "—")}</td><td>${esc(row.item_summary || "—")}</td>
                    ${amounts.map(field => `<td class="num">${this.fmtMoney(row[field])}</td>`).join("")}
                    <td>${esc(row.purchase_mode || "—")}<br>${esc(row.payment_mode || "—")}</td>
                    <td>${esc(row.settlement_status_label || "—")}<br>${esc((row.linked_rr_names || []).join("、") || "—")}</td>
                </tr>`).join("")}
                <tr class="total"><th colspan="5">清单合计（共 ${rows.length} 张）</th>
                    ${amounts.map(field => `<td class="num">${this.fmtMoney(t[field])}</td>`).join("")}<td colspan="2"></td>
                </tr></tbody></table>`,
        }, `${this._loadedPeriod} 采购发票清单`);
    }
}
