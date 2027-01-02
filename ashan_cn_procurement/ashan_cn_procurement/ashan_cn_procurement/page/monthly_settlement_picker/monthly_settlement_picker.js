// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.pages["monthly-settlement-picker"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("月结补录"),
        single_column: true,
    });

    $(page.wrapper).find(".page-head").hide();
    wrapper.monthly_picker = new MonthlySettlementPicker(page);
    wrapper.monthly_picker._skipInitialShow = true;
};

frappe.pages["monthly-settlement-picker"].on_page_show = function (wrapper) {
    if (wrapper.monthly_picker) {
        if (wrapper.monthly_picker._skipInitialShow) {
            wrapper.monthly_picker._skipInitialShow = false;
            return;
        }
        if (typeof wrapper.monthly_picker.show === "function") {
            wrapper.monthly_picker.show();
        } else if (typeof wrapper.monthly_picker.refresh_all === "function") {
            wrapper.monthly_picker.refresh_all();
        }
    }
};

frappe.pages["monthly-settlement-picker"].on_page_hide = function (wrapper) {
    const picker = wrapper && wrapper.monthly_picker;
    if (picker) {
        picker._skipInitialShow = false;
        picker._table_request_id = (picker._table_request_id || 0) + 1;
        if (picker._search_timer) {
            clearTimeout(picker._search_timer);
            picker._search_timer = null;
        }
    }
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === "function") {
        window.AshanUI.cleanupScopedListeners(wrapper, "monthlyPicker");
    }
};

class MonthlySettlementPicker {
    constructor(page) {
        this.page = page;
        this.active_company = window.AshanWorkContext?.getCompany?.() || "All";
        this.companies = [];
        this.view_mode = "doc"; // doc | detail
        this.match_status = "pending"; // pending | completed | all
        this._user_selected_match_status = false;
        this.selected_items = new Set();
        this.cached_rows = [];
        this.kpis = { receipt_only: true };

        this.init();
    }

    show() {
        const globalComp = window.AshanWorkContext ? (window.AshanWorkContext.getCompany() || "All") : "";
        if (globalComp && (this.companies.some((c) => c.name === globalComp) || globalComp === "All") && this.active_company !== globalComp) {
            this.active_company = globalComp;
            this._user_selected_match_status = false;
            $(this.page.body).find("#monthly-company-select").val(globalComp);
        }
        this.refresh_all();
    }

    async init() {
        this.render_layout();
        await this.load_companies();
        this.bind_global_events();
        this.refresh_all();
    }

