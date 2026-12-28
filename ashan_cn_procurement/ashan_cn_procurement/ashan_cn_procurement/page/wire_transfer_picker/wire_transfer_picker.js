// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.pages["wire-transfer-picker"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("自办电汇"),
        single_column: true,
    });

    $(page.wrapper).find(".page-head").hide();
    wrapper.wire_transfer_picker = new WireTransferPicker(page);
    wrapper.wire_transfer_picker._skipInitialShow = true;
};

frappe.pages["wire-transfer-picker"].on_page_show = function (wrapper) {
    if (wrapper.wire_transfer_picker) {
        if (wrapper.wire_transfer_picker._skipInitialShow) {
            wrapper.wire_transfer_picker._skipInitialShow = false;
            return;
        }
        if (typeof wrapper.wire_transfer_picker.show === "function") {
            wrapper.wire_transfer_picker.show();
        } else if (typeof wrapper.wire_transfer_picker.refresh_all === "function") {
            wrapper.wire_transfer_picker.refresh_all();
        }
    }
};

frappe.pages["wire-transfer-picker"].on_page_hide = function (wrapper) {
    const picker = wrapper && wrapper.wire_transfer_picker;
    if (picker) {
        picker._skipInitialShow = false;
        if (picker._filter_timer) {
            clearTimeout(picker._filter_timer);
            picker._filter_timer = null;
        }
    }
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === "function") {
        window.AshanUI.cleanupScopedListeners(wrapper, "wirePicker");
    }
};

class WireTransferPicker {
    constructor(page) {
        this.page = page;
        this.companies = [];
        this.active_company = window.AshanWorkContext?.getCompany?.() || "All";
        this.locked_company = null;
        this.view_mode = "doc"; // Default to "doc" view for clean overview
        this.filters = {
            match_status: "",
            lifecycle_status: "all",
            supplier: "",
            bill_no: "",
            item_code: "",
            owner: "",
        };

        this.kpis = {};
        this.table_data = [];
        this.selected_map = new Map();

        this.init();
    }

    show() {
        const globalComp = window.AshanWorkContext ? (window.AshanWorkContext.getCompany() || "All") : "";
        let companyChanged = false;
        if (globalComp && (this.companies.some((c) => c.name === globalComp) || globalComp === "All") && this.active_company !== globalComp) {
            this.active_company = globalComp;
            this.locked_company = null;
            this.selected_map.clear();
            $(this.page.body).find("#wire-company-select").val(globalComp);
            companyChanged = true;
        }
        if (companyChanged || this.table_data === null || this.table_data === undefined) {
            this.refresh_all();
        } else {
            this.load_table_data();
        }
    }

    async init() {
        this.setup_ui_skeleton();
        await this.load_companies();
        this.bind_global_events();
        this.refresh_all();
    }