    render_layout() {
        const html = `
            <div class="picker-page-container" data-workbench="monthly-settlement">
                <!-- Top Header (Unified Unboxed Standard) -->
                <div class="picker-top-bar ashan-clean-title-bar">
                    <div class="picker-title-group">
                        <h2 id="monthly-page-title">月结补录</h2>
                    </div>
                </div>

                <!-- Filter Controls Bar -->
                <div class="monthly-filters" id="monthly-filter-bar">
                    <div class="picker-filter-group">
                        <label for="monthly-day">入库日期</label>
                        <input id="monthly-day" type="date" class="picker-filter-input" data-filter="posting_date">
                    </div>
                    <div class="picker-filter-group ashan-hidden" id="monthly-invoicing-filter-group">

                        <div class="picker-status-btn-group" id="monthly-status-btn-group" role="group" aria-label="开票状态">
                            <button type="button" class="picker-status-btn active" data-status="pending">待开票</button>
                            <button type="button" class="picker-status-btn" data-status="completed">已开票</button>
                            <button type="button" class="picker-status-btn" data-status="all">全部</button>
                        </div>
                    </div>
                    <div class="picker-filter-group">
                        <label for="monthly-search-supplier">月结供应商</label>
                        <input id="monthly-search-supplier" type="search" class="picker-filter-input" data-filter="supplier" placeholder="搜索供应商" />
                    </div>
                    <div class="picker-filter-group">
                        <label for="monthly-search-pr_name">入库单号</label>
                        <input id="monthly-search-pr_name" type="search" class="picker-filter-input" data-filter="pr_name" placeholder="单号" />
                    </div>
                    <div class="picker-filter-group">
                        <label for="monthly-search-item_code">物料</label>
                        <input id="monthly-search-item_code" type="search" class="picker-filter-input" data-filter="item_code" placeholder="编码或名称" />
                    </div>
                    <div class="picker-filter-group">
                        <label for="monthly-search-owner">制单人</label>
                        <input id="monthly-search-owner" type="search" class="picker-filter-input" data-filter="owner" placeholder="制单人" />
                    </div>
                    <button type="button" class="btn btn-default" id="monthly-reset" hidden>清除筛选</button>
                </div>

                <!-- Action Bar (View Switcher + Selection Summary + Primary Actions) -->
                <div class="picker-action-bar">
                    <div class="picker-summary-text">
                        <div class="picker-view-switch-group">
                            <button type="button" class="picker-view-btn active" data-mode="doc">单号视图</button>
                            <button type="button" class="picker-view-btn" data-mode="detail">明细视图</button>
                        </div>
                        <span class="monthly-selection ashan-hidden" role="status">已选 <strong id="monthly-selected-count"></strong><span id="monthly-selected-unit"></span></span>
                        <span class="monthly-selection ashan-hidden">入库金额 <strong id="monthly-selected-amount"></strong></span>
                        <span id="monthly-unbilled-summary" class="ashan-hidden">未开票金额 <strong id="monthly-selected-unbilled"></strong></span>
                    </div>
                    <div class="picker-btn-group">
                        <button type="button" class="picker-btn-secondary monthly-selection ashan-hidden" id="monthly-clear-sel-btn">清空选择</button>
                        <button type="button" class="picker-btn-secondary ashan-hidden" id="monthly-open-invoices">前往发票登记</button>
                        <button type="button" class="picker-btn-primary ashan-hidden" id="monthly-open-create-modal-btn">补录月结采购</button>
                    </div>
                </div>

                <!-- Big Wide Data Table Container (Canonical ashan-table-card Architecture) -->
                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <!-- Main Table Scroll Area -->
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="monthly-main-table-scroll">
                        <table class="picker-data-table ashan-data-table" id="monthly-data-table">
                            <thead id="monthly-table-thead"></thead>
                            <tbody id="monthly-table-tbody">
                                <tr>
                                    <td colspan="14" class="picker-empty-box ashan-empty-cell">
                                        <div class="ashan-empty-state-inner">
                                            <div class="si-empty-desc">正在加载月结单据...</div>
                                        </div>
                                    </td>
                                </tr>
                            </tbody>
                            <tfoot id="monthly-table-tfoot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;
        $(this.page.body).html(html);
        this.apply_access(null);
        if (this.view_mode === "detail") {
            this.render_detail_view();
        } else {
            this.render_doc_view();
        }
    }

    async load_companies() {
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_user_procurement_companies",
            });
            if (r.message && r.message.companies) {
                const comp_names = r.message.companies;
                this.companies = comp_names.map((name) => ({ name, company_name: name }));
                const $select = $("#monthly-company-select");
                $select.empty();
                if (this.companies.length > 1) {
                    $select.append(`<option value="All">全部公司</option>`);
                }
                this.companies.forEach((c) => {
                    $select.append(`<option value="${frappe.utils.escape_html(c.name)}">${frappe.utils.escape_html(c.company_name || c.name)}</option>`);
                });
                if (!this.companies.some((company) => company.name === this.active_company)) {
                    this.active_company = this.companies.length === 1 ? this.companies[0].name : "All";
                }
                $select.val(this.active_company);
            }
        } catch (e) {
            console.error("Failed to load companies for monthly settlement picker:", e);
        }
    }

    bind_global_events() {
        const self = this;

        this.get_table_runtime().bindCompanySync({
            namespace: "monthly",
            selectEl: "#monthly-company-select",
            onSelectCompany: (val) => {
                self.active_company = val;
                self._user_selected_match_status = false;
                self.selected_items.clear();
                self.refresh_all();
            },
            onContextChange: (selectedCompany) => {
                if (selectedCompany === self.active_company) return;
                if (selectedCompany !== "All" && !self.companies.some((company) => company.name === selectedCompany)) return;
                self.active_company = selectedCompany;
                self._user_selected_match_status = false;
                self.selected_items.clear();
                self.refresh_all();
            },
        });
        this.get_table_runtime().bindResize();

        // Filter button group
        $("#monthly-status-btn-group").on("click", ".picker-status-btn", function () {
            $(this).siblings().removeClass("active");
            $(this).addClass("active");
            self.match_status = $(this).data("status");
            self._user_selected_match_status = true;
            self.selected_items.clear();
            self.load_table_data();
        });

        const $root = $(this.page.body);
        $root.find("#monthly-reset").on("click", () => {
            $root.find("#monthly-filter-bar input").val("");
            $root.find("#monthly-reset").prop("hidden", true);
            $root.find("#monthly-day").trigger("focus");
            this.load_table_data();
        });
        $root.on("click", "#monthly-retry", () => this.refresh_all());
        // Search inputs with debounce
        $("#monthly-filter-bar").on("input change", "input[data-filter]", function () {
            self.clear_list();
            $root.find("#monthly-reset").prop("hidden", !$root.find("#monthly-filter-bar input").toArray().some(input => input.value));
            self._search_timer = setTimeout(() => {
                self.selected_items.clear();
                self.load_table_data();
            }, 300);
        });

        // View mode switch
        $(this.page.body).find(".picker-view-switch-group").on("click", ".picker-view-btn", function () {
            $(this).siblings().removeClass("active");
            $(this).addClass("active");
            self.view_mode = $(this).data("mode");
            self.selected_items.clear();
            self.load_table_data();
        });

        $(this.page.body).on("change", "#monthly-select-all-header", function () {
            self.selected_items.clear();
            if (this.checked) {
                for (const row of self.cached_rows) {
                    self.selected_items.add(self.view_mode === "detail" ? row.pri_name : row.pr_name);
                }
            }
            self.sync_checkbox_states();
            self.update_selection_summary();
        });
        $(this.page.body).find("#monthly-clear-sel-btn").on("click", function () {
            self.selected_items.clear();
            self.sync_checkbox_states();
            self.update_selection_summary();
        });

        // Checkbox change in table
        $("#monthly-table-tbody").on("change", ".picker-row-checkbox", function () {
            const key = this.dataset.key;
            $(this).closest("tr").toggleClass("row-selected", this.checked);
            if ($(this).is(":checked")) {
                self.selected_items.add(key);
            } else {
                self.selected_items.delete(key);
            }
            self.update_selection_summary();
        });

        $(this.page.body).find("#monthly-open-invoices").on("click", () => {
            if (!this.can_manage_invoicing()) return;
            const route = AshanUI.resolveProcurementRoute("pr_to_pi");
            if (route.length) frappe.set_route(...route);
        });

        // Open create modal
        $("#monthly-open-create-modal-btn").on("click", function () {
            self.open_create_monthly_receipt_modal();
        });

        // Table drill-down
        $("#monthly-table-tbody").on("click", ".picker-clickable-doc, .picker-doc-clickable-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const dt = $(this).data("doctype");
            const dn = $(this).data("name");
            if (dt && dn) {
                self.show_doc_detail_modal(dt, dn);
            }
        });

        $("#monthly-table-tbody").on("click", "tr[data-doctype][data-name]", function (e) {
            const $chkCell = $(e.target).closest("td.picker-col-sticky-2, td.picker-col-checkbox, td:has(input.picker-row-checkbox)");
            if ($chkCell.length) {
                if (!$(e.target).is("input[type='checkbox']")) {
                    const $cb = $chkCell.find("input.picker-row-checkbox");
                    if ($cb.length) {
                        $cb.prop("checked", !$cb.prop("checked")).trigger("change");
                    }
                }
                return;
            }

            if ($(e.target).closest("input, button, a, .picker-clickable-doc, .ashan-tag-badge").length) {
                return;
            }
            const dt = $(this).attr("data-doctype");
            const dn = $(this).attr("data-name");
            if (dt && dn) {
                self.show_doc_detail_modal(dt, dn);
            }
        });

        // Mousewheel-to-Horizontal Scroll
        this.bind_wheel_horizontal_scroll();
    }

    bind_wheel_horizontal_scroll() {
        this.get_table_runtime().bindWheel();
    }

    sync_top_scrollbar_width() {
        // 顶部辅助滚动条已废弃，统一使用 ashan-table-wrapper 底端滚动结构
    }

    get_current_filters() {
        const filters = {
            match_status: this.match_status,
        };
        $("#monthly-filter-bar input[data-filter]").each(function () {
            if (this.disabled) return;
            const k = $(this).data("filter");
            const v = $(this).val().trim();
            if (v) filters[k] = v;
        });
        return filters;
    }

    sync_status_btn_ui() {
        const $group = $("#monthly-status-btn-group");
        $group.find(".picker-status-btn").removeClass("active");
        $group.find(`.picker-status-btn[data-status="${this.match_status}"]`).addClass("active");
    }

    auto_adapt_default_match_status() {
        if (!this.can_manage_invoicing()) {
            this.match_status = "all";
            this.sync_status_btn_ui();
            return;
        }
        if (this._user_selected_match_status) return;
        this.match_status = this.kpis.has_pending_receipts ? "pending" : "all";
        this.sync_status_btn_ui();
    }

    apply_access(access) {
        this.kpis = {
            receipt_only: access?.receipt_only !== false,
            can_create_receipt: access?.can_create_receipt === true,
            can_invoice: access?.can_invoice === true,
            can_auto_invoice: access?.can_auto_invoice === true,
            can_auto_issue_stock: access?.can_auto_issue_stock === true,
            has_pending_receipts: access?.has_pending_receipts === true,
        };
        const restricted = this.receipt_only();
        const $page = $(this.page.body);
        const financeOnly = this.can_manage_invoicing() && !this.can_create_receipt();
        $page.find("#monthly-page-title").text(restricted && access ? "月结收货明细" : financeOnly ? "月结发票核对" : "月结补录");
        $page.find("#monthly-open-invoices").toggleClass("ashan-hidden", !this.can_manage_invoicing());
        $page.find("#monthly-open-create-modal-btn").toggleClass("ashan-hidden", !this.can_create_receipt());
        $page.find("#monthly-invoicing-filter-group").toggleClass("ashan-hidden", !this.can_manage_invoicing());
        $page.find("#monthly-search-supplier, #monthly-search-owner").prop("disabled", restricted)
            .closest(".picker-filter-group").toggleClass("ashan-hidden", restricted);
        if (restricted) $page.find("#monthly-search-supplier, #monthly-search-owner").val("");
        $page.find(".picker-view-switch-group").toggleClass("ashan-hidden", restricted);
        if (restricted && access) this.view_mode = "detail";
        $page.find(".picker-view-btn").removeClass("active").filter(`[data-mode="${this.view_mode}"]`).addClass("active");
        if (access && !this.can_manage_invoicing()) {
            this.match_status = "all";
            this._user_selected_match_status = false;
        }
    }

    show_load_error() {
        this.clear_results("加载失败");
        $(this.page.body).find("#monthly-table-tbody .picker-empty-text").append('<button type="button" class="btn btn-default" id="monthly-retry">重试</button>');
    }

    clear_results(message) {
        this.selected_items.clear();
        this.cached_rows = [];
        this.apply_access(null);
        this.render_table();
        $(this.page.body).find("#monthly-table-tbody .picker-empty-text").text(message);
    }

    async refresh_all() {
        clearTimeout(this._search_timer);
        const request = this._table_request_id = (this._table_request_id || 0) + 1;
        this.clear_results("正在加载收货信息…");
        try {
            const { message } = await frappe.call({
                method: "ashan_cn_procurement.services.monthly_settlement_service.get_monthly_settlement_overview_kpis",
                args: { company: this.active_company },
            });
            if (request !== this._table_request_id) return;
            if (!message?.can_read) return this.clear_results("暂无收货信息访问权限");
            this.apply_access(message);
            this.auto_adapt_default_match_status();
            await this.load_table_data();
        } catch (error) {
            if (request === this._table_request_id) this.show_load_error();
        }
    }

    clear_list() {
        clearTimeout(this._search_timer);
        this._table_request_id = (this._table_request_id || 0) + 1;
        this.cached_rows = [];
        this.selected_items.clear();
        this.render_table();
        $(this.page.body).find("#monthly-table-tbody .picker-empty-text").text("加载中…");
    }

    async load_table_data() {
        this.clear_list();
        const request_id = this._table_request_id;
        const method = this.view_mode === "detail"
            ? "ashan_cn_procurement.services.monthly_settlement_service.get_monthly_settlement_picker_rows"
            : "ashan_cn_procurement.services.monthly_settlement_service.get_monthly_settlement_doc_summary_rows";

        try {
            const r = await frappe.call({
                method: method,
                args: {
                    company: this.active_company,
                    filters: this.get_current_filters(),
                },
            });
            if (request_id !== this._table_request_id) return;
            if (!r.message?.can_read) return this.clear_results("暂无收货信息访问权限");
            const previousMode = this.view_mode;
            this.apply_access(r.message);
            if (previousMode !== this.view_mode) {
                this.cached_rows = [];
                this.selected_items.clear();
                this.render_table();
                return this.load_table_data();
            }
            if (!Array.isArray(r.message.rows)) return this.clear_results("收货信息格式异常");
            this.cached_rows = r.message.rows;
            this.selected_items.clear();
            this._pendingResetSort = true;
            if (this.view_mode === "detail") {
                this.render_detail_view();
            } else {
                this.render_doc_view();
            }
            this._pendingResetSort = false;
            this.sync_top_scrollbar_width();
            this.update_selection_summary();
        } catch (e) {
            if (request_id !== this._table_request_id) return;
            this.show_load_error();
        }
    }

    receipt_only() {
        return this.kpis?.receipt_only !== false;
    }

    can_create_receipt() {
        return !this.receipt_only() && this.kpis.can_create_receipt === true;
    }

    can_manage_invoicing() {
        return !this.receipt_only() && this.kpis.can_invoice === true;
    }

    can_auto_issue_stock() {
        return this.can_create_receipt() && this.kpis.can_auto_issue_stock === true;
    }

    get_table_runtime() {
        if (this._tableRuntime) return this._tableRuntime;
        const self = this;
        this._tableRuntime = AshanUI.createTableProfileRuntime({
            name: "monthly_settlement_picker",
            bottomMargin: 24,
            minHeight: 360,
            getSelectors: () => ({
                scrollEl: $(self.page.body).find("#monthly-main-table-scroll")[0],
                thead: $(self.page.body).find("#monthly-table-thead")[0],
                tbody: $(self.page.body).find("#monthly-table-tbody")[0],
                tfoot: $(self.page.body).find("#monthly-table-tfoot")[0],
            }),
            getRowKey: (r) => (self.view_mode === "detail" ? r.pri_name : r.pr_name),
            getHeaderSpec: () => {
                const can_invoice = self.can_manage_invoicing();
                return {
                    key: `${self.view_mode}|${self.receipt_only()}|${can_invoice ? 1 : 0}`,
                    html: self.build_header_html(),
                };
            },
            buildRowHtml: (r, idx) => (self.view_mode === "detail" ? self.build_detail_row_html(r, idx) : self.build_doc_row_html(r, idx)),
            getEmptySpec: () => {
                const can_invoice = self.can_manage_invoicing();
                const total_cols = self.receipt_only() ? 8 : self.view_mode === "detail"
                    ? (3 + 13 + (can_invoice ? 3 : 0))
                    : (3 + 8 + (can_invoice ? 3 : 0));
                const msg = self.receipt_only() ? "未找到匹配的收货明细" : self.view_mode === "detail"
                    ? "暂无匹配的入库明细"
                    : "暂无匹配的入库单";
                return {
                    key: `${self.view_mode}|${total_cols}`,
                    html: `
                        <tr>
                            <td colspan="${total_cols}" class="picker-empty-state">
                                <div class="picker-empty-text">${msg}</div>
                            </td>
                        </tr>
                    `,
                };
            },
            getFooterSpec: (rows) => self.build_footer_spec(rows),
            onAfterRender: () => {
                self.sync_top_scrollbar_width();
                self.sync_checkbox_states();
                self.update_selection_summary();
            },
        });
        return this._tableRuntime;
    }

    adjust_table_height() {
        this.get_table_runtime().adjustHeight();
    }

    render_table() {
        this.get_table_runtime().render(this.cached_rows || [], { resetSort: Boolean(this._pendingResetSort) });
    }

    build_header_html() {
        if (this.receipt_only()) {
            return `<tr><th class="picker-col-company col-w-company-badge">所属公司</th>
                <th class="picker-col-docname col-w-docname">入库单号</th>
                <th class="picker-col-date col-w-date">入库日期</th>
                <th class="picker-col-item-code col-w-item-code">物料代码</th>
                <th class="picker-col-name col-w-fluid">物料名称</th>
                <th class="picker-col-qty-val col-w-qty">收货数量</th>
                <th class="picker-col-uom col-w-uom">单位</th><th class="picker-col-warehouse">收货仓库</th></tr>`;
        }
        const can_invoice = this.can_manage_invoicing();
        let ths = `
            <th class="picker-col-sticky-1">#</th>
            <th class="picker-col-sticky-2 picker-col-checkbox-th col-w-check">
                <input type="checkbox" id="monthly-select-all-header" class="picker-header-checkbox" title="全选/取消全选" />
            </th>
            <th class="picker-col-company col-w-company-badge">所属公司</th>
        `;
        ths += `<th class="picker-col-docname col-w-docname">入库单号</th>`;
        ths += `<th class="picker-col-date col-w-date">入库日期</th>`;
        if (can_invoice) {
            ths += `<th class="picker-col-status col-w-status">开票状态</th>`;
        }
        if (this.view_mode === "detail") {
            ths += `
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-item-code col-w-item-code">物料代码</th>
                <th class="picker-col-name col-w-fluid">物料名称</th>
                <th class="picker-col-spec">规格型号</th>
                <th class="picker-col-qty-val col-w-qty">数量</th>
                <th class="picker-col-uom col-w-uom">单位</th>
                <th class="picker-col-rate col-w-rate">单价</th>
                <th class="picker-col-money col-w-money">入库金额</th>
            `;
            if (can_invoice) {
                ths += `<th class="picker-col-money col-w-money">未开票金额</th>`;
            }
            ths += `
                <th class="picker-col-warehouse">收货仓库</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
            `;
        } else {
            ths += `
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-item-count col-w-item-count">物料项数</th>
                <th class="picker-col-money col-w-money">入库金额</th>
            `;
            if (can_invoice) {
                ths += `<th class="picker-col-money col-w-money">未开票金额</th>`;
            }
            ths += `<th class="picker-col-doc-details col-w-fluid">单据明细</th>`;
            ths += `<th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>`;
        }
        if (can_invoice) {
            ths += `<th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>`;
        }
        ths += `<th class="picker-col-user col-w-user text-center">制单人</th>`;
        return `<tr>${ths}</tr>`;
    }

    render_detail_view() {
        this.render_table();
    }

    build_detail_row_html(r, idx) {
        const esc = frappe.utils.escape_html;
        if (this.receipt_only()) {
            return `<tr><td>${AshanUI.formatCompanyShort(r.company).html}</td>
                <td>${esc(r.pr_name)}</td><td>${esc(r.posting_date)}</td>
                <td>${esc(r.item_code)}</td><td>${esc(r.item_name)}</td>
                <td class="picker-qty-cell">${esc(String(r.qty))}</td>
                <td>${esc(r.uom)}</td><td>${esc(r.warehouse || "—")}</td></tr>`;
        }
        const can_invoice = this.can_manage_invoicing();
        const is_checked = this.selected_items.has(r.pri_name) ? "checked" : "";
        const compMeta = window.AshanUI?.formatCompanyShort
            ? AshanUI.formatCompanyShort(r.company)
            : { html: `<span class="picker-company-badge">${esc(r.company || "-")}</span>` };

        return `
            <tr class="ashan-row-clickable ${is_checked ? "row-selected" : ""}" data-doctype="Purchase Receipt" data-name="${esc(r.pr_name)}">
                <td class="picker-col-sticky-1">${idx + 1}</td>
                <td class="picker-col-sticky-2">
                    <input type="checkbox" class="picker-row-checkbox" data-key="${esc(r.pri_name)}" aria-label="选择 ${esc(r.pr_name)} 第 ${idx + 1} 项" ${is_checked} />
                </td>
                <td class="picker-col-company">${compMeta.html}</td>
                <td class="picker-col-docname">
                    <span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Purchase Receipt" data-name="${esc(r.pr_name)}">
                        ${esc(r.pr_name)}
                    </span>
                </td>
                <td class="picker-col-date">${esc(r.posting_date || "-")}</td>
                ${can_invoice ? `
                    <td class="picker-col-status">
                        <span class="ashan-status-badge ${r.status_label === "已开票" ? "ashan-status-green" : "ashan-status-amber"}">
                            ${frappe.utils.escape_html(r.status_label || "待开票")}
                        </span>
                    </td>
                ` : ""}
                <td class="picker-col-supplier">${frappe.utils.escape_html(r.supplier || "-")}</td>
                <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || r.item_code)}</td>
                <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "-")}</td>
                <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.qty).toFixed(2)}</strong></td>
                <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                <td class="picker-col-rate picker-money-cell">${this.fmt_money(r.rate)}</td>
                <td class="picker-col-money picker-money-cell">${this.fmt_money(r.amount)}</td>
                ${can_invoice ? `
                    <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.unbilled_amount)}</strong></td>
                ` : ""}
                <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                <td class="picker-col-linked-doc">${r.purchase_order ? `<span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Purchase Order" data-name="${frappe.utils.escape_html(r.purchase_order)}">${frappe.utils.escape_html(r.purchase_order)}</span>` : "-"}</td>
                ${can_invoice ? (() => {
                    const piSum = window.AshanUI && AshanUI.formatCompactSummary ? AshanUI.formatCompactSummary(r.linked_pi_names, { label: "关联采购发票", unit: "张", mono: true }) : null;
                    return `<td class="picker-col-linked-doc" ${piSum ? piSum.attrs : ""}>${piSum ? piSum.html : frappe.utils.escape_html(r.linked_pi_names || "-")}</td>`;
                })() : ""}
                <td class="picker-col-user text-center text-xs">${esc(window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-"))}</td>
            </tr>
        `;
    }

    render_doc_view() {
        this.render_table();
    }

    receipt_links(names, doctype) {
        const esc = frappe.utils.escape_html;
        return String(names || "").split("、").map(name => name.trim()).filter(name => name && name !== "-").map(name =>
            `<button type="button" class="btn btn-link picker-doc-clickable-link" data-doctype="${esc(doctype)}" data-name="${esc(name)}">${esc(name)}</button>`
        ).join(" ") || "—";
    }

    build_doc_row_html(r, idx) {
        if (this.receipt_only()) return this.build_detail_row_html(r, idx);
        const esc = frappe.utils.escape_html;
        const can_invoice = this.can_manage_invoicing();
        const is_checked = this.selected_items.has(r.pr_name) ? "checked" : "";
        const compMeta = window.AshanUI?.formatCompanyShort
            ? AshanUI.formatCompanyShort(r.company)
            : { html: `<span class="picker-company-badge">${esc(r.company || "-")}</span>` };

        return `
            <tr class="ashan-row-clickable ${is_checked ? "row-selected" : ""}" data-doctype="Purchase Receipt" data-name="${esc(r.pr_name)}">
                <td class="picker-col-sticky-1">${idx + 1}</td>
                <td class="picker-col-sticky-2">
                    <input type="checkbox" class="picker-row-checkbox" data-key="${esc(r.pr_name)}" aria-label="选择 ${esc(r.pr_name)}" ${is_checked} />
                </td>
                <td class="picker-col-company">${compMeta.html}</td>
                <td class="picker-col-docname">
                    <span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Purchase Receipt" data-name="${esc(r.pr_name)}">
                        ${esc(r.pr_name)}
                    </span>
                </td>
                <td class="picker-col-date">${esc(r.posting_date || "-")}</td>
                ${can_invoice ? `
                    <td class="picker-col-status">
                        <span class="ashan-status-badge ${r.status_label === "已开票" ? "ashan-status-green" : "ashan-status-amber"}">
                            ${frappe.utils.escape_html(r.status_label || "待开票")}
                        </span>
                    </td>
                ` : ""}
                <td class="picker-col-supplier">${frappe.utils.escape_html(r.supplier || "-")}</td>
                <td class="picker-col-item-count picker-qty-cell">${r.item_count || 1}</td>
                <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.total_amount)}</strong></td>
                ${can_invoice ? `
                    <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.unbilled_amount)}</strong></td>
                ` : ""}
                ${(() => {
                    const detailCell = (window.AshanUI && AshanUI.formatDocDetailsCell)
                        ? AshanUI.formatDocDetailsCell(r.doc_details || r.items_preview, r.doc_details_full, r.item_count || r.doc_details_count, "单据明细")
                        : { attrs: "", html: frappe.utils.escape_html(r.doc_details || r.items_preview || "-") };
                    return `<td class="picker-col-doc-details col-w-fluid"${detailCell.attrs}>${detailCell.html}</td>`;
                })()}
                <td class="picker-col-linked-doc">${this.receipt_links(r.linked_pos, "Purchase Order")}</td>
                ${can_invoice ? `<td class="picker-col-linked-doc">${this.receipt_links(r.linked_pis, "Purchase Invoice")}</td>` : ""}
                <td class="picker-col-user text-center text-xs">${esc(window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-"))}</td>
            </tr>
        `;
    }

    build_footer_spec(rows) {
        const list = rows || [];
        if (!list.length) return { key: "__EMPTY__", html: "" };
        if (this.receipt_only()) {
            return { key: `received|${list.length}`, html: `<tr><td colspan="8">当前收货明细共 ${list.length} 行</td></tr>` };
        }
        const can_invoice = this.can_manage_invoicing();
        const prefix_cols = 3;

        if (this.view_mode === "detail") {
            let sum_qty = 0;
            let sum_amt = 0;
            let sum_unbilled = 0;
            list.forEach((r) => {
                sum_qty += flt(r.qty);
                sum_amt += flt(r.amount);
                sum_unbilled += flt(r.unbilled_amount);
            });
            const units = new Set(list.map((row) => row.uom));
            const unit = units.size === 1 ? list[0]?.uom : "";
            const middle_empty = can_invoice ? 7 : 6;
            return {
                key: `detail|${can_invoice ? 1 : 0}|${unit}|${list.length}|${sum_qty.toFixed(2)}|${sum_amt.toFixed(2)}|${sum_unbilled.toFixed(2)}`,
                html: `
                    <tr>
                        <td colspan="${prefix_cols}" class="picker-col-sticky-foot">合计 (共 ${list.length} 笔)</td>
                        <td colspan="${middle_empty}"></td>
                        <td class="picker-qty-cell">${unit ? sum_qty.toFixed(2) : "—"}</td>
                        <td>${frappe.utils.escape_html(unit || "")}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(sum_amt)}</td>
                        ${can_invoice ? `<td class="picker-money-cell">${this.fmt_money(sum_unbilled)}</td>` : ""}
                        <td colspan="2"></td>
                        ${can_invoice ? "<td></td>" : ""}
                        <td></td>
                    </tr>
                `,
            };
        }

        let sum_total = 0;
        let sum_unbilled = 0;
        let sum_items = 0;
        list.forEach((r) => {
            sum_total += flt(r.total_amount);
            sum_unbilled += flt(r.unbilled_amount);
            sum_items += (r.item_count || 1);
        });
        const middle_empty = can_invoice ? 4 : 3;
        return {
            key: `doc|${can_invoice ? 1 : 0}|${list.length}|${sum_items}|${sum_total.toFixed(2)}|${sum_unbilled.toFixed(2)}`,
            html: `
                <tr>
                    <td colspan="${prefix_cols}" class="picker-col-sticky-foot">合计 (共 ${list.length} 笔)</td>
                    <td colspan="${middle_empty}"></td>
                    <td class="picker-qty-cell">${sum_items}</td>
                    <td class="picker-money-cell">${this.fmt_money(sum_total)}</td>
                    ${can_invoice ? `<td class="picker-money-cell">${this.fmt_money(sum_unbilled)}</td>` : ""}
                    <td colspan="2"></td>
                    ${can_invoice ? "<td></td>" : ""}
                    <td></td>
                </tr>
            `,
        };
    }
    update_selection_summary() {
        if (this.receipt_only()) {
            $(this.page.body).find(".monthly-selection, #monthly-unbilled-summary").addClass("ashan-hidden");
            $(this.page.body).find("#monthly-selected-amount, #monthly-selected-unbilled, #monthly-selected-count").empty();
            return;
        }
        const detail = this.view_mode === "detail";
        const can_invoice = this.can_manage_invoicing();
        let count = 0;
        let amount = 0;
        let unbilled = 0;
        for (const row of this.cached_rows) {
            if (!this.selected_items.has(detail ? row.pri_name : row.pr_name)) continue;
            count++;
            amount += flt(detail ? row.amount : row.total_amount);
            if (can_invoice) unbilled += flt(row.unbilled_amount);
        }
        const full = count > 0 && count === this.cached_rows.length;
        $("#monthly-select-all-header").prop({ checked: full, indeterminate: count > 0 && !full, disabled: !this.cached_rows.length });
        $("#monthly-selected-count").text(count);
        $("#monthly-selected-unit").text(detail ? "项" : "单");
        $("#monthly-selected-amount").text(this.fmt_money(amount));
        $("#monthly-selected-unbilled").text(can_invoice ? this.fmt_money(unbilled) : "");
        $("#monthly-unbilled-summary").toggleClass("ashan-hidden", !count || !can_invoice);
        $(this.page.body).find(".monthly-selection").toggleClass("ashan-hidden", !count);
    }

    sync_checkbox_states() {
        const self = this;
        $("#monthly-table-tbody .picker-row-checkbox").each(function () {
            const key = this.dataset.key;
            const selected = self.selected_items.has(key);
            $(this).prop("checked", selected).closest("tr").toggleClass("row-selected", selected);
        });
    }

    fmt_money(val) {
        return AshanUI.formatMoney(flt(val, 2));
    }

    // =========================================================================
    // Fast Monthly Settlement Creation Modal (Receipt-driven PO+PR Auto Bundle)
    // =========================================================================

    open_create_monthly_receipt_modal() {
        const self = this;
        if (!this.can_create_receipt()) return;
        if (!self.companies.length) {
            frappe.msgprint(__("暂无可用公司，请刷新后重试。"));
            return;
        }

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("补录月结采购"),
            size: "extra-large",
            static: true,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "form_html",
                },
            ],
            primary_action_label: __("生成订单并入库"),
            primary_action: async function () {
                await self.submit_create_monthly_receipt(d);
            },
            secondary_action_label: __("关闭"),
            secondary_action: function () {
                d.hide();
            },
        });

        const defaultCompany = window.AshanWorkContext?.resolveDefaultCompany
            ? window.AshanWorkContext.resolveDefaultCompany(self.companies)
            : (self.active_company === "All" ? "" : self.active_company);
        const comp_options = `${defaultCompany ? "" : '<option value="" selected>请选择公司</option>'}${this.companies.map((c) =>
            `<option value="${frappe.utils.escape_html(c.name)}" ${c.name === defaultCompany ? "selected" : ""}>${frappe.utils.escape_html(c.company_name || c.name)}</option>`
        ).join("")}`;

        const form_html = `
            <div class="ashan-smart-modal-body">
                <!-- Section 1: Basic Info -->
                <div class="ashan-smart-section monthly-receipt-fields">
                    <div class="ashan-smart-grid-4">
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label" for="modal-monthly-company">所属公司 <span class="req">*</span></label>
                            <select class="ashan-smart-control" id="modal-monthly-company">
                                ${comp_options}
                            </select>
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label" for="modal-monthly-supplier">月结供应商 <span class="req">*</span></label>
                            <input type="text" class="ashan-smart-control" id="modal-monthly-supplier" placeholder="请输入供应商名称" aria-describedby="monthly-supplier-hint" />
                            <small class="text-muted" id="monthly-supplier-hint">未匹配时，提交将尝试新建供应商。</small>
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label" for="modal-monthly-date">实际入库日期</label>
                            <div class="ashan-input-action-row monthly-receipt-lookup">
                                <input type="date" class="ashan-smart-control" id="modal-monthly-date" value="${window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.nowdate()}" />
                                <button type="button" class="btn btn-default" id="monthly-check-receipts" aria-controls="monthly-check-result">核对当天入库</button>
                            </div>
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label" for="modal-monthly-warehouse">收货目标仓库</label>
                            <input type="text" class="ashan-smart-control" id="modal-monthly-warehouse" placeholder="填写实际收货仓库" />
                        </div>
                    </div>
                    <div id="monthly-check-result" role="status"></div>
                    ${self.can_auto_issue_stock() || self.kpis.can_auto_invoice ? `
                    <div class="d-flex flex-wrap monthly-receipt-options">
                        ${self.can_auto_issue_stock() ? `
                        <label class="d-flex align-items-center" id="modal-monthly-auto-issue-wrap">
                            <input type="checkbox" id="modal-monthly-auto-issue" />
                            <span>即入即出，入库后自动将库存物料全部出库</span>
                        </label>` : ""}
                        ${self.kpis.can_auto_invoice ? `
                        <label class="d-flex align-items-center" id="modal-monthly-no-invoice-wrap">
                            <input type="checkbox" id="modal-monthly-no-invoice-supplier" />
                            <span>以“无票供应商”自动生成入库当日的 0% 税率采购发票</span>
                        </label>` : ""}
                    </div>
                    ` : ""}
                </div>

                <!-- Section 2: Items Details Table (The Integrated Sheet & Ledger) -->
                <div class="ashan-po-table-section">
                    <div class="ashan-po-table-wrap">
                        <table class="ashan-po-item-table" id="modal-monthly-items-table">
                            <colgroup>
                                <col class="col-w-seq">
                                <col class="col-w-code">
                                <col class="col-w-name">
                                <col class="col-w-spec">
                                <col class="col-w-uom">
                                <col class="col-w-qty">
                                <col class="col-w-rate">
                                <col class="col-w-tax-rate">
                                <col class="col-w-amount">
                                <col class="col-w-tax-amount">
                                <col class="col-w-total">
                                <col class="col-w-remarks">
                                <col class="col-w-action">
                            </colgroup>
                            <thead>
                                <tr>
                                    <th class="ashan-cell-center">#</th>
                                    <th><strong>物料代码</strong> <span class="ashan-req">*</span></th>
                                    <th>物料名称</th>
                                    <th>规格</th>
                                    <th class="ashan-cell-center">单位</th>
                                    <th class="ashan-cell-right col-required"><strong>入库数量</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right col-required"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-center">税率 %</th>
                                    <th class="ashan-cell-right">不含税金额</th>
                                    <th class="ashan-cell-right">税额</th>
                                    <th class="ashan-cell-right">总金额</th>
                                    <th>备注</th>
                                    <th class="ashan-cell-center">操作</th>
                                </tr>
                            </thead>
                            <tbody id="modal-monthly-items-tbody"></tbody>
                            <tfoot>
                                <tr>
                                    <td colspan="5" class="ashan-cell-center">合计汇总</td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="modal-monthly-sum-qty">0.00</span></td>
                                    <td></td>
                                    <td></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-monthly-sum-amt">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-monthly-sum-tax">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-monthly-sum-total">¥ 0.00</span></td>
                                    <td class="ashan-cell-center">
                                        <button type="button" class="ashan-btn-add-row" id="modal-monthly-add-row-btn">+ 添加物料行</button>
                                    </td>
                                    <td></td>
                                </tr>
                            </tfoot>
                        </table>
                    </div>
                </div>
            </div>
            </div>
        `;

        const $formWrap = d.fields_dict.form_html.$wrapper;
        $formWrap.html(form_html);

        let checkSequence = 0;
        const $check = $formWrap.find("#monthly-check-receipts");
        const $result = $formWrap.find("#monthly-check-result");
        $formWrap.on("input change", "#modal-monthly-company, #modal-monthly-supplier, #modal-monthly-date, #modal-monthly-no-invoice-supplier", () => {
            checkSequence++;
            $result.empty();
            $check.prop("disabled", false);
        });
        $check.on("click", async () => {
            const company = $formWrap.find("#modal-monthly-company").val();
            const supplier = $formWrap.find("#modal-monthly-supplier").val().trim();
            const posting_date = $formWrap.find("#modal-monthly-date").val();
            if (!company || !posting_date || !supplier) {
                $result.text("请先选择公司、供应商和入库日期。");
                return;
            }
            const seq = ++checkSequence;
            $check.prop("disabled", true);
            $result.text("核对中…");
            try {
                const { message } = await frappe.call({
                    method: "ashan_cn_procurement.services.monthly_settlement_service.get_monthly_settlement_doc_summary_rows",
                    args: { company, filters: { supplier, posting_date, match_status: "all" } },
                });
                if (seq !== checkSequence) return;
                if (!message?.can_create_receipt || !Array.isArray(message.rows)) throw new Error();
                $result.empty();
                $result.text(message.rows.length
                    ? `当天入库 · 当前可见 ${message.rows.length} 单`
                    : "本次查询未找到可见的月结入库单。");
                for (const row of message.rows) {
                    $("<div>").text([row.pr_name, row.supplier, row.doc_details, this.fmt_money(row.total_amount)].join("　")).appendTo($result);
                }
            } catch (error) {
                if (seq === checkSequence) $result.text("核对失败，请重试。");
            } finally {
                if (seq === checkSequence) $check.prop("disabled", false);
            }
        });

        // Bind no-invoice toggle
        $formWrap.on("change", "#modal-monthly-no-invoice-supplier", function () {
            const checked = $(this).is(":checked");
            const $supp = $formWrap.find("#modal-monthly-supplier");
            if (checked) {
                if (!$supp.val().trim()) {
                    $supp.val("无票供应商");
                }
                $formWrap.find("#modal-monthly-items-tbody .monthly-item-tax-rate").val("0").prop("readonly", true);
            } else {
                $formWrap.find("#modal-monthly-items-tbody .monthly-item-tax-rate").prop("readonly", false);
            }
            $formWrap.find("#modal-monthly-items-tbody tr").each(function () {
                self.recalc_monthly_modal_row($(this));
            });
            self.recalc_monthly_modal_totals(d);
        });

        // Bind Add Row
        $formWrap.on("click", "#modal-monthly-add-row-btn", () => this.add_monthly_modal_row(d));

        // Bind Row Delete
        $formWrap.on("click", ".monthly-row-delete-btn", function () {
            $(this).closest("tr").remove();
            self.recalc_monthly_modal_totals(d);
        });

        // Bind Calculations
        $formWrap.on("input change", ".monthly-item-qty, .monthly-item-rate, .monthly-item-tax-rate", function () {
            const $tr = $(this).closest("tr");
            self.recalc_monthly_modal_row($tr);
            self.recalc_monthly_modal_totals(d);
        });

        // Autocomplete Item Code
        $formWrap.on("change", ".monthly-item-code", async function () {
            const $tr = $(this).closest("tr");
            const code = $(this).val().trim();
            if (!code) return;

            try {
                const item_info = await frappe.db.get_value("Item", code, ["item_name", "stock_uom", "standard_rate", "description"]);
                if (item_info && item_info.message) {
                    const msg = item_info.message;
                    $tr.find(".monthly-item-name").val(msg.item_name || code);
                    $tr.find(".monthly-item-uom").val(msg.stock_uom || "Nos");
                    const $spec = $tr.find(".monthly-item-spec");
                    if (!$spec.val().trim()) {
                        $spec.val(msg.description || "");
                    }
                    if (flt(msg.standard_rate) > 0 && flt($tr.find(".monthly-item-rate").val()) === 0) {
                        $tr.find(".monthly-item-rate").val(flt(msg.standard_rate).toFixed(2));
                    }
                    self.recalc_monthly_modal_row($tr);
                    self.recalc_monthly_modal_totals(d);
                }
            } catch (e) {
                console.log("Item lookup error:", e);
            }
        });

        d.show();

        // Add 2 initial rows
        this.add_monthly_modal_row(d);
        this.add_monthly_modal_row(d);
    }

    add_monthly_modal_row(dialog) {
        const $wrap = (dialog && dialog.$wrapper) ? dialog.$wrapper : $(document);
        const $tbody = $wrap.find("#modal-monthly-items-tbody");
        const isNoInv = $wrap.find("#modal-monthly-no-invoice-supplier").is(":checked");
        const row_idx = $tbody.find("tr").length + 1;
        const tr_html = `
            <tr>
                <td class="ashan-smart-cell-idx">${row_idx}</td>
                <td><input type="text" class="ashan-smart-cell-input monthly-item-code" placeholder="输入物料代码..." /></td>
                <td><input type="text" class="ashan-smart-cell-input monthly-item-name" placeholder="物料名称" /></td>
                <td><input type="text" class="ashan-smart-cell-input monthly-item-spec" placeholder="规格" /></td>
                <td><input type="text" class="ashan-smart-cell-input monthly-item-uom text-center" value="Nos" /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-qty text-right font-bold" value="1" min="0.001" step="any" /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-rate text-right font-bold" value="0.00" min="0.01" step="any" /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-tax-rate text-center" value="${isNoInv ? 0 : 13}" min="0" max="100" ${isNoInv ? "readonly" : ""} /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-amt text-right font-bold" value="0.00" readonly /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-tax-amt text-right" value="0.00" readonly /></td>
                <td><input type="number" class="ashan-smart-cell-input monthly-item-total text-right font-bold text-success" value="0.00" readonly /></td>
                <td><input type="text" class="ashan-smart-cell-input monthly-item-remarks" placeholder="备注" /></td>
                <td class="text-center">
                    <button type="button" class="ashan-btn-row-del monthly-row-delete-btn" title="移除此行">移除</button>
                </td>
            </tr>
        `;
        $tbody.append(tr_html);
    }

    recalc_monthly_modal_row($tr) {
        const qty = flt($tr.find(".monthly-item-qty").val());
        const rate = flt($tr.find(".monthly-item-rate").val());
        const tax_rate = flt($tr.find(".monthly-item-tax-rate").val());

        const amt = flt(qty * rate, 2);
        const tax_amt = flt(amt * (tax_rate / 100.0), 2);
        const total = flt(amt + tax_amt, 2);

        $tr.find(".monthly-item-amt").val(amt.toFixed(2));
        $tr.find(".monthly-item-tax-amt").val(tax_amt.toFixed(2));
        $tr.find(".monthly-item-total").val(total.toFixed(2));
    }

    recalc_monthly_modal_totals(dialog) {
        const $wrap = (dialog && dialog.$wrapper) ? dialog.$wrapper : $(document);
        let sum_qty = 0;
        let sum_amt = 0;
        let sum_tax = 0;
        let sum_total = 0;

        $wrap.find("#modal-monthly-items-tbody tr").each(function () {
            sum_qty += flt($(this).find(".monthly-item-qty").val());
            sum_amt += flt($(this).find(".monthly-item-amt").val());
            sum_tax += flt($(this).find(".monthly-item-tax-amt").val());
            sum_total += flt($(this).find(".monthly-item-total").val());
        });

        $wrap.find("#modal-monthly-sum-qty").text(sum_qty.toFixed(2));
        $wrap.find("#modal-monthly-sum-amt").text(this.fmt_money(sum_amt));
        $wrap.find("#modal-monthly-sum-tax").text(this.fmt_money(sum_tax));
        $wrap.find("#modal-monthly-sum-total").text(this.fmt_money(sum_total));
    }

    async submit_create_monthly_receipt(dialog) {
        if (!this.can_create_receipt()) return;
        const $wrap = dialog.$wrapper;
        const company = $wrap.find("#modal-monthly-company").val();
        const no_invoice_supplier = $wrap.find("#modal-monthly-no-invoice-supplier").is(":checked") ? 1 : 0;
        const supplier = $wrap.find("#modal-monthly-supplier").val().trim() || (no_invoice_supplier ? "无票供应商" : "");
        const posting_date = $wrap.find("#modal-monthly-date").val();
        const warehouse = $wrap.find("#modal-monthly-warehouse").val().trim();
        const auto_issue_stock = (this.can_auto_issue_stock() && $wrap.find("#modal-monthly-auto-issue").is(":checked")) ? 1 : 0;

        if (!company) {
            frappe.msgprint(__("请选择所属公司！"));
            return;
        }
        if (!supplier && !no_invoice_supplier) {
            frappe.msgprint(__("请填写月结供应商名称！"));
            return;
        }

        const items = [];
        let has_zero_error = false;

        $wrap.find("#modal-monthly-items-tbody tr").each(function (idx) {
            const item_code = $(this).find(".monthly-item-code").val().trim();
            const item_name = $(this).find(".monthly-item-name").val().trim();
            const spec = $(this).find(".monthly-item-spec").val().trim();
            const uom = $(this).find(".monthly-item-uom").val().trim();
            const qty = flt($(this).find(".monthly-item-qty").val());
            const rate = flt($(this).find(".monthly-item-rate").val());
            const tax_rate = flt($(this).find(".monthly-item-tax-rate").val());
            const amount = flt($(this).find(".monthly-item-amt").val());
            const tax_amount = flt($(this).find(".monthly-item-tax-amt").val());
            const total_amount = flt($(this).find(".monthly-item-total").val());
            const remarks = $(this).find(".monthly-item-remarks").val().trim();

            if (!item_code) return;

            if (qty <= 0 || rate <= 0 || amount <= 0) {
                frappe.msgprint(`第 ${idx + 1} 行物料 [${item_code}] 的单价或金额为 0！根据财务纪律，单价与金额严禁为 0。`);
                has_zero_error = true;
                return false;
            }

            items.push({
                item_code,
                item_name,
                spec,
                uom,
                qty,
                rate,
                tax_rate,
                amount,
                tax_amount,
                total_amount,
                remarks,
            });
        });

        if (has_zero_error) return;

        if (items.length === 0) {
            frappe.msgprint(__("请至少添加一行有效的物料明细！"));
            return;
        }

        if (this._submittingMonthly || dialog.monthlySubmitted) return;
        this._submittingMonthly = true;
        const $btn = dialog.get_primary_btn ? dialog.get_primary_btn() : $();
        $btn.prop("disabled", true);
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.monthly_settlement_service.create_monthly_settlement_receipt_bundle",
                args: {
                    company,
                    supplier,
                    posting_date,
                    warehouse,
                    items,
                    auto_issue_stock,
                    no_invoice_supplier,
                },
            });

            if (r.message && r.message.success) {
                dialog.monthlySubmitted = true;
                window.AshanWorkContext?.recordLastOperatedCompany?.(company);
                const seSuffix = r.message.se_name ? `，并已全部出库（${r.message.se_name}）` : "";
                const piSuffix = r.message.pi_name ? `，并自动生成无票发票（${r.message.pi_name}）` : "";
                frappe.show_alert({
                    message: `成功生成月结入库单！入库单：${r.message.pr_name}${piSuffix}${seSuffix}`,
                    indicator: "green",
                }, 5);

                this.refresh_all();
                if (r.message.pr_name) {
                    this.show_doc_detail_modal("Purchase Receipt", r.message.pr_name);
                } else {
                    dialog.hide();
                }
            }
        } catch (e) {
            console.error("Failed to create monthly receipt bundle:", e);
            frappe.msgprint(e.message || __("生成月结入库单失败"));
        } finally {
            this._submittingMonthly = false;
            $btn.prop("disabled", Boolean(dialog.monthlySubmitted));
        }
    }

    // =========================================================================
    // Document Detail Modal (Full Upstream/Downstream Inspection)
    // =========================================================================

    async show_doc_detail_modal(doctype, name, nav_stack = []) {
        if (!doctype || !name || this.receipt_only()) return;
        const self = this;
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack: nav_stack,
            formatMoney: (val) => self.fmt_money(val),
            onAfterMutate: () => self.refresh_all(),
            onNavigate: (nextDt, nextName, nextStack) => self.show_doc_detail_modal(nextDt, nextName, nextStack),
            onPrint: (doc) => {
                if (doc.doctype === "Reimbursement Request") {
                    AshanUI.openReimbursementPrintPreview(doc.name);
                    return;
                }
                window.open(`/printview?doctype=${encodeURIComponent(doc.doctype)}&name=${encodeURIComponent(doc.name)}&trigger_print=1`, "_blank");
            },
        });
    }
}