    setup_ui_skeleton() {
        const html = `
            <div class="picker-page-container">
                <!-- Top Header (Unified Unboxed Standard) -->
                <div class="picker-top-bar ashan-clean-title-bar">
                    <div class="picker-title-group">
                        <h2>自办电汇</h2>
                    </div>
                </div>

                <!-- Dynamic Filter Bar & Lifecycle Segmented Control -->
                <div class="picker-filter-bar" id="wire-filter-bar">
                    <div class="picker-filter-group">
                        <label>单据状态:</label>
                        <div class="ashan-segmented-control picker-lifecycle-segment-group" data-filter="lifecycle_status">
                            <button type="button" class="ashan-segment-btn picker-lifecycle-seg-btn active" data-value="all">全部</button>
                            <button type="button" class="ashan-segment-btn picker-lifecycle-seg-btn" data-value="draft">草稿</button>
                            <button type="button" class="ashan-segment-btn picker-lifecycle-seg-btn" data-value="completed">已完成</button>
                        </div>
                    </div>
                    <div class="picker-filter-group">
                        <label>供应商:</label>
                        <input type="text" class="picker-filter-input" data-filter="supplier" placeholder="搜索供应商..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>发票/暂估号码:</label>
                        <input type="text" class="picker-filter-input" data-filter="bill_no" placeholder="发票号码..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>物料代码/名称:</label>
                        <input type="text" class="picker-filter-input" data-filter="item_code" placeholder="搜索物料..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>经手人:</label>
                        <input type="text" class="picker-filter-input" data-filter="owner" placeholder="录单人..." />
                    </div>
                </div>

                <!-- Action Bar (View Switcher + Selection Summary + Primary Actions) -->
                <div class="picker-action-bar">
                    <div class="picker-summary-text">
                        <div class="picker-view-switch-group">
                            <button type="button" class="picker-view-btn active" data-mode="doc">单号视图</button>
                            <button type="button" class="picker-view-btn" data-mode="detail">明细视图</button>
                        </div>
                        <span>已选 <strong class="picker-summary-highlight" id="wire-selected-count">0</strong> 项</span>
                        <span>本次总计: <strong class="picker-summary-highlight" id="wire-selected-amount">¥ 0.00</strong></span>
                    </div>
                    <div class="picker-btn-group">
                        <button type="button" class="picker-btn-secondary" id="wire-select-all-btn">全选本页</button>
                        <button type="button" class="picker-btn-secondary" id="wire-clear-sel-btn">清空选择</button>
                        <button type="button" class="picker-btn-secondary" id="wire-batch-issue-btn" title="为所选发票生成并提交领料出库单及整算单">批量生成领料出库及整算单</button>
                        <button type="button" class="picker-btn-primary" id="wire-open-create-modal-btn">新建自办电汇</button>
                    </div>
                </div>

                <!-- Big Wide Data Table Container (Canonical ashan-table-card Architecture) -->
                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <!-- Main Table Scroll Area -->
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="wire-main-table-scroll">
                        <table class="picker-data-table ashan-data-table" id="wire-data-table">
                            <thead id="wire-table-thead"></thead>
                            <tbody id="wire-table-tbody">
                                <tr>
                                    <td colspan="19" class="picker-empty-box ashan-empty-cell">
                                        <div class="ashan-empty-state-inner">
                                            <div class="si-empty-desc">正在加载电汇单据...</div>
                                        </div>
                                    </td>
                                </tr>
                            </tbody>
                            <tfoot id="wire-table-tfoot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;
        $(this.page.body).html(html);
        this.render_table_header();
    }
    async load_companies() {
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_user_procurement_companies",
            });
            if (r.message && r.message.companies) {
                const comp_names = r.message.companies;
                this.companies = comp_names.map((name) => ({ name, company_name: name }));
                const $select = $("#wire-company-select");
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
            console.error("Failed to load companies for wire transfer picker:", e);
        }
    }

    bind_global_events() {
        const self = this;

        this.get_table_runtime().bindCompanySync({
            namespace: "wire",
            selectEl: $(this.page.body).find("#wire-company-select")[0],
            onSelectCompany: (val) => {
                self.active_company = val;
                self.locked_company = null;
                self.selected_map.clear();
                self.refresh_all();
            },
            onContextChange: (selectedCompany, detail) => {
                if (selectedCompany === self.active_company) return;
                if (selectedCompany !== "All" && !self.companies.some((company) => company.name === selectedCompany)) return;
                self.active_company = selectedCompany;
                self.locked_company = null;
                self.selected_map.clear();
                self.refresh_all();
            },
        });
        this.get_table_runtime().bindResize();

        // Filter inputs are debounced
        $(this.page.body).on("input change", ".picker-filter-input, .picker-input", function () {
            const field = $(this).attr("data-filter");
            const val = $(this).val().trim();
            if (field) {
                self.filters[field] = val;
                clearTimeout(self._filter_timer);
                self._filter_timer = setTimeout(() => {
                    self.selected_map.clear();
                    self.load_table_data();
                }, 300);
            }
        });

        // Lifecycle Segment Filter Buttons
        $(this.page.body).on("click", ".picker-lifecycle-seg-btn", function () {
            const val = $(this).attr("data-value");
            $(this).siblings().removeClass("active");
            $(this).addClass("active");
            self.filters.lifecycle_status = val;
            self.selected_map.clear();
            self.load_table_data();
        });

        // KPI Card Clicks (Sync with Lifecycle Filter)
        $(this.page.body).on("click", ".picker-kpi-card", function () {
            const card_id = $(this).attr("data-card");
            if (!card_id) return;
            let filter_val = "all";
            if (card_id === "paid_pending_receipt") filter_val = "paid_pending_receipt";
            else if (card_id === "received_pending_invoice") filter_val = "received_pending_invoice";
            else if (card_id === "completed_closed") filter_val = "completed_closed";
            else if (card_id === "pending_payment") filter_val = "pending_payment";

            self.filters.lifecycle_status = filter_val;
            $(self.page.body).find(".picker-lifecycle-seg-btn").removeClass("active");
            $(self.page.body).find(`.picker-lifecycle-seg-btn[data-value="${filter_val}"]`).addClass("active");
            self.selected_map.clear();
            self.load_table_data();
        });

        // View Mode Switcher
        $(this.page.body).on("click", ".picker-view-btn", function () {
            const mode = $(this).attr("data-mode");
            if (mode && self.view_mode !== mode) {
                self.view_mode = mode;
                $(self.page.body).find(".picker-view-btn").removeClass("active");
                $(this).addClass("active");
                self.selected_map.clear();
                self.load_table_data();
            }
        });

        // Open Create Modal Button
        $(this.page.body).on("click", "#wire-open-create-modal-btn", function () {
            self.open_create_wire_transfer_modal();
        });

        // Batch Issue Button ("全部出库")
        $(this.page.body).on("click", "#wire-batch-issue-btn", function () {
            self.batch_issue_selected_stock();
        });

        // Row Action: Submit Draft Wire Transfer
        $(this.page.body).on("click", ".wire-action-submit-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const $btn = $(this);
            if ($btn.prop("disabled") || self._submittingDraftPi) return;
            const pi_name = $btn.attr("data-pi");
            if (!pi_name) return;

            const origText = $btn.text();
            self._submittingDraftPi = true;
            $btn.prop("disabled", true).text(__("提交中..."));

            frappe.call({
                method: "ashan_cn_procurement.services.wire_transfer_service.submit_draft_wire_transfer",
                type: "POST",
                args: { pi_name },
                callback: (r) => {
                    self._submittingDraftPi = false;
                    $btn.prop("disabled", false).text(origText);
                    if (r && r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("电汇单据提交成功！"),
                            indicator: "green",
                        }, 5);
                        self.refresh_all();
                    }
                },
                error: (err) => {
                    self._submittingDraftPi = false;
                    $btn.prop("disabled", false).text(origText);
                    frappe.msgprint((err && err.message) || __("提交电汇单据失败，请重试"));
                },
            });
        });

        // Row Action: One-Click Stock Receive (【📦 确认入库】)
        $(this.page.body).on("click", ".wire-action-receive-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            const supplier = $(this).attr("data-supplier");
            self.open_receive_stock_modal(pi_name, supplier);
        });

        // Row Action: One-Click Complete Tax Invoice (【🧾 补录发票】)
        $(this.page.body).on("click", ".wire-action-complete-inv-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            const supplier = $(this).attr("data-supplier");
            const bill_no = $(this).attr("data-bill-no");
            self.open_complete_invoice_modal(pi_name, supplier, bill_no);
        });

        // 1-Click Create PR Button (【➕ 补建入库单】)
        $(this.page.body).on("click", ".wire-quick-create-pr", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            const supplier = $(this).attr("data-supplier");
            if (pi_name) {
                self.open_receive_stock_modal(pi_name, supplier);
            }
        });

        // 1-Click Create SE Button (【➕ 补建出库单】)
        $(this.page.body).on("click", ".wire-quick-create-se", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            if (!pi_name) return;

            frappe.confirm(
                __("确定要为发票【{0}】立即生成【领料出库单】吗？", [pi_name]),
                async function () {
                    try {
                        frappe.dom.freeze(__("正在生成领料出库单..."));
                        const r = await frappe.call({
                            method: "ashan_cn_procurement.services.wire_transfer_service.create_wire_transfer_stock_entry",
                            args: { pi_name: pi_name },
                        });
                        frappe.dom.unfreeze();
                        if (r.message && r.message.success) {
                            frappe.show_alert({
                                message: r.message.message || __("领料出库单生成成功！"),
                                indicator: "green",
                            }, 5);
                            self.refresh_all();
                        }
                    } catch (err) {
                        frappe.dom.unfreeze();
                        console.error("Failed to create stock entry:", err);
                        frappe.msgprint((err && err.message) || __("生成领料出库单失败，请重试"));
                    }
                }
            );
        });

        // 1-Click Create RR Button (【➕ 补建整算单】)
        $(this.page.body).on("click", ".wire-quick-create-rr", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            if (!pi_name) return;

            frappe.confirm(
                __("确定要为发票【{0}】立即生成【自办电汇整算单】吗？", [pi_name]),
                async function () {
                    try {
                        frappe.dom.freeze(__("正在生成电汇整算单..."));
                        const r = await frappe.call({
                            method: "ashan_cn_procurement.services.wire_transfer_service.create_wire_transfer_reimbursement_request",
                            args: { pi_name: pi_name },
                        });
                        frappe.dom.unfreeze();
                        if (r.message && r.message.success) {
                            frappe.show_alert({
                                message: r.message.message || __("电汇整算单生成成功！"),
                                indicator: "green",
                            }, 5);
                            self.refresh_all();
                        }
                    } catch (err) {
                        frappe.dom.unfreeze();
                        const handled = window.AshanUI && typeof AshanUI.tryShowQuotaErrorModal === "function"
                            ? AshanUI.tryShowQuotaErrorModal(err, { pi_name: pi_name })
                            : false;
                        if (!handled) {
                            console.error("Failed to create reimbursement request:", err);
                            frappe.msgprint((err && err.message) || __("生成电汇整算单失败，请重试"));
                        }
                    }
                }
            );
        });

        $(this.page.body).on("click", ".wire-quota-inspect-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const key = String($(this).attr("data-key") || $(this).closest("tr").attr("data-key") || "");
            const row = (self.table_data || []).find((r) => String(self.get_row_key(r)) === key);
            if (row && (row.occupancies || row.occupied_amount > 0 || row.is_overclaimed)) {
                AshanUI.showInvoiceQuotaOccupancyModal({
                    pi_name: row.pi_name,
                    bill_no: row.bill_no,
                    grand_total: row.grand_total,
                    occupied_amount: row.occupied_amount,
                    available_amount: row.net_available_amount,
                    is_overclaimed: row.is_overclaimed,
                    overclaimed_amount: row.overclaimed_amount,
                    occupancies: row.occupancies || [],
                });
                return;
            }
            const piName = $(this).attr("data-pi") || "";
            if (piName) {
                AshanUI.inspectInvoiceQuota({ pi_name: piName });
            }
        });

        // 1-Click Create Payment Entry Button (【➕ 新建付款】)
        $(this.page.body).on("click", ".wire-quick-create-pe", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const pi_name = $(this).attr("data-pi");
            const supplier = $(this).attr("data-supplier");
            const amt = $(this).attr("data-amt");
            const total = $(this).attr("data-total");
            if (pi_name) {
                self.open_create_payment_modal(pi_name, supplier, amt, total);
            }
        });

        this.get_table_runtime().bindWheel();

        // Row Checkbox Click
        $(this.page.body).on("change", ".picker-row-checkbox", function () {
            const key = $(this).attr("data-key");
            const is_checked = $(this).is(":checked");
            const row = self.table_data.find((r) => self.get_row_key(r) === key);
            if (!row) return;

            if (is_checked) {
                if (self.active_company === "All" && !self.locked_company) {
                    self.locked_company = row.company;
                }
                if (self.locked_company && row.company !== self.locked_company) {
                    $(this).prop("checked", false);
                    return;
                }
                self.selected_map.set(key, row);
                $(this).closest("tr").addClass("row-selected");
            } else {
                self.selected_map.delete(key);
                $(this).closest("tr").removeClass("row-selected");
                if (self.selected_map.size === 0) {
                    self.locked_company = null;
                }
            }
            self.update_action_summary();
        });

        // Select All / Clear Selection
        $(this.page.body).on("change", "#wire-select-all-header", function () {
            if ($(this).is(":checked")) {
                self.select_all_visible();
            } else {
                self.clear_selection();
            }
        });
        $(this.page.body).on("click", "#wire-select-all-btn", () => this.select_all_visible());
        $(this.page.body).on("click", "#wire-clear-sel-btn", () => this.clear_selection());

        // Click on doc link to open Detail Modal
        $(this.page.body).on("click", ".picker-doc-clickable-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                self.show_doc_detail_modal(dt, nm);
            }
        });

        $(this.page.body).on("click", "#wire-table-tbody tr[data-doctype][data-name]", function (e) {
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

            if ($(e.target).closest("input, button, a, .picker-doc-clickable-link, .wire-action-receive-btn, .wire-action-complete-inv-btn, .wire-quick-create-btn").length) {
                return;
            }
            const dt = $(this).attr("data-doctype") || "Purchase Invoice";
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                self.show_doc_detail_modal(dt, nm);
            }
        });
    }

    async refresh_all() {
        await Promise.all([this.load_kpis(), this.load_table_data()]);
        this.render_kpis();
    }

    async load_kpis() {
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.wire_transfer_service.get_wire_transfer_overview_kpis",
                args: { company: this.active_company },
            });
            if (r.message && r.message.kpis) {
                this.kpis = r.message.kpis;
            }
        } catch (e) {
            console.error("Failed to load wire transfer KPIs:", e);
        }
    }

    render_kpis() {
        const total = this.kpis.total?.count || 0;
        const pending = this.kpis.pending_payment?.count || 0;
        const totalAmt = this.fmt_money(this.kpis.total?.amount || 0);
        // section badge removed
    }

    async load_table_data() {
        const request_id = (this._table_request_id || 0) + 1;
        this._table_request_id = request_id;
        const method = this.view_mode === "doc"
            ? "ashan_cn_procurement.services.wire_transfer_service.get_wire_transfer_doc_summary_rows"
            : "ashan_cn_procurement.services.wire_transfer_service.get_wire_transfer_picker_rows";

        try {
            const r = await frappe.call({
                method: method,
                args: {
                    company: this.active_company,
                    filters: this.filters,
                },
            });
            if (request_id !== this._table_request_id) return;
            this.table_data = (r.message && r.message.rows) ? r.message.rows : [];
            this.get_table_runtime().render(this.table_data, { resetSort: true });
        } catch (e) {
            console.error("Failed to load wire transfer table data:", e);
        }
    }

    get_row_key(r) {
        return this.view_mode === "doc" ? r.pi_name : (r.pii_name || `${r.pi_name}_${r.item_code}`);
    }

    get_table_runtime() {
        if (this._tableRuntime) return this._tableRuntime;
        const self = this;
        this._tableRuntime = AshanUI.createTableProfileRuntime({
            name: "wire_transfer_picker",
            bottomMargin: 24,
            minHeight: 360,
            getSelectors: () => ({
                scrollEl: $(self.page.body).find("#wire-main-table-scroll")[0],
                thead: $(self.page.body).find("#wire-table-thead")[0],
                tbody: $(self.page.body).find("#wire-table-tbody")[0],
                tfoot: $(self.page.body).find("#wire-table-tfoot")[0],
            }),
            getRowKey: (r) => self.get_row_key(r),
            getHeaderSpec: () => ({
                key: `${self.view_mode}`,
                html: self.build_header_html(),
            }),
            buildRowHtml: (r, idx) => self.build_row_html(r, idx),
            getEmptySpec: () => {
                const col_span = self.view_mode === "doc" ? 19 : 21;
                return {
                    key: `${self.view_mode}|${col_span}`,
                    html: `
                        <tr>
                            <td colspan="${col_span}">
                                <div class="picker-empty-state">
                                    <div class="picker-empty-text">当前暂无符合条件的自办电汇记录，点击上方“新建自办电汇”即可开始录入。</div>
                                </div>
                            </td>
                        </tr>
                    `,
                };
            },
            getFooterSpec: (rows) => self.build_footer_spec(rows),
            onAfterRender: () => {
                self.update_action_summary();
                self.sync_top_scrollbar_width();
            },
        });
        return this._tableRuntime;
    }

    render_table() {
        this.get_table_runtime().render(this.table_data || []);
    }

    adjust_table_height() {
        this.get_table_runtime().adjustHeight();
    }

    build_header_html() {
        let ths = `
            <th class="picker-col-sticky-1">#</th>
            <th class="picker-col-sticky-2 picker-col-checkbox-th col-w-check">
                <input type="checkbox" id="wire-select-all-header" class="picker-header-checkbox" title="全选/取消全选" />
            </th>
            <th class="picker-col-company col-w-company-badge">所属公司</th>
        `;

        if (this.view_mode === "doc") {
            ths += `
                <th class="picker-col-docname col-w-docname">单据编号</th>
                <th class="picker-col-date col-w-date">单据日期</th>
                <th class="picker-col-status col-w-status">单据状态</th>
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                <th class="picker-col-status col-w-status">票据类型</th>
                <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                <th class="picker-col-money col-w-money">单据总额</th>
                <th class="picker-col-money col-w-money">已占额度</th>
                <th class="picker-col-money col-w-money">剩余可用</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联出库单</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联整算单</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联付款单</th>
                <th class="picker-col-user col-w-user text-center">制单人</th>
                <th class="picker-col-action col-w-action text-center">操作</th>
            `;
        } else {
            ths += `
                <th class="picker-col-docname col-w-docname">单据编号</th>
                <th class="picker-col-date col-w-date">单据日期</th>
                <th class="picker-col-status col-w-status">单据状态</th>
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                <th class="picker-col-item-code col-w-item-code">物料代码</th>
                <th class="picker-col-name col-w-fluid">物料名称</th>
                <th class="picker-col-spec">规格型号</th>
                <th class="picker-col-qty-val col-w-qty">数量</th>
                <th class="picker-col-uom col-w-uom">单位</th>
                <th class="picker-col-rate col-w-rate">单价</th>
                <th class="picker-col-status col-w-tax-rate">税率 %</th>
                <th class="picker-col-money col-w-tax-amount">税额</th>
                <th class="picker-col-money col-w-money">单据总额</th>
                <th class="picker-col-money col-w-money">待付金额</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                <th class="picker-col-user col-w-user text-center">制单人</th>
                <th class="picker-col-action col-w-action text-center">操作</th>
            `;
        }
        return `<tr>${ths}</tr>`;
    }

    render_table_header() {
        AshanUI.keyedTable.syncHeader("#wire-table-thead", `${this.view_mode}`, this.build_header_html());
    }

    build_row_html(r, idx) {
        const esc = frappe.utils.escape_html;
        const key = this.get_row_key(r);
        const is_selected = this.selected_map.has(key);
        const compMeta = window.AshanUI?.formatCompanyShort
            ? AshanUI.formatCompanyShort(r.company)
            : { html: `<span class="picker-company-badge">${esc(r.company || "-")}</span>` };
        let tr_html = `
            <tr data-key="${esc(key)}" data-doctype="Purchase Invoice" data-name="${esc(r.pi_name)}" class="ashan-row-clickable ${is_selected ? "row-selected" : ""}">
                <td class="picker-col-sticky-1">${idx + 1}</td>
                <td class="picker-col-sticky-2">
                    <input type="checkbox" class="picker-row-checkbox" data-key="${esc(key)}" ${is_selected ? "checked" : ""} />
                </td>
                <td class="picker-col-company">${compMeta.html}</td>
        `;

        const is_draft = (r.docstatus === 0);
        const lifecycle_badge = is_draft
            ? `<span class="ashan-status-badge ashan-status-amber">草稿</span>`
            : `<span class="ashan-status-badge ashan-status-green">已完成</span>`;

        let action_btns = `<div class="wire-table-actions">`;
        if (is_draft) {
            action_btns += `<button type="button" class="btn btn-xs btn-primary wire-action-submit-btn" data-pi="${esc(r.pi_name)}" title="提交电汇单据并完成入库过账">提交</button>`;
        } else {
            action_btns += `<span class="text-muted">-</span>`;
        }
        action_btns += `</div>`;

        if (this.view_mode === "doc") {
            const inv_type_badge = r.is_temporary_estimate
                ? `<span class="ashan-status-badge ashan-status-amber">暂估发票</span>`
                : (r.invoice_type === "专用发票"
                    ? `<span class="ashan-status-badge ashan-status-purple">专用发票</span>`
                    : `<span class="ashan-status-badge ashan-status-blue">普通发票</span>`);

            tr_html += `
                <td class="picker-col-docname">
                    <span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${esc(r.pi_name)}">
                        ${esc(r.pi_name)}
                    </span>
                </td>
                <td class="picker-col-date">${esc(r.bill_date || r.posting_date || "-")}</td>
                <td class="picker-col-status">${lifecycle_badge}</td>
                <td class="picker-col-supplier">${frappe.utils.escape_html(r.supplier || "-")}</td>
                <td class="picker-col-bill-no col-w-bill-no">${frappe.utils.escape_html(r.bill_no || "暂估待补票")}</td>
                <td class="picker-col-status">${inv_type_badge}</td>
                ${(() => {
                    const detailCell = (window.AshanUI && AshanUI.formatDocDetailsCell)
                        ? AshanUI.formatDocDetailsCell(r.custom_doc_details, r.doc_details_full, r.item_count || r.doc_details_count, "单据明细")
                        : { attrs: "", html: this.render_doc_badges(r.custom_doc_details) };
                    return `<td class="picker-col-doc-details col-w-fluid"${detailCell.attrs}>${detailCell.html}</td>`;
                })()}
                <td class="picker-col-money picker-money-cell">${this.fmt_money(r.grand_total)}</td>
                <td class="picker-col-money picker-money-cell">${flt(r.occupied_amount) > 0 ? `<span class="ashan-quota-occupied-link wire-quota-inspect-btn" data-key="${frappe.utils.escape_html(key)}" data-pi="${frappe.utils.escape_html(r.pi_name)}" title="点击查看占用单据">${this.fmt_money(r.occupied_amount)}</span>` : `<span class="ashan-text-muted">${this.fmt_money(0)}</span>`}${r.is_overclaimed ? `<span class="ashan-quota-overclaimed-badge wire-quota-inspect-btn" data-key="${frappe.utils.escape_html(key)}" data-pi="${frappe.utils.escape_html(r.pi_name)}">超额</span>` : ""}</td>
                <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.net_available_amount)}</strong></td>
                <td class="picker-col-linked-doc">${this.render_linked_badges(r.linked_pr_names, "purchase-receipt", r.pi_name, r.supplier, null, r.has_stock_items)}</td>
                <td class="picker-col-linked-doc">${this.render_linked_badges(r.linked_se_names, "stock-entry", r.pi_name, r.supplier, null, r.has_stock_items)}</td>
                <td class="picker-col-linked-doc">${this.render_linked_badges(r.linked_rr_names, "reimbursement-request", r.pi_name, r.supplier, null, r.has_stock_items)}</td>
                <td class="picker-col-linked-doc">${this.render_linked_badges(r.linked_pe_names, "payment-entry", r.pi_name, r.supplier, r.net_available_amount || r.outstanding_amount, r.has_stock_items, r.grand_total || r.total_amount)}</td>
                <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                <td class="picker-col-action text-center">${action_btns}</td>
            `;
        } else {
            tr_html += `
                <td class="picker-col-docname">
                    <span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${esc(r.pi_name)}">
                        ${esc(r.pi_name)}
                    </span>
                </td>
                <td class="picker-col-date">${esc(r.bill_date || r.posting_date || "-")}</td>
                <td class="picker-col-status">${lifecycle_badge}</td>
                <td class="picker-col-supplier">${frappe.utils.escape_html(r.supplier || "-")}</td>
                <td class="picker-col-bill-no col-w-bill-no">${frappe.utils.escape_html(r.bill_no || "暂估待补票")}</td>
                <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code || "-")}</strong></td>
                <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || r.item_code || "-")}</td>
                <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "-")}</td>
                <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.qty).toFixed(2)}</strong></td>
                <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                <td class="picker-col-rate picker-money-cell">${this.fmt_money(r.rate)}</td>
                <td class="picker-col-status ashan-cell-center">${flt(r.tax_rate)}%</td>
                <td class="picker-col-money picker-money-cell">${this.fmt_money(r.tax_amount)}</td>
                <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.total_amount || r.amount)}</strong></td>
                <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.net_available_amount)}</strong></td>
                <td class="picker-col-linked-doc">${this.render_linked_badges(r.linked_pr_names, "purchase-receipt", r.pi_name, r.supplier, null, r.has_stock_items)}</td>
                <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                <td class="picker-col-action text-center">${action_btns}</td>
            `;
        }

        tr_html += `</tr>`;
        return tr_html;
    }

    render_table_rows() {
        this.get_table_runtime().render(this.table_data || []);
    }

    build_footer_spec(rows) {
        const list = rows || [];
        if (!list.length) return { key: "__EMPTY__", html: "" };
        let total_qty = 0;
        let total_amt = 0;
        let total_tax = 0;
        let total_grand = 0;
        let total_outstanding = 0;

        list.forEach((r) => {
            total_qty += flt(r.qty || r.total_qty || 0);
            total_amt += flt(r.amount || r.grand_total || 0);
            total_tax += flt(r.tax_amount || 0);
            total_grand += flt(r.total_amount || r.grand_total || 0);
            total_outstanding += flt(r.net_available_amount !== undefined ? r.net_available_amount : (r.outstanding_amount || 0));
        });

        const prefix_cols = 3;
        let foot_html = `
            <tr>
                <td colspan="${prefix_cols}" class="picker-col-sticky-foot">合计 (共 ${list.length} 笔)</td>
        `;

        if (this.view_mode === "doc") {
            foot_html += `
                <td colspan="7"></td>
                <td class="picker-money-cell"><strong>${this.fmt_money(total_grand)}</strong></td>
                <td></td>
                <td class="picker-money-cell"><strong>${this.fmt_money(total_outstanding)}</strong></td>
                <td colspan="6"></td>
            `;
        } else {
            foot_html += `
                <td colspan="8"></td>
                <td class="picker-qty-cell"><strong>${total_qty.toFixed(2)}</strong></td>
                <td></td>
                <td></td>
                <td></td>
                <td class="picker-money-cell"><strong>${this.fmt_money(total_tax)}</strong></td>
                <td class="picker-money-cell"><strong>${this.fmt_money(total_grand || total_amt)}</strong></td>
                <td class="picker-money-cell"><strong>${this.fmt_money(total_outstanding)}</strong></td>
                <td colspan="3"></td>
            `;
        }

        foot_html += `</tr>`;
        return {
            key: `${this.view_mode}|${list.length}|${total_qty.toFixed(2)}|${total_grand.toFixed(2)}|${total_outstanding.toFixed(2)}`,
            html: foot_html,
        };
    }

    render_table_footer() {
        const spec = this.build_footer_spec(this.table_data || []);
        AshanUI.keyedTable.syncFooter("#wire-table-tfoot", spec.key, spec.html);
    }
update_action_summary() {
        const count = this.selected_map.size;
        let total_amt = 0;
        this.selected_map.forEach((r) => {
            total_amt += flt(r.net_available_amount || r.total_amount || r.grand_total || 0);
        });

        $("#wire-selected-count").text(count);
        $("#wire-selected-amount").text(this.fmt_money(total_amt));
    }

    select_all_visible() {
        this.selected_map.clear();
        this.table_data.forEach((r) => {
            const key = this.get_row_key(r);
            this.selected_map.set(key, r);
        });
        $(".picker-row-checkbox").prop("checked", true);
        $("#wire-table-tbody tr").addClass("row-selected");
        this.update_action_summary();
    }

    clear_selection() {
        this.selected_map.clear();
        this.locked_company = null;
        $(".picker-row-checkbox").prop("checked", false);
        $("#wire-table-tbody tr").removeClass("row-selected");
        $("#wire-select-all-header").prop("checked", false);
        this.update_action_summary();
    }

    sync_top_scrollbar_width() {
        // 顶部辅助滚动条已废弃，统一使用 ashan-table-wrapper 底端滚动结构
    }

    fmt_money(val) {
        return (window.AshanUI && AshanUI.formatMoney) ? AshanUI.formatMoney(val) : `¥ ${flt(val).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    render_doc_badges(doc_details_str) {
        if (!doc_details_str) return "-";
        const items = doc_details_str.split("、").map((s) => s.trim()).filter(Boolean);
        if (!items.length) return "-";
        return items.map((it) => {
            const match = it.match(/^(.+?)\s*\((.+?)\)$/);
            if (match) {
                return `<span class="ashan-doc-detail-badge"><span class="badge-item-name">${frappe.utils.escape_html(match[1])}</span><span class="badge-item-qty">${frappe.utils.escape_html(match[2])}</span></span>`;
            }
            return `<span class="ashan-doc-detail-badge">${frappe.utils.escape_html(it)}</span>`;
        }).join(" ");
    }

    render_linked_badges(linked_str, doctype_class, pi_name, supplier, amount, has_stock_items = true, grand_total = 0) {
        if ((doctype_class === "purchase-receipt" || doctype_class === "stock-entry") && has_stock_items === false) {
            return `<span class="picker-not-required-badge" title="纯非库存/服务类物料，无需实物出入库">/</span>`;
        }

        const names = linked_str ? linked_str.split(/[、,]/).map((s) => s.trim()).filter(Boolean) : [];
        if (names.length) {
            const esc = frappe.utils.escape_html;
            const dt = this.get_doctype_by_class(doctype_class);
            if (names.length === 1) {
                return `<div class="picker-linked-wrap"><span class="picker-linked-badge badge-${doctype_class} picker-doc-clickable-link" data-doctype="${dt}" data-name="${esc(names[0])}">${esc(names[0])}</span></div>`;
            }
            const tipAttrs = window.AshanUI && AshanUI.buildTooltipAttrs
                ? AshanUI.buildTooltipAttrs(names.map((nm, i) => `${i + 1}. ${nm}`).join("\n"), `关联单据 (共 ${names.length} 张)`, true)
                : "";
            return `<div class="picker-linked-wrap" ${tipAttrs}><span class="picker-linked-badge badge-${doctype_class} picker-doc-clickable-link" data-doctype="${dt}" data-name="${esc(names[0])}">${esc(names[0])}</span><span class="ashan-cell-count-hint"> 等${names.length}张</span></div>`;
        }

        const pi_attr = pi_name ? `data-pi="${frappe.utils.escape_html(pi_name)}"` : "";
        const sup_attr = supplier ? `data-supplier="${frappe.utils.escape_html(supplier)}"` : "";
        const amt_attr = amount !== undefined ? `data-amt="${amount}"` : "";
        const total_attr = grand_total ? `data-total="${grand_total}"` : "";

        if (doctype_class === "purchase-receipt") {
            return `<button type="button" class="wire-quick-create-btn wire-quick-create-pr" ${pi_attr} ${sup_attr} title="为此发票一键补建采购入库单">➕ 补建入库单</button>`;
        }
        if (doctype_class === "stock-entry") {
            return `<button type="button" class="wire-quick-create-btn wire-quick-create-se" ${pi_attr} ${sup_attr} title="为此发票一键补建领料出库单">➕ 补建出库单</button>`;
        }
        if (doctype_class === "reimbursement-request") {
            return `<button type="button" class="wire-quick-create-btn wire-quick-create-rr" ${pi_attr} ${sup_attr} title="为此发票一键补建电汇整算单">➕ 补建整算单</button>`;
        }
        if (doctype_class === "payment-entry") {
            return `<button type="button" class="wire-quick-create-btn wire-quick-create-pe" ${pi_attr} ${sup_attr} ${amt_attr} ${total_attr} title="为此发票一键新建电汇付款单">➕ 新建付款</button>`;
        }

        return `<span class="picker-linked-none">-</span>`;
    }

    get_doctype_by_class(cls) {
        if (cls === "purchase-receipt") return "Purchase Receipt";
        if (cls === "stock-entry") return "Stock Entry";
        if (cls === "purchase-invoice") return "Purchase Invoice";
        if (cls === "reimbursement-request") return "Reimbursement Request";
        if (cls === "payment-entry") return "Payment Entry";
        return "";
    }

    // =========================================================================
    // Batch creation of stock issues and reimbursement requests.
    // =========================================================================

    async batch_issue_selected_stock() {
        const self = this;
        const pi_names = [];
        this.selected_map.forEach((row) => {
            if (row.pi_name && !pi_names.includes(row.pi_name)) {
                pi_names.push(row.pi_name);
            }
        });

        if (pi_names.length === 0) {
            frappe.msgprint(__("请先勾选需要出库的自办电汇发票记录！"));
            return;
        }

        frappe.confirm(
            __(
                "将为已选的 {0} 笔自办发票生成并提交领料出库单及整算单。该操作会影响库存和结算状态，确认继续？",
                [pi_names.length]
            ),
            async function () {
                if (self._batchIssuing) return;
                self._batchIssuing = true;
                try {
                    frappe.dom.freeze(__("正在批量生成出库单与关联整算单..."));
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.wire_transfer_service.issue_all_wire_transfer_stock",
                        args: { pi_names },
                    });
                    frappe.dom.unfreeze();

                    if (r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("领料出库单及整算单已生成并提交。"),
                            indicator: "green",
                        }, 5);
                        self.clear_selection();
                        self.refresh_all();
                    }
                } catch (e) {
                    frappe.dom.unfreeze();
                    console.error("Failed to issue stock:", e);
                    frappe.msgprint((e && e.message) || __("批量生成出库单及整算单失败，请重试"));
                } finally {
                    self._batchIssuing = false;
                }
            }
        );
    }

    // =========================================================================
    // One-Click Action: 确认入库弹窗
    // =========================================================================

    open_receive_stock_modal(pi_name, supplier, source_doc = null) {
        const self = this;
        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("确认到货入库 · {0}", [pi_name]),
            size: "medium",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "receive_html",
                },
            ],
            primary_action_label: __("确认入库"),
            primary_action: async function () {
                const auto_issue = d.$wrapper.find("#modal-recv-auto-issue").is(":checked") ? 1 : 0;
                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.wire_transfer_service.receive_wire_transfer_stock",
                        args: {
                            pi_names: [pi_name],
                            auto_issue: auto_issue,
                        },
                    });
                    if (r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("到货入库成功！"),
                            indicator: "green",
                        }, 5);
                        self.refresh_all();
                        if (source_doc) {
                            self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (e) {
                    console.error("Failed to receive stock:", e);
                    frappe.msgprint(e.message || __("确认入库失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
            secondary_action_label: __("取消"),
            secondary_action: function () {
                d.hide();
            },
        });

        const html = `
            <div class="ashan-smart-modal-body">
                <div class="ashan-smart-section">
                    <p class="text-slate-700 font-medium">确认供应商 <strong>${frappe.utils.escape_html(supplier || "-")}</strong> 的物料已送达厂区？</p>
                    <div class="ashan-smart-toggle-box ashan-smart-toggle-first">
                        <input type="checkbox" id="modal-recv-auto-issue" checked />
                        <span>同步生成领料出库单</span>
                    </div>
                </div>
            </div>
        `;

        d.fields_dict.receive_html.$wrapper.html(html);
        d.show();
    }

    // =========================================================================
    // One-Click Action: 补录税局正式发票弹窗
    // =========================================================================

    open_complete_invoice_modal(pi_name, supplier, current_bill_no, source_doc = null) {
        const self = this;
        const targetComp = (source_doc && source_doc.company)
            || (this.active_company && this.active_company !== "All" ? this.active_company : "");
        const docGrandTotal = source_doc && source_doc.grand_total !== undefined ? flt(source_doc.grand_total, 2) : null;
        let linked_ti = null;
        let tiPicker = null;
        let cleanupTiInput = null;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("补录税局正式发票 · {0}", [pi_name]),
            size: "medium",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            onHide: () => {
                if (typeof cleanupTiInput === "function") cleanupTiInput();
            },
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "inv_html",
                },
            ],
            primary_action_label: __("确认补录发票"),
            primary_action: async function () {
                const $wrap = d.fields_dict.inv_html.$wrapper;
                const bill_no = ($wrap.find("#modal-comp-bill-no").val() || "").trim();
                const bill_date = $wrap.find("#modal-comp-bill-date").val();
                const invoice_type = $wrap.find("#modal-comp-inv-type").val();

                if (invoice_type !== "无发票" && !bill_no) {
                    frappe.msgprint(__("请输入有效的正式发票号码！"));
                    return;
                }

                if (invoice_type !== "无发票" && bill_no && tiPicker) {
                    const ok = await tiPicker.verifyBeforeSubmit({
                        billNo: bill_no,
                        docname: pi_name,
                        linkedTi: linked_ti,
                        dialogTotal: docGrandTotal,
                        dialogSupplier: supplier,
                    });
                    if (!ok) return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.wire_transfer_service.complete_wire_transfer_invoice",
                        args: {
                            pi_name: pi_name,
                            bill_no: bill_no,
                            bill_date: bill_date,
                            invoice_type: invoice_type,
                        },
                    });
                    if (r.message && r.message.success) {
                        if (typeof cleanupTiInput === "function") cleanupTiInput();
                        frappe.show_alert({
                            message: r.message.message || __("正式发票登记成功！"),
                            indicator: "green",
                        }, 5);
                        self.refresh_all();
                        if (source_doc) {
                            self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (e) {
                    console.error("Failed to complete invoice:", e);
                    frappe.msgprint(e.message || __("补录正式发票失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
            secondary_action_label: __("取消"),
            secondary_action: function () {
                if (typeof cleanupTiInput === "function") cleanupTiInput();
                d.hide();
            },
        });

        const html = `
            <div class="ashan-smart-modal-body">
                <div class="ashan-smart-section">
                    <p class="text-slate-600 text-xs mb-2">当前单据为暂估入库（原暂估号: <code>${frappe.utils.escape_html(current_bill_no || "-")}</code>），录入收到税局发票：</p>
                    <div class="ashan-smart-grid-2">
                        <div class="ashan-smart-field">
                            <div class="ashan-po-label-row">
                                <label class="ashan-smart-field-label">正式发票号码 <span class="req">*</span></label>
                                <span class="ashan-ti-btn-row">
                                    <span id="comp-ti-upload-status" class="ashan-ti-upload-status"></span>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-comp-pick-ti">筛选/选择</button>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-comp-upload-ti">上传</button>
                                    <input type="file" id="comp-ti-file-input" class="ashan-ti-hidden" accept=".pdf,.zip" multiple>
                                </span>
                            </div>
                            <div class="ashan-suggest-wrapper">
                                <input type="text" class="ashan-smart-control" id="modal-comp-bill-no" placeholder="输入发票尾号联想，或点击筛选/上传..." autocomplete="off" />
                            </div>
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">单据日期</label>
                            <input type="date" class="ashan-smart-control" id="modal-comp-bill-date" value="${window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.nowdate())}" />
                        </div>
                        <div class="ashan-smart-field wire-detail-grid-span2">
                            <label class="ashan-smart-field-label">发票类型</label>
                            <div class="ashan-segmented-control">
                                <button type="button" class="ashan-segment-btn modal-comp-type-btn active" data-type="专用发票">增值税专用发票</button>
                                <button type="button" class="ashan-segment-btn modal-comp-type-btn" data-type="普通发票">普通发票</button>
                                <button type="button" class="ashan-segment-btn modal-comp-type-btn" data-type="无发票">无发票</button>
                            </div>
                            <input type="hidden" id="modal-comp-inv-type" value="专用发票" />
                        </div>
                    </div>
                    <div id="comp-ti-bar" class="ashan-ti-bar-host ashan-ti-hidden"></div>
                </div>
            </div>
        `;

        const $wrap = d.fields_dict.inv_html.$wrapper;
        $wrap.html(html);

        const $billInput = $wrap.find("#modal-comp-bill-no");
        const $tiBarHost = $wrap.find("#comp-ti-bar");

        const refreshCompTiBar = () => {
            if (!tiPicker) return;
            tiPicker.renderComparisonBar($tiBarHost, linked_ti, {
                dialogTotal: docGrandTotal,
                dialogSupplier: supplier || "",
                showRecalc: false,
                onDetach: () => {
                    linked_ti = null;
                    refreshCompTiBar();
                },
            });
        };

        $wrap.on("click", ".modal-comp-type-btn", function () {
            const tp = $(this).attr("data-type");
            $wrap.find(".modal-comp-type-btn").removeClass("active");
            $(this).addClass("active");
            $wrap.find("#modal-comp-inv-type").val(tp);
            if (tp === "无发票") {
                linked_ti = null;
                refreshCompTiBar();
                $billInput.val("").prop("disabled", true);
                $wrap.find("#btn-comp-pick-ti, #btn-comp-upload-ti").prop("disabled", true);
            } else {
                $billInput.prop("disabled", false);
                $wrap.find("#btn-comp-pick-ti, #btn-comp-upload-ti").prop("disabled", false);
            }
        });

        d.show();

        tiPicker = new AshanUI.TaxInvoicePicker({
            company: targetComp,
            supplier: supplier || "",
        });
        tiPicker.preload();

        const applyTaxDocToComp = (taxDoc) => {
            if (!taxDoc) return;
            linked_ti = taxDoc;
            $billInput.val(taxDoc.invoice_no || "").prop("disabled", false);
            $wrap.find("#btn-comp-pick-ti, #btn-comp-upload-ti").prop("disabled", false);
            if (taxDoc.issue_date) {
                $wrap.find("#modal-comp-bill-date").val(String(taxDoc.issue_date).slice(0, 10));
            }
            const mappedType = tiPicker.mapInvoiceType(taxDoc.invoice_type);
            $wrap.find(".modal-comp-type-btn").removeClass("active");
            $wrap.find(`.modal-comp-type-btn[data-type="${mappedType}"]`).addClass("active");
            $wrap.find("#modal-comp-inv-type").val(mappedType);
            refreshCompTiBar();
            frappe.show_alert({
                message: __("已关联税局发票【{0}】（{1}）", [
                    taxDoc.invoice_no,
                    AshanUI.formatMoney ? AshanUI.formatMoney(flt(taxDoc.payable_total || 0)) : flt(taxDoc.payable_total || 0).toFixed(2),
                ]),
                indicator: "green",
            }, 4);
        };

        cleanupTiInput = tiPicker.wireInput($billInput, {
            isDisabled: () => $wrap.find("#modal-comp-inv-type").val() === "无发票",
            onManualChange: (val) => {
                if (linked_ti && val !== String(linked_ti.invoice_no || "").trim()) {
                    linked_ti = null;
                    refreshCompTiBar();
                }
            },
            onSelect: applyTaxDocToComp,
        });

        $wrap.on("click", "#btn-comp-pick-ti", () => {
            if ($wrap.find("#modal-comp-inv-type").val() === "无发票") return;
            tiPicker.openPickerModal({ onSelect: applyTaxDocToComp });
        });

        $wrap.on("click", "#btn-comp-upload-ti", () => {
            if ($wrap.find("#modal-comp-inv-type").val() === "无发票") return;
            $wrap.find("#comp-ti-file-input").val("").trigger("click");
        });

        $wrap.on("change", "#comp-ti-file-input", function () {
            if (this.files && this.files.length) {
                tiPicker.handleUpload(this.files, {
                    $status: $wrap.find("#comp-ti-upload-status"),
                    onSelect: applyTaxDocToComp,
                });
            }
        });
    }

    // =========================================================================
    // Create Self-Service Wire Transfer Modal
    // =========================================================================

    open_create_wire_transfer_modal() {
        const self = this;
        const default_company = window.AshanWorkContext?.resolveDefaultCompany
            ? window.AshanWorkContext.resolveDefaultCompany(this.companies)
            : (this.active_company !== "All" ? this.active_company : (this.companies[0]?.name || ""));

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("新建自办电汇"),
            size: "extra-large",
            static: true,
            hasCustomFooter: true,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "form_html",
                },
            ],
            primary_action_label: __("生成自办电汇单据"),
            primary_action: async function () {
                await self.submit_create_wire_transfer(d);
            },
            secondary_action_label: __("关闭"),
            secondary_action: function () {
                d.hide();
            },
        });

        let company_options = `${default_company ? "" : '<option value="" selected>请选择公司</option>'}` + this.companies.map((c) => `<option value="${frappe.utils.escape_html(c.name)}" ${c.name === default_company ? 'selected' : ''}>${frappe.utils.escape_html(c.company_name || c.name)}</option>`).join("");

        const form_html = `
            <div class="ashan-smart-modal-body">
                <!-- Section 1: Basic Info & Invoice Arrival Mode -->
                <div class="ashan-smart-section">
                    <div class="ashan-smart-section-header">
                        <div class="ashan-smart-section-title">
                            <span>电汇业务与票物状态</span>
                        </div>
                    </div>
                    <div class="ashan-smart-grid-4">
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">所属公司 <span class="req">*</span></label>
                            <select id="modal-wire-company" class="ashan-smart-control">
                                ${company_options}
                            </select>
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">供应商名称 <span class="req">*</span></label>
                            <input type="text" class="ashan-smart-control" id="modal-wire-supplier" placeholder="输入或搜索供应商..." />
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">发票到票情况</label>
                            <div class="ashan-segmented-control" id="modal-wire-invoice-arrival-control">
                                <button type="button" class="ashan-segment-btn wire-inv-arrival-btn active" data-arrival="real">🟢 正式发票已到</button>
                                <button type="button" class="ashan-segment-btn wire-inv-arrival-btn" data-arrival="estimate">🟡 暂估入库(票未到)</button>
                            </div>
                            <input type="hidden" id="modal-wire-is-estimate" value="0" />
                        </div>
                        <div class="ashan-smart-field" id="modal-wire-bill-no-container">
                            <label class="ashan-smart-field-label">发票号码 <span class="req">*</span></label>
                            <input type="text" class="ashan-smart-control" id="modal-wire-bill-no" placeholder="输入税局发票号..." />
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">业务/发票日期</label>
                            <input type="date" class="ashan-smart-control" id="modal-wire-bill-date" value="${window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.nowdate())}" />
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">发票类型</label>
                            <div class="ashan-segmented-control" aria-label="发票类型">
                                <button type="button" class="ashan-segment-btn wire-invoice-type-btn active" data-invoice-type="专用发票">专用发票</button>
                                <button type="button" class="ashan-segment-btn wire-invoice-type-btn" data-invoice-type="普通发票">普通发票</button>
                                <button type="button" class="ashan-segment-btn wire-invoice-type-btn" data-invoice-type="无发票">无发票</button>
                            </div>
                            <input type="hidden" id="modal-wire-inv-type" value="专用发票" />
                        </div>
                        <div class="ashan-smart-field">
                            <label class="ashan-smart-field-label">默认目标仓库</label>
                            <input type="text" class="ashan-smart-control" id="modal-wire-warehouse" placeholder="默认 Goods In Transit..." />
                        </div>
                    </div>

                    <div class="ashan-smart-toggle-box ashan-smart-toggle-item">
                        <input type="checkbox" id="modal-wire-auto-receive" checked />
                        <span><strong>自动入库</strong>：库存物料自动生成采购入库单并完成收货入库</span>
                    </div>
                    <div class="ashan-smart-toggle-box ashan-smart-toggle-item">
                        <input type="checkbox" id="modal-wire-auto-issue" checked />
                        <span><strong>即入即出</strong>：库存物料自动生成领料出库单并完成全部出库</span>
                    </div>
                    <div class="ashan-smart-toggle-box ashan-smart-toggle-item">
                        <input type="checkbox" id="modal-wire-auto-reim" checked />
                        <span><strong>整算单据</strong>：自动生成电汇付款整算单</span>
                    </div>
                    ${(frappe.boot && frappe.boot.ashan_can_manage_bill_folding) ? `
                    <div class="ashan-smart-toggle-box ashan-smart-toggle-item">
                        <input type="checkbox" id="modal-wire-collapse-in-bill" />
                        <span><strong>账单折叠</strong>：在祺富与吉众账单中不展开明细，仅展示整算标题</span>
                    </div>
                    ` : ""}
                </div>

                <!-- Section 2: Items Details Table (The Integrated Sheet & Ledger) -->
                <div class="ashan-po-table-section">
                    <div class="ashan-po-table-wrap">
                        <table class="ashan-po-item-table" id="modal-wire-items-table">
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
                                    <th class="ashan-cell-right col-required"><strong>采购数量</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right col-required"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-center">税率 %</th>
                                    <th class="ashan-cell-right">不含税金额</th>
                                    <th class="ashan-cell-right">税额</th>
                                    <th class="ashan-cell-right">总金额</th>
                                    <th>备注</th>
                                    <th class="ashan-cell-center">操作</th>
                                </tr>
                            </thead>
                            <tbody id="modal-wire-items-tbody"></tbody>
                            <tfoot>
                                <tr>
                                    <td colspan="5" class="ashan-cell-center">电汇款项总计</td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="modal-wire-sum-qty">0.00</span></td>
                                    <td></td>
                                    <td></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-wire-sum-amt">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-wire-sum-tax">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-wire-sum-total">¥ 0.00</span></td>
                                    <td class="ashan-cell-center">
                                        <button type="button" class="ashan-btn-add-row" id="modal-wire-add-row-btn">+ 添加物料行</button>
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

        // Toggle Invoice Arrival Mode (正式发票 vs 暂估入库)
        $formWrap.on("click", ".wire-inv-arrival-btn", function () {
            const arrival = $(this).attr("data-arrival");
            $formWrap.find(".wire-inv-arrival-btn").removeClass("active");
            $(this).addClass("active");

            if (arrival === "estimate") {
                $formWrap.find("#modal-wire-is-estimate").val("1");
                $formWrap.find("#modal-wire-bill-no").val("暂估-系统自动生成").prop("disabled", true);
            } else {
                $formWrap.find("#modal-wire-is-estimate").val("0");
                if ($formWrap.find("#modal-wire-bill-no").val().includes("暂估")) {
                    $formWrap.find("#modal-wire-bill-no").val("");
                }
                $formWrap.find("#modal-wire-bill-no").prop("disabled", false);
            }
        });

        $formWrap.on("click", ".wire-invoice-type-btn", function () {
            const invoice_type = $(this).attr("data-invoice-type");
            $formWrap.find(".wire-invoice-type-btn").removeClass("active");
            $(this).addClass("active");
            $formWrap.find("#modal-wire-inv-type").val(invoice_type);
            const $supp = $formWrap.find("#modal-wire-supplier");
            const $billNo = $formWrap.find("#modal-wire-bill-no");
            if (invoice_type === "无发票") {
                if ($supp.val().trim() && $supp.val().trim() !== "无票供应商") {
                    $supp.data("prev-supplier", $supp.val().trim());
                }
                $supp.val("无票供应商").prop("disabled", true).prop("readonly", true);
                $billNo.val("").prop("disabled", true);
                $formWrap.find("#modal-wire-items-tbody .wire-item-tax-rate").val("0").prop("readonly", true);
            } else {
                const prevSupp = $supp.data("prev-supplier") || "";
                $supp.val($supp.val().trim() === "无票供应商" ? prevSupp : $supp.val()).prop("disabled", false).prop("readonly", false);
                if ($formWrap.find("#modal-wire-is-estimate").val() !== "1") {
                    $billNo.prop("disabled", false);
                }
                $formWrap.find("#modal-wire-items-tbody .wire-item-tax-rate").prop("readonly", false);
            }
            $formWrap.find("#modal-wire-items-tbody tr").each(function () {
                self.recalc_wire_modal_row($(this));
            });
            self.recalc_wire_modal_totals(d);
        });

        // Bind Add Row
        $formWrap.on("click", "#modal-wire-add-row-btn", () => this.add_wire_modal_row(d));

        // Bind Row Delete
        $formWrap.on("click", ".wire-row-delete-btn", function () {
            $(this).closest("tr").remove();
            self.recalc_wire_modal_totals(d);
        });

        // Bind Calculations
        $formWrap.on("input change", ".wire-item-qty, .wire-item-rate, .wire-item-tax-rate", function () {
            const $tr = $(this).closest("tr");
            self.recalc_wire_modal_row($tr);
            self.recalc_wire_modal_totals(d);
        });

        // Autocomplete Item Code
        $formWrap.on("change", ".wire-item-code", async function () {
            const $tr = $(this).closest("tr");
            const code = $(this).val().trim();
            if (!code) return;

            try {
                const item_info = await frappe.db.get_value("Item", code, ["item_name", "stock_uom", "standard_rate", "description"]);
                if (item_info && item_info.message) {
                    const msg = item_info.message;
                    $tr.find(".wire-item-name").val(msg.item_name || code);
                    $tr.find(".wire-item-uom").val(msg.stock_uom || "Nos");
                    const $spec = $tr.find(".wire-item-spec");
                    if (!$spec.val().trim()) {
                        $spec.val(msg.description || "");
                    }
                    if (flt(msg.standard_rate) > 0 && flt($tr.find(".wire-item-rate").val()) === 0) {
                        $tr.find(".wire-item-rate").val(flt(msg.standard_rate).toFixed(2));
                    }
                    self.recalc_wire_modal_row($tr);
                    self.recalc_wire_modal_totals(d);
                }
            } catch (e) {
                console.log("Item lookup error:", e);
            }
        });

        d.show();
        d.footer.empty().append(`
            <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-wire-dialog-cancel">取消</button>
            <button type="button" class="ashan-btn ashan-btn-draft" id="btn-wire-dialog-draft">保存为草稿</button>
            <button type="button" class="ashan-btn ashan-btn-primary" id="btn-wire-dialog-submit">保存为正式单据</button>
        `);
        d.footer.find("#btn-wire-dialog-cancel").on("click", () => d.hide());
        d.footer.find("#btn-wire-dialog-draft").on("click", () => self.submit_create_wire_transfer(d, 0));
        d.footer.find("#btn-wire-dialog-submit").on("click", () => self.submit_create_wire_transfer(d, 1));

        // Add 2 initial rows after show
        this.add_wire_modal_row(d);
    }

    add_wire_modal_row(dialog) {
        const $wrap = (dialog && dialog.$wrapper) ? dialog.$wrapper : $(document);
        const $tbody = $wrap.find("#modal-wire-items-tbody");
        const isNoInv = $wrap.find("#modal-wire-inv-type").val() === "无发票";
        const row_idx = $tbody.find("tr").length + 1;
        const tr_html = `
            <tr>
                <td class="wire-col-idx wire-col-idx-val">${row_idx}</td>
                <td class="wire-col-item-code"><input type="text" class="wire-table-input wire-item-code" placeholder="输入物料代码..." /></td>
                <td class="wire-col-item-name"><input type="text" class="wire-table-input wire-item-name" placeholder="物料名称" /></td>
                <td class="wire-col-spec"><input type="text" class="wire-table-input wire-item-spec" placeholder="规格" /></td>
                <td class="wire-col-uom"><input type="text" class="wire-table-input wire-item-uom text-center" value="Nos" /></td>
                <td class="wire-col-qty"><input type="number" class="wire-table-input wire-item-qty text-right font-bold" value="1" min="0.001" step="any" /></td>
                <td class="wire-col-rate"><input type="number" class="wire-table-input wire-item-rate text-right font-bold" value="0.00" min="0.01" step="any" /></td>
                <td class="wire-col-tax-rate"><input type="number" class="wire-table-input wire-item-tax-rate text-center" value="${isNoInv ? 0 : 13}" min="0" max="100" ${isNoInv ? "readonly" : ""} /></td>
                <td class="wire-col-amt"><input type="number" class="wire-table-input wire-item-amt text-right font-bold" value="0.00" readonly /></td>
                <td class="wire-col-tax-amt"><input type="number" class="wire-table-input wire-item-tax-amt text-right" value="0.00" readonly /></td>
                <td class="wire-col-total"><input type="number" class="wire-table-input wire-item-total text-right font-bold text-primary" value="0.00" readonly /></td>
                <td class="wire-col-remarks"><input type="text" class="wire-table-input wire-item-remarks" placeholder="备注" /></td>
                <td class="wire-col-op text-center">
                    <button type="button" class="ashan-btn-row-del wire-row-delete-btn" title="移除此行">移除</button>
                </td>
            </tr>
        `;
        $tbody.append(tr_html);
    }

    recalc_wire_modal_row($tr) {
        const qty = flt($tr.find(".wire-item-qty").val());
        const rate = flt($tr.find(".wire-item-rate").val());
        const tax_rate = flt($tr.find(".wire-item-tax-rate").val());

        const amt = flt(qty * rate, 2);
        const tax_amt = flt(amt * (tax_rate / 100.0), 2);
        const total = flt(amt + tax_amt, 2);

        $tr.find(".wire-item-amt").val(amt.toFixed(2));
        $tr.find(".wire-item-tax-amt").val(tax_amt.toFixed(2));
        $tr.find(".wire-item-total").val(total.toFixed(2));
    }

    recalc_wire_modal_totals(dialog) {
        const $wrapper = dialog.$wrapper;
        let sum_qty = 0;
        let sum_amt = 0;
        let sum_tax = 0;
        let sum_total = 0;

        $wrapper.find("#modal-wire-items-tbody tr").each(function () {
            const qty = flt($(this).find(".wire-item-qty").val());
            const amt = flt($(this).find(".wire-item-amt").val());
            const tax = flt($(this).find(".wire-item-tax-amt").val());
            const total = flt($(this).find(".wire-item-total").val());

            sum_qty += qty;
            sum_amt += amt;
            sum_tax += tax;
            sum_total += total;
        });

        $wrapper.find("#modal-wire-sum-qty").text(sum_qty.toFixed(2));
        $wrapper.find("#modal-wire-sum-amt").text(this.fmt_money(sum_amt));
        $wrapper.find("#modal-wire-sum-tax").text(this.fmt_money(sum_tax));
        $wrapper.find("#modal-wire-sum-total").text(this.fmt_money(sum_total));
    }

    async submit_create_wire_transfer(dialog, submit_doc = 1) {
        const $wrapper = dialog.$wrapper;
        const company = $wrapper.find("#modal-wire-company").val();
        const supplier = $wrapper.find("#modal-wire-supplier").val().trim();
        const is_estimate = $wrapper.find("#modal-wire-is-estimate").val() === "1";
        let bill_no = $wrapper.find("#modal-wire-bill-no").val().trim();
        const bill_date = $wrapper.find("#modal-wire-bill-date").val();
        const invoice_type = $wrapper.find("#modal-wire-inv-type").val();
        const warehouse = $wrapper.find("#modal-wire-warehouse").val().trim();
        const auto_receive = $wrapper.find("#modal-wire-auto-receive").is(":checked") ? 1 : 0;
        const auto_issue = $wrapper.find("#modal-wire-auto-issue").is(":checked") ? 1 : 0;
        const auto_reim = $wrapper.find("#modal-wire-auto-reim").is(":checked") ? 1 : 0;
        const collapse_in_bill = (frappe.boot && frappe.boot.ashan_can_manage_bill_folding && $wrapper.find("#modal-wire-collapse-in-bill").is(":checked")) ? 1 : 0;
        const fold_remark = "";

        if (!company) {
            frappe.msgprint(__("请选择所属公司！"));
            return;
        }

        if (!supplier && invoice_type !== "无发票") {
            frappe.msgprint(__("请输入供应商名称！"));
            return;
        }

        if (invoice_type !== "无发票" && !is_estimate && !bill_no) {
            frappe.msgprint(__("正式发票号码不能为空！"));
            return;
        }

        const items = [];
        let has_zero_val = false;

        $wrapper.find("#modal-wire-items-tbody tr").each(function () {
            const item_code = $(this).find(".wire-item-code").val().trim();
            const item_name = $(this).find(".wire-item-name").val().trim();
            const spec = $(this).find(".wire-item-spec").val().trim();
            const uom = $(this).find(".wire-item-uom").val().trim() || "Nos";
            const qty = flt($(this).find(".wire-item-qty").val());
            const rate = flt($(this).find(".wire-item-rate").val());
            const tax_rate = flt($(this).find(".wire-item-tax-rate").val());
            const amt = flt($(this).find(".wire-item-amt").val());
            const tax_amt = flt($(this).find(".wire-item-tax-amt").val());
            const total = flt($(this).find(".wire-item-total").val());
            const remarks = $(this).find(".wire-item-remarks").val().trim();

            if (item_code) {
                if (qty <= 0 || rate <= 0) {
                    has_zero_val = true;
                }
                items.push({
                    item_code,
                    item_name: item_name || item_code,
                    spec,
                    uom,
                    qty,
                    rate,
                    tax_rate,
                    amount: amt,
                    tax_amount: tax_amt,
                    total_amount: total,
                    remarks,
                });
            }
        });

        if (items.length === 0) {
            frappe.msgprint(__("请录入至少一行物料明细！"));
            return;
        }

        if (has_zero_val) {
            frappe.msgprint(__("财务纪律：物料数量与单价严禁为 0，请修正！"));
            return;
        }

        if (this._submittingWire) return;
        this._submittingWire = true;
        const $draftBtn = dialog.footer ? dialog.footer.find("#btn-wire-dialog-draft") : $();
        const $submitBtn = dialog.footer ? dialog.footer.find("#btn-wire-dialog-submit") : $();
        $draftBtn.prop("disabled", true);
        $submitBtn.prop("disabled", true);
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.wire_transfer_service.create_self_service_wire_transfer_bundle",
                args: {
                    company,
                    supplier,
                    bill_no: is_estimate ? "" : bill_no,
                    bill_date,
                    invoice_type,
                    warehouse,
                    is_temporary_estimate: is_estimate ? 1 : 0,
                    auto_receive_stock: auto_receive,
                    auto_issue_stock: auto_issue,
                    create_reimbursement_request: auto_reim,
                    collapse_in_bill,
                    fold_remark,
                    items,
                    submit_doc: submit_doc ? 1 : 0,
                },
            });

            if (r.message && r.message.success) {
                window.AshanWorkContext?.recordLastOperatedCompany?.(company);
                frappe.show_alert({
                    message: r.message.message || __("成功生成自办电汇单据！"),
                    indicator: "green",
                }, 5);
                this.refresh_all();
                const createdPi = r.message.pi_name || r.message.purchase_invoice || r.message.name;
                if (createdPi) {
                    this.show_doc_detail_modal("Purchase Invoice", createdPi);
                } else {
                    dialog.hide();
                }
            }
        } catch (e) {
            console.error("Failed to create wire transfer bundle:", e);
            frappe.msgprint(e.message || __("创建自办电汇单据失败"));
        } finally {
            this._submittingWire = false;
            $draftBtn.prop("disabled", false);
            $submitBtn.prop("disabled", false);
        }
    }

    // =========================================================================
    // Document Detail Modal & In-Place Contextual Actions
    // =========================================================================

    async open_create_payment_modal(pi_name, supplier, default_amt, grand_total = 0, source_doc = null) {
        const self = this;
        const outstandingAmt = flt(default_amt) > 0 ? flt(default_amt) : 0;
        const totalOrderAmt = flt(grand_total) > 0 ? flt(grand_total) : (outstandingAmt > 0 ? outstandingAmt : 0);
        const alreadyPaidAmt = Math.max(0, flt(totalOrderAmt - outstandingAmt, 2));

        const rowMeta = (this.table_data || []).find((r) => r.pi_name === pi_name) || null;
        let targetCompany = source_doc?.company || rowMeta?.company || (this.active_company !== "All" ? this.active_company : "");
        if (!targetCompany && pi_name) {
            try {
                const compRes = await frappe.db.get_value("Purchase Invoice", pi_name, "company");
                targetCompany = compRes?.message?.company || "";
            } catch (err) {
                console.warn("Failed to lookup Purchase Invoice company:", err);
            }
        }

        let bankAccounts = [];
        if (targetCompany) {
            try {
                const accRes = await frappe.call({
                    method: "ashan_cn_procurement.reimbursement.api.get_quick_pay_accounts",
                    args: { company: targetCompany },
                });
                const allAccs = (accRes && accRes.message && accRes.message.accounts) || [];
                bankAccounts = allAccs.filter((a) => a.account_type === "Bank");
            } catch (err) {
                console.warn("Failed to load bank accounts for wire transfer:", err);
            }
        }

        const bankOptions = bankAccounts.length
            ? bankAccounts.map((a) => ({
                label: `${a.account_name || a.label}（对公电汇）`,
                value: a.paid_from_account,
            }))
            : [{ label: "银行（对公电汇）", value: "" }];

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("自办电汇 · 智能分期付款"),
            size: "medium",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "pay_info_html",
                },
                {
                    fieldname: "paid_amount",
                    label: __("本次实付金额 (¥)"),
                    fieldtype: "Currency",
                    default: outstandingAmt,
                    reqd: 1,
                },
                {
                    fieldname: "paid_from_account",
                    label: __("付款账单（银行账户）"),
                    fieldtype: "Select",
                    options: bankOptions,
                    default: bankOptions[0].value,
                    read_only: bankOptions.length <= 1 ? 1 : 0,
                    reqd: 1,
                },
                {
                    fieldname: "posting_date",
                    label: __("付款/出账日期"),
                    fieldtype: "Date",
                    default: window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()),
                    reqd: 1,
                },
                {
                    fieldname: "reference_no",
                    label: __("银行交易流水号 / 电汇参考号"),
                    fieldtype: "Data",
                    placeholder: "选填，例如：WT-BANK-20260826-001 或 银行回单号",
                },
                {
                    fieldname: "remarks",
                    label: __("付款备注"),
                    fieldtype: "Small Text",
                    default: `自办电汇款项出账 · 发票: ${pi_name} · 供应商: ${supplier || '-'}`,
                },
            ],
            primary_action_label: __("确认执行付款"),
            secondary_action_label: __("取消"),
            secondary_action: function () {
                d.hide();
            },
            primary_action: async function (values) {
                const payAmt = flt(values.paid_amount);
                if (!payAmt || payAmt <= 0) {
                    frappe.msgprint(__("付款金额必须大于 0！"));
                    return;
                }
                if (payAmt > outstandingAmt + 0.01) {
                    frappe.msgprint(__("本次付款金额 (¥ {0}) 不能大于待付余额 (¥ {1})！", [payAmt.toFixed(2), outstandingAmt.toFixed(2)]));
                    return;
                }
                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.wire_transfer_service.create_wire_transfer_payment_entry",
                        args: {
                            pi_name: pi_name,
                            paid_amount: values.paid_amount,
                            paid_from_account: values.paid_from_account || bankOptions[0].value || "",
                            mode_of_payment: "电汇",
                            posting_date: values.posting_date,
                            reference_no: values.reference_no,
                            remarks: values.remarks,
                        },
                    });
                    if (r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("电汇付款单生成成功！"),
                            indicator: "green",
                        }, 5);
                        self.refresh_all();
                        if (source_doc) {
                            self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (err) {
                    console.error("Failed to create payment entry:", err);
                    frappe.msgprint(err.message || __("生成电汇付款单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        const update_calculations = (payAmt) => {
            const currentPay = Math.max(0, flt(payAmt, 2));
            const remainAfter = Math.max(0, flt(outstandingAmt - currentPay, 2));
            const totalPaidAfter = flt(alreadyPaidAmt + currentPay, 2);
            
            const totalBase = totalOrderAmt > 0 ? totalOrderAmt : outstandingAmt;
            const paidPct = totalBase > 0 ? (alreadyPaidAmt / totalBase * 100).toFixed(1) : "0.0";
            const currentPct = totalBase > 0 ? (currentPay / totalBase * 100).toFixed(1) : "0.0";
            const remainPct = totalBase > 0 ? (remainAfter / totalBase * 100).toFixed(1) : "0.0";

            d.$wrapper.find("#smart-pay-current-amt").text(self.fmt_money(currentPay));
            d.$wrapper.find("#smart-pay-current-pct").text(`${currentPct}%`);
            d.$wrapper.find("#smart-pay-remain-amt").text(self.fmt_money(remainAfter));
            d.$wrapper.find("#smart-pay-remain-pct").text(`${remainPct}%`);

            d.$wrapper.find("#smart-bar-paid").css("width", `${Math.min(100, flt(paidPct))}%`);
            d.$wrapper.find("#smart-bar-current").css("width", `${Math.min(100, flt(currentPct))}%`);

            if (currentPay > outstandingAmt + 0.01) {
                d.$wrapper.find("#smart-pay-remain-badge").addClass("warning").html(`⚠️ 超出待付欠款 ¥ ${self.fmt_money(currentPay - outstandingAmt)}`);
            } else {
                d.$wrapper.find("#smart-pay-remain-badge").removeClass("warning").html(`付款后剩余待付: <strong>${self.fmt_money(remainAfter)}</strong> (${remainPct}%)`);
            }
        };

        const pay_info_html = `
            <div class="ashan-payment-calc-card">
                <div class="ashan-smart-grid-3">
                    <div><span class="text-xs text-muted">采购发票:</span> <span class="font-mono text-primary font-bold">${frappe.utils.escape_html(pi_name)}</span></div>
                    <div><span class="text-xs text-muted">收款商户:</span> <span class="font-bold text-slate-800">${frappe.utils.escape_html(supplier || '-')}</span></div>
                    <div><span class="text-xs text-muted">单据总额:</span> <span class="font-mono text-slate-700 font-bold">${self.fmt_money(totalOrderAmt)}</span></div>
                </div>

                <div class="ashan-payment-divider">
                    <div class="ashan-payment-preset-header">
                        <span class="text-xs font-bold text-slate-700">快捷比例分期付款:</span>
                        <span class="ashan-remain-badge" id="smart-pay-remain-badge">付款后剩余待付: <strong>${self.fmt_money(0)}</strong></span>
                    </div>
                    <div class="ashan-percent-pill-group">
                        <button type="button" class="ashan-percent-pill" data-pct="20">20% 预付/定金</button>
                        <button type="button" class="ashan-percent-pill" data-pct="30">30% 进度款</button>
                        <button type="button" class="ashan-percent-pill" data-pct="50">50% 中期款</button>
                        <button type="button" class="ashan-percent-pill" data-pct="80">80% 验收款</button>
                        <button type="button" class="ashan-percent-pill active" data-pct="100">100% 全额付清</button>
                    </div>
                </div>

                <div class="ashan-payment-progress-wrap">
                    <div class="ashan-payment-progress-labels">
                        <span>已付累计: ${self.fmt_money(alreadyPaidAmt)}</span>
                        <span>本次实付: <strong class="text-blue-600 font-mono" id="smart-pay-current-amt">${self.fmt_money(outstandingAmt)}</strong> (<span id="smart-pay-current-pct">100%</span>)</span>
                    </div>
                    <div class="ashan-payment-progress-bar">
                        <div class="ashan-progress-paid ashan-progress-init-0" id="smart-bar-paid"></div>
                        <div class="ashan-progress-current ashan-progress-init-100" id="smart-bar-current"></div>
                        <div class="ashan-progress-remain"></div>
                    </div>
                </div>
            </div>
        `;
        d.fields_dict.pay_info_html.$wrapper.html(pay_info_html);
        d.show();

        const $payWrap = d.fields_dict.pay_info_html.$wrapper;
        // 绑定比例点击事件
        $payWrap.on("click", ".ashan-percent-pill", function () {
            $payWrap.find(".ashan-percent-pill").removeClass("active");
            $(this).addClass("active");
            const pct = flt($(this).data("pct"));
            let targetAmt = 0;
            if (pct === 100) {
                targetAmt = outstandingAmt;
            } else {
                const base = totalOrderAmt > 0 ? totalOrderAmt : outstandingAmt;
                targetAmt = flt(base * (pct / 100), 2);
                if (targetAmt > outstandingAmt) targetAmt = outstandingAmt;
            }
            d.set_value("paid_amount", targetAmt);
            update_calculations(targetAmt);
        });

        // 监听金额输入变动
        d.$wrapper.off("input.wirePayAmt change.wirePayAmt");
        d.$wrapper.on("input.wirePayAmt change.wirePayAmt", 'input[data-fieldname="paid_amount"]', function () {
            $payWrap.find(".ashan-percent-pill").removeClass("active");
            const val = flt($(this).val());
            update_calculations(val);
        });

        update_calculations(outstandingAmt);
    }

    async show_doc_detail_modal(doctype, name, nav_stack = []) {
        if (!doctype || !name) return;
        const self = this;
        const rowMeta = (this.table_data || []).find((r) => r.pi_name === name) || null;
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack: nav_stack,
            formatMoney: (val) => self.fmt_money(val),
            onAfterMutate: () => self.refresh_all(),
            onNavigate: (nextDt, nextName, nextStack) => self.show_doc_detail_modal(nextDt, nextName, nextStack),
            primaryActionsHtml: (doc) => {
                if (doc.doctype !== "Purchase Invoice") return "";
                const btns = [];
                if (Number(doc.docstatus) === 0) {
                    btns.push(`<button type="button" class="picker-btn-primary" id="wire-detail-submit-btn">提交电汇单据</button>`);
                } else if (Number(doc.docstatus) === 1) {
                    const outAmt = rowMeta ? flt(rowMeta.net_available_amount || rowMeta.outstanding_amount) : 0;
                    if (rowMeta && !rowMeta.linked_pr_names && rowMeta.has_stock_items) {
                        btns.push(`<button type="button" class="picker-btn-action-view" id="wire-detail-recv-btn">确认入库</button>`);
                    }
                    if (rowMeta && (rowMeta.is_temporary_estimate || !doc.bill_no)) {
                        btns.push(`<button type="button" class="picker-btn-action-view" id="wire-detail-comp-inv-btn">补录发票</button>`);
                    }
                    if (outAmt > 0) {
                        btns.push(`<button type="button" class="picker-btn-primary" id="wire-detail-pay-btn">执行付款</button>`);
                    }
                }
                return btns.join("");
            },
            onPrint: (doc) => {
                if (doc.doctype === "Reimbursement Request") {
                    AshanUI.openReimbursementPrintPreview(doc.name);
                    return;
                }
                window.open(`/printview?doctype=${encodeURIComponent(doc.doctype)}&name=${encodeURIComponent(doc.name)}&trigger_print=1`, "_blank");
            },
            onBindCustomEvents: ($drawer, doc) => {
                $drawer.on("click.wsContent", "#wire-detail-recv-btn", function () {
                    self.open_receive_stock_modal(doc.name, doc.supplier, doc);
                });
                $drawer.on("click.wsContent", "#wire-detail-comp-inv-btn", function () {
                    self.open_complete_invoice_modal(doc.name, doc.supplier, doc.bill_no, doc);
                });
                $drawer.on("click.wsContent", "#wire-detail-pay-btn", function () {
                    const outAmt = rowMeta ? flt(rowMeta.net_available_amount || rowMeta.outstanding_amount) : flt(doc.grand_total);
                    self.open_create_payment_modal(doc.name, doc.supplier, outAmt, doc.grand_total, doc);
                });
                $drawer.on("click.wsContent", "#wire-detail-submit-btn", async function () {
                    const $btn = $(this);
                    $btn.prop("disabled", true);
                    try {
                        const r = await frappe.call({
                            method: "ashan_cn_procurement.services.wire_transfer_service.submit_draft_wire_transfer",
                            type: "POST",
                            args: { pi_name: doc.name },
                        });
                        if (r.message && r.message.success) {
                            frappe.show_alert({ message: r.message.message || __("提交成功！"), indicator: "green" }, 5);
                            self.refresh_all();
                            self.show_doc_detail_modal(doc.doctype, doc.name, nav_stack);
                        }
                    } catch (err) {
                        frappe.msgprint(err.message || __("提交失败"));
                    } finally {
                        $btn.prop("disabled", false);
                    }
                });
            },
        });
    }
}
