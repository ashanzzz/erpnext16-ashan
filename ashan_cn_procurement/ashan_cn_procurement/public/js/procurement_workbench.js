// Copyright (c) 2026, Ashan CN Procurement and contributors
// Shared, role-focused procurement workbench runtime.

(() => {
function open_wl_item_quick_entry_for_row($trigger, rows_data, on_updated) {
    const $tr = $trigger.closest("tr");
    const idx = parseInt($tr.attr("data-idx"), 10);
    const typed_val = ($tr.find(".modal-input-code").val() || "").trim();
    const typed_name = ($tr.find(".modal-input-name").val() || "").trim();
    const prefill_name = typed_name || (typed_val && typed_val !== "WL-######" ? typed_val : "");
    frappe.route_options = prefill_name ? { name_field: prefill_name } : null;
    frappe.ui.form.make_quick_entry("Item", (doc) => {
        if (!doc || !doc.name) return;
        const spec_text = frappe.utils.strip_html(doc.description || doc.custom_guige_xinghao || "").trim();
        if (!Number.isNaN(idx) && rows_data[idx]) {
            rows_data[idx].item_code = doc.name;
            rows_data[idx].item_name = doc.item_name || rows_data[idx].item_name || doc.name;
            rows_data[idx].spec = spec_text;
            rows_data[idx].uom = doc.stock_uom || rows_data[idx].uom || "个";
            if (typeof on_updated === "function") {
                on_updated();
            }
        }
        frappe.show_alert({
            message: __("物料 [{0}] {1} 已创建并回填", [doc.name, doc.item_name || doc.name]),
            indicator: "green",
        });
    });
}

// Native Material Request.status describes the entire application in both views.
const REQUEST_PROGRESS = new Map([
    ["Pending", ["未下单", "ashan-status-amber"]],
    ["Partially Ordered", ["部分下单", "ashan-status-blue"]],
    ["Ordered", ["已下单", "ashan-status-blue"]],
    ["Partially Received", ["部分收货", "ashan-status-blue"]],
    ["Received", ["已收货", "ashan-status-green"]],
    ["Stopped", ["已停止", "ashan-status-gray"]],
]);

const PROCUREMENT_WORKBENCH_PROFILES = {
    request: {
        key: "request",
        route: "material-request-workbench",
        title: "物料申请",
        subtitle: "登记物料、数量、参考价格与备注，跟踪后续采购进度",
        stages: ["item_to_mr"],
    },
    execution: {
        key: "execution",
        route: "procurement-execution-workbench",
        title: "采购执行",
        subtitle: "集中处理采购订货、发票登记、整算单与对公付款单",
        stages: ["mr_to_po", "pr_to_pi", "pi_to_rr", "pi_to_pay"],
    },
    receipt: {
        key: "receipt",
        route: "material-receipt-workbench",
        title: "收货入库",
        subtitle: "核对订购数量、实收数量、未收数量与入库金额",
        stages: ["po_to_pr"],
    },
};

class ProcurementOrderPickerCenter {
    constructor(page, profile) {
        this.page = page;
        this.$body = $(page.body);
        this.profile = profile;
        this.page_route = profile.route;
        this._initialized = false;
        this.allowed_stages = [...profile.stages];
        this.active_stage = this.allowed_stages[0];
        this.capabilities = {};
        this.is_manager = false;
        this.view_modes = {
            item_to_mr: "doc",
            mr_to_po: "doc",
            po_to_pr: "doc",
            pr_to_pi: "doc",
            pi_to_rr: "doc",
            pi_to_pay: "doc",
        };
        this.active_company = window.AshanWorkContext?.getCompany?.() || "All";
        this.companies = [];
        this.locked_company = null; // Dynamically set when first row is checked in "All" mode
        this.kpis = {};
        this.table_data = [];
        this.selected_map = new Map(); // key -> row object
        this._resizeDebounce = null;
        this._onContextChanged = null;
        this.filters = {
            item_to_mr: { request_scope: "mine", match_status: "submitted", request_progress: "", mr_name: "", item_code: "", item_group: "", department: "" },
            mr_to_po: { request_scope: "authorized", match_status: "pending", linked_doc: "", supplier: "", department: "", item_code: "", from_date: "", to_date: "" },
            po_to_pr: { match_status: "pending", linked_doc: "", supplier: "", warehouse: "", po_name: "", item_code: "" },
            pr_to_pi: { match_status: "pending", source_type: "all", linked_doc: "", supplier: "", pr_name: "", item_code: "" },
            pi_to_rr: { match_status: "pending", linked_doc: "", supplier: "", bill_no: "", owner: "" },
            pi_to_pay: { match_status: "pending", linked_doc: "", supplier: "", bill_no: "", owner: "" },
        };

        this.stages_config = {
            item_to_mr: {
                id: "item_to_mr",
                name: "物料申请",
                banner_title: "当前：物料申请",
                banner_desc: "登记物料申请，核对草稿与正式单据；支持对未关联下游的单据执行撤单或删除。",
                sub_label: "草稿",
                btn_label: "",
            },
            mr_to_po: {
                id: "mr_to_po",
                name: "采购订货",
                banner_title: "当前：采购订货",
                banner_desc: "按供应商整理待采购物料，核对数量、单价、金额和备注后生成采购订单。",
                sub_label: "待采购",
                btn_label: "生成采购订单",
            },
            po_to_pr: {
                id: "po_to_pr",
                name: "收货入库",
                banner_title: "当前：收货入库",
                banner_desc: "核对订购数量、累计已收和本次实收数量，确认后生成采购入库单。",
                sub_label: "待入库",
                btn_label: "生成采购入库单",
            },
            pr_to_pi: {
                id: "pr_to_pi",
                name: "发票登记",
                banner_title: "当前：发票登记",
                banner_desc: "支持按已入库采购入库单或未入库采购订单混合勾选，登记发票号码、日期、金额和税额生成采购发票。",
                sub_label: "待开票",
                btn_label: "生成采购发票",
            },
            pi_to_rr: {
                id: "pi_to_rr",
                name: "整算单",
                banner_title: "当前：整算单 (采购发票归集与结算确认)",
                banner_desc: "按采购发票或发票明细归集待付金额，明确选择现金支付或电汇支付，生成正式整算单。",
                sub_label: "待整算",
                btn_label: "生成发票整算单",
            },
            pi_to_pay: {
                id: "pi_to_pay",
                name: "付款单",
                banner_title: "当前：付款单 (对公电汇与付款核销)",
                banner_desc: "核对待付采购发票，选择公司付款银行账户向供应商电汇付清货款，生成付款凭单并核销应付账款。",
                sub_label: "待付款",
                btn_label: "生成对公电汇付款单",
            },
        };

        this.init();
    }

    show() {
        if (!this._initialized) {
            return;
        }
        this.bind_global_events();
        const globalComp = window.AshanWorkContext ? (window.AshanWorkContext.getCompany() || "All") : "";
        let companyChanged = false;
        if (globalComp && (this.companies.includes(globalComp) || globalComp === "All") && this.active_company !== globalComp) {
            this.active_company = globalComp;
            this.locked_company = null;
            this.selected_map.clear();
            this.reset_user_selected_match_status();
            companyChanged = true;
        }
        this.sync_route_params();
        this.render_company_select();
        this.adjust_table_viewport_height();
        // 丝滑静默刷新：切页面时不重绘整个骨架，仅在后台静默拉取数据并在返回后置换
        if (companyChanged || this.table_data === null || this.table_data === undefined) {
            this.refresh_all();
        } else {
            this.load_kpis(false).then(() => this.render_kpis());
            this.load_table_data();
        }
    }

    async init() {
        this.sync_route_params();
        try {
            await Promise.all([this.load_workbench_context(), this.load_companies()]);
        } catch (error) {
            const message = error && error.message ? error.message : __("当前账号无法打开此工作台。请联系管理员检查岗位权限。");
            this.$body.html(`
                <div class="picker-access-state">
                    <div class="picker-access-title">无法打开工作台</div>
                    <div class="picker-access-message">${frappe.utils.escape_html(message)}</div>
                </div>
            `);
            return;
        }
        this.sync_route_params();
        this.setup_ui_skeleton();
        if (this.allowed_stages.length <= 1) {
            this.$body.find(".picker-nav-tabs-wrap").remove();
        }
        this.$body.find(".picker-page-container").attr("data-stage-count", this.allowed_stages.length);
        this.render_kpis();
        this.render_filter_bar();
        this.bind_global_events();
        await this.refresh_all();
        this._initialized = true;
    }

    async load_workbench_context() {
        const response = await frappe.call({
            method: "ashan_cn_procurement.services.procurement_picker_service.get_procurement_workbench_context",
            args: { workbench: this.profile.key },
        });
        const context = response && response.message ? response.message : {};
        const server_stages = context.allowed_stages || [];
        this.allowed_stages = this.profile.stages.filter((stage) => server_stages.includes(stage));
        if (!this.allowed_stages.length) {
            frappe.throw(__("当前账号没有此工作台的业务权限。"));
        }
        this.active_stage = this.allowed_stages[0];
        this.capabilities = context.capabilities || {};
        this.is_manager = Boolean(context.is_manager);
    }

    adjust_table_viewport_height() {
        const $scroll = this.$body.find("#picker-main-table-scroll");
        if (!$scroll.length) return;
        AshanUI.keyedTable.scheduleViewportHeight($scroll[0], 22, 300, true);
    }

    setup_ui_skeleton() {
        const tabs_nav_html = this.allowed_stages.length > 1 ? `
                <!-- Single-tier Task Tabs Navigation -->
                <div class="picker-nav-tabs-wrap">
                    <div class="picker-nav-tabs" id="picker-kpi-grid"></div>
                </div>
        ` : "";

        const banner_html = "";

        const html = `
            <div class="picker-page-container stock-issue-workbench-page" data-workbench="${this.profile.key}" data-stage-count="${this.allowed_stages.length}">
                <!-- Top Header (Unified Unboxed Standard) -->
                <div class="picker-top-bar ashan-clean-title-bar">
                    <div class="picker-title-group">
                        <h2>${frappe.utils.escape_html(this.profile.title)}</h2>
                    </div>
                    <div class="d-flex align-items-center" data-request-scope-control></div>
                </div>

                ${tabs_nav_html}

                ${banner_html}

                <!-- Dynamic Filter Bar -->
                <div class="picker-filter-bar" id="picker-filter-bar"></div>

                <!-- Action Bar -->
                <div class="picker-action-bar" id="picker-action-bar"></div>

                <!-- Table Wrapper (Canonical ashan-table-card Architecture) -->
                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="picker-main-table-scroll">
                        <table class="ashan-data-table picker-data-table si-data-table" id="picker-data-table">
                            <thead id="picker-table-thead" class="si-table-head"></thead>
                            <tbody id="picker-table-tbody" class="si-table-body">
                                <tr>
                                    <td colspan="15" class="si-empty-box picker-empty-box ashan-empty-cell">
                                        <div class="ashan-empty-state-inner">
                                            <div class="si-empty-desc">正在加载工作台数据...</div>
                                        </div>
                                    </td>
                                </tr>
                            </tbody>
                            <tfoot id="picker-table-tfoot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;
        this.$body.html(html);
        this.render_table_header();
        this.update_action_summary();
    }

    destroy() {
        if (this._resizeDebounce) {
            clearTimeout(this._resizeDebounce);
            this._resizeDebounce = null;
        }
        $(window).off("resize.procurement_picker");
        $(document).off("click.picker_suggest_edit click.picker_suggest_po_out");
        if (this._onContextChanged) {
            document.removeEventListener("ashan-work-context-changed", this._onContextChanged);
            this._onContextChanged = null;
        }
        if (this.$body) {
            this.$body.off(".procurement_picker");
        }
    }

    async load_companies() {
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_user_procurement_companies",
            });
            if (r && r.message) {
                this.companies = r.message.companies || [];
                const globalComp = window.AshanWorkContext?.getCompany?.() || "";
                if (globalComp && (this.companies.includes(globalComp) || globalComp === "All")) {
                    this.active_company = globalComp;
                }
                this.render_company_select();
            }
        } catch (e) {
            console.error("Failed to load user companies", e);
        }
    }

    render_company_select() {
        const $select = this.$body.find("#picker-company-select");
        $select.empty();

        $select.append(`<option value="All" ${this.active_company === 'All' ? 'selected' : ''}>全部公司</option>`);

        this.companies.forEach((comp) => {
            const is_selected = this.active_company === comp;
            $select.append(`<option value="${frappe.utils.escape_html(comp)}" ${is_selected ? 'selected' : ''}>${frappe.utils.escape_html(comp)}</option>`);
        });
    }

    bind_global_events() {
        const self = this;

        if (this.$body) {
            this.$body.off(".procurement_picker");
        }

        // Global Resize & Viewport Auto-Adaptation Engine
        $(window).off("resize.procurement_picker").on("resize.procurement_picker", function () {
            clearTimeout(self._resizeDebounce);
            self._resizeDebounce = setTimeout(() => {
                self.adjust_table_viewport_height();
            }, 60);
        });

        if (this._onContextChanged) {
            document.removeEventListener("ashan-work-context-changed", this._onContextChanged);
        }
        this._onContextChanged = (event) => {
            const selectedCompany = event.detail?.company || "All";
            if (selectedCompany === self.active_company) return;
            if (selectedCompany !== "All" && !self.companies.includes(selectedCompany)) return;
            self.active_company = selectedCompany;
            self.locked_company = null;
            self.selected_map.clear();
            self.reset_user_selected_match_status();
            self.refresh_all();
        };
        document.addEventListener("ashan-work-context-changed", this._onContextChanged);

        // Company Select Change (Synced with global AshanWorkContext)
        this.$body.on("change.procurement_picker", "#picker-company-select", function () {
            const comp = $(this).val();
            if (self.active_company === comp) return;
            self.active_company = comp;
            self.locked_company = null;
            self.selected_map.clear();
            self.reset_user_selected_match_status();
            if (window.AshanWorkContext?.setCompany) {
                window.AshanWorkContext.setCompany(comp === "All" ? "" : comp);
            }
            self.refresh_all();
        });

        this.$body.on("change.procurement_picker", "[data-request-scope]", function () {
            const stage = self.active_stage;
            if (!["item_to_mr", "mr_to_po"].includes(stage)) return;
            clearTimeout(self._debounce_timer);
            self.filters[stage].request_scope = this.value;
            self.load_table_data();
        });

        this.$body.on("click.procurement_picker", "[data-retry-request]", () => self.load_table_data());

        // Refresh the current stage
        this.$body.on("click.procurement_picker", "#picker-header-refresh-btn, #picker-refresh-btn", function () {
            self.refresh_all();
        });

        this.$body.on("click.procurement_picker", "#mr-clear-filters", function () {
            if (self.active_stage !== "item_to_mr") return;
            clearTimeout(self._debounce_timer);
            Object.assign(self.filters.item_to_mr, { mr_name: "", item_code: "", request_progress: "" });
            self.$body.find("#mr-search-number, #mr-search-item, #mr-progress").val("");
            if (self.selected_map.size) self.clear_selection();
            self.$body.find("#mr-search-number").trigger("focus");
            self.load_table_data();
        });

        // Unlock Button Click
        this.$body.on("click.procurement_picker", "#picker-unlock-btn", function () {
            self.locked_company = null;
            self.selected_map.clear();
            self.update_company_lock_ui();
            self.render_table_rows();
            self.update_action_summary();
        });

        // KPI Card Click (Master Flow Navigation)
        this.$body.on("click.procurement_picker", ".picker-kpi-card", function () {
            const stage = $(this).attr("data-stage");
            if (stage && self.active_stage !== stage) {
                self.switch_stage(stage);
            }
        });

        // View Mode Switcher (明细视图 vs 单号视图 for all stages)
        this.$body.on("click.procurement_picker", ".picker-view-btn", function () {
            const mode = $(this).attr("data-mode");
            const stage = self.active_stage;
            if (mode && self.view_modes[stage] !== mode) {
                self.view_modes[stage] = mode;
                self.$body.find(".picker-view-btn").removeClass("active");
                $(this).addClass("active");
                self.selected_map.clear();
                self.locked_company = null;
                self.load_table_data();
            }
        });

        // Quick Create Material Request Button
        this.$body.on("click.procurement_picker", "#picker-create-mr-btn", function () {
            self.open_create_mr_dialog();
        });

        // Toggle Sub-Bills (已付款下级核销账单展开/收起)
        this.$body.on("click.procurement_picker", ".picker-btn-sub-invoices", function (e) {
            e.stopPropagation();
            const pe = $(this).attr("data-pe");
            const $subRow = self.$body.find(`#sub-row-${pe}`);
            if ($subRow.hasClass("ashan-hidden") || !$subRow.is(":visible")) {
                $subRow.removeClass("ashan-hidden");
                $(this).text($(this).text().replace("▾", "▴"));
            } else {
                $subRow.addClass("ashan-hidden");
                $(this).text($(this).text().replace("▴", "▾"));
            }
        });

        const $table_scroll = this.$body.find("#picker-main-table-scroll");
        const thead_el = this.$body.find("#picker-table-thead")[0];
        if ($table_scroll[0] && thead_el && window.AshanUI?.keyedTable?.bindWheelScroll) {
            AshanUI.keyedTable.bindWheelScroll($table_scroll[0], thead_el);
        }

        // Row Checkbox Click
        this.$body.on("change.procurement_picker", ".picker-row-checkbox", function () {
            const key = $(this).attr("data-key");
            const is_checked = $(this).is(":checked");
            const row = self.table_data.find((r) => self.get_row_key(r) === key);
            if (!row || !self.can_select_row(row)) { this.checked = false; return; }

            if (is_checked) {
                // If in "All" mode and not locked yet, lock to this company
                if (self.active_company === "All" && !self.locked_company) {
                    self.locked_company = row.company;
                    self.update_company_lock_ui(true);
                }

                // If locked and row is from another company, ignore
                if (self.locked_company && row.company !== self.locked_company) {
                    $(this).prop("checked", false);
                    return;
                }

                const $tr = $(this).closest("tr");
                const input_qty = flt($tr.find(".picker-input-qty").val() ?? row.this_qty ?? row.pending_qty ?? row.qty ?? 1);
                row.this_qty = input_qty;
                self.selected_map.set(key, row);
                $tr.addClass("row-selected si-row-checked");
            } else {
                self.selected_map.delete(key);
                $(this).closest("tr").removeClass("row-selected si-row-checked");

                // If no rows selected, release lock
                if (self.selected_map.size === 0) {
                    self.locked_company = null;
                    self.update_company_lock_ui(false);
                }
            }

            self.update_table_visibility_by_lock();
            self.update_action_summary();
        });

        // Row Qty Input Change (Only in detail views for stages 2..4)
        this.$body.on("input.procurement_picker change.procurement_picker", ".picker-input-qty", function () {
            const $tr = $(this).closest("tr");
            const key = $tr.attr("data-key");
            const val = flt($(this).val());
            const row = self.table_data.find((r) => self.get_row_key(r) === key);
            if (row) {
                row.this_qty = val;
                if (self.selected_map.has(key)) {
                    self.selected_map.get(key).this_qty = val;
                }
            }
            self.update_row_amount_display($tr, row);
            self.update_action_summary();
        });

        // Select All / Clear Selection / Fill Max
        this.$body.on("change.procurement_picker", "#picker-select-all-header", function () {
            const is_checked = $(this).prop("checked");
            if (is_checked) {
                self.select_all_visible();
            } else {
                self.clear_selection();
            }
        });
        this.$body.on("click.procurement_picker", "#picker-select-all-btn", () => this.select_all_visible());
        this.$body.on("click.procurement_picker", "#picker-clear-sel-btn", () => this.clear_selection());
        this.$body.on("click.procurement_picker", "#picker-fill-max-btn", () => this.fill_max_quantities());
        this.$body.on("click.procurement_picker", "#picker-batch-delete-btn", () => this.batch_delete_selected());
        this.$body.on("click.procurement_picker", "#picker-cancel-mr-btn", () => this.batch_cancel_material_requests());
        this.$body.on("click.procurement_picker", "#picker-delete-mr-btn", () => this.batch_delete_material_requests());

        // Primary Action Submit
        this.$body.on("click.procurement_picker", "#picker-submit-btn", () => this.execute_primary_action());
        this.$body.on("click.procurement_picker", "#picker-pr-no-invoice-btn", () => this.execute_pr_no_invoice_action());

        // Click on document link / badge to open Doc Detail Modal
        this.$body.on("click.procurement_picker", ".picker-doc-clickable-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                self.show_doc_detail_modal(dt, nm);
            }
        });

        // Click to copy formatted PO supplier text
        this.$body.on("click.procurement_picker", ".btn-copy-po-supplier-text", async function (e) {
            e.preventDefault();
            e.stopPropagation();
            const po_name = $(this).attr("data-po");
            if (po_name) {
                await self.copy_po_supplier_text_by_name(po_name);
            }
        });

        // Click to directly edit PO from row
        this.$body.on("click.procurement_picker", ".btn-edit-po-row", async function (e) {
            e.preventDefault();
            e.stopPropagation();
            const po_name = $(this).attr("data-po");
            if (po_name) {
                const ws = AshanUI.workspaceDrawer;
                const opened = ws.open({
                    title: `修改采购订单 · ${po_name}`,
                    subtitle: "正在读取单据...",
                    loading: true,
                    loadingHint: `正在加载采购订单 ${po_name}...`,
                    static: true,
                    hideFooter: true,
                });
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.get_document_details",
                        args: { doctype: "Purchase Order", name: po_name },
                    });
                    if (!ws.isCurrentSeq(opened.seq)) return;
                    if (r && r.message) {
                        self.open_edit_po_dialog(r.message, null);
                    } else {
                        ws.close();
                    }
                } catch (err) {
                    if (ws.isCurrentSeq(opened.seq)) {
                        ws.close();
                    }
                    frappe.msgprint(err.message || __("加载单据失败"));
                }
            }
        });

        // A table row is the primary inspection target. Explicit controls keep
        // their own behavior, so selection and document links never open twice.
        this.$body.on("click.procurement_picker", "#picker-table-tbody tr[data-doctype][data-name]", function (e) {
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

            if ($(e.target).closest("input, button, a, .picker-doc-clickable-link, .ashan-tag-badge, .picker-quota-inspect-btn").length) {
                return;
            }
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");

            if (dt && nm) {
                self.show_doc_detail_modal(dt, nm);
            }
        });

        this.$body.on("click.procurement_picker", ".picker-quota-inspect-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const key = String($(this).attr("data-key") || $(this).closest("tr").attr("data-key") || "");
            const row = (self.table_data || []).find((r) => String(self.get_row_key(r)) === key);
            if (row && (row.occupancies || row.occupied_amount > 0 || row.is_overclaimed)) {
                AshanUI.showInvoiceQuotaOccupancyModal({
                    pi_name: row.pi_name,
                    bill_no: row.bill_no,
                    grand_total: row.invoice_grand_total || row.grand_total,
                    occupied_amount: row.occupied_amount,
                    available_amount: row.net_available_amount,
                    is_overclaimed: row.is_overclaimed,
                    overclaimed_amount: row.overclaimed_amount,
                    occupancies: row.occupancies || [],
                }, {
                    onOpenDoc: (dt, nm) => self.show_doc_detail_modal(dt, nm),
                });
                return;
            }
            const piName = $(this).attr("data-pi") || "";
            if (piName) {
                AshanUI.inspectInvoiceQuota({
                    pi_name: piName,
                    onOpenDoc: (dt, nm) => self.show_doc_detail_modal(dt, nm),
                });
            }
        });

        // Sub-invoice rows under Payment Entry rows are also clickable to open detail drawer
        this.$body.on("click.procurement_picker", ".picker-sub-invoices-wrap tbody tr.ashan-row-clickable[data-doctype][data-name]", function (e) {
            if ($(e.target).closest("input, button, a, .picker-doc-clickable-link").length) {
                return;
            }
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                self.show_doc_detail_modal(dt, nm);
            }
        });
    }

    sync_route_params() {
        const route = frappe.get_route();
        if (route && route.length > 1) {
            const param = route[1];
            if (this.stages_config[param] && this.allowed_stages.includes(param)) {
                this.active_stage = param;
            }
            if (this.active_stage === "pr_to_pi" && route.length > 2 && ["all", "pr", "po"].includes(route[2])) {
                this.filters.pr_to_pi.source_type = route[2];
                this.filters.pr_to_pi.match_status = "pending";
            }
        }
    }

    reset_user_selected_match_status() {
        this.allowed_stages.forEach((st) => {
            if (this.filters[st]) {
                delete this.filters[st]._user_selected_match_status;
            }
        });
    }

    auto_adapt_default_match_status(target_stage) {
        const stages_to_check = target_stage ? [target_stage] : this.allowed_stages;
        stages_to_check.forEach((st) => {
            if (!this.filters[st]) return;
            if (st === "item_to_mr") {
                if (!this.filters[st]._user_selected_match_status) {
                    this.filters[st].match_status = "submitted";
                    this.filters[st].request_progress = "";
                }
                return;
            }
            // 仅在用户未在当前会话中主动点击切换状态筛选时，根据待办数量自适应默认视图
            if (!this.filters[st]._user_selected_match_status) {
                const kpi = this.kpis[st];
                const count = (kpi && typeof kpi.count === "number") ? kpi.count : 0;
                this.filters[st].match_status = count > 0 ? "pending" : "all";
            }
        });
    }

    switch_stage(stage) {
        if (!this.allowed_stages.includes(stage)) {
            return;
        }
        this.active_stage = stage;
        this.locked_company = null;
        this.selected_map.clear();
        this.update_company_lock_ui();
        this.auto_adapt_default_match_status(stage);
        frappe.set_route(this.page_route, stage);
        this.render_kpis();
        this.render_section_banner();
        this.render_filter_bar();
        this.render_table_header();
        this.update_action_summary();
        this.load_table_data();
    }

    reset_fulfilment_rows() {
        clearTimeout(this._debounce_timer);
        this._table_request_id = (this._table_request_id || 0) + 1;
        this.table_data = [];
        this.selected_map.clear();
        this.locked_company = null;
        this.$body.find("#picker-data-table").attr("aria-busy", "true");
        AshanUI.keyedTable.reconcileBody(this.$body.find("#picker-table-tbody")[0], [], {
            emptyKey: "loading", emptyHtml: '<tr><td colspan="4" role="status">加载中…</td></tr>',
        });
        AshanUI.keyedTable.syncFooter(this.$body.find("#picker-table-tfoot")[0], "loading", "");
        this.update_action_summary();
    }

    async refresh_all() {
        if (this.is_fulfilment()) {
            this.reset_fulfilment_rows();
            this.kpis = {};
            this.render_kpis();
        }
        const sequence = this._refresh_seq = (this._refresh_seq || 0) + 1;
        await this.load_kpis();
        if (sequence !== this._refresh_seq) return;
        this.render_kpis();
        this.render_section_banner();
        this.render_filter_bar();
        this.render_table_header();
        this.update_action_summary();
        await this.load_table_data();
    }

    async load_kpis(adapt = true) {
        const company = this.active_company;
        const sequence = this._kpi_seq = (this._kpi_seq || 0) + 1;
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_procurement_picker_overview_kpis",
                args: { company: this.active_company, workbench: this.profile.key },
            });
            if (sequence !== this._kpi_seq || company !== this.active_company) return;
            if (r && r.message) {
                this.kpis = r.message.kpis || {};
                if (adapt) this.auto_adapt_default_match_status();
                if (window.AshanUI && window.AshanUI.refreshSidebarBadges) {
                    window.AshanUI.refreshSidebarBadges();
                }
            }
        } catch (e) {
            console.error("Failed to load KPIs", e);
        }
    }

    render_kpis() {
        const $container = this.$body.find("#picker-kpi-grid");
        if (!$container.length) return;

        const stage_keys = this.allowed_stages;
        let html = "";
        stage_keys.forEach((key) => {
            const cfg = this.stages_config[key];
            const data = this.kpis[key] || { count: 0 };
            const is_active = this.active_stage === key;

            const num_text = data.count || 0;
            const sub_text = cfg.sub_label || "";
            const has_pending = num_text > 0;
            const badge_class = has_pending ? "has-pending" : "all-done";
            const badge_text = has_pending ? `${sub_text} ${num_text}` : "";

            html += `
                <button type="button" class="picker-tab-item picker-kpi-card ${is_active ? 'active' : ''}" data-stage="${key}" aria-pressed="${is_active}">
                    <div class="picker-tab-left">
                        <span class="picker-tab-item-title picker-kpi-title">${cfg.name}</span>
                    </div>
                    ${badge_text ? `<span class="picker-tab-badge ${badge_class}">${badge_text}</span>` : ""}
                </button>
            `;
        });
        $container.html(html);
    }

    render_section_banner() {
        const $container = this.$body.find("#picker-section-banner");
        if (this.allowed_stages.length <= 1 || this.is_fulfilment()) {
            $container.hide().empty();
            return;
        }
        $container.show();
        const cfg = this.stages_config[this.active_stage];
        const data = this.kpis[this.active_stage] || { count: 0 };
        const badge_prefix = this.active_stage === "item_to_mr" ? "草稿" : "待办";

        const html = `
            <div class="picker-section-main">
                <div class="picker-section-heading">
                    <div class="picker-section-title">
                        <span>${cfg.banner_title}</span>
                    </div>
                    <div class="picker-section-desc">${cfg.banner_desc}</div>
                </div>
            </div>
            <div class="picker-section-badge">
                ${badge_prefix}: ${data.count || 0} 笔
            </div>
        `;
        $container.html(html);
    }

    render_filter_bar() {
        const $bar = this.$body.find("#picker-filter-bar");
        if (!$bar.length) return;
        const stage = this.active_stage;

        const fulfilment = this.is_fulfilment();
        $bar.toggleClass("picker-filter-bar", !fulfilment).toggleClass("picker-fulfilment-filters", fulfilment);
        this.$body.find(".picker-page-container").toggleClass("picker-fulfilment", fulfilment);
        this.$body.find("#picker-action-bar").toggleClass("picker-action-bar", !fulfilment).toggleClass("picker-fulfilment-actions", fulfilment);
        let filters_html = "";
        if (stage === "item_to_mr") {
            const ms = this.filters[stage].match_status || "submitted";
            const progress = this.filters[stage].request_progress;
            const options = Array.from(REQUEST_PROGRESS, ([status, [label]]) =>
                `<option value="${status}" ${progress === status ? "selected" : ""}>${label}</option>`
            ).join("");
            filters_html = `
                <div class="picker-filter-group">
                    <div class="picker-status-btn-group" data-filter="match_status" role="group" aria-label="申请单范围">
                        ${[["submitted", "已提交"], ["draft", "草稿"], ["all", "全部"]].map(([value, label]) => `
                            <button type="button" class="picker-status-btn ${ms === value ? "active" : ""}" aria-pressed="${ms === value}" data-value="${value}">${label}</button>`).join("")}
                    </div>
                </div>
                <div class="picker-filter-group">
                    <label for="mr-progress">采购进度</label>
                    <select id="mr-progress" class="picker-filter-select" ${ms === "submitted" ? "" : "disabled"}>
                        <option value="">全部进度</option>${options}
                    </select>
                </div>
                <div class="picker-filter-group">
                    <label for="mr-search-number">申请单号</label>
                    <input id="mr-search-number" type="search" class="picker-filter-input" data-filter="mr_name" placeholder="搜索申请单号" value="${frappe.utils.escape_html(this.filters[stage].mr_name || '')}">
                </div>
                <div class="picker-filter-group">
                    <label for="mr-search-item">物料</label>
                    <input id="mr-search-item" type="search" class="picker-filter-input" data-filter="item_code" placeholder="编码或名称" value="${frappe.utils.escape_html(this.filters[stage].item_code || '')}">
                </div>
            `;
        } else if (fulfilment) {
            const order = stage === "mr_to_po";
            const filters = this.filters[stage];
            const history = filters.match_status === "all";
            const field = (key, label, type = "search") => `<input type="${type}" class="picker-filter-input form-control"
                aria-label="${label}" placeholder="${label}" data-filter="${key}" value="${frappe.utils.escape_html(filters[key] || "")}">`;
            const secondary = order
                ? [["supplier", history ? "供应商" : "建议供应商全名"], ["from_date", "起始日期", "date"], ["to_date", "截止日期", "date"]]
                : [["supplier", "供应商"], [history ? "po_name" : "linked_doc", history ? "采购订单号" : "关联入库单号"]];
            const count = secondary.filter(([key]) => filters[key]).length + Number(Boolean(order && !history && filters.linked_doc));
            filters_html = `
                <div class="picker-status-btn-group" role="group" aria-label="单据范围" data-filter="match_status">
                    <button type="button" class="picker-status-btn ${history ? "" : "active"}" data-value="pending" aria-pressed="${!history}">${order ? "待采购" : "待入库"}</button>
                    <button type="button" class="picker-status-btn ${history ? "active" : ""}" data-value="all" aria-pressed="${history}">${order ? "全部采购单" : "全部入库单"}</button>
                </div>
                ${order ? (history ? field("linked_doc", "订单或关联单号") : field("mr_name", "申请单号")) : (history ? field("pr_name", "入库单号") : field("po_name", "采购订单号"))}
                ${field("item_code", "物料编码或名称")}
                <details class="picker-more-filters" ${count ? "open" : ""}>
                    <summary>更多筛选</summary>
                    <div>${secondary.map(args => field(...args)).join("")}${order && !history ? field("linked_doc", "关联采购订单号") : ""}</div>
                </details>
                <button type="button" class="btn btn-default" data-clear-fulfilment>清除筛选</button>`;
        } else if (stage === "pr_to_pi") {
            const ms = this.filters[stage].match_status || "pending";
            const srcType = this.filters[stage].source_type || "all";
            const sourceFilterHtml = ms === "pending" ? `
                <div class="picker-filter-group">
                    <label>待开来源:</label>
                    <div class="picker-status-btn-group" data-filter="source_type">
                        <button type="button" class="picker-status-btn ${srcType === 'all' ? 'active' : ''}" data-value="all">全部待开</button>
                        <button type="button" class="picker-status-btn ${srcType === 'pr' ? 'active' : ''}" data-value="pr">已入库(PR)</button>
                        <button type="button" class="picker-status-btn ${srcType === 'po' ? 'active' : ''}" data-value="po">未入库(PO)</button>
                    </div>
                </div>
            ` : "";
            filters_html = `
                <div class="picker-filter-group">
                    <label>开票状态:</label>
                    <div class="picker-status-btn-group" data-filter="match_status">
                        <button type="button" class="picker-status-btn ${ms === 'pending' ? 'active' : ''}" data-value="pending">待开票</button>
                        <button type="button" class="picker-status-btn ${ms === 'all' ? 'active' : ''}" data-value="all">全部发票</button>
                    </div>
                </div>
                ${sourceFilterHtml}
                <div class="picker-filter-group">
                    <label>关联发票号:</label>
                    <input type="text" class="picker-filter-input" data-filter="linked_doc" placeholder="搜索关联PI发票号..." value="${this.filters[stage].linked_doc || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>供应商:</label>
                    <input type="text" class="picker-filter-input" data-filter="supplier" placeholder="搜索供应商..." value="${this.filters[stage].supplier || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>来源单号:</label>
                    <input type="text" class="picker-filter-input" data-filter="pr_name" placeholder="PR-... / CG-..." value="${this.filters[stage].pr_name || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>物料搜索:</label>
                    <input type="text" class="picker-filter-input" data-filter="item_code" placeholder="输入编码或名称..." value="${this.filters[stage].item_code || ''}">
                </div>
            `;
        } else if (stage === "pi_to_rr") {
            const ms = this.filters[stage].match_status || "pending";
            filters_html = `
                <div class="picker-filter-group">
                    <label>整算状态:</label>
                    <div class="picker-status-btn-group" data-filter="match_status">
                        <button type="button" class="picker-status-btn ${ms === 'pending' ? 'active' : ''}" data-value="pending">待整算</button>
                        <button type="button" class="picker-status-btn ${ms === 'all' ? 'active' : ''}" data-value="all">全部整算单</button>
                    </div>
                </div>
                <div class="picker-filter-group">
                    <label>关联整算单:</label>
                    <input type="text" class="picker-filter-input" data-filter="linked_doc" placeholder="搜索关联整算单号..." value="${this.filters[stage].linked_doc || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>供应商:</label>
                    <input type="text" class="picker-filter-input" data-filter="supplier" placeholder="搜索供应商..." value="${this.filters[stage].supplier || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>发票号码:</label>
                    <input type="text" class="picker-filter-input" data-filter="bill_no" placeholder="发票号码..." value="${this.filters[stage].bill_no || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>经手人:</label>
                    <input type="text" class="picker-filter-input" data-filter="owner" placeholder="搜索经手人..." value="${this.filters[stage].owner || ''}">
                </div>
            `;
        } else if (stage === "pi_to_pay") {
            const ms = this.filters[stage].match_status || "pending";
            filters_html = `
                <div class="picker-filter-group">
                    <label>付款状态:</label>
                    <div class="picker-status-btn-group" data-filter="match_status">
                        <button type="button" class="picker-status-btn ${ms === 'pending' ? 'active' : ''}" data-value="pending">待付款</button>
                        <button type="button" class="picker-status-btn ${ms === 'all' ? 'active' : ''}" data-value="all">全部付款单</button>
                    </div>
                </div>
                <div class="picker-filter-group">
                    <label>供应商:</label>
                    <input type="text" class="picker-filter-input" data-filter="supplier" placeholder="搜索供应商..." value="${this.filters[stage].supplier || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>发票号码:</label>
                    <input type="text" class="picker-filter-input" data-filter="bill_no" placeholder="发票号码..." value="${this.filters[stage].bill_no || ''}">
                </div>
                <div class="picker-filter-group">
                    <label>经手人:</label>
                    <input type="text" class="picker-filter-input" data-filter="owner" placeholder="搜索经手人..." value="${this.filters[stage].owner || ''}">
                </div>
            `;
        }

        $bar.html(filters_html);

        const self = this;
        const showClear = () => $bar.find("[data-clear-fulfilment]").prop("hidden",
            !$bar.find(".picker-filter-input").toArray().some(input => input.value));
        if (fulfilment) {
            showClear();
            $bar.find("details").on("toggle", () => self.adjust_table_viewport_height());
            $bar.find("[data-clear-fulfilment]").on("click", () => {
                $bar.find(".picker-filter-input").each((_, input) => {
                    self.filters[stage][input.dataset.filter] = "";
                    input.value = "";
                }).first().trigger("focus");
                showClear();
                self.load_table_data();
            });
        }
        $bar.find(".picker-filter-input").on("change input", function () {
            const key = $(this).attr("data-filter");
            if (stage === "item_to_mr") {
                if (self.filters[stage][key] === this.value) return;
                if (self.selected_map.size) self.clear_selection();
                self._table_request_id = (self._table_request_id || 0) + 1;
            }
            if (fulfilment) {
                if ((self.filters[stage][key] || "") === this.value) return;
                self.reset_fulfilment_rows();
                showClear();
            }
            self.filters[stage][key] = this.value;
            self.debounce_reload();
        });

        if (stage === "item_to_mr") {
            $bar.find("#mr-progress").on("change", function () {
                self.filters[stage].request_progress = this.value;
                self.filters[stage]._user_selected_match_status = true;
                clearTimeout(self._debounce_timer);
                if (self.selected_map.size) self.clear_selection();
                self.load_table_data();
            });
        }
        $bar.find(".picker-status-btn").on("click", function (e) {
            e.preventDefault();
            const $group = $(this).closest(".picker-status-btn-group");
            const key = $group.attr("data-filter") || "match_status";
            const val = $(this).attr("data-value");
            if (fulfilment) {
                if (self.filters[stage].match_status === val) return;
                const prev = self.filters[stage];
                self.filters[stage] = { match_status: val, _user_selected_match_status: true,
                    request_scope: prev.request_scope, item_code: prev.item_code || "" };
                self.render_filter_bar();
                $bar.find("[data-value=" + val + "]").trigger("focus");
                self.render_table_header();
                self.load_table_data();
                return;
            }
            $group.find(".picker-status-btn").removeClass("active");
            $(this).addClass("active");
            self.filters[stage][key] = val;
            if (key === "match_status") {
                self.filters[stage]._user_selected_match_status = true;
                if (stage === "item_to_mr") {
                    $group.find(".picker-status-btn").attr("aria-pressed", "false");
                    $(this).attr("aria-pressed", "true");
                    self.filters[stage].request_progress = "";
                    $bar.find("#mr-progress").val("").prop("disabled", val !== "submitted");
                    clearTimeout(self._debounce_timer);
                    if (self.selected_map.size) self.clear_selection();
                    self.load_table_data();
                    return;
                }
                if (stage === "pr_to_pi") {
                    self.render_filter_bar();
                }
            }
            self.debounce_reload();
        });
    }

    debounce_reload() {
        clearTimeout(this._debounce_timer);
        this._debounce_timer = setTimeout(() => {
            this.load_table_data();
        }, 300);
    }

    render_request_scope(response) {
        const $control = this.$body.find("[data-request-scope-control]");
        if (!response?.request_scope) {
            $control.empty();
            return;
        }
        const current = response.request_scope;
        this.filters[this.active_stage].request_scope = current;
        if (!response.can_view_others) {
            $control.text("仅本人申请");
            return;
        }
        if (!$control.find("select").length) {
            $control.html(`<select class="picker-filter-select" aria-label="申请范围" data-request-scope>
                <option value="mine">我的申请</option>
                <option value="authorized">授权范围</option>
            </select>`);
        }
        $control.find("select").val(current);
    }

    request_balance(row, key, lines) {
        if ((row.docstatus != null && Number(row.docstatus) !== 1) || ["Stopped", "Cancelled", "Closed"].includes(row.status)) return "—";
        if (row[key] != null && row.uom) {
            return `${frappe.utils.escape_html(String(Number(Number(row[key]).toFixed(6))))} ${frappe.utils.escape_html(row.uom)}`;
        }
        return row[lines] == null ? "—" : `${Number(row[lines])} 项`;
    }

    is_fulfilment() {
        return ["mr_to_po", "po_to_pr"].includes(this.active_stage);
    }

    async load_table_data() {
        const stage = this.active_stage;
        const fulfilment = this.is_fulfilment();
        if (fulfilment) this.reset_fulfilment_rows();
        const mode = this.view_modes[stage] || "doc";
        const request_id = (this._table_request_id || 0) + 1;
        this._table_request_id = request_id;
        const requestList = stage === "item_to_mr" || (stage === "mr_to_po" && this.filters[stage].match_status !== "all");
        if (!requestList) this.render_request_scope(null);
        if (requestList && !fulfilment) {
            this.table_data = [];
            this.selected_map.clear();
            this.locked_company = null;
            this.update_company_lock_ui();
            AshanUI.keyedTable.reconcileBody(this.$body.find("#picker-table-tbody")[0], [], { emptyKey: "loading", emptyHtml: "" });
            this.$body.find("#picker-table-tfoot").empty();
            this.$body.find("#picker-data-table").attr("aria-busy", "true");
            this.update_action_summary();
        }
        let method = "";

        if (stage === "item_to_mr") {
            method = mode === "doc"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_material_request_doc_rows"
                : "ashan_cn_procurement.services.procurement_picker_service.get_material_request_picker_rows";
        } else if (stage === "mr_to_po") {
            method = mode === "doc"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_pending_material_request_docs"
                : "ashan_cn_procurement.services.procurement_picker_service.get_pending_material_request_items";
        } else if (stage === "po_to_pr") {
            method = mode === "doc"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_order_docs"
                : "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_order_items";
        } else if (stage === "pr_to_pi") {
            method = mode === "doc"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_receipt_docs"
                : "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_receipt_items";
        } else if (stage === "pi_to_rr") {
            method = mode === "detail"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_pending_reimbursement_invoice_items"
                : "ashan_cn_procurement.services.procurement_picker_service.get_pending_reimbursement_invoices";
        } else if (stage === "pi_to_pay") {
            method = mode === "doc"
                ? "ashan_cn_procurement.services.procurement_picker_service.get_pending_payment_docs"
                : "ashan_cn_procurement.services.procurement_picker_service.get_pending_payment_invoices";
        }

        try {
            const r = await frappe.call({
                method: method,
                args: {
                    company: this.active_company,
                    filters: this.filters[stage],
                },
            });
            if (request_id !== this._table_request_id) return;
            if ((requestList || fulfilment) && !Array.isArray(r?.message?.rows)) throw new Error("申请列表加载失败");
            if (r && r.message) {
                if (requestList) this.render_request_scope(r.message);
                this.table_data = r.message.rows || [];
                this.selected_map.clear();
                this.locked_company = null;
                this.update_company_lock_ui();
                this._pendingResetSort = true;
                this.render_table_header();
                this.render_table_rows();
                this._pendingResetSort = false;
                this.render_table_footer();
                this.sync_scroll_widths();
                this.adjust_table_viewport_height();
                this.update_action_summary();
            }
        } catch (e) {
            if (request_id !== this._table_request_id) return;
            if (!requestList && !fulfilment) console.error("Failed to load picker rows", e);
            else this.$body.find("#picker-table-tbody").html(`<tr><td colspan="${this.$body.find("#picker-table-thead th").length}" class="ashan-empty-cell">加载失败 <button type="button" class="btn btn-default" data-retry-request>重试</button></td></tr>`);
        } finally {
            if (request_id === this._table_request_id) this.$body.find("#picker-data-table").attr("aria-busy", "false");
        }
    }

    get_row_key(row) {
        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const ms = (this.filters[stage] && this.filters[stage].match_status) || "pending";

        if (stage === "item_to_mr") {
            return mode === "doc" ? (row.mr_name || row.name) : (row.mri_name || row.name);
        }
        if (stage === "mr_to_po") {
            if (ms === "all") return mode === "doc" ? (row.po_name || row.name) : (row.poi_name || row.name);
            return mode === "doc" ? (row.mr_name || row.name) : (row.mri_name || row.name);
        }
        if (stage === "po_to_pr") {
            if (ms === "all") return mode === "doc" ? (row.pr_name || row.name) : (row.pri_name || row.name);
            return mode === "doc" ? (row.po_name || row.name) : (row.poi_name || row.name);
        }
        if (stage === "pr_to_pi") {
            if (ms === "all") return mode === "doc" ? (row.pi_name || row.name) : (row.pii_name || row.name);
            if (row.source_doctype === "Purchase Order") {
                return mode === "doc" ? `PO:${row.po_name || row.doc_name || row.name}` : `POI:${row.poi_name || row.name}`;
            }
            return mode === "doc" ? (row.pr_name || row.doc_name || row.name) : (row.pri_name || row.name);
        }
        if (stage === "pi_to_rr") {
            if (ms === "all") return mode === "doc" ? (row.rr_name || row.name) : (row.rii_name || row.name);
            return mode === "detail" ? (row.pii_name || row.name) : (row.pi_name || row.name);
        }
        if (stage === "pi_to_pay") {
            if (ms === "all" || ms === "completed") return mode === "doc" ? (row.pe_name || row.name) : (row.per_name || row.name);
            return (mode === "doc" && row.pe_name) ? row.pe_name : (row.pi_name || row.name);
        }
        return row.name || String(Math.random());
    }

    render_table() {
        this.render_table_header();
        this.render_table_rows();
        this.render_table_footer();
        this.sync_scroll_widths();
        this.adjust_table_viewport_height();
    }

    render_table_header() {
        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const can_process = this.can_process_active_stage();
        const ms = (this.filters[stage] && this.filters[stage].match_status) || "pending";
        const header_key = `${stage}|${mode}|${can_process ? 1 : 0}|${ms}`;
        const $thead = this.$body.find("#picker-table-thead");
        const thead_el = $thead[0];
        const $scroll = this.$body.find("#picker-main-table-scroll");
        if (thead_el && thead_el._ashanHeaderKey === header_key && thead_el.children.length > 0) {
            const tbl = thead_el.closest("table");
            if (tbl) AshanUI.keyedTable.syncCanonicalColgroup(tbl);
            AshanUI.keyedTable.bindWheelScroll($scroll[0], thead_el);
            return;
        }

        let ths = `
            <th class="picker-col-sticky-1">#</th>
            <th class="picker-col-sticky-2 picker-col-checkbox-th col-w-check">
                <input type="checkbox" id="picker-select-all-header" class="picker-header-checkbox" title="全选或取消全选当前页" ${can_process ? "" : "disabled"}>
            </th>
            <th class="picker-col-company col-w-company-badge">所属公司</th>
        `;

        if (stage === "item_to_mr") {
            if (mode === "doc") {
                ths += `
                    <th class="picker-col-docname col-w-docname">申请单号</th>
                    <th class="picker-col-status cell-center" title="整张申请单的下单与收货状态">申请进度</th>
                    <th class="picker-col-doc-details picker-col-name col-w-fluid">单据明细</th>
                    <th class="picker-col-qty-val cell-right" title="已扣除采购订单与发票覆盖量">待下单</th>
                    <th class="picker-col-qty-val cell-right" title="申请数量减去已收数量，包含尚未下单部分">尚未收齐</th>
                    <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                    <th class="picker-col-money col-w-money cell-right">单据总额</th>
                    <th class="picker-col-user col-w-user text-center">制单人</th>
                `;
            } else {
                ths += `
                    <th class="picker-col-docname col-w-docname">申请单号</th>
                    <th class="picker-col-date col-w-date cell-center">申请日期</th>
                    <th class="picker-col-status col-w-status cell-center" title="整张申请单的下单与收货状态">申请进度</th>
                    <th class="picker-col-item-code col-w-item-code">物料代码</th>
                    <th class="picker-col-name col-w-fluid">物料名称</th>
                    <th class="picker-col-spec">规格型号</th>
                    <th class="picker-col-qty-val col-w-qty cell-right">待下单</th>
                    <th class="picker-col-qty-val col-w-qty cell-right" title="包含尚未下单部分">尚未收齐</th>
                    <th class="picker-col-qty-val col-w-qty cell-right">数量</th>
                    <th class="picker-col-uom col-w-uom cell-center">单位</th>
                    <th class="picker-col-rate col-w-rate cell-right">单价</th>
                    <th class="picker-col-money col-w-money cell-right">金额</th>
                    <th class="picker-col-remarks col-w-remarks">备注</th>
                    <th class="picker-col-user col-w-user text-center">制单人</th>
                `;
            }
        } else if (stage === "mr_to_po") {
            if (ms === "all") {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-date col-w-date cell-center">期望交付日</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">物料项数</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-item-code col-w-item-code">物料代码</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">订购数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">已收数量</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">金额</th>
                        <th class="picker-col-warehouse">收货仓库</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            } else {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">申请单号</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">待采购</th>
                        <th class="picker-col-money col-w-money cell-right">预估金额</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-supplier col-w-supplier">建议供应商</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-dept">所属部门</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">待采项数</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-item-code col-w-item-code">物料代码</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">已订数</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">未订数量</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">金额</th>
                        <th class="picker-col-money col-w-tax-amount cell-right">税额</th>
                        <th class="picker-col-money col-w-money cell-right">含税总价</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            }
        } else if (stage === "po_to_pr") {
            if (ms === "all") {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-warehouse">收货仓库</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">物料项数</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-item-code col-w-item-code">物料代码</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">实收数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">已开票数</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">金额</th>
                        <th class="picker-col-warehouse">收货仓库</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            } else {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">采购订单号</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">待收货</th>
                        <th class="picker-col-money col-w-money cell-right">待收金额</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-warehouse">收货仓库</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">待收项数</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">订购数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">入库数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">待入数量</th>
                        <th class="picker-col-rate col-w-tax-rate cell-right">税率 %</th>
                        <th class="picker-col-rate col-w-rate cell-right">含税单价</th>
                        <th class="picker-col-money col-w-money cell-right">含税总价</th>
                        <th class="picker-col-warehouse">收货仓库</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            }
        } else if (stage === "pr_to_pi") {
            if (ms === "all") {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-status col-w-status cell-center">票据类型</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">已付金额</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-status col-w-status cell-center">付款状态</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库/订单</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联付款单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-item-code col-w-item-code">物料代码</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">开票数量</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">金额</th>
                        <th class="picker-col-money col-w-tax-amount cell-right">税额</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-status col-w-status cell-center">付款状态</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联入库/订单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            } else {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">物料项数</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">总数量</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">已开票数</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">未结数量</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购订单</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            }
        } else if (stage === "pi_to_rr") {
            if (ms === "all") {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-user col-w-user text-center">申请人</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-item-count col-w-item-count cell-center">发票张数</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-user col-w-user text-center">申请人</th>
                        <th class="picker-col-docname col-w-docname">关联采购发票号</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-date col-w-date cell-center">开票日期</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">发票总额</th>
                        <th class="picker-col-money col-w-money cell-right">本次整算金额</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            } else {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-status col-w-status cell-center">票据类型</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">已付金额</th>
                        <th class="picker-col-money col-w-money cell-right">已占额度</th>
                        <th class="picker-col-money col-w-money cell-right">剩余可报销/电汇</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联整算单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-name col-w-fluid">物料名称</th>
                        <th class="picker-col-spec">规格型号</th>
                        <th class="picker-col-uom col-w-uom cell-center">单位</th>
                        <th class="picker-col-qty-val col-w-qty cell-right">开票数量</th>
                        <th class="picker-col-rate col-w-rate cell-right">单价</th>
                        <th class="picker-col-money col-w-money cell-right">明细金额</th>
                        <th class="picker-col-money col-w-money cell-right">已占额度</th>
                        <th class="picker-col-money col-w-money cell-right">剩余可报销/电汇</th>
                        <th class="picker-col-remarks col-w-remarks">备注</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联整算单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            }
        } else if (stage === "pi_to_pay") {
            if (ms === "all" || ms === "completed") {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-warehouse col-w-bank">付款银行账户</th>
                        <th class="picker-col-status col-w-status cell-center">结算方式</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">已付金额</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-status col-w-status cell-center">单据状态</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-warehouse col-w-bank">付款银行账户</th>
                        <th class="picker-col-docname col-w-docname">核销采购发票号</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">本次核销金额</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            } else {
                if (mode === "doc") {
                    ths += `
                        <th class="picker-col-docname col-w-docname">整算单号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">整算摘要</th>
                        <th class="picker-col-doc-details col-w-fluid">关联发票</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">已付金额</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-money col-w-money cell-right">本次付款金额</th>
                        <th class="picker-col-status col-w-status cell-center">付款状态</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联付款单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                } else {
                    ths += `
                        <th class="picker-col-docname col-w-docname">单据编号</th>
                        <th class="picker-col-date col-w-date cell-center">单据日期</th>
                        <th class="picker-col-supplier col-w-supplier">供应商</th>
                        <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                        <th class="picker-col-warehouse col-w-bank">开户行及账号</th>
                        <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                        <th class="picker-col-money col-w-money cell-right">单据总额</th>
                        <th class="picker-col-money col-w-money cell-right">已付金额</th>
                        <th class="picker-col-money col-w-money cell-right">本次付款金额</th>
                        <th class="picker-col-money col-w-money cell-right">待付金额</th>
                        <th class="picker-col-status col-w-status cell-center">付款状态</th>
                        <th class="picker-col-linked-doc col-w-linked-doc">关联付款单</th>
                        <th class="picker-col-user col-w-user text-center">制单人</th>
                    `;
                }
            }
        }

        AshanUI.keyedTable.syncHeader(thead_el, header_key, `<tr>${ths}</tr>`);
        AshanUI.keyedTable.bindWheelScroll($scroll[0], thead_el);
    }

    request_filter_action() {
        return this.has_request_filters()
            ? '<button type="button" class="picker-btn-secondary" id="mr-clear-filters">清除筛选</button>'
            : "";
    }

    has_request_filters() {
        const filters = this.filters.item_to_mr;
        return Boolean(filters.mr_name || filters.item_code || filters.request_progress);
    }

    render_table_rows() {
        const $tbody = this.$body.find("#picker-table-tbody");
        if (!$tbody.length) return;
        const scrollEl = this.$body.find("#picker-main-table-scroll")[0];

        const col_span = this.$body.find("#picker-table-thead th").length || 10;
        const request = this.active_stage === "item_to_mr";
        const filtered = request && this.has_request_filters();
        const empty_title = this.is_fulfilment() ? "暂无匹配单据" : request
            ? (filtered ? "没有匹配的申请" : "暂无物料申请")
            : "暂无符合条件的单据记录";
        const empty_html = `
            <tr>
                <td colspan="${col_span}" class="si-empty-box picker-empty-box ashan-empty-cell">
                    <div class="ashan-empty-state-inner">
                        <div class="si-empty-title">${empty_title}</div>
                        ${request || this.is_fulfilment() ? "" : '<div class="si-empty-desc">请检查公司范围和筛选条件</div>'}
                    </div>
                </td>
            </tr>
        `;

        if (!this.table_data || this.table_data.length === 0) {
            AshanUI.keyedTable.reconcileBody($tbody[0], [], {
                scrollEl,
                emptyKey: `${this.active_stage}|${col_span}|${filtered}`,
                emptyHtml: empty_html,
            });
            return;
        }

        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const can_process = this.can_process_active_stage();
        const ms = (this.filters[stage] && this.filters[stage].match_status) || "pending";

        const slug_map = {
            "material-request": "Material Request",
            "purchase-order": "Purchase Order",
            "purchase-receipt": "Purchase Receipt",
            "purchase-invoice": "Purchase Invoice",
            "reimbursement-request": "Reimbursement Request",
            "payment-entry": "Payment Entry",
        };

        const render_linked_badges = (names_str, slug) => {
            if (!names_str || !names_str.trim()) {
                return `<span class="picker-no-link">-</span>`;
            }
            const dt = slug_map[slug] || "Purchase Order";
            const names = names_str.split(/[、,]/).map((s) => s.trim()).filter(Boolean);
            if (!names.length) return `<span class="picker-no-link">-</span>`;
            const esc = frappe.utils.escape_html;
            if (names.length === 1) {
                return `<span class="picker-linked-badge picker-doc-clickable-link" data-doctype="${dt}" data-name="${esc(names[0])}">${esc(names[0])}</span>`;
            }
            const tipAttrs = window.AshanUI && AshanUI.buildTooltipAttrs
                ? AshanUI.buildTooltipAttrs(names.map((n, i) => `${i + 1}. ${n}`).join("\n"), `关联单据 (共 ${names.length} 张)`, true)
                : "";
            return `<span class="picker-linked-summary-wrap"${tipAttrs}><span class="picker-linked-badge picker-doc-clickable-link" data-doctype="${dt}" data-name="${esc(names[0])}">${esc(names[0])}</span><span class="ashan-cell-count-hint"> 等${names.length}张</span></span>`;
        };

        const render_bill_no_cell = (billNo) => {
            const val = (billNo || "").trim();
            if (!val || val === "0" || val === "无票" || val === "无发票") {
                return `<span class="ashan-cell-muted">${frappe.utils.escape_html(val === "0" || val === "无票" || val === "无发票" ? "无发票" : "未填")}</span>`;
            }
            return `<span class="font-mono">${frappe.utils.escape_html(val)}</span>`;
        };

        const render_supplier_cell = (value, emphasize = false) => {
            const supplier = String(value || "-");
            const safeSupplier = frappe.utils.escape_html(supplier);
            return `<td class="picker-col-supplier" title="${safeSupplier}">${emphasize ? `<strong>${safeSupplier}</strong>` : safeSupplier}</td>`;
        };

        const build_row_html = (r, idx) => {
            const key = this.get_row_key(r);
            const is_selected = this.selected_map.has(key);
            const is_hidden_by_lock = this.locked_company && r.company !== this.locked_company;

            const is_completed = can_process && !this.can_select_row(r);
            const checkbox_attr = can_process && !is_completed
                ? (is_selected ? "checked" : "") : 'disabled title="当前不可选择"';

            const primary_doc = {
                item_to_mr: { doctype: "Material Request", name: r.mr_name },
                mr_to_po: { doctype: ms === "all" ? "Purchase Order" : "Material Request", name: ms === "all" ? r.po_name : r.mr_name },
                po_to_pr: { doctype: ms === "all" ? "Purchase Receipt" : "Purchase Order", name: ms === "all" ? r.pr_name : r.po_name },
                pr_to_pi: ms === "all"
                    ? { doctype: "Purchase Invoice", name: r.pi_name }
                    : (r.source_doctype === "Purchase Order"
                        ? { doctype: "Purchase Order", name: r.po_name || r.doc_name }
                        : { doctype: "Purchase Receipt", name: r.pr_name }),
                pi_to_rr: { doctype: ms === "all" ? "Reimbursement Request" : "Purchase Invoice", name: ms === "all" ? r.rr_name : r.pi_name },
                pi_to_pay: { doctype: (mode === "doc" && r.pe_name) ? "Payment Entry" : "Purchase Invoice", name: r.pe_name || r.pi_name },
            }[stage] || {};
            const primary_doc_attrs = primary_doc.name
                ? `data-doctype="${primary_doc.doctype}" data-name="${frappe.utils.escape_html(primary_doc.name)}"`
                : "";
            
            const is_draft_row = r.docstatus === 0 || r.status === "Draft";

            const compMeta = window.AshanUI?.formatCompanyShort
                ? AshanUI.formatCompanyShort(r.company)
                : { html: `<span class="picker-company-badge">${frappe.utils.escape_html(r.company || "-")}</span>` };

            let tr_html = `
                <tr class="ashan-row-clickable ${is_selected ? 'row-selected si-row-checked' : ''} ${is_completed ? 'picker-row-completed' : ''} ${is_draft_row ? 'ashan-row-draft si-row-draft' : ''} ${is_hidden_by_lock ? 'picker-row-company-hidden' : ''}" data-key="${frappe.utils.escape_html(key)}" data-company="${frappe.utils.escape_html(r.company || '')}" ${primary_doc_attrs}>
                    <td class="picker-col-sticky-1">${idx + 1}</td>
                    <td class="picker-col-sticky-2">
                        <input type="checkbox" class="picker-row-checkbox" data-key="${frappe.utils.escape_html(key)}" aria-label="选择第 ${idx + 1} 行" ${checkbox_attr}>
                    </td>
                    <td class="picker-col-company">${compMeta.html}</td>
            `;

            const render_doc_details_td = (summaryText, fullText, itemCount) => {
                if (window.AshanUI && typeof AshanUI.formatDocDetailsCell === "function") {
                    const res = AshanUI.formatDocDetailsCell(summaryText, fullText, itemCount, "单据明细");
                    return `<td class="picker-col-doc-details col-w-fluid"${res.attrs}>${res.html}</td>`;
                }
                return `<td class="picker-col-doc-details col-w-fluid">${frappe.utils.escape_html(summaryText || "-")}</td>`;
            };
            const doc_badges = (val) => frappe.utils.escape_html(val || "");

            if (stage === "item_to_mr") {
                const status_badge = this.format_doc_status("Material Request", r.status, r.docstatus, r);
                const name = frappe.utils.escape_html(r.mr_name || "");
                const requestLink = `<a class="picker-linked-badge picker-doc-clickable-link" href="/desk/material-request/${encodeURIComponent(r.mr_name)}" data-doctype="Material Request" data-name="${name}" title="查看申请和关联单据" aria-label="查看 ${name} 和关联单据">${name}</a>`;
                if (mode === "doc") {
                    tr_html += `
                        <td class="picker-col-docname">${requestLink}<small class="d-block">${frappe.utils.escape_html(r.transaction_date || "-")}</small></td>
                        <td class="picker-col-status">${status_badge}</td>
                        ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                        <td class="picker-col-qty-val picker-qty-cell">${this.request_balance(r, "pending_qty", "pending_lines")}</td>
                        <td class="picker-col-qty-val picker-qty-cell">${this.request_balance(r, "unreceived_qty", "unreceived_lines")}</td>
                        <td class="picker-col-qty-val picker-qty-cell"><strong>${r.uom ? `${flt(r.total_qty).toFixed(2)} ${frappe.utils.escape_html(r.uom)}` : "—"}</strong></td>
                        <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.total_amount)}</strong></td>
                        <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                    `;
                } else {
                    tr_html += `
                        <td class="picker-col-docname">
                            ${requestLink}
                        </td>
                        <td class="picker-col-date">${r.transaction_date || "-"}</td>
                        <td class="picker-col-status">${status_badge}</td>
                        <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                        <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || r.item_code)}</td>
                        <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                        <td class="picker-col-qty-val picker-qty-cell">${this.request_balance(r, "pending_qty", "pending_lines")}</td>
                        <td class="picker-col-qty-val picker-qty-cell">${this.request_balance(r, "unreceived_qty", "unreceived_lines")}</td>
                        <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.qty).toFixed(2)}</strong></td>
                        <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                        <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                        <td class="picker-col-money picker-money-cell">${this.fmt_money(r.amount)}</td>
                        <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                        <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                    `;
                }
            } else if (stage === "mr_to_po") {
                if (ms === "all") {
                    if (mode === "doc") {
                        const status_badge = this.format_doc_status("Purchase Order", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname">
                                <span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Order" data-name="${r.po_name}" title="点击查看采购订单详情">${frappe.utils.escape_html(r.po_name)}</span>
                                <button type="button" class="ashan-btn-row-copy btn-copy-po-supplier-text" data-po="${r.po_name}" title="复制文本给供应商">复制文本</button>
                                <button type="button" class="ashan-btn-row-edit btn-edit-po-row" data-po="${r.po_name}" title="修改此采购订单">修改</button>
                            </td>
                            <td class="picker-col-date">${r.transaction_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-date">${r.schedule_date || "-"}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-item-count picker-qty-cell">${r.items_count || 0}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.total_qty).toFixed(2)}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pr_names, "purchase-receipt")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_doc_status("Purchase Order", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname">
                                <span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Order" data-name="${r.po_name}" title="点击查看采购订单详情">${frappe.utils.escape_html(r.po_name)}</span>
                                <button type="button" class="ashan-btn-row-copy btn-copy-po-supplier-text" data-po="${r.po_name}" title="复制文本给供应商">复制文本</button>
                                <button type="button" class="ashan-btn-row-edit btn-edit-po-row" data-po="${r.po_name}" title="修改此采购订单">修改</button>
                            </td>
                            <td class="picker-col-date">${r.transaction_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                            <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${r.qty}</strong></td>
                            <td class="picker-col-qty-val picker-qty-cell">${r.received_qty}</td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.amount)}</strong></td>
                            <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pr_names, "purchase-receipt")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                } else {
                    const status_badge = this.format_doc_status("Material Request", r.status, r.docstatus, r);
                    if (mode === "doc") {
                        const pending_details_str = (ms === "pending" && r.custom_pending_doc_details)
                            ? r.custom_pending_doc_details
                            : (r.custom_doc_details || "");
                        tr_html += `
                            <td class="picker-col-docname"><a class="picker-source-docname picker-doc-clickable-link" href="/desk/material-request/${encodeURIComponent(r.mr_name)}" data-doctype="Material Request" data-name="${frappe.utils.escape_html(r.mr_name)}">${frappe.utils.escape_html(r.mr_name)}</a>
                                <small class="picker-compact-balance">待采 ${this.request_balance(r, "pending_qty", "pending_item_count")}</small></td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${this.request_balance(r, "pending_qty", "pending_item_count")}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.estimated_amount)}</strong></td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            ${render_supplier_cell(r.supplier)}
                            <td class="picker-col-date">${r.transaction_date || "-"}</td>
                            <td class="picker-col-dept">${frappe.utils.escape_html(r.department || "-")}</td>
                            <td class="picker-col-item-count picker-qty-cell">${r.pending_item_count ?? r.item_count ?? 0}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_po_names, "purchase-order")}</td>
                            <td class="picker-col-user text-center text-xs">${frappe.utils.escape_html(AshanUI.formatUser(r.owner) || "-")}</td>
                        `;
                    } else {
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Material Request" data-name="${r.mr_name}" title="点击查看详情与操作">${frappe.utils.escape_html(r.mr_name)}</span></td>
                            <td class="picker-col-date">${r.transaction_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier)}
                            <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                            <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${flt(r.qty).toFixed(2)}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${flt(r.ordered_qty).toFixed(2)}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong class="picker-pending-qty">${flt(r.pending_qty).toFixed(2)}</strong></td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.amount)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.tax_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.total_amount)}</strong></td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_po_names, "purchase-order")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                }
            } else if (stage === "po_to_pr") {
                if (ms === "all") {
                    if (mode === "doc") {
                        const status_badge = this.format_doc_status("Purchase Receipt", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Receipt" data-name="${r.pr_name}" title="点击查看入库单详情">${frappe.utils.escape_html(r.pr_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-item-count picker-qty-cell">${r.items_count || 0}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.total_qty).toFixed(2)}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-linked-doc">${frappe.utils.escape_html(r.purchase_order || "-")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pi_names, "purchase-invoice")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_doc_status("Purchase Receipt", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Receipt" data-name="${r.pr_name}" title="点击查看入库单详情">${frappe.utils.escape_html(r.pr_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-item-code"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                            <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.qty).toFixed(2)}</strong></td>
                            <td class="picker-col-qty-val picker-qty-cell">${flt(r.billed_amt).toFixed(2)}</td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.amount)}</strong></td>
                            <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                            <td class="picker-col-linked-doc">${frappe.utils.escape_html(r.purchase_order || "-")}</td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pi_names, "purchase-invoice")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                } else {
                    if (mode === "doc") {
                        const status_badge = this.format_doc_status("Purchase Order", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><a class="picker-source-docname picker-doc-clickable-link" href="/desk/purchase-order/${encodeURIComponent(r.po_name)}" data-doctype="Purchase Order" data-name="${frappe.utils.escape_html(r.po_name)}">${frappe.utils.escape_html(r.po_name)}</a>
                                <small class="picker-compact-balance">待收 ${this.request_balance(r, "pending_qty", "pending_item_count")}</small></td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${this.request_balance(r, "pending_qty", "pending_item_count")}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">${this.fmt_money(r.pending_amount)}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-date">${r.po_date || "-"}</td>
                            <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                            <td class="picker-col-item-count picker-qty-cell">${r.pending_item_count || 0}</td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.grand_total)}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pr_names, "purchase-receipt")}</td>
                            <td class="picker-col-user text-center text-xs">${frappe.utils.escape_html(AshanUI.formatUser(r.owner) || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_doc_status("Purchase Order", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Order" data-name="${r.po_name}" title="点击查看详情与操作">${frappe.utils.escape_html(r.po_name)}</span></td>
                            <td class="picker-col-date">${r.po_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${flt(r.qty).toFixed(2)}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${flt(r.received_qty).toFixed(2)}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong class="picker-pending-qty">${flt(r.pending_qty).toFixed(2)}</strong></td>
                            <td class="picker-col-rate ashan-cell-center">${flt(r.tax_rate)}%</td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.amount)}</strong></td>
                            <td class="picker-col-warehouse">${frappe.utils.escape_html(r.warehouse || "-")}</td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pr_names, "purchase-receipt")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                }
            } else if (stage === "pr_to_pi") {
                if (ms === "all") {
                    if (mode === "doc") {
                        const inv_type_badge = `<span class="picker-plain-invoice-type">${frappe.utils.escape_html(r.invoice_type || "普通发票")}</span>`;
                        const status_badge = this.format_payment_status(r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看发票详情">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            <td class="picker-col-status">${this.format_doc_status("Purchase Invoice", r.status, r.docstatus, r)}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            <td class="picker-col-status">${inv_type_badge}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.paid_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.outstanding_amount)}</strong></td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-linked-doc">${(r.linked_pr_names && r.linked_po_names) ? `${render_linked_badges(r.linked_pr_names, "purchase-receipt")} ${render_linked_badges(r.linked_po_names, "purchase-order")}` : (r.linked_pr_names ? render_linked_badges(r.linked_pr_names, "purchase-receipt") : render_linked_badges(r.linked_po_names, "purchase-order"))}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.paid_via_pe_names || r.linked_rr_names, "payment-entry")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_payment_status(r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看发票详情">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            <td class="picker-col-item-code"><span class="ashan-tag-badge">${frappe.utils.escape_html(r.item_code)}</span></td>
                            <td class="picker-col-name">${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${r.qty}</strong></td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.amount)}</td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.tax_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.grand_total || r.amount)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.outstanding_amount)}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-linked-doc">${r.purchase_receipt ? render_linked_badges(r.purchase_receipt, "purchase-receipt") : render_linked_badges(r.purchase_order, "purchase-order")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                } else {
                    const is_po_src = r.source_doctype === "Purchase Order";
                    const src_doctype = is_po_src ? "Purchase Order" : "Purchase Receipt";
                    const src_name = is_po_src ? (r.po_name || r.doc_name) : r.pr_name;
                    const src_doc_cell = `<span class="picker-source-docname picker-doc-clickable-link" data-doctype="${src_doctype}" data-name="${frappe.utils.escape_html(src_name)}" title="${is_po_src ? '未入库采购订单 · 点击查看详情与操作' : '点击查看详情与操作'}">${frappe.utils.escape_html(src_name)}</span>`;
                    const src_po_col_cell = is_po_src
                        ? `<span class="ashan-cell-muted">${r.linked_pr_names ? `部分入库(${frappe.utils.escape_html(r.linked_pr_names)})` : "按PO未入库"}</span>`
                        : frappe.utils.escape_html(r.purchase_order || "-");
                    if (mode === "doc") {
                        tr_html += `
                            <td class="picker-col-docname">${src_doc_cell}</td>
                            <td class="picker-col-date">${r.pr_date || r.po_date || "-"}</td>
                            ${render_supplier_cell(r.supplier)}
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-item-count picker-qty-cell">${r.unbilled_item_count || 0}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.pending_qty).toFixed(2)}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">${this.fmt_money(r.pending_amount)}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-linked-doc">${src_po_col_cell}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pi_names, "purchase-invoice")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        tr_html += `
                            <td class="picker-col-docname">${src_doc_cell}</td>
                            <td class="picker-col-date">${r.pr_date || r.po_date || "-"}</td>
                            ${render_supplier_cell(r.supplier)}
                            <td class="picker-col-name"><span class="ashan-tag-badge">${frappe.utils.escape_html(r.item_code)}</span> ${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${r.qty}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${r.billed_qty}</td>
                            <td class="picker-col-qty-val picker-qty-cell"><strong>${r.pending_qty}</strong></td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">${this.fmt_money(r.pending_amount)}</td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${src_po_col_cell}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_pi_names, "purchase-invoice")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                }
            } else if (stage === "pi_to_rr") {
                if (ms === "all") {
                    if (mode === "doc") {
                        const status_badge = this.format_doc_status("Reimbursement Request", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Reimbursement Request" data-name="${r.rr_name}" title="点击查看整算单详情">${frappe.utils.escape_html(r.rr_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-user"><strong>${frappe.utils.escape_html(r.applicant || "-")}</strong></td>
                            <td class="picker-col-doc-details">${doc_badges(r.purpose || "-")}</td>
                            <td class="picker-col-item-count picker-qty-cell">${r.invoices_count || 0}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.total_claim_amount)}</strong></td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_doc_status("Reimbursement Request", r.status, r.docstatus, r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Reimbursement Request" data-name="${r.rr_name}" title="点击查看整算单详情">${frappe.utils.escape_html(r.rr_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-user"><strong>${frappe.utils.escape_html(r.applicant || "-")}</strong></td>
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.source_pi}">${frappe.utils.escape_html(r.source_pi)}</span></td>
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-date">${r.bill_date || "-"}</td>
                            <td class="picker-col-doc-details col-w-fluid">${doc_badges(r.remarks || r.purpose || "-")}</td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.invoice_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.claim_amount)}</strong></td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                } else {
                    if (mode === "doc") {
                        const inv_type_badge = `<span class="picker-plain-invoice-type">${frappe.utils.escape_html(r.invoice_type || "普通发票")}</span>`;
                        const occAmt = flt(r.occupied_amount || 0);
                        const occCell = occAmt > 0
                            ? `<span class="ashan-quota-occupied-link picker-quota-inspect-btn" data-key="${frappe.utils.escape_html(this.get_row_key(r))}" data-pi="${frappe.utils.escape_html(r.pi_name)}" title="点击查看已占用单据">${this.fmt_money(occAmt)}</span>${r.is_overclaimed ? `<span class="ashan-quota-overclaimed-badge picker-quota-inspect-btn" data-key="${frappe.utils.escape_html(this.get_row_key(r))}" data-pi="${frappe.utils.escape_html(r.pi_name)}">超额</span>` : ""}`
                            : `<span class="ashan-text-muted">${this.fmt_money(0)}</span>`;
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看详情与操作">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            <td class="picker-col-status">${inv_type_badge}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.grand_total - r.outstanding_amount)}</td>
                            <td class="picker-col-money picker-money-cell">${occCell}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.net_available_amount)}</strong></td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_rr_names, "reimbursement-request")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const occAmt = flt(r.occupied_amount || 0);
                        const occCell = occAmt > 0
                            ? `<span class="ashan-quota-occupied-link picker-quota-inspect-btn" data-key="${frappe.utils.escape_html(this.get_row_key(r))}" data-pi="${frappe.utils.escape_html(r.pi_name)}" title="点击查看已占用单据">${this.fmt_money(occAmt)}</span>${r.is_overclaimed ? `<span class="ashan-quota-overclaimed-badge picker-quota-inspect-btn" data-key="${frappe.utils.escape_html(this.get_row_key(r))}" data-pi="${frappe.utils.escape_html(r.pi_name)}">超额</span>` : ""}`
                            : `<span class="ashan-text-muted">${this.fmt_money(0)}</span>`;
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看详情与操作">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            <td class="picker-col-name"><span class="ashan-tag-badge">${frappe.utils.escape_html(r.item_code)}</span> ${frappe.utils.escape_html(r.item_name || "")}</td>
                            <td class="picker-col-spec">${frappe.utils.escape_html(r.spec || "")}</td>
                            <td class="picker-col-uom ashan-cell-center">${frappe.utils.escape_html(r.uom || "")}</td>
                            <td class="picker-col-qty-val picker-qty-cell">${r.qty}</td>
                            <td class="picker-col-rate picker-money-cell">${this.fmt_rate(r.rate)}</td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.amount)}</td>
                            <td class="picker-col-money picker-money-cell">${occCell}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.net_available_amount)}</strong></td>
                            <td class="picker-col-remarks">${frappe.utils.escape_html(r.remarks || "")}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.linked_rr_names, "reimbursement-request")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                }
            } else if (stage === "pi_to_pay") {
                if (ms === "all" || ms === "completed") {
                    if (mode === "doc" && r.pe_name) {
                        const sub_count = r.sub_invoices_count || (r.sub_invoices ? r.sub_invoices.length : 0);
                        const sub_btn = sub_count > 0
                            ? `<button type="button" class="btn btn-xs btn-default picker-btn-sub-invoices" data-pe="${frappe.utils.escape_html(r.pe_name)}">查看核销账单 (${sub_count}张) ▾</button>`
                            : `<span class="picker-no-link">无关联账单</span>`;

                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Payment Entry" data-name="${r.pe_name}" title="点击查看付款单详情">${frappe.utils.escape_html(r.pe_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-warehouse col-w-bank">${frappe.utils.escape_html(r.paid_from || "-")}</td>
                            <td class="picker-col-status"><span class="ashan-status-badge ashan-status-blue">${frappe.utils.escape_html(r.mode_of_payment || "电汇")}</span></td>
                            <td class="picker-col-doc-details col-w-fluid">${sub_btn}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt"><strong>${this.fmt_money(r.paid_amount)}</strong></td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Payment Entry" data-name="${r.pe_name}" title="点击查看付款单详情">${frappe.utils.escape_html(r.pe_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-status">${this.format_doc_status("Payment Entry", r.status, r.docstatus, r)}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-warehouse col-w-bank">${frappe.utils.escape_html(r.paid_from || "-")}</td>
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.reference_name}">${frappe.utils.escape_html(r.reference_name)}</span> ${r.bill_no ? `<span class="ashan-tag-badge ashan-tag-blue">${frappe.utils.escape_html(r.bill_no)}</span>` : ''}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.total_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt picker-allocated-amt"><strong>${this.fmt_money(r.allocated_amount)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.outstanding_amount)}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                } else {
                    if (mode === "doc" && r.rr_name) {
                        const piCnt = r.pi_count || (r.sub_invoices ? r.sub_invoices.length : 0);
                        const piBtn = piCnt > 0
                            ? `<span class="picker-linked-badge picker-doc-clickable-link" data-doctype="Reimbursement Request" data-name="${frappe.utils.escape_html(r.rr_name)}" title="点击查看整算单及其发票明细">发票 ${piCnt} 张 ▾</span>`
                            : `<span class="picker-no-link">无关联发票</span>`;
                        const supTxt = r.supplier_count > 1
                            ? `${frappe.utils.escape_html(r.supplier)} <span class="ashan-tag-badge ashan-tag-orange">${r.supplier_count}家</span>`
                            : frappe.utils.escape_html(r.supplier || "-");
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Reimbursement Request" data-name="${frappe.utils.escape_html(r.rr_name)}" title="点击查看整算单详情">${frappe.utils.escape_html(r.rr_name)}</span></td>
                            <td class="picker-col-date">${r.posting_date || "-"}</td>
                            <td class="picker-col-supplier" title="${frappe.utils.escape_html(r.supplier || "-")}"><strong>${supTxt}</strong></td>
                            <td class="picker-col-bill-no col-w-bill-no"><span class="ashan-cell-muted">${frappe.utils.escape_html(r.purpose || "-")}</span></td>
                            <td class="picker-col-doc-details col-w-fluid">${piBtn}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.paid_amount)}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.outstanding_amount)}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">
                                <input type="number" class="picker-input-qty picker-cell-input picker-rr-pay-amt" data-rr="${frappe.utils.escape_html(r.rr_name)}" value="${r.outstanding_amount}" min="0.01" max="${r.outstanding_amount}" step="0.01">
                            </td>
                            <td class="picker-col-status">${this.format_payment_status(r)}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.paid_via_pe_names, "payment-entry")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else if (mode === "doc") {
                        const status_badge = this.format_payment_status(r);
                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看发票详情">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            ${render_doc_details_td(r.custom_doc_details, r.doc_details_full, r.item_count || r.items_count || r.pending_item_count || r.unbilled_item_count || r.doc_details_count)}
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.paid_amount)}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.outstanding_amount)}</strong></td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">
                                <input type="number" class="picker-input-qty picker-cell-input picker-input-qty--wide" value="${r.this_amount !== undefined ? r.this_amount : r.outstanding_amount}" min="0.01" max="${r.outstanding_amount}" step="0.01">
                            </td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.paid_via_pe_names, "payment-entry")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    } else {
                        const status_badge = this.format_payment_status(r);
                        const bank_text = [r.bank_name || "", r.bank_account_no || ""].filter(Boolean).join(" ").trim();
                        const bank_info = bank_text
                            ? `<span>${frappe.utils.escape_html(bank_text)}</span>`
                            : `<span class="ashan-cell-muted">-</span>`;

                        tr_html += `
                            <td class="picker-col-docname"><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${r.pi_name}" title="点击查看发票详情">${frappe.utils.escape_html(r.pi_name)}</span></td>
                            <td class="picker-col-date">${r.bill_date || r.posting_date || "-"}</td>
                            ${render_supplier_cell(r.supplier, true)}
                            <td class="picker-col-bill-no col-w-bill-no">${render_bill_no_cell(r.bill_no)}</td>
                            <td class="picker-col-warehouse col-w-bank">${bank_info}</td>
                            <td class="picker-col-doc-details col-w-fluid">${doc_badges(r.custom_doc_details || r.item_name)}</td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.grand_total)}</strong></td>
                            <td class="picker-col-money picker-money-cell">${this.fmt_money(r.paid_amount)}</td>
                            <td class="picker-col-money picker-money-cell cell-row-amt">
                                <input type="number" class="picker-input-qty picker-cell-input picker-input-qty--wide" value="${r.this_amount !== undefined ? r.this_amount : r.outstanding_amount}" min="0.01" max="${r.outstanding_amount}" step="0.01">
                            </td>
                            <td class="picker-col-money picker-money-cell"><strong>${this.fmt_money(r.outstanding_amount)}</strong></td>
                            <td class="picker-col-status">${status_badge}</td>
                            <td class="picker-col-linked-doc">${render_linked_badges(r.paid_via_pe_names, "payment-entry")}</td>
                            <td class="picker-col-user text-center text-xs">${window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-")}</td>
                        `;
                    }
                }
            }

            tr_html += `</tr>`;
            return tr_html;
        };

        const build_extra_html = (r) => {
            if (!(stage === "pi_to_pay" && mode === "doc" && r.pe_name && r.sub_invoices && r.sub_invoices.length > 0)) {
                return "";
            }
            const sub_rows_html = r.sub_invoices.map((si, sidx) => `
                <tr class="ashan-row-clickable" data-doctype="Purchase Invoice" data-name="${frappe.utils.escape_html(si.name)}">
                    <td class="picker-modal-cell-center">${sidx + 1}</td>
                    <td><span class="picker-source-docname picker-doc-clickable-link" data-doctype="Purchase Invoice" data-name="${si.name}">${frappe.utils.escape_html(si.name)}</span></td>
                    <td><span class="ashan-tag-badge ashan-tag-blue">${frappe.utils.escape_html(si.bill_no || '-')}</span></td>
                    <td>${frappe.utils.escape_html(si.supplier || r.supplier || '-')}</td>
                    <td>${si.bill_date || si.invoice_date || '-'}</td>
                    <td class="picker-money-cell">${this.fmt_money(si.grand_total)}</td>
                    <td class="picker-money-cell picker-sub-amt-positive">${this.fmt_money(si.allocated_amount)}</td>
                    <td class="picker-money-cell">${this.fmt_money(si.outstanding_amount)}</td>
                    <td><span class="ashan-status-badge ashan-status-green">已核销</span></td>
                </tr>
            `).join("");

            const sub_table_html = `
                <div class="picker-sub-invoices-wrap">
                    <div class="picker-sub-invoices-title">
                        付款单 <strong>${frappe.utils.escape_html(r.pe_name)}</strong> 下级核销账单明细 (${r.sub_invoices.length} 张发票):
                    </div>
                    <table class="picker-modal-item-table picker-sub-invoices-table">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>采购发票号</th>
                                <th>发票号码</th>
                                <th>供应商</th>
                                <th>开票日期</th>
                                <th>发票总额</th>
                                <th>本次核销金额</th>
                                <th>当前未付余额</th>
                                <th>核销状态</th>
                            </tr>
                        </thead>
                        <tbody>${sub_rows_html}</tbody>
                    </table>
                </div>
            `;

            const total_cols = this.$body.find("#picker-table-thead th").length || 10;
            return `<tr class="picker-sub-invoices-row ashan-hidden" id="sub-row-${r.pe_name}"><td colspan="${total_cols}">${sub_table_html}</td></tr>`;
        };

        AshanUI.keyedTable.reconcileBody($tbody[0], this.table_data, {
            scrollEl,
            getKey: (r) => this.get_row_key(r),
            buildRowHtml: build_row_html,
            buildExtraHtml: build_extra_html,
            emptyKey: `${this.active_stage}|${col_span}`,
            emptyHtml: empty_html,
            resetSort: Boolean(this._pendingResetSort),
        });
        // A reused row can retain user-edited checkbox state even when its HTML is unchanged.
        for (const box of $tbody[0].querySelectorAll(".picker-row-checkbox")) {
            const selected = this.selected_map.has(box.dataset.key);
            if (box.checked !== selected) box.checked = selected;
            const row = box.closest("tr");
            row.classList.toggle("row-selected", selected);
            row.classList.toggle("si-row-checked", selected);
        }
        if (window.AshanUI && typeof AshanUI.bindHoverTooltip === "function" && this.$body && this.$body.length && !this.$body[0]._ashanHoverTooltipBound) {
            this.$body[0]._ashanHoverTooltipBound = true;
            AshanUI.bindHoverTooltip(this.$body);
        }
    }

    render_table_footer() {
        const $tfoot = this.$body.find("#picker-table-tfoot");
        if (!this.table_data || this.table_data.length === 0) {
            AshanUI.keyedTable.syncFooter($tfoot[0], "__EMPTY__", "");
            return;
        }
        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const ms = (this.filters[stage] && this.filters[stage].match_status) || "pending";
        let total_qty = 0;
        let total_ordered_qty = 0;
        let total_received_qty = 0;
        let total_amt = 0;
        let total_tax = 0;
        let total_grand = 0;
        let total_gross_amt = 0;
        let total_paid = 0;
        let total_invoice_amt = 0;
        let total_claim_amt = 0;
        let total_occupied = 0;
        const requestUnits = new Set();
        let visibleCount = 0;

        this.table_data.forEach((r) => {
            if (this.locked_company && r.company !== this.locked_company) return;
            visibleCount++;
            if (stage === "item_to_mr" || (["mr_to_po", "po_to_pr"].includes(stage) && ms !== "all")) requestUnits.add(r.uom);
            const rowQty = stage === "item_to_mr"
                ? flt(mode === "detail" ? r.qty : r.total_qty)
                : flt(r.pending_qty ?? r.total_qty ?? r.qty ?? 0);
            const rowAmt = flt(r.amount || r.estimated_amount || r.pending_amount || r.net_available_amount || r.total_claim_amount || r.paid_amount || r.allocated_amount || 0);
            const rowTax = (r.tax_amount !== undefined && r.tax_amount !== null)
                ? flt(r.tax_amount)
                : (flt(r.tax_rate) > 0 ? flt(rowAmt * (flt(r.tax_rate) / 100), 2) : 0);
            const rowGrand = flt(r.grand_total || r.total_amount || (rowAmt + rowTax));

            total_qty += rowQty;
            total_ordered_qty += flt(r.qty || 0);
            total_received_qty += flt(r.received_qty || 0);
            total_amt += rowAmt;
            total_tax += rowTax;
            total_grand += rowGrand;
            total_gross_amt += flt(r.gross_amount || r.grand_total || r.total_amount || (rowAmt + rowTax));
            total_paid += flt(r.paid_amount || (r.grand_total ? (r.grand_total - (r.outstanding_amount || 0)) : 0));
            total_invoice_amt += flt(r.invoice_amount || r.grand_total || 0);
            total_claim_amt += flt(r.claim_amount !== undefined ? r.claim_amount : (r.total_claim_amount || 0));
            total_occupied += flt(r.occupied_amount || 0);
        });

        const requestUnit = requestUnits.size === 1 ? Array.from(requestUnits)[0] : "";
        const pendingTotal = (quantity) => requestUnit ? `${quantity.toFixed(2)} ${frappe.utils.escape_html(requestUnit)}` : "—";
        const prefix_cols = 3;
        let foot_html = `
            <tr>
                <td colspan="${prefix_cols}" class="picker-col-sticky-foot">
                    合计 (共 ${visibleCount} 笔)
                </td>
        `;

        if (stage === "item_to_mr") {
            if (mode === "doc") {
                const mid_span = 5;
                foot_html += `
                    <td colspan="${mid_span}"></td>
                    <td class="picker-qty-cell cell-right font-bold">${requestUnit ? `${total_qty.toFixed(2)} ${frappe.utils.escape_html(requestUnit)}` : "—"}</td>
                    <td class="picker-money-cell cell-right font-bold">${this.fmt_money(total_grand)}</td>
                    <td></td>
                `;
            } else {
                const mid_span = 8;
                foot_html += `
                    <td colspan="${mid_span}"></td>
                    <td class="picker-qty-cell cell-right font-bold">${requestUnit ? total_qty.toFixed(2) : "—"}</td>
                    <td>${frappe.utils.escape_html(requestUnit || "")}</td>
                    <td></td>
                    <td class="picker-money-cell cell-right font-bold">${this.fmt_money(total_amt)}</td>
                    <td class="cell-center text-muted"></td>
                    <td></td>
                `;
            }
        } else if (stage === "mr_to_po") {
            if (ms === "all") {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-qty-cell">${total_qty.toFixed(2)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td colspan="2"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="8"></td>
                        <td class="picker-qty-cell">${total_ordered_qty.toFixed(2)}</td>
                        <td class="picker-qty-cell">${total_received_qty.toFixed(2)}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="4"></td>
                    `;
                }
            } else {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="2"></td>
                        <td class="picker-qty-cell">${pendingTotal(total_qty)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="7"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="8"></td>
                        <td class="picker-qty-cell">${pendingTotal(total_ordered_qty)}</td>
                        <td></td>
                        <td class="picker-qty-cell">${pendingTotal(total_qty)}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_tax)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td colspan="3"></td>
                    `;
                }
            }
        } else if (stage === "po_to_pr") {
            if (ms === "all") {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-qty-cell"><strong>${total_qty.toFixed(2)}</strong></td>
                        <td class="picker-money-cell cell-row-amt"><strong>${this.fmt_money(total_grand)}</strong></td>
                        <td colspan="3"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="8"></td>
                        <td class="picker-qty-cell"><strong>${total_qty.toFixed(2)}</strong></td>
                        <td colspan="2"></td>
                        <td class="picker-money-cell cell-row-amt"><strong>${this.fmt_money(total_amt)}</strong></td>
                        <td colspan="5"></td>
                    `;
                }
            } else {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="2"></td>
                        <td class="picker-qty-cell"><strong>${pendingTotal(total_qty)}</strong></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="5"></td>
                        <td class="picker-money-cell cell-row-amt"><strong>${this.fmt_money(total_grand)}</strong></td>
                        <td colspan="2"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-qty-cell">${pendingTotal(total_ordered_qty)}</td>
                        <td class="picker-qty-cell">${pendingTotal(total_received_qty)}</td>
                        <td class="picker-qty-cell"><strong>${pendingTotal(total_qty)}</strong></td>
                        <td colspan="2"></td>
                        <td class="picker-money-cell cell-row-amt"><strong>${this.fmt_money(total_gross_amt)}</strong></td>
                        <td colspan="4"></td>
                    `;
                }
            }
        } else if (stage === "pr_to_pi") {
            if (ms === "all") {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_paid)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand - total_paid)}</td>
                        <td colspan="4"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="8"></td>
                        <td class="picker-qty-cell">${total_qty.toFixed(2)}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_tax)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand - total_paid)}</td>
                        <td colspan="3"></td>
                    `;
                }
            } else {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="4"></td>
                        <td></td>
                        <td class="picker-qty-cell">${total_qty.toFixed(2)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td colspan="3"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="6"></td>
                        <td colspan="2"></td>
                        <td class="picker-qty-cell">${total_qty.toFixed(2)}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="4"></td>
                    `;
                }
            }
        } else if (stage === "pi_to_rr") {
            if (ms === "all") {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="6"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="9"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_invoice_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_claim_amt || total_amt)}</td>
                        <td></td>
                    `;
                }
            } else {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="6"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_paid)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_occupied)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="2"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-qty-cell">${total_qty.toFixed(2)}</td>
                        <td></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_occupied)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="3"></td>
                    `;
                }
            }
        } else if (stage === "pi_to_pay") {
            if (ms === "all" || ms === "completed") {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="6"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="7"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand - total_amt)}</td>
                        <td></td>
                    `;
                }
            } else {
                if (mode === "doc") {
                    foot_html += `
                        <td colspan="5"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_paid)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="3"></td>
                    `;
                } else {
                    foot_html += `
                        <td colspan="6"></td>
                        <td class="picker-money-cell">${this.fmt_money(total_grand)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_paid)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td class="picker-money-cell">${this.fmt_money(total_amt)}</td>
                        <td colspan="3"></td>
                    `;
                }
            }
        }

        foot_html += `</tr>`;
        const foot_key = `${stage}|${mode}|${ms}|${this.active_company}|${this.locked_company || ""}|${visibleCount}|${requestUnit}|${total_qty.toFixed(2)}|${total_amt.toFixed(2)}|${total_grand.toFixed(2)}|${total_paid.toFixed(2)}`;
        AshanUI.keyedTable.syncFooter(this.$body.find("#picker-table-tfoot")[0], foot_key, foot_html);
    }

    update_company_lock_ui(is_locking = false) {
        if (is_locking && !this.is_fulfilment() && this.locked_company && this.active_company === "All") {
            frappe.show_alert({
                message: __("已按【{0}】锁定选单生单范围（已自动隐藏其他公司明细，取消勾选后恢复全量视图）", [frappe.utils.escape_html(this.locked_company)]),
                indicator: "orange"
            }, 5);
        }
    }

    update_table_visibility_by_lock() {
        const self = this;
        this.$body.find("#picker-table-tbody tr").each(function () {
            const comp = $(this).attr("data-company");
            if (self.locked_company && comp !== self.locked_company) {
                $(this).addClass("picker-row-company-hidden");
            } else {
                $(this).removeClass("picker-row-company-hidden");
            }
        });
        this.render_table_footer();
    }

    update_row_amount_display($tr, row) {
        if (!row) return;
        const rate = flt(row.rate);
        const this_qty = flt(row.this_qty);
        const new_amt = flt(rate * this_qty, 2);
        if (row.estimated_amount !== undefined) row.estimated_amount = new_amt;
        if (row.pending_amount !== undefined) row.pending_amount = new_amt;
        $tr.find(".cell-row-amt").text(this.fmt_money(new_amt));
    }

    can_process_active_stage() {
        const capability = this.capabilities[this.active_stage] || {};
        return Boolean(capability.can_create);
    }

    update_action_summary() {
        const $bar = this.$body.find("#picker-action-bar");
        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const cfg = this.stages_config[stage];
        const sel_count = this.selected_map.size;
        const can_process = this.can_process_active_stage();

        let total_sel_amt = 0;
        this.selected_map.forEach((item) => {
            const rate = flt(item.rate);
            const qty = flt(item.this_qty ?? item.pending_qty ?? 1);
            if (item.net_available_amount !== undefined) {
                total_sel_amt += flt(item.net_available_amount);
            } else if (item.estimated_amount !== undefined && mode === "doc") {
                total_sel_amt += flt(item.estimated_amount);
            } else if (item.pending_amount !== undefined && mode === "doc") {
                total_sel_amt += flt(item.pending_amount);
            } else {
                total_sel_amt += flt(rate * qty, 2);
            }
        });

        let target_comp_suffix = "";
        if (this.locked_company) {
            target_comp_suffix = `【${this.locked_company}】`;
        } else if (this.active_company !== "All") {
            target_comp_suffix = `【${this.active_company}】`;
        }

        const view_switch_html = `
            <div class="ashan-segmented-control picker-view-switch-group">
                <button type="button" class="ashan-seg-item picker-view-btn ${mode === "doc" ? "active" : ""}" data-mode="doc">单号视图</button>
                <button type="button" class="ashan-seg-item picker-view-btn ${mode === "detail" ? "active" : ""}" data-mode="detail">明细视图</button>
            </div>
        `;
        if (!can_process) {
            $bar.html(`
                <div class="picker-summary-text">
                    ${view_switch_html}
                    <span class="ashan-status-badge ashan-status-gray">只读查看</span>
                </div>
                ${stage === "item_to_mr" ? this.request_filter_action() : '<div class="picker-readonly-note">当前账号可查看单据，但不能执行本阶段业务操作。</div>'}
            `);
            return;
        }

        if (stage === "item_to_mr") {
            const count_unit = mode === "doc" ? "单" : "项";
            const capability = this.capabilities[stage] || {};
            const can_cancel = capability.can_cancel && Array.from(this.selected_map.values()).some(
                (row) => Number(row.docstatus) === 1
            );
            const html = `
                <div class="picker-summary-text">
                    ${view_switch_html}
                    ${sel_count ? `<span role="status">已选 ${sel_count} ${count_unit}</span>` : this.request_filter_action()}
                </div>
                <div class="picker-btn-group">
                    ${sel_count ? `<button type="button" class="picker-btn-secondary" id="picker-clear-sel-btn">清空选择</button>` : ""}
                    ${can_cancel ? `<button type="button" class="picker-btn-secondary picker-btn-cancel-action" id="picker-cancel-mr-btn" title="撤销已提交且未生成下游单据的整张申请单">撤销整单</button>` : ""}
                    ${sel_count && capability.can_delete ? `<button type="button" class="picker-btn-secondary picker-btn-delete-action" id="picker-delete-mr-btn" title="仅限没有关联单据的整张申请单">删除整单</button>` : ""}
                    <button class="picker-btn-secondary" id="picker-refresh-btn">刷新</button>
                    <button type="button" class="picker-btn-primary" id="picker-create-mr-btn">新建物料申请</button>
                </div>
            `;
            $bar.html(html);
            this.sync_table_layout_controls();
            this.update_header_checkbox_state();
            this.adjust_table_viewport_height();
            return;
        }

        const count_unit = mode === "doc" ? "单" : "行";
        const is_all_view = this.filters[stage]?.match_status === "all";
        if (this.is_fulfilment()) {
            const selected = Array.from(this.selected_map.values());
            const names = new Set(selected.map(row => stage === "mr_to_po" ? row.mr_name : row.po_name));
            const company = this.locked_company || this.active_company;
            const shortName = company && company !== "All" ? AshanUI.formatCompanyShort(company).shortName : "";
            const canSelect = !is_all_view && this.table_data?.some(row => this.can_select_row(row));
            const multiCompany = canSelect && !this.locked_company && this.active_company === "All" &&
                new Set(this.table_data.filter(row => this.can_select_row(row)).map(row => row.company)).size > 1;
            const summary = sel_count ? `<span role="status">${frappe.utils.escape_html(shortName)}　已选 ${names.size} 单${mode === "detail" ? ` · ${sel_count} 行` : ""}　${this.fmt_money(total_sel_amt)}</span>` : "";
            $bar.html(`<div class="picker-summary-text">${view_switch_html}${summary}</div>
                <div class="picker-btn-group">
                    ${canSelect && !multiCompany ? '<button type="button" class="picker-btn-secondary" id="picker-select-all-btn">全选本页</button>' : ""}
                    ${sel_count ? '<button type="button" class="picker-btn-secondary" id="picker-clear-sel-btn">清空选择</button>' : ""}
                    ${sel_count && this.is_manager ? '<button type="button" class="picker-btn-secondary picker-btn-delete-action" id="picker-batch-delete-btn">删除所选</button>' : ""}
                    <button type="button" class="picker-btn-secondary" id="picker-refresh-btn">刷新</button>
                    ${sel_count && !is_all_view ? `<button type="button" class="picker-btn-primary" id="picker-submit-btn">${stage === "mr_to_po" ? "核对采购订单" : "核对收货"}</button>` : ""}
                </div>`);
            this.sync_table_layout_controls();
            this.update_header_checkbox_state();
            this.adjust_table_viewport_height();
            return;
        }
        const delete_btn_text = (stage === "item_to_mr") ? "删除单据" : (is_all_view ? "删除单据" : "删除单据/草稿");
        const delete_button = this.is_manager
            ? `<button class="picker-btn-secondary picker-btn-delete-action" id="picker-batch-delete-btn" ${sel_count === 0 ? 'disabled' : ''} title="删除所选单据（包含下级关联的连带逆序级联删除）">${delete_btn_text}</button>`
            : "";
        const submit_button = (is_all_view && stage === "mr_to_po")
            ? ""
            : `<button class="picker-btn-primary" id="picker-submit-btn" ${sel_count === 0 ? 'disabled' : ''}>
                    ${cfg.btn_label}${target_comp_suffix}
               </button>`;
        const no_invoice_pr_btn = (stage === "pr_to_pi" && !is_all_view)
            ? `<button class="picker-btn-secondary" id="picker-pr-no-invoice-btn" ${sel_count === 0 ? 'disabled' : ''} title="勾选无票供应商，按入库日期1:1自动生成无票采购发票">
                    无票供应商开票
               </button>`
            : "";

        const html = `
            <div class="picker-summary-text">
                ${view_switch_html}
                <span>已选 <strong class="picker-summary-highlight">${sel_count}</strong> ${count_unit}</span>
                <span>本次总计: <strong class="picker-summary-highlight">${this.fmt_money(total_sel_amt)}</strong></span>
            </div>
            <div class="picker-btn-group">
                <button class="picker-btn-secondary" id="picker-select-all-btn">全选本页</button>
                <button class="picker-btn-secondary" id="picker-clear-sel-btn">清空选择</button>
                ${delete_button}
                <button class="picker-btn-secondary" id="picker-refresh-btn">刷新</button>
                ${no_invoice_pr_btn}
                ${submit_button}
            </div>
        `;
        $bar.html(html);
        this.sync_table_layout_controls();
        this.update_header_checkbox_state();
    }

    sync_table_layout_controls() {
        if (window.AshanUI && window.AshanUI.TableLayoutEngine) {
            const table = this.$body.find("#picker-data-table")[0];
            if (table && table._ashanTableLayoutInstance) {
                table._ashanTableLayoutInstance.refreshBar();
            } else if (window.AshanUI.TableLayoutEngine.scan) {
                window.AshanUI.TableLayoutEngine.scan();
            }
        }
    }

    can_select_row(row) {
        if (!this.can_process_active_stage() || !this.get_row_key(row)) return false;
        if (this.active_company !== "All" && row.company !== this.active_company) return false;
        if (this.is_fulfilment()) {
            if (this.filters[this.active_stage].match_status === "all") return false;
            if (!row.company || (row.docstatus != null && Number(row.docstatus) !== 1)) return false;
            if (["Stopped", "Closed", "Completed", "Cancelled"].includes(row.status)) return false;
            return flt(row.pending_qty) > 0.0001 || Number(row.pending_item_count) > 0;
        }
        if (this.active_stage === "pr_to_pi") return flt(row.pending_qty) > 0.0001;
        if (this.active_stage === "pi_to_rr") return flt(row.net_available_amount) > 0.0001;
        if (this.active_stage === "pi_to_pay") return flt(row.outstanding_amount) > 0.0001;
        return true;
    }

    update_header_checkbox_state() {
        const $hdr_cb = this.$body.find("#picker-select-all-header");
        if (!$hdr_cb.length) return;
        const visible_rows = (this.table_data || []).filter(r => this.can_select_row(r) && (!this.locked_company || r.company === this.locked_company));
        const total_visible = visible_rows.length;
        const sel_count = visible_rows.filter(row => this.selected_map.has(this.get_row_key(row))).length;
        const el = $hdr_cb[0];
        const mixed = this.is_fulfilment() && new Set(visible_rows.map(row => row.company)).size > 1;
        el.disabled = !total_visible || mixed;
        el.title = mixed ? "先勾选一张单据以确定公司" : "全选或取消全选当前页";

        if (total_visible > 0 && sel_count >= total_visible) {
            el.checked = true;
            el.indeterminate = false;
        } else if (sel_count > 0) {
            el.checked = false;
            el.indeterminate = true;
        } else {
            el.checked = false;
            el.indeterminate = false;
        }
    }

    select_all_visible() {
        const self = this;
        const eligible = (this.table_data || []).filter(row => this.can_select_row(row));
        if (!eligible.length) return;
        if (this.is_fulfilment() && !this.locked_company && new Set(eligible.map(row => row.company)).size > 1) return;

        if (this.active_company === "All" && !this.locked_company) {
            const first_visible = eligible.find((r) => !self.locked_company || r.company === self.locked_company);
            if (first_visible) {
                this.locked_company = first_visible.company;
                this.update_company_lock_ui(true);
            }
        }

        eligible.forEach((r) => {
            if (self.locked_company && r.company !== self.locked_company) return;
            const key = self.get_row_key(r);
            self.selected_map.set(key, r);
        });

        this.render_table_rows();
        this.update_table_visibility_by_lock();
        this.update_action_summary();
    }

    clear_selection() {
        this.selected_map.clear();
        this.locked_company = null;
        this.update_company_lock_ui();
        this.render_table_rows();
        this.update_table_visibility_by_lock();
        this.update_action_summary();
    }

    fill_max_quantities() {
        const self = this;
        this.table_data.forEach((r) => {
            if (self.locked_company && r.company !== self.locked_company) return;
            const max_qty = flt(r.pending_qty || r.qty);
            r.this_qty = max_qty;
            const key = self.get_row_key(r);
            if (self.selected_map.has(key)) {
                self.selected_map.get(key).this_qty = max_qty;
            }
        });
        this.render_table_rows();
        this.update_action_summary();
    }

    sync_scroll_widths() {
        // 顶部辅助滚动条已废弃，统一收口至 ashan-table-wrapper 底端滚动结构
    }

    fmt_money(val) {
        return `¥ ${flt(val || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
    }

    fmt_rate(val) {
        if (window.AshanUI && typeof window.AshanUI.formatRate === "function") {
            return window.AshanUI.formatRate(val);
        }
        return this.fmt_money(val);
    }

    fmt_rate_val(val) {
        if (window.AshanUI && typeof window.AshanUI.formatRateValue === "function") {
            return window.AshanUI.formatRateValue(val);
        }
        return flt(val || 0).toFixed(2);
    }

    async open_create_mr_dialog() {
        const self = this;
        await new Promise((resolve) => {
            if (window.frappe && frappe.ui && frappe.ui.form && typeof frappe.ui.form.make_control === "function") {
                resolve();
            } else if (window.frappe && typeof frappe.require === "function") {
                frappe.require("form.bundle.js", resolve);
            } else {
                resolve();
            }
        });

        const compList = self.companies || [];
        if (!compList.length) {
            frappe.msgprint(__("暂无可用公司，请刷新后重试。"));
            return;
        }
        const default_company = window.AshanWorkContext?.resolveDefaultCompany
            ? window.AshanWorkContext.resolveDefaultCompany(compList)
            : (this.active_company !== "All" ? this.active_company : (compList[0] || ""));
        const default_schedule_date = (typeof frappe !== "undefined" && frappe.datetime && frappe.datetime.add_months)
            ? frappe.datetime.add_months(frappe.datetime.nowdate(), 1)
            : "";
        const todayStr = (window.AshanWorkContext && typeof window.AshanWorkContext.getWorkDate === "function" && window.AshanWorkContext.getWorkDate())
            || (window.frappe && window.frappe.datetime && window.frappe.datetime.get_today && window.frappe.datetime.get_today())
            || new Date().toISOString().split("T")[0];

        let rows_data = [
            { item_code: "", item_name: "", spec: "", uom: "Nos", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, remarks: "" }
        ];

        const update_summary = ($wrap) => {
            const unique_codes = new Set(rows_data.map(r => r.item_code).filter(Boolean)).size;
            let total_qty = 0;
            let total_amount = 0;

            rows_data.forEach(r => {
                total_qty += flt(r.qty);
                total_amount += flt(r.total_amount);
            });

            $wrap.find("#foot-item-types").text(unique_codes || rows_data.length);
            const units = new Set(rows_data.map((row) => row.uom));
            const unit = units.size === 1 ? rows_data[0]?.uom : "";
            $wrap.find("#foot-total-qty").text(unit ? `${total_qty.toFixed(2)} ${unit}` : "—");
            $wrap.find("#foot-total-amount").text(self.fmt_money(total_amount));
        };

        const render_table_rows = async ($wrap) => {
            await new Promise((resolve) => {
                if (window.frappe && frappe.ui && frappe.ui.form && typeof frappe.ui.form.make_control === "function") {
                    resolve();
                } else if (window.frappe && typeof frappe.require === "function") {
                    frappe.require("form.bundle.js", resolve);
                } else {
                    resolve();
                }
            });

            const $tbody = $wrap.find("#ashan-mr-tbody");
            $tbody.empty();

            rows_data.forEach((row, idx) => {
                const tr_html = `
                    <tr data-idx="${idx}">
                        <td class="ashan-cell-center col-seq-num">${idx + 1}</td>
                        <td class="col-item-code-cell">
                            <div class="ashan-link-control-wrap" id="mr-item-code-${idx}"></div>
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-name" readonly tabindex="-1" placeholder="物料名称..." value="${frappe.utils.escape_html(row.item_name || '')}">
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-spec" readonly tabindex="-1" placeholder="规格..." value="${frappe.utils.escape_html(row.spec || '')}">
                        </td>
                        <td class="ashan-cell-center col-uom-text">${frappe.utils.escape_html(row.uom || 'Nos')}</td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0.0001" class="ashan-cell-input is-number modal-input-qty" value="${row.qty}">
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" class="ashan-cell-input is-number modal-input-rate" value="${self.fmt_rate_val(row.rate)}">
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" class="ashan-cell-input is-number is-total modal-input-total" value="${flt(row.total_amount).toFixed(2)}">
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" max="100" class="ashan-cell-input is-number modal-input-tax-rate" value="${row.tax_rate !== undefined ? row.tax_rate : 13}">
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-remarks" readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改" value="${frappe.utils.escape_html(row.remarks || '')}">
                        </td>
                        <td class="ashan-cell-center">
                            <button type="button" class="ashan-btn-row-del" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr_html);
            });

            // Mount native ControlLink for each row
            rows_data.forEach((row, idx) => {
                const $targetDiv = $tbody.find(`#mr-item-code-${idx}`);
                if (!$targetDiv.length) return;

                let ctrl = null;
                try {
                    ctrl = frappe.ui.form.make_control({
                        df: {
                            fieldtype: "Link",
                            options: "Item",
                            fieldname: `mr_item_code_${idx}`,
                            placeholder: __("输入物料代码或搜索..."),
                        },
                        parent: $targetDiv[0],
                        render_input: true,
                        only_input: true,
                    });
                    ctrl.refresh();
                    if (row.item_code) {
                        ctrl.set_value(row.item_code);
                    }
                } catch (e) {
                    console.error("make_control error on row", idx, e);
                }

                if (!ctrl || !ctrl.$input) return;

                const $tr = $targetDiv.closest("tr");
                const $td = $targetDiv.closest("td");

                const update_awesomplete_pos = () => {
                    const input_el = ctrl.$input[0];
                    if (input_el && ctrl.awesomplete && ctrl.awesomplete.ul && !ctrl.awesomplete.ul.hasAttribute("hidden")) {
                        const rect = input_el.getBoundingClientRect();
                        if (rect.bottom < 40 || rect.top > window.innerHeight - 40) {
                            ctrl.awesomplete.close();
                            return;
                        }
                        $(ctrl.awesomplete.ul).css({
                            position: "fixed",
                            top: (rect.bottom + 4) + "px",
                            left: rect.left + "px",
                            width: Math.max(rect.width, 360) + "px",
                            "z-index": 9999999,
                            "box-shadow": "0 8px 24px rgba(15, 23, 42, 0.2)",
                        });
                    }
                };

                ctrl.$input.on("awesomplete-open", () => {
                    $tr.addClass("is-awesomplete-open");
                    $td.addClass("is-awesomplete-open");
                    update_awesomplete_pos();
                });
                ctrl.$input.on("awesomplete-close", () => {
                    $tr.removeClass("is-awesomplete-open");
                    $td.removeClass("is-awesomplete-open");
                });

                $wrap.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.awesomplete_mr").on("scroll.awesomplete_mr", update_awesomplete_pos);
                $wrap.find("#ashan-mr-table-scroll-wrap").off("scroll.awesomplete_mr").on("scroll.awesomplete_mr", update_awesomplete_pos);

                const sync_item_details = async (val) => {
                    const code = (val || ctrl.get_value() || ctrl.$input.val() || "").trim();
                    row.item_code = code;
                    if (!code) {
                        row.item_name = "";
                        row.spec = "";
                        row.uom = "Nos";
                        row.rate = 0.0;
                        row.total_amount = 0.0;
                        row.amount = 0.0;
                        row.tax_amount = 0.0;
                        $tr.find(".modal-input-name").val("");
                        $tr.find(".modal-input-spec").val("");
                        $tr.find(".col-uom-text").text("Nos");
                        $tr.find(".modal-input-rate").val("0.00");
                        $tr.find(".modal-input-total").val("0.00");
                        update_summary($wrap);
                        return;
                    }

                    try {
                        const r = await frappe.db.get_value("Item", code, [
                            "name",
                            "item_name",
                            "stock_uom",
                            "standard_rate",
                            "last_purchase_rate",
                            "custom_guige_xinghao",
                            "description",
                        ]);
                        const it = r && r.message;
                        if (it) {
                            row.item_name = it.item_name || code;
                            row.spec = (it.custom_guige_xinghao || "").trim() || (it.description || "").trim();
                            row.uom = it.stock_uom || "Nos";
                            const p = flt(it.last_purchase_rate) || flt(it.standard_rate) || 0.0;
                            if (p > 0 || flt(row.rate) === 0) {
                                row.rate = p;
                            }
                            row.total_amount = Math.round(row.qty * row.rate * 100) / 100;
                            const tax_pct = flt(row.tax_rate) || 0;
                            row.amount = Math.round((row.total_amount / (1 + tax_pct / 100)) * 100) / 100;
                            row.tax_amount = Math.round((row.total_amount - row.amount) * 100) / 100;

                            $tr.find(".modal-input-name").val(row.item_name);
                            $tr.find(".modal-input-spec").val(row.spec);
                            $tr.find(".col-uom-text").text(row.uom);
                            $tr.find(".modal-input-rate").val(self.fmt_rate_val(row.rate));
                            $tr.find(".modal-input-total").val(flt(row.total_amount).toFixed(2));
                            update_summary($wrap);
                        }
                    } catch (err) {
                        console.error("Item detail fetch error:", err);
                    }
                };

                ctrl.$input.on("change", () => sync_item_details());
                ctrl.$input.on("awesomplete-selectcomplete", () => sync_item_details(ctrl.get_value() || ctrl.$input.val()));
            });

            update_summary($wrap);
        };

        let companyOptionsHtml = default_company ? "" : `<option value="" selected>请选择所属公司...</option>`;
        compList.forEach(c => {
            const isSel = (c === default_company) ? "selected" : "";
            companyOptionsHtml += `<option value="${frappe.utils.escape_html(c)}" ${isSel}>${frappe.utils.escape_html(c)}</option>`;
        });

        const modal_body_html = `
            <div>
                <!-- 1. 严格 5 大法定要素卡片 (所属公司在最前面，纯净无申请部门，不乱加多余项) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <select class="ashan-po-input" id="field-mr-company">
                                ${companyOptionsHtml}
                            </select>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">物料申请单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-mr-name" value="MR-新单待生成" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display is-new" id="field-mr-docstatus">新建单据</div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据日期</label>
                            <input type="date" class="ashan-po-input ashan-po-input-readonly" id="field-mr-order-date" value="${todayStr}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>期望日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-mr-schedule-date" value="${default_schedule_date}">
                        </div>
                    </div>
                </div>

                <!-- 2. 一体化物理工作表 (单行表头 + 严格列宽 + 末行备注列内嵌增行) -->
                <div class="ashan-po-table-section">
                    <div class="ashan-po-table-wrap" id="ashan-mr-table-scroll-wrap">
                        <table class="ashan-po-item-table">
                            <thead id="ashan-mr-thead">
                                <tr>
                                    <th class="ashan-cell-center">#</th>
                                    <th>物料代码</th>
                                    <th>物料名称</th>
                                    <th>规格</th>
                                    <th class="ashan-cell-center">单位</th>
                                    <th class="ashan-cell-right col-required"><strong>申请数量</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right col-required"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right">总金额</th>
                                    <th class="ashan-cell-right">税率 %</th>
                                    <th>备注</th>
                                    <th class="ashan-cell-center">操作</th>
                                </tr>
                            </thead>
                            <tbody id="ashan-mr-tbody"></tbody>
                            <tfoot id="ashan-mr-tfoot">
                                <tr>
                                    <td colspan="5" class="ashan-cell-center">合计 (共 <span id="foot-item-types">0</span> 种物料)</td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="foot-total-qty">—</span></td>
                                    <td></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="foot-total-amount">¥ 0.00</span></td>
                                    <td></td>
                                    <td class="ashan-cell-center">
                                        <button type="button" class="ashan-btn-add-row" id="btn-add-mr-row">+ 添加物料行</button>
                                    </td>
                                    <td></td>
                                </tr>
                            </tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;

        const save_mr = async (submit_doc) => {
            const comp_val = ($wrap.find("#field-mr-company").val() || "").trim();
            const sched_date_val = ($wrap.find("#field-mr-schedule-date").val() || "").trim();

            if (!comp_val) {
                $wrap.find("#field-mr-company").addClass("ashan-field-flash-error").focus();
                frappe.msgprint(__("请选择所属公司。"));
                return;
            }
            if (!sched_date_val) {
                $wrap.find("#field-mr-schedule-date").addClass("ashan-field-flash-error").focus();
                frappe.msgprint(__("请选择期望到货日期。"));
                return;
            }

            const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
            if (!valid_items.length) {
                frappe.msgprint(__("请至少填写一行有效的物料代码。"));
                return;
            }

            const $draftBtn = d.footer.find("#btn-mr-dialog-draft");
            const $submitBtn = d.footer.find("#btn-mr-dialog-submit");
            $draftBtn.prop("disabled", true);
            $submitBtn.prop("disabled", true);
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.quick_create_material_request",
                    args: {
                        company: comp_val,
                        schedule_date: sched_date_val,
                        items: valid_items,
                        submit_doc: submit_doc ? 1 : 0,
                    },
                });
                if (res && res.message && res.message.success) {
                    window.AshanWorkContext?.recordLastOperatedCompany?.(comp_val);
                    const mr_name = res.message.name;
                    frappe.show_alert({
                        message: submit_doc
                            ? __("成功生成并正式提交采购申请单：<b>{0}</b>", [mr_name])
                            : __("成功保存采购申请草稿：<b>{0}</b>", [mr_name]),
                        indicator: "green",
                    }, 6);
                    const filters = self.filters.item_to_mr;
                    filters.match_status = submit_doc ? "submitted" : "draft";
                    filters.request_progress = "";
                    filters._user_selected_match_status = true;
                    self.refresh_all();
                    if (mr_name) {
                        self.show_doc_detail_modal("Material Request", mr_name);
                    } else {
                        d.hide();
                    }
                }
            } catch (e) {
                frappe.msgprint(e.message || __("创建采购申请单失败"));
            } finally {
                $draftBtn.prop("disabled", false);
                $submitBtn.prop("disabled", false);
            }
        };

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("新建物料申请"),
            size: "extra-large",
            static: true,
            hasCustomFooter: true,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ]
        });

        d.$wrapper.addClass("ashan-dialog-abgs");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;

        // Custom Footer Buttons (取消 | 保存为草稿 | 保存为正式单据)
        d.footer.empty().append(`
            <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-mr-dialog-cancel">取消</button>
            <button type="button" class="ashan-btn ashan-btn-draft" id="btn-mr-dialog-draft">保存为草稿</button>
            <button type="button" class="ashan-btn ashan-btn-primary" id="btn-mr-dialog-submit">保存为正式单据</button>
        `);

        d.footer.find("#btn-mr-dialog-cancel").on("click", () => d.hide());
        d.footer.find("#btn-mr-dialog-draft").on("click", () => save_mr(false));
        d.footer.find("#btn-mr-dialog-submit").on("click", () => save_mr(true));

        render_table_rows($wrap);

        // Bind Table Cell Changes
        $wrap.on("input change", ".modal-input-qty", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.qty = Math.max(0.0001, flt($(this).val()) || 0);
            r.total_amount = Math.round(r.qty * r.rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            $(this).closest("tr").find(".modal-input-total").val(r.total_amount.toFixed(2));
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-rate", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.rate = Math.max(0, flt($(this).val()) || 0);
            r.total_amount = Math.round(r.qty * r.rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            $(this).closest("tr").find(".modal-input-total").val(r.total_amount.toFixed(2));
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-total", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.total_amount = Math.max(0, flt($(this).val()) || 0);
            if (r.qty > 0) {
                r.rate = Math.round((r.total_amount / r.qty) * 1e9) / 1e9;
                $(this).closest("tr").find(".modal-input-rate").val(self.fmt_rate_val(r.rate));
            }
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-tax-rate", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.tax_rate = flt($(this).val()) || 0;
            const tax_pct = r.tax_rate;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
        });

        $wrap.on("input change", ".modal-input-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                rows_data[idx].remarks = $(this).val();
            }
        });

        // Add Row Button in tfoot
        $wrap.on("click", "#btn-add-mr-row", function () {
            rows_data.push({
                item_code: "",
                item_name: "",
                spec: "",
                uom: "Nos",
                qty: 1.0,
                rate: 0.0,
                amount: 0.0,
                tax_rate: 13.0,
                tax_amount: 0.0,
                total_amount: 0.0,
                remarks: "",
            });
            render_table_rows($wrap);
        });

        // Remove Row Button
        $wrap.on("click", ".ashan-btn-row-del", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) {
                rows_data.push({
                    item_code: "",
                    item_name: "",
                    spec: "",
                    uom: "Nos",
                    qty: 1.0,
                    rate: 0.0,
                    amount: 0.0,
                    tax_rate: 13.0,
                    tax_amount: 0.0,
                    total_amount: 0.0,
                    remarks: "",
                });
            }
            render_table_rows($wrap);
        });
    }

    validate_and_get_dialog_values(dialog, required_fields) {
        const vals = dialog.get_values(true) || {};
        const missing = [];

        (required_fields || []).forEach((f) => {
            const fieldname = typeof f === "string" ? f : f.fieldname;
            const label = typeof f === "string" ? (dialog.get_field(fieldname)?.df?.label || fieldname) : f.label;
            const val = vals[fieldname];
            if (val === undefined || val === null || (typeof val === "string" && !val.trim())) {
                missing.push({ fieldname, label });
            }
        });

        if (missing.length) {
            missing.forEach((m) => {
                const fld = dialog.get_field(m.fieldname);
                if (fld && fld.$wrapper) {
                    fld.$wrapper.addClass("ashan-field-flash-error");
                    setTimeout(() => {
                        fld.$wrapper.removeClass("ashan-field-flash-error");
                    }, 2600);
                }
            });

            const first_field = dialog.get_field(missing[0].fieldname);
            if (first_field) {
                if (first_field.$input) {
                    first_field.$input.focus();
                    if (first_field.awesomplete && typeof first_field.awesomplete.close === "function") {
                        first_field.awesomplete.close();
                    }
                    setTimeout(() => {
                        if (first_field.awesomplete && typeof first_field.awesomplete.close === "function") {
                            first_field.awesomplete.close();
                        }
                    }, 80);
                } else if (first_field.$wrapper) {
                    first_field.$wrapper.find("input, select, textarea").focus();
                }
            }

            frappe.msgprint({
                title: __("请填写必填项"),
                message: __("以下必填项尚未填写，请补充完整：<br><br>• <strong class='ashan-required-missing'>{0}</strong>", [
                    missing.map((m) => m.label).join("、")
                ]),
                indicator: "orange"
            });
            return null;
        }

        return vals;
    }

    format_doc_status(doctype, status, docstatus, r) {
        status = (status || "").trim();
        if (docstatus === 0 || status === "Draft") {
            return `<span class="ashan-status-badge ashan-status-amber">待提交草稿</span>`;
        }
        if (docstatus === 2 || status === "Cancelled") {
            return `<span class="ashan-status-badge ashan-status-gray">已作废</span>`;
        }

        if (doctype === "Material Request" && Number(docstatus) === 1 && REQUEST_PROGRESS.has(status)) {
            const [label, cls] = REQUEST_PROGRESS.get(status);
            return `<span class="ashan-status-badge ${cls}">${label}</span>`;
        }

        const STATUS_MAP = {
            // Purchase Order & Receipt Statuses
            "To Receive and Bill": { label: "待收货待开票", cls: "ashan-status-blue" },
            "To Receive": { label: "待收货入库", cls: "ashan-status-blue" },
            "To Bill": { label: "待开票结算", cls: "ashan-status-purple" },
            "Completed": { label: "已完成", cls: "ashan-status-green" },
            "Submitted": { label: "已生效", cls: "ashan-status-green" },
            "Closed": { label: "已关闭", cls: "ashan-status-gray" },
            "Stopped": { label: "已停止", cls: "ashan-status-red" },
            "On Hold": { label: "挂起中", cls: "ashan-status-amber" },
            "Delivered": { label: "已交付", cls: "ashan-status-green" },

            // Workflow Statuses
            "Draft": { label: "待提交草稿", cls: "ashan-status-amber" },
            "Pending": { label: "待处理", cls: "ashan-status-amber" },
            "Ordered": { label: "已订购", cls: "ashan-status-green" },
            "Issued": { label: "已发料", cls: "ashan-status-green" },
            "Transferred": { label: "已调拨", cls: "ashan-status-blue" },
            "Approved": { label: "已核准", cls: "ashan-status-green" },
            "Rejected": { label: "已驳回", cls: "ashan-status-red" },

            // Payment / Claim Statuses
            "Paid": { label: "已付款", cls: "ashan-status-green" },
            "Unpaid": { label: "待付款", cls: "ashan-status-red" },
            "未付款": { label: "待付款", cls: "ashan-status-red" },
            "已付款": { label: "已付款", cls: "ashan-status-green" },
            "Partly Paid": { label: "部分付款", cls: "ashan-status-amber" },
            "部分付款": { label: "部分付款", cls: "ashan-status-amber" },
            "Overdue": { label: "已逾期", cls: "ashan-status-red" },
        };

        const conf = STATUS_MAP[status];
        if (conf) {
            return `<span class="ashan-status-badge ${conf.cls}">${conf.label}</span>`;
        }

        return `<span class="ashan-status-badge ashan-status-blue">${frappe.utils.escape_html(status || "已生效")}</span>`;
    }

    format_payment_status(r) {
        if (r && r.docstatus === 0) {
            return `<span class="ashan-status-badge ashan-status-amber">待提交草稿</span>`;
        }
        const outstanding = flt(r?.outstanding_amount);
        const paid = flt(r?.paid_amount);
        if (outstanding <= 0.0001) {
            return `<span class="ashan-status-badge ashan-status-green">已结清</span>`;
        }
        if (paid > 0.0001) {
            return `<span class="ashan-status-badge ashan-status-blue">部分付款</span>`;
        }
        return `<span class="ashan-status-badge ashan-status-amber">待付款</span>`;
    }

    async execute_primary_action() {
        const stage = this.active_stage;
        const mode = this.view_modes[stage] || "doc";
        const selected_items = Array.from(this.selected_map.values());
        if (!selected_items.length) {
            frappe.msgprint(__("请至少选择一项记录。"));
            return;
        }

        const target_comp = this.locked_company || (this.active_company !== "All" ? this.active_company : selected_items[0].company);
        if (this.is_fulfilment() && selected_items.some(row => row.company !== target_comp || !this.can_select_row(row))) {
            this.clear_selection();
            frappe.msgprint(__("所选单据已变化，请重新选择。"));
            return;
        }

        if (stage === "mr_to_po") {
            await this.open_create_po_from_mr_dialog(selected_items, target_comp);
        } else if (stage === "po_to_pr") {
            await this.open_create_pr_from_po_dialog(selected_items, target_comp);
        } else if (stage === "pr_to_pi") {
            await this.open_create_pi_from_pr_dialog(selected_items, target_comp);
        } else if (stage === "pi_to_rr") {
            this.open_create_rr_from_pi_dialog(selected_items, target_comp);
        } else if (stage === "pi_to_pay") {
            // 待付款以整算单为单位：选中行带 rr_name 就走整算付款，不再按发票逐张开票。
            if (selected_items.some((i) => i.rr_name)) {
                await this.open_rr_payment_dialog(selected_items, target_comp);
            } else {
                this.open_create_payment_entry_dialog(selected_items, target_comp);
            }
        }
    }

    async execute_pr_no_invoice_action() {
        const self = this;
        const selected_items = Array.from(this.selected_map.values());
        if (!selected_items.length) {
            frappe.msgprint(__("请至少选择一项入库记录。"));
            return;
        }
        const target_comp = this.locked_company || (this.active_company !== "All" ? this.active_company : selected_items[0].company);
        const payload = selected_items.map((it) => {
            if (it.pri_name) {
                return {
                    pri_name: it.pri_name,
                    pr_name: it.pr_name,
                    qty: flt(it.this_qty || it.pending_qty || it.qty),
                    this_qty: flt(it.this_qty || it.pending_qty || it.qty),
                    rate: flt(it.rate),
                    tax_rate: 0,
                    tax_amount: 0,
                };
            }
            if (it.poi_name) {
                return {
                    poi_name: it.poi_name,
                    po_name: it.po_name,
                    qty: flt(it.this_qty || it.pending_qty || it.qty),
                    this_qty: flt(it.this_qty || it.pending_qty || it.qty),
                    rate: flt(it.rate),
                    tax_rate: 0,
                    tax_amount: 0,
                };
            }
            if (it.source_doctype === "Purchase Order" || it.po_name) {
                return { po_name: it.po_name || it.doc_name || it.name };
            }
            return { pr_name: it.pr_name || it.doc_name || it.name };
        });

        frappe.confirm(
            __("确认将选中的 {0} 项待开票记录按「无票供应商」开票？系统将为每张来源单据分别生成一张税率 0%、供应商为「无票供应商」的无票采购发票并直接提交。", [selected_items.length]),
            async () => {
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_purchase_invoices_from_pr_items",
                        args: {
                            company: target_comp,
                            selected_items: payload,
                            invoice_type: "无发票",
                            no_invoice_supplier: 1,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        const invoice_names = (res.message.invoices || []).map((i) => i.name).filter(Boolean);
                        frappe.show_alert({
                            message: __("已生成并提交 {0} 张无票供应商采购发票：{1}", [
                                invoice_names.length,
                                invoice_names.slice(0, 3).join("、") + (invoice_names.length > 3 ? " 等" : ""),
                            ]),
                            indicator: "green",
                        }, 6);
                        self.clear_selection();
                        self.refresh_all();
                        if (invoice_names.length === 1) {
                            self.show_doc_detail_modal("Purchase Invoice", invoice_names[0]);
                        }
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("生成无票供应商采购发票失败"));
                }
            }
        );
    }

    show_generation_success_dialog(doc_title, docs_created, route_prefix) {
        if (!docs_created || !docs_created.length) return;
        const self = this;

        const dt_map = {
            "purchase-order": "Purchase Order",
            "purchase-receipt": "Purchase Receipt",
            "purchase-invoice": "Purchase Invoice",
            "reimbursement-request": "Reimbursement Request",
        };
        const dt_name = dt_map[route_prefix] || "Purchase Order";

        let items_html = docs_created
            .map(
                (d) => `
            <div class="picker-dialog-doc-item">
                <div class="picker-dialog-doc-main">
                    <span class="picker-source-docname picker-doc-clickable-link" data-doctype="${dt_name}" data-name="${frappe.utils.escape_html(d.name)}" title="点击就地弹窗查看与修改">
                        <strong>${frappe.utils.escape_html(d.name)}</strong>
                    </span>
                    ${dt_name === "Purchase Order" ? `<button type="button" class="ashan-btn-row-copy btn-copy-po-supplier-text" data-po="${frappe.utils.escape_html(d.name)}" title="复制文本给供应商">复制文本</button>` : ''}
                    ${d.supplier ? `<span class="picker-summary-highlight">(${frappe.utils.escape_html(d.supplier)})</span>` : ''}
                    ${d.company ? `<span class="picker-company-badge">[${frappe.utils.escape_html(d.company)}]</span>` : ''}
                </div>
                <div class="picker-dialog-doc-stats">
                    <span>数量: <strong>${d.total_qty || d.item_count}</strong></span>
                    ${d.grand_total ? `<span>金额: <strong>${this.fmt_money(d.grand_total)}</strong></span>` : ''}
                </div>
            </div>
        `
            )
            .join("");

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("成功生成 {0} 张{1}", [docs_created.length, doc_title]),
            size: "medium",
            static: false,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "result_html",
                    options: `
                        <div class="picker-dialog-desc">
                            已成功为您生成以下单据，您可以点击单号就地平滑查看与修改：
                        </div>
                        <div class="picker-dialog-list">
                            ${items_html}
                        </div>
                    `,
                },
            ],
            primary_action_label: __("查看第一张单据"),
            primary_action: () => {
                self.show_doc_detail_modal(dt_name, docs_created[0].name);
            },
            secondary_action_label: __("关闭"),
        });

        d.show();

        d.$wrapper.off(".batchCreateDialog");
        d.$wrapper.on("click.batchCreateDialog", ".picker-doc-clickable-link", function (e) {
            e.preventDefault();
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            self.show_doc_detail_modal(dt, nm);
        });

        d.$wrapper.on("click.batchCreateDialog", ".btn-copy-po-supplier-text", async function (e) {
            e.preventDefault();
            e.stopPropagation();
            const po_name = $(this).attr("data-po");
            if (po_name) {
                await self.copy_po_supplier_text_by_name(po_name);
            }
        });
    }

    build_supplier_order_text(doc) {
        if (!doc || !doc.items || !doc.items.length) {
            return "";
        }
        const clean_num = (val) => {
            const n = Number(val);
            if (isNaN(n)) return "0";
            if (Number.isInteger(n)) return n.toString();
            return parseFloat(n.toFixed(4)).toString();
        };

        const comp = (doc.company || "").trim();
        let title_line = "订货";
        if (comp) {
            title_line = comp.includes("公司") ? `${comp} 订货` : `${comp}公司 订货`;
        }

        const lines = [title_line];
        doc.items.forEach((it) => {
            const name = (it.item_name || it.item_code || "").trim();
            const spec = (it.spec || it.custom_spec_model || it.custom_guige_xinghao || it.custom_item_spec || "").trim() || "-";
            const qty = clean_num(it.qty || 1);
            const uom = (it.uom || it.stock_uom || "个").trim();

            const q = flt(it.qty) || 1.0;
            const netAmt = flt(it.amount) || (q * flt(it.rate));
            const taxAmt = flt(it.tax_amount) || 0.0;
            const totAmt = flt(it.total_amount) || flt(it.gross_amount) || flt(it.custom_gross_amount) || (netAmt + taxAmt);
            const grossRate = flt(it.gross_rate) || flt(it.custom_gross_rate) || (q > 0 && totAmt > 0 ? (totAmt / q) : flt(it.rate));

            const rateStr = clean_num(grossRate);
            const totStr = clean_num(totAmt);

            lines.push(`品名：${name} 规格：${spec} 数量：${qty}${uom} 含税单价：${rateStr}元 含税总价${totStr}元`);
        });

        return lines.join("\n");
    }

    async copy_po_supplier_text_by_name(po_name) {
        if (!po_name) return;
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_document_details",
                args: { doctype: "Purchase Order", name: po_name },
            });
            if (!r || !r.message) {
                frappe.msgprint(__("未找到采购订单详情"));
                return;
            }
            const doc = r.message;
            const text = this.build_supplier_order_text(doc);
            if (!text) {
                frappe.msgprint(__("该采购订单无有效物料明细，无法生成供应商订购文本"));
                return;
            }
            frappe.utils.copy_to_clipboard(text);
            frappe.show_alert({
                message: __("已复制采购订单文本到剪贴板，可直接粘贴发给供应商"),
                indicator: "green",
            });
        } catch (e) {
            frappe.msgprint(e.message || __("复制供应商文本失败"));
        }
    }

    build_detail_next_step_config(doc) {
        if (!doc || Number(doc.docstatus) !== 1) return null;
        const st = doc.status || "";
        if (["Cancelled", "Stopped", "Closed"].includes(st)) return null;

        if (doc.doctype === "Material Request") {
            if (["Ordered", "Issued", "Transferred", "Manufactured"].includes(st)) return null;
            return {
                label: "生成采购订单",
                action: (d) => this.open_create_po_from_mr_dialog([{ mr_name: d.name, company: d.company }], d.company, d),
            };
        }
        if (doc.doctype === "Purchase Order") {
            if (["Completed", "To Bill"].includes(st)) return null;
            return {
                label: "确认收货入库",
                action: (d) => this.open_create_pr_from_po_dialog([{ po_name: d.name, company: d.company }], d.company, d),
            };
        }
        if (doc.doctype === "Purchase Receipt") {
            if (!doc.can_invoice_source || ["Completed"].includes(st)) return null;
            return {
                label: "登记采购发票",
                action: (d) => this.open_create_pi_from_pr_dialog([{ pr_name: d.name, company: d.company }], d.company, d),
            };
        }
        if (doc.doctype === "Purchase Invoice") {
            if (st === "Paid") return null;
            return {
                label: "生成整算单",
                action: (d) => this.open_create_rr_from_pi_dialog([{ pi_name: d.name, company: d.company, supplier: d.supplier, bill_no: d.bill_no, bill_date: d.date, grand_total: d.grand_total, outstanding_amount: d.outstanding_amount || d.grand_total }], d.company, d),
            };
        }
        return null;
    }

    async show_doc_detail_modal(doctype, name, nav_stack = []) {
        if (!doctype || !name) return;
        const self = this;
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack: nav_stack,
            formatDocStatus: (dt, status, docstatus, doc) => self.format_doc_status(dt, status, docstatus, doc),
            formatMoney: (val) => self.fmt_money(val),
            canEdit: (doc) => Boolean(doc.can_quick_edit) && Boolean(doc.can_write),
            primaryActionsHtml: (doc) => {
                const nextStep = self.build_detail_next_step_config(doc);
                const canQuickNoInvoicePr = (
                    doc.can_quick_no_invoice === true &&
                    doc.doctype === "Purchase Receipt"
                    && Number(doc.docstatus) === 1
                    && doc.status !== "Completed"
                    && !Number(doc.custom_no_invoice_supplier || 0)
                );
                const canDirectPoBill = (
                    doc.can_invoice_source === true &&
                    doc.doctype === "Purchase Order"
                    && Number(doc.docstatus) === 1
                    && !["Cancelled", "Stopped", "Closed", "Completed", "To Bill"].includes(doc.status || "")
                    && (doc.supplier || "").trim() !== "无票供应商"
                    && flt(doc.per_billed) < 99.99
                    && flt(doc.per_received) < 99.99
                );
                const noInvBtn = canQuickNoInvoicePr
                    ? `<button type="button" class="picker-btn-secondary" id="picker-modal-no-invoice-pr-btn">勾选无票供应商</button>`
                    : "";
                const poBillBtn = canDirectPoBill
                    ? `<button type="button" class="picker-btn-secondary" id="picker-modal-po-bill-btn">登记采购发票</button>`
                    : "";
                const nextBtn = nextStep
                    ? `<button type="button" class="picker-btn-primary" id="picker-modal-next-step-btn">${frappe.utils.escape_html(nextStep.label)}</button>`
                    : "";
                return `${noInvBtn}${poBillBtn}${nextBtn}`;
            },
            onCopySupplierText: (doc) => {
                const text = self.build_supplier_order_text(doc);
                if (!text) {
                    frappe.msgprint(__("该采购订单无有效物料明细，无法生成供应商订购文本"));
                    return;
                }
                frappe.utils.copy_to_clipboard(text);
                frappe.show_alert({
                    message: __("已复制采购订单文本到剪贴板，可直接粘贴发给供应商"),
                    indicator: "green",
                });
            },
            onEdit: (doc, drawerApi) => {
                if (doc.doctype === "Material Request") {
                    self.open_edit_mr_dialog(doc, drawerApi);
                } else if (doc.doctype === "Purchase Order") {
                    self.open_edit_po_dialog(doc, drawerApi);
                } else if (doc.doctype === "Purchase Receipt") {
                    self.open_edit_pr_dialog(doc, drawerApi);
                } else if (doc.doctype === "Purchase Invoice") {
                    self.open_edit_pi_dialog(doc, drawerApi);
                }
            },
            onDelete: (doc, drawerApi) => {
                self.handle_document_deletion(doc.doctype, doc.name, { hide: () => drawerApi.close() });
            },
            onBindCustomEvents: ($drawer, doc) => {
                const nextStep = self.build_detail_next_step_config(doc);
                if (nextStep) {
                    $drawer.on("click.wsContent", "#picker-modal-next-step-btn", function () {
                        nextStep.action(doc);
                    });
                }
                $drawer.on("click.wsContent", "#picker-modal-po-bill-btn", function () {
                    self.open_create_pi_from_pr_dialog(
                        [{ source_doctype: "Purchase Order", po_name: doc.name, company: doc.company }],
                        doc.company,
                        doc
                    );
                });
                $drawer.on("click.wsContent", "#picker-modal-no-invoice-pr-btn", function () {
                    frappe.confirm(
                        __("确认将该入库单【{0}】勾选为「无票供应商」，并自动生成入库日期（{1}）相同、供应商为「无票供应商」的无票采购发票？", [doc.name, doc.date || ""]),
                        async () => {
                            try {
                                const res = await frappe.call({
                                    method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_purchase_receipt",
                                    args: { name: doc.name, no_invoice_supplier: 1 },
                                });
                                if (res && res.message && res.message.success) {
                                    frappe.show_alert({ message: res.message.message, indicator: "green" }, 5);
                                    self.refresh_all();
                                    self.show_doc_detail_modal("Purchase Receipt", doc.name);
                                }
                            } catch (e) {
                                frappe.msgprint(e.message || __("无票供应商自动生票失败"));
                            }
                        }
                    );
                });
            },
        });
    }

    render_doc_detail_dialog(doc, nav_stack = []) {
        if (!doc || !doc.doctype || !doc.name) return;
        return this.show_doc_detail_modal(doc.doctype, doc.name, nav_stack);
    }

    async load_audit_timeline(doctype, name, $w) {
        return AshanUI.workspaceDrawer.loadAuditTimeline(doctype, name, $w);
    }

    open_edit_mr_dialog(doc, parent_dialog) {
        const default_company = doc.company || this.companies[0] || "";
        const default_schedule_date = (doc.schedule_date ? doc.schedule_date.split(" ")[0] : null)
            || (typeof frappe !== "undefined" && frappe.datetime && frappe.datetime.add_months ? frappe.datetime.add_months(frappe.datetime.nowdate(), 1) : "");
        let rows_data = [];

        (doc.items || []).forEach((it) => {
            rows_data.push({
                item_code: it.item_code || "",
                item_name: it.item_name || "",
                spec: it.custom_spec_model || it.custom_guige_xinghao || it.custom_item_spec || it.spec || "",
                uom: it.stock_uom || it.uom || "个",
                qty: flt(it.qty) || 1.0,
                rate: flt(it.rate) || 0.0,
                amount: flt(it.amount) || 0.0,
                tax_rate: flt(it.custom_tax_rate !== undefined ? it.custom_tax_rate : (it.tax_rate !== undefined ? it.tax_rate : 13.0)),
                tax_amount: flt(it.custom_tax_amount !== undefined ? it.custom_tax_amount : (it.tax_amount || 0.0)),
                total_amount: flt(it.custom_total_amount !== undefined ? it.custom_total_amount : (it.total_amount || 0.0)),
                description: it.description || "",
            });
        });

        if (!rows_data.length) {
            rows_data.push({
                item_code: "",
                item_name: "",
                spec: "",
                qty: 1.0,
                rate: 0.0,
                amount: 0.0,
                tax_rate: 13.0,
                tax_amount: 0.0,
                total_amount: 0.0,
                description: "",
            });
        }

        const recalculate_row_state = (r) => {
            const qty = flt(r.qty) || 0.0;
            const rate = flt(r.rate) || 0.0;
            r.amount = Math.round(qty * rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0.0;
            r.tax_amount = Math.round(r.amount * (tax_pct / 100.0) * 100) / 100;
            r.total_amount = Math.round((r.amount + r.tax_amount) * 100) / 100;
        };

        const update_bottom_summary = ($wrapper) => {
            let sum_qty = 0;
            let sum_amount = 0;
            let sum_tax = 0;
            let sum_total = 0;
            rows_data.forEach((r) => {
                sum_qty += flt(r.qty);
                sum_amount += flt(r.amount);
                sum_tax += flt(r.tax_amount);
                sum_total += flt(r.total_amount);
            });
            $wrapper.find("#modal-sum-qty").text(sum_qty.toFixed(2));
            $wrapper.find("#modal-sum-amt").text(this.fmt_money(sum_amount));
            $wrapper.find("#modal-sum-tax").text(this.fmt_money(sum_tax));
            $wrapper.find("#modal-sum-total").text(this.fmt_money(sum_total));
        };

        const recalculate_and_sync_row = ($tr, field_changed, $wrap) => {
            const idx = parseInt($tr.attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;

            let qty = flt($tr.find(".modal-input-qty").val());
            if (isNaN(qty) || qty < 0) qty = 0;

            let rate = flt($tr.find(".modal-input-rate").val());
            if (isNaN(rate) || rate < 0) rate = 0;

            let amount = flt($tr.find(".modal-input-amount").val());
            if (isNaN(amount) || amount < 0) amount = 0;

            let tax_rate = flt($tr.find(".modal-input-tax-rate").val());
            if (isNaN(tax_rate) || tax_rate < 0) tax_rate = 0;

            let tax_amount = flt($tr.find(".modal-input-tax-amount").val());
            if (isNaN(tax_amount) || tax_amount < 0) tax_amount = 0;

            let total_amount = flt($tr.find(".modal-input-total-amount").val());
            if (isNaN(total_amount) || total_amount < 0) total_amount = 0;

            if (field_changed === "qty" || field_changed === "rate") {
                amount = Math.round(qty * rate * 100) / 100;
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tr.find(".modal-input-amount").val(amount.toFixed(2));
                $tr.find(".modal-input-tax-amount").val(tax_amount.toFixed(2));
                $tr.find(".modal-input-total-amount").val(total_amount.toFixed(2));
            } else if (field_changed === "tax_rate") {
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tr.find(".modal-input-tax-amount").val(tax_amount.toFixed(2));
                $tr.find(".modal-input-total-amount").val(total_amount.toFixed(2));
            } else if (field_changed === "amount") {
                if (qty > 0) {
                    rate = Math.round((amount / qty) * 10000) / 10000;
                    $tr.find(".modal-input-rate").val(rate);
                }
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tr.find(".modal-input-tax-amount").val(tax_amount.toFixed(2));
                $tr.find(".modal-input-total-amount").val(total_amount.toFixed(2));
            } else if (field_changed === "tax_amount") {
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                if (amount > 0) {
                    tax_rate = Math.round((tax_amount / amount) * 10000) / 100;
                    $tr.find(".modal-input-tax-rate").val(tax_rate);
                }
                $tr.find(".modal-input-total-amount").val(total_amount.toFixed(2));
            } else if (field_changed === "total_amount") {
                amount = Math.round((total_amount / (1 + tax_rate / 100.0)) * 100) / 100;
                tax_amount = Math.round((total_amount - amount) * 100) / 100;
                if (qty > 0) {
                    rate = Math.round((amount / qty) * 10000) / 10000;
                    $tr.find(".modal-input-rate").val(rate);
                }
                $tr.find(".modal-input-amount").val(amount.toFixed(2));
                $tr.find(".modal-input-tax-amount").val(tax_amount.toFixed(2));
            }

            r.qty = qty;
            r.rate = rate;
            r.amount = amount;
            r.tax_rate = tax_rate;
            r.tax_amount = tax_amount;
            r.total_amount = total_amount;

            update_bottom_summary($wrap);
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("content_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-item-tbody");
            $tbody.empty();

            rows_data.forEach((r, idx) => {
                recalculate_row_state(r);

                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-cell-col-idx">${idx + 1}</td>
                        <td>
                            <div class="picker-suggest-wrapper">
                                <input type="text" class="modal-input-code" placeholder="输入物料代码..." value="${frappe.utils.escape_html(r.item_code || '')}">
                                <div class="picker-suggest-dropdown" id="suggest-dd-${idx}"></div>
                            </div>
                        </td>
                        <td>
                            <input type="text" class="modal-input-name modal-input-readonly" readonly tabindex="-1" placeholder="自动带出物料名称..." value="${frappe.utils.escape_html(r.item_name || '')}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-spec modal-input-readonly" readonly tabindex="-1" placeholder="自动带出规格..." value="${frappe.utils.escape_html(r.spec || '')}">
                        </td>
                        <td class="picker-modal-cell-center">
                            <input type="text" class="modal-input-uom modal-input-readonly" readonly tabindex="-1" value="${frappe.utils.escape_html(r.uom || '个')}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-qty" value="${r.qty}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-rate" value="${this.fmt_rate_val(r.rate)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-amount" value="${flt(r.amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" max="100" class="modal-input-tax-rate" value="${r.tax_rate}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-tax-amount" value="${flt(r.tax_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-total-amount" value="${flt(r.total_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-remarks ${ (r.material_request || r.material_request_item) ? 'modal-input-readonly' : '' }" placeholder="备注说明..." value="${frappe.utils.escape_html(r.remarks || r.description || '')}" ${ (r.material_request || r.material_request_item) ? 'readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改"' : '' }>
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-copy picker-modal-copy-btn" data-idx="${idx}" title="复制本行">复制</button>
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}" title="移除本行">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const status_cls = doc.docstatus === 1 ? "is-submitted" : "is-draft";
        const status_txt = doc.docstatus === 1 ? __("已提交") : __("草稿");
        const today_str = doc.transaction_date || doc.date || frappe.datetime.get_today();

        const modal_body_html = `
            <div>
                <!-- 1. 严格 5 大法定要素对称卡片 (所属公司在最前面，无申请部门冗余项) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-mr-company" value="${frappe.utils.escape_html(default_company)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">物料申请单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-mr-name" value="${frappe.utils.escape_html(doc.name)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display ${status_cls}" id="field-mr-docstatus">${status_txt}</div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据日期</label>
                            <input type="date" class="ashan-po-input ashan-po-input-readonly" id="field-mr-order-date" value="${today_str}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>期望日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-mr-schedule-date" value="${default_schedule_date}">
                        </div>
                    </div>
                </div>

                <!-- 2. 一体化物理工作表 (13列全功能物料表 + 批量税率快捷器) -->
                <div class="picker-modal-item-table-wrap">
                    <table class="picker-modal-item-table picker-table-13cols">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>物料代码</th>
                                <th>物料名称</th>
                                <th>规格</th>
                                <th class="picker-modal-cell-center">单位</th>
                                <th class="picker-cell-right"><strong>申请数量</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right">不含税金额</th>
                                <th class="picker-cell-right">税率 %</th>
                                <th class="picker-cell-right">税额</th>
                                <th class="picker-cell-right">含税总价</th>
                                <th>备注</th>
                                <th class="picker-modal-cell-center">操作</th>
                            </tr>
                        </thead>
                        <tbody id="picker-modal-item-tbody"></tbody>
                    </table>
                </div>

                <div class="picker-modal-table-toolbar">
                    <button type="button" class="picker-modal-add-btn" id="picker-modal-add-row-btn">+ 添加物料行</button>
                    <div class="picker-modal-tax-preset-group">
                        <span class="picker-tax-preset-lbl">统一税率:</span>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="13">13%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="9">9%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="6">6%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="0">0%</button>
                    </div>
                </div>

                <div class="picker-modal-summary-bar">
                    <span>合计汇总:</span>
                    <div class="picker-modal-summary-items">
                        <span>申请总数: <strong id="modal-sum-qty" class="picker-summary-highlight">0</strong></span>
                        <span>不含税金额: <strong id="modal-sum-amt" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>税额: <strong id="modal-sum-tax" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>含税总额: <strong id="modal-sum-total" class="picker-summary-highlight">¥ 0.00</strong></span>
                    </div>
                </div>
            </div>
        `;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("修改物料申请单 · {0}", [doc.name]),
            size: "extra-large",
            static: true,
            onBack: parent_dialog ? () => this.show_doc_detail_modal(doc.doctype, doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ],
            primary_action_label: __("保存修改并正式发布"),
            primary_action: async () => {
                const sched_date_val = ($wrap.find("#field-mr-schedule-date").val() || "").trim();
                if (!sched_date_val) {
                    frappe.msgprint(__("请选择期望日期。"));
                    return;
                }

                const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行有效的物料代码。"));
                    return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_material_request",
                        args: {
                            name: doc.name,
                            company: default_company,
                            schedule_date: sched_date_val,
                            items: valid_items,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        frappe.show_alert({
                            message: __("成功更新并正式发布采购申请单：{0}", [doc.name]),
                            indicator: "green",
                        });
                        this.refresh_all();
                        this.show_doc_detail_modal(doc.doctype, doc.name);
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("更新采购申请单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;
        render_rows(d);

        $wrap.on("click", "#picker-modal-add-row-btn", () => {
            rows_data.push({ item_code: "", item_name: "", spec: "", uom: "个", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "" });
            render_rows(d);
        });

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) rows_data.push({ item_code: "", item_name: "", spec: "", uom: "个", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "" });
            render_rows(d);
        });

        $wrap.on("click", ".picker-modal-copy-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            if (rows_data[idx]) {
                const clone = Object.assign({}, rows_data[idx]);
                rows_data.splice(idx + 1, 0, clone);
                render_rows(d);
            }
        });

        $wrap.on("click", ".ashan-btn-tax-tag", function () {
            const tax_val = flt($(this).attr("data-tax"));
            rows_data.forEach((r) => {
                r.tax_rate = tax_val;
            });
            $wrap.find("#picker-modal-item-tbody tr").each(function () {
                const idx = parseInt($(this).attr("data-idx"));
                if (rows_data[idx]) {
                    $(this).find(".modal-input-tax-rate").val(tax_val);
                    recalculate_and_sync_row($(this), "tax_rate", $wrap);
                }
            });
        });

        // Autocomplete Search on item input
        let search_timeout = null;
        $wrap.on("input focus", ".modal-input-code", function () {
            const $input = $(this);
            const idx = parseInt($input.closest("tr").attr("data-idx"));
            const $dd = $wrap.find(`#suggest-dd-${idx}`);
            const query = $input.val();

            clearTimeout(search_timeout);
            search_timeout = setTimeout(async () => {
                const comp = d.get_value("company") || default_company;
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.search_picker_items",
                        args: { query: query, company: comp },
                    });
                    const items = (r && r.message && r.message.items) || [];
                    let dd_html = "";
                    items.forEach((it) => {
                        dd_html += `
                            <div class="picker-suggest-item" data-code="${frappe.utils.escape_html(it.item_code)}" data-name="${frappe.utils.escape_html(it.item_name)}" data-spec="${frappe.utils.escape_html(it.spec || it.custom_guige_xinghao || '')}" data-rate="${it.rate}" data-uom="${it.uom}" data-tax="${it.tax_rate}">
                                <div class="picker-suggest-main">
                                    <span class="picker-suggest-code">${frappe.utils.escape_html(it.item_code)}</span>
                                    <span class="picker-suggest-name">${frappe.utils.escape_html(it.item_name)} (${it.uom})</span>
                                </div>
                                <div class="picker-suggest-price">¥ ${flt(it.rate).toFixed(2)}</div>
                            </div>
                        `;
                    });

                    dd_html += `
                        <div class="picker-suggest-create-btn" id="modal-create-new-item-btn">
                            <span>新建物料 (Create Item)</span>
                        </div>
                    `;

                    $dd.html(dd_html).addClass("is-open");

                    // Direct Fixed positioning on top of the viewport
                    const input_el = $input[0];
                    if (input_el) {
                        const rect = input_el.getBoundingClientRect();
                        $dd.css({
                            top: (rect.bottom + 2) + "px",
                            left: rect.left + "px",
                            width: Math.max(rect.width, 380) + "px",
                        });
                    }
                } catch (err) {
                    console.error("Autocomplete search error", err);
                }
            }, 250);
        });

        // Close dropdown when scrolling modal body
        $wrap.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.picker_suggest_edit").on("scroll.picker_suggest_edit", () => {
            $wrap.find(".picker-suggest-dropdown.is-open").removeClass("is-open");
        });

        // Select an item from dropdown
        $wrap.on("click", ".picker-suggest-item", function () {
            const $tr = $(this).closest("tr");
            const idx = parseInt($tr.attr("data-idx"));
            const code = $(this).attr("data-code");
            const name = $(this).attr("data-name");
            const spec = $(this).attr("data-spec") || "";
            const uom = $(this).attr("data-uom");
            const rate = flt($(this).attr("data-rate"));
            const taxAttr = $(this).attr("data-tax");
            const tax = (taxAttr !== undefined && taxAttr !== "" && taxAttr !== "undefined" && taxAttr !== "null") ? flt(taxAttr) : 0;

            rows_data[idx].item_code = code;
            rows_data[idx].item_name = name;
            rows_data[idx].spec = spec;
            rows_data[idx].uom = uom || "";
            rows_data[idx].rate = rate;
            rows_data[idx].tax_rate = tax;

            $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            render_rows(d);
        });

        // Quick create item click
        $wrap.on("click", "#modal-create-new-item-btn", function () {
            $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            open_wl_item_quick_entry_for_row($(this), rows_data, () => render_rows(d));
        });

        // Close dropdown when clicking outside
        $(document).off("click.picker_suggest_edit").on("click.picker_suggest_edit", (e) => {
            if (!$(e.target).closest(".picker-suggest-wrapper").length && !$(e.target).closest(".picker-suggest-dropdown").length) {
                $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            }
        });

        // Live text and calculation event bindings
        $wrap.on("input change", ".modal-input-code", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                rows_data[idx].item_code = $(this).val().trim();
            }
        });

        $wrap.on("input change", ".modal-input-name", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            rows_data[idx].item_name = $(this).val();
        });

        $wrap.on("input change", ".modal-input-spec", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            rows_data[idx].spec = $(this).val();
        });

        $wrap.on("input change", ".modal-input-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const row = rows_data[idx];
            if (!row || row.material_request || row.material_request_item || $(this).prop("readonly")) {
                if (row) $(this).val(row.remarks || row.description || "");
                return;
            }
            const val = $(this).val();
            row.description = val;
            row.remarks = val;
            row.custom_line_remark = val;
        });

        $wrap.on("input change", ".modal-input-qty", function () {
            recalculate_and_sync_row($(this).closest("tr"), "qty", $wrap);
        });

        $wrap.on("input change", ".modal-input-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "rate", $wrap);
        });

        $wrap.on("input change", ".modal-input-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "amount", $wrap);
        });

        $wrap.on("input change", ".modal-input-tax-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_rate", $wrap);
        });

        $wrap.on("input change", ".modal-input-tax-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_amount", $wrap);
        });

        $wrap.on("input change", ".modal-input-total-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "total_amount", $wrap);
        });
    }

    open_edit_po_dialog(doc, parent_dialog) {
        const default_company = doc.company;
        const default_supplier = doc.supplier || "";
        const default_schedule_date = (doc.schedule_date ? doc.schedule_date.split(" ")[0] : null)
            || (typeof frappe !== "undefined" && frappe.datetime && frappe.datetime.add_months ? frappe.datetime.add_months(frappe.datetime.nowdate(), 1) : "");
        const status_cls = doc.docstatus === 1 ? "is-submitted" : "is-draft";
        const status_txt = doc.docstatus === 1 ? __("已提交") : __("草稿");
        const today_str = (doc.transaction_date || doc.date || frappe.datetime.get_today()).split(" ")[0];

        let rows_data = (doc.items || []).map((it) => ({
            name: it.name || "",
            material_request: it.material_request || "",
            material_request_item: it.material_request_item || "",
            item_code: it.item_code || "",
            item_name: it.item_name || "",
            spec: it.custom_spec_model || it.custom_guige_xinghao || it.spec || "",
            uom: it.stock_uom || it.uom || "个",
            qty: flt(it.qty) || 1.0,
            rate: flt(it.rate) || 0.0,
            amount: flt(it.amount) || flt(it.qty * it.rate) || 0.0,
            tax_rate: flt(it.tax_rate !== undefined ? it.tax_rate : 13.0),
            tax_amount: flt(it.tax_amount) || 0.0,
            total_amount: flt(it.total_amount) || 0.0,
            description: it.description || "",
            remarks: it.custom_line_remark || it.remarks || it.description || "",
        }));

        if (!rows_data.length) {
            rows_data.push({ item_code: "", item_name: "", spec: "", uom: "个", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "", remarks: "" });
        }

        const recalculate_row_state = (r) => {
            const qty = flt(r.qty) || 0.0;
            const rate = flt(r.rate) || 0.0;
            r.amount = Math.round(qty * rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0.0;
            r.tax_amount = Math.round(r.amount * (tax_pct / 100.0) * 100) / 100;
            r.total_amount = Math.round((r.amount + r.tax_amount) * 100) / 100;
        };

        const update_bottom_summary = ($wrapper) => {
            let total_qty = 0;
            let total_amt = 0;
            let total_tax = 0;
            let grand_total = 0;
            $wrapper.find("#picker-modal-item-tbody tr").each(function () {
                const q = flt($(this).find(".modal-input-qty").val()) || 0;
                const a = flt($(this).find(".modal-input-amount").val()) || 0;
                const tx = flt($(this).find(".modal-input-tax-amount").val()) || 0;
                const tot = flt($(this).find(".modal-input-total-amount").val()) || 0;
                total_qty += q;
                total_amt += a;
                total_tax += tx;
                grand_total += tot;
            });
            $wrapper.find("#modal-sum-qty").text(total_qty.toFixed(2));
            $wrapper.find("#modal-sum-amt").text(this.fmt_money(total_amt));
            $wrapper.find("#modal-sum-tax").text(this.fmt_money(total_tax));
            $wrapper.find("#modal-sum-total").text(this.fmt_money(grand_total));
        };

        const recalculate_and_sync_row = ($tr, field_changed, $wrapper) => {
            const idx = parseInt($tr.attr("data-idx"));
            const $qty = $tr.find(".modal-input-qty");
            const $rate = $tr.find(".modal-input-rate");
            const $amount = $tr.find(".modal-input-amount");
            const $tax_rate = $tr.find(".modal-input-tax-rate");
            const $tax_amount = $tr.find(".modal-input-tax-amount");
            const $total_amount = $tr.find(".modal-input-total-amount");

            let qty = flt($qty.val()) || 0.0;
            let rate = flt($rate.val()) || 0.0;
            let amount = flt($amount.val()) || 0.0;
            let tax_rate = flt($tax_rate.val()) || 0.0;
            let tax_amount = flt($tax_amount.val()) || 0.0;
            let total_amount = flt($total_amount.val()) || 0.0;

            if (field_changed === "qty" || field_changed === "rate") {
                amount = Math.round(qty * rate * 100) / 100;
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_rate") {
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "amount") {
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(this.fmt_rate_val(rate));
                }
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_amount") {
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $total_amount.val(total_amount.toFixed(2));
                if (amount > 0) {
                    tax_rate = Math.round((tax_amount / amount) * 10000) / 100;
                    $tax_rate.val(tax_rate);
                }
            } else if (field_changed === "total_amount") {
                amount = tax_rate > 0 ? Math.round((total_amount / (1 + tax_rate / 100.0)) * 100) / 100 : Math.round(total_amount * 100) / 100;
                tax_amount = Math.round((total_amount - amount) * 100) / 100;
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(this.fmt_rate_val(rate));
                }
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
            }

            if (rows_data[idx]) {
                rows_data[idx].qty = qty;
                rows_data[idx].this_qty = qty;
                rows_data[idx].rate = rate;
                rows_data[idx].amount = amount;
                rows_data[idx].tax_rate = tax_rate;
                rows_data[idx].tax_amount = tax_amount;
                rows_data[idx].total_amount = total_amount;
                rows_data[idx]._preserve_exact = false;
            }

            update_bottom_summary($wrapper);
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("content_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-item-tbody");
            $tbody.empty();

            rows_data.forEach((r, idx) => {
                recalculate_row_state(r);
                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-modal-cell-center">${idx + 1}</td>
                        <td class="picker-suggest-wrapper">
                            <input type="text" class="modal-input-code" placeholder="物料代码/搜索..." value="${frappe.utils.escape_html(r.item_code || '')}">
                            <div class="picker-suggest-dropdown" id="suggest-dd-po-edit-${idx}"></div>
                        </td>
                        <td>
                            <input type="text" class="modal-input-name" placeholder="物料名称..." value="${frappe.utils.escape_html(r.item_name || '')}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-spec" placeholder="规格..." value="${frappe.utils.escape_html(r.spec || '')}">
                        </td>
                        <td class="picker-modal-cell-center">
                            <input type="text" class="modal-input-uom modal-input-readonly" readonly tabindex="-1" value="${frappe.utils.escape_html(r.uom || '个')}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0.0001" class="modal-input-qty" value="${r.qty}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-rate" value="${this.fmt_rate_val(r.rate)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-amount" value="${flt(r.amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" max="100" class="modal-input-tax-rate" value="${r.tax_rate}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-tax-amount" value="${flt(r.tax_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-total-amount" value="${flt(r.total_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-remarks ${ (r.material_request || r.material_request_item) ? 'modal-input-readonly' : '' }" placeholder="备注说明..." value="${frappe.utils.escape_html(r.remarks || r.description || '')}" ${ (r.material_request || r.material_request_item) ? 'readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改"' : '' }>
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-copy picker-modal-copy-btn" data-idx="${idx}" title="复制本行">复制</button>
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}" title="移除本行">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const modal_body_html = `
            <div>
                <!-- 1. 严格 6 大法定要素对称卡片 (所属公司在最前面，2行3列) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-po-company" value="${frappe.utils.escape_html(default_company)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">采购订单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-po-name" value="${frappe.utils.escape_html(doc.name)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display ${status_cls}" id="field-po-docstatus">${status_txt}</div>
                        </div>
                        <div class="ashan-po-form-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>采购供应商</strong> <span class="ashan-req">*</span></label>
                            </div>
                            <div class="ashan-link-control-wrap" id="field-po-supplier-wrap"></div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据日期</label>
                            <input type="date" class="ashan-po-input ashan-po-input-readonly" id="field-po-order-date" value="${today_str}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>期望日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-po-schedule-date" value="${default_schedule_date}">
                        </div>
                    </div>
                </div>

                <!-- 2. 一体化物理工作表 (单行表头 + 13列全功能物料表 + 批量税率快捷器) -->
                <div class="picker-modal-item-table-wrap">
                    <table class="picker-modal-item-table picker-table-13cols">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>物料代码</th>
                                <th>物料名称</th>
                                <th>规格</th>
                                <th class="picker-modal-cell-center">单位</th>
                                <th class="picker-cell-right"><strong>订购数量</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right">不含税金额</th>
                                <th class="picker-cell-right">税率 %</th>
                                <th class="picker-cell-right">税额</th>
                                <th class="picker-cell-right">含税总价</th>
                                <th>备注</th>
                                <th class="picker-modal-cell-center">操作</th>
                            </tr>
                        </thead>
                        <tbody id="picker-modal-item-tbody"></tbody>
                    </table>
                </div>

                <div class="picker-modal-table-toolbar">
                    <button type="button" class="picker-modal-add-btn" id="picker-modal-add-row-btn">+ 添加物料行</button>
                    <div class="picker-modal-tax-preset-group">
                        <span class="picker-tax-preset-lbl">统一税率:</span>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="13">13%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="9">9%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="6">6%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="0">0%</button>
                    </div>
                </div>

                <div class="picker-modal-summary-bar">
                    <span>合计汇总:</span>
                    <div class="picker-modal-summary-items">
                        <span>采购总数: <strong id="modal-sum-qty" class="picker-summary-highlight">0</strong></span>
                        <span>不含税金额: <strong id="modal-sum-amt" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>税额: <strong id="modal-sum-tax" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>含税总额: <strong id="modal-sum-total" class="picker-summary-highlight">¥ 0.00</strong></span>
                    </div>
                </div>
            </div>
        `;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("修改采购订单 · {0}", [doc.name]),
            size: "extra-large",
            static: true,
            onBack: parent_dialog ? () => this.show_doc_detail_modal(doc.doctype, doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ],
            primary_action_label: doc.docstatus === 1 ? __("保存修改并重新生效") : __("保存修改并正式发布"),
            primary_action: async () => {
                const supplier_val = (
                    (supplier_ctrl && (supplier_ctrl.get_value() || supplier_ctrl.get_input_value()))
                    || $wrap.find("#field-po-supplier-wrap input").val()
                    || default_supplier
                ).trim();
                const sched_date_val = ($wrap.find("#field-po-schedule-date").val() || "").trim();

                if (!supplier_val) {
                    frappe.msgprint(__("请选择或填写采购供应商。"));
                    return;
                }
                if (!sched_date_val) {
                    frappe.msgprint(__("请选择期望日期。"));
                    return;
                }

                const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行有效的物料代码。"));
                    return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_purchase_order",
                        args: {
                            name: doc.name,
                            supplier: supplier_val,
                            schedule_date: sched_date_val,
                            items: valid_items,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        frappe.show_alert({
                            message: (res.message && res.message.message) || __("成功修改采购订单：{0}", [doc.name]),
                            indicator: "green",
                        });
                        this.refresh_all();
                        this.show_doc_detail_modal(doc.doctype, doc.name);
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("更新采购订单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;
        render_rows(d);

        let supplier_ctrl = null;
        try {
            supplier_ctrl = frappe.ui.form.make_control({
                df: {
                    fieldtype: "Link",
                    options: "Supplier",
                    fieldname: "po_edit_supplier",
                    placeholder: __("输入或选择供应商..."),
                    reqd: 1,
                    default: default_supplier,
                },
                parent: $wrap.find("#field-po-supplier-wrap")[0],
                render_input: true,
                only_input: true,
            });
            supplier_ctrl.refresh();
            if (default_supplier) {
                supplier_ctrl.set_value(default_supplier);
            }
        } catch (e) {
            console.error("make_control error on supplier", e);
        }

        $wrap.on("click", "#picker-modal-add-row-btn", () => {
            rows_data.push({ item_code: "", item_name: "", spec: "", uom: "个", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "", remarks: "" });
            render_rows(d);
        });

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) rows_data.push({ item_code: "", item_name: "", spec: "", uom: "个", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "", remarks: "" });
            render_rows(d);
        });

        $wrap.on("click", ".picker-modal-copy-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            if (rows_data[idx]) {
                const clone = Object.assign({}, rows_data[idx]);
                rows_data.splice(idx + 1, 0, clone);
                render_rows(d);
            }
        });

        $wrap.on("click", ".ashan-btn-tax-tag", function () {
            const tax_val = flt($(this).attr("data-tax"));
            rows_data.forEach((r) => {
                r.tax_rate = tax_val;
            });
            $wrap.find("#picker-modal-item-tbody tr").each(function () {
                const idx = parseInt($(this).attr("data-idx"));
                if (rows_data[idx]) {
                    $(this).find(".modal-input-tax-rate").val(tax_val);
                    recalculate_and_sync_row($(this), "tax_rate", $wrap);
                }
            });
        });

        // Autocomplete Search on item input
        let search_timeout = null;
        $wrap.on("input focus", ".modal-input-code", function () {
            const $input = $(this);
            const idx = parseInt($input.closest("tr").attr("data-idx"));
            const $dd = $wrap.find(`#suggest-dd-po-edit-${idx}`);
            const query = $input.val();

            clearTimeout(search_timeout);
            search_timeout = setTimeout(async () => {
                const comp = d.get_value("company") || default_company;
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.search_picker_items",
                        args: { query: query, company: comp },
                    });
                    const items = (r && r.message && r.message.items) || [];
                    let dd_html = "";
                    items.forEach((it) => {
                        dd_html += `
                            <div class="picker-suggest-item" data-code="${frappe.utils.escape_html(it.item_code)}" data-name="${frappe.utils.escape_html(it.item_name)}" data-spec="${frappe.utils.escape_html(it.spec || it.custom_guige_xinghao || '')}" data-rate="${it.rate}" data-uom="${it.uom}" data-tax="${it.tax_rate}">
                                <div class="picker-suggest-main">
                                    <span class="picker-suggest-code">${frappe.utils.escape_html(it.item_code)}</span>
                                    <span class="picker-suggest-name">${frappe.utils.escape_html(it.item_name)} (${it.uom})</span>
                                </div>
                                <div class="picker-suggest-price">¥ ${flt(it.rate).toFixed(2)}</div>
                            </div>
                        `;
                    });

                    dd_html += `
                        <div class="picker-suggest-create-btn" id="modal-create-new-item-po-btn">
                            <span>新建物料 (Create Item)</span>
                        </div>
                    `;

                    $dd.html(dd_html).addClass("is-open");

                    const input_el = $input[0];
                    if (input_el) {
                        const rect = input_el.getBoundingClientRect();
                        $dd.css({
                            top: (rect.bottom + 2) + "px",
                            left: rect.left + "px",
                            width: Math.max(rect.width, 380) + "px",
                        });
                    }
                } catch (err) {
                    console.error("Autocomplete search error", err);
                }
            }, 250);
        });

        // Close dropdown when scrolling modal body
        $wrap.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.picker_suggest_po_edit").on("scroll.picker_suggest_po_edit", () => {
            $wrap.find(".picker-suggest-dropdown.is-open").removeClass("is-open");
        });

        // Pick item from dropdown
        $wrap.on("click", ".picker-suggest-item", function () {
            const $tr = $(this).closest("tr");
            const idx = parseInt($tr.attr("data-idx"));
            const code = $(this).attr("data-code");
            const name = $(this).attr("data-name");
            const spec = $(this).attr("data-spec") || "";
            const uom = $(this).attr("data-uom");
            const rate = flt($(this).attr("data-rate"));
            const taxAttr = $(this).attr("data-tax");
            const tax = (taxAttr !== undefined && taxAttr !== "" && taxAttr !== "undefined" && taxAttr !== "null") ? flt(taxAttr) : 0;

            rows_data[idx].item_code = code;
            rows_data[idx].item_name = name;
            rows_data[idx].spec = spec;
            rows_data[idx].uom = uom || "";
            rows_data[idx].rate = rate;
            rows_data[idx].tax_rate = tax;

            $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            render_rows(d);
        });

        // Quick create item click
        $wrap.on("click", "#modal-create-new-item-po-btn", function () {
            $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            open_wl_item_quick_entry_for_row($(this), rows_data, () => render_rows(d));
        });

        // Close dropdown when clicking outside
        $(document).off("click.picker_suggest_po_out").on("click.picker_suggest_po_out", (e) => {
            if (!$(e.target).closest(".picker-suggest-wrapper").length && !$(e.target).closest(".picker-suggest-dropdown").length) {
                $wrap.find(".picker-suggest-dropdown").removeClass("is-open");
            }
        });

        // Live text and calculation event bindings
        $wrap.on("input change", ".modal-input-code", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                rows_data[idx].item_code = $(this).val().trim();
            }
        });

        $wrap.on("input change", ".modal-input-name", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            rows_data[idx].item_name = $(this).val();
        });

        $wrap.on("input change", ".modal-input-spec", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            rows_data[idx].spec = $(this).val();
        });

        $wrap.on("input change", ".modal-input-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const row = rows_data[idx];
            if (!row || row.material_request || row.material_request_item || $(this).prop("readonly")) {
                if (row) $(this).val(row.remarks || row.description || "");
                return;
            }
            const val = $(this).val();
            row.description = val;
            row.remarks = val;
            row.custom_line_remark = val;
        });

        $wrap.on("input change", ".modal-input-qty", function () {
            recalculate_and_sync_row($(this).closest("tr"), "qty", $wrap);
        });

        $wrap.on("input change", ".modal-input-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "rate", $wrap);
        });

        $wrap.on("input change", ".modal-input-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "amount", $wrap);
        });

        $wrap.on("input change", ".modal-input-tax-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_rate", $wrap);
        });

        $wrap.on("input change", ".modal-input-tax-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_amount", $wrap);
        });

        $wrap.on("input change", ".modal-input-total-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "total_amount", $wrap);
        });
    }

    open_edit_pr_dialog(doc, parent_dialog) {
        const self = this;
        const default_company = doc.company || this.active_company;
        const default_supplier = doc.supplier || "";
        const default_posting_date = doc.date || (window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()));

        let rows_data = (doc.items || []).map((it) => ({
            name: it.name || "",
            material_request: it.material_request || "",
            material_request_item: it.material_request_item || "",
            purchase_order_item: it.purchase_order_item || "",
            item_code: it.item_code || "",
            item_name: it.item_name || it.item_code || "",
            spec: it.spec || "",
            uom: it.uom || "个",
            warehouse: it.warehouse || "",
            qty: flt(it.qty) || 1.0,
            rate: flt(it.rate) || 0.0,
            amount: flt(it.amount) || (flt(it.qty) * flt(it.rate)),
            remarks: it.custom_line_remark || it.description || it.remarks || "",
        }));

        const update_bottom_summary = ($wrapper) => {
            let total_qty = 0;
            let total_amount = 0;
            rows_data.forEach((r) => {
                total_qty += flt(r.qty);
                total_amount += flt(r.amount);
            });
            $wrapper.find("#modal-sum-pr-qty").text(total_qty.toFixed(2));
            $wrapper.find("#modal-sum-pr-amt").text(self.fmt_money(total_amount));
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("content_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-pr-tbody");
            $tbody.empty();

            rows_data.forEach((r, idx) => {
                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-modal-cell-center">${idx + 1}</td>
                        <td><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                        <td>${frappe.utils.escape_html(r.item_name)}</td>
                        <td>${frappe.utils.escape_html(r.spec || "-")}</td>
                        <td>
                            <input type="text" class="modal-input-wh" placeholder="收货仓库..." value="${frappe.utils.escape_html(r.warehouse || '')}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0.0001" class="modal-input-pr-qty" value="${r.qty}">
                        </td>
                        <td class="picker-modal-cell-center">${frappe.utils.escape_html(r.uom || "-")}</td>
                        <td class="picker-money-cell">${self.fmt_rate(r.rate)}</td>
                        <td class="picker-money-cell font-bold">${self.fmt_money(r.amount)}</td>
                        <td>
                            <input type="text" class="modal-input-pr-remarks ${ (r.material_request || r.material_request_item) ? 'modal-input-readonly' : '' }" placeholder="入库备注..." value="${frappe.utils.escape_html(r.remarks || '')}" ${ (r.material_request || r.material_request_item) ? 'readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改"' : '' }>
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const status_cls = doc.docstatus === 1 ? "is-submitted" : "is-draft";
        const status_txt = doc.docstatus === 1 ? __("已提交") : __("草稿");

        const modal_body_html = `
            <div>
                <!-- 1. 严格 5 大法定要素对称卡片 (所属公司在最前面) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pr-company" value="${frappe.utils.escape_html(default_company)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">采购入库单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pr-name" value="${frappe.utils.escape_html(doc.name)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display ${status_cls}" id="field-pr-docstatus">${status_txt}</div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>供货单位</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pr-supplier" value="${frappe.utils.escape_html(default_supplier)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>实际入库日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-pr-posting-date" value="${default_posting_date}">
                        </div>
                    </div>
                    ${doc.can_quick_no_invoice ? `
                    <label class="ashan-smart-toggle-box" id="field-pr-no-invoice-wrap">
                        <input type="checkbox" id="field-pr-no-invoice-supplier" ${Number(doc.custom_no_invoice_supplier || 0) ? "checked" : ""} />
                        <span><strong>无票供应商</strong>：保存生效后自动生成入库同日、供应商为「无票供应商」的无票采购发票</span>
                    </label>` : ""}
                </div>

                <!-- 2. 实收物料明细工作表 -->
                <div class="picker-modal-item-table-wrap">
                    <table class="picker-modal-item-table">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>物料代码</th>
                                <th>物料名称</th>
                                <th>规格</th>
                                <th>收货仓库</th>
                                <th>实收数量</th>
                                <th>单位</th>
                                <th>参考单价</th>
                                <th>入库金额</th>
                                <th>备注</th>
                                <th>操作</th>
                            </tr>
                        </thead>
                        <tbody id="picker-modal-pr-tbody"></tbody>
                    </table>
                </div>

                <div class="picker-modal-summary-bar">
                    <span>入库合计:</span>
                    <div class="picker-modal-summary-items">
                        <span>实收总数: <strong id="modal-sum-pr-qty" class="picker-summary-highlight">0.00</strong></span>
                        <span>入库总额: <strong id="modal-sum-pr-amt" class="picker-summary-highlight">¥ 0.00</strong></span>
                    </div>
                </div>
            </div>
        `;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("修改采购入库单 · {0}", [doc.name]),
            size: "extra-large",
            static: true,
            onBack: parent_dialog ? () => this.show_doc_detail_modal(doc.doctype, doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ],
            primary_action_label: doc.docstatus === 1 ? __("保存修改并重新生效") : __("保存修改并正式发布"),
            primary_action: async () => {
                const posting_date = ($wrap.find("#field-pr-posting-date").val() || "").trim();
                const no_invoice_supplier = doc.can_quick_no_invoice
                    ? ($wrap.find("#field-pr-no-invoice-supplier").is(":checked") ? 1 : 0) : null;
                if (!posting_date) {
                    frappe.msgprint(__("请选择实际入库日期。"));
                    return;
                }

                const valid_items = rows_data.filter((r) => flt(r.qty) > 0);
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行数量大于 0 的有效明细。"));
                    return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_purchase_receipt",
                        args: {
                            name: doc.name,
                            posting_date: posting_date,
                            items: valid_items,
                            no_invoice_supplier: no_invoice_supplier,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        frappe.show_alert({
                            message: (res.message && res.message.message) || __("成功修改采购入库单：{0}", [doc.name]),
                            indicator: "green",
                        });
                        this.refresh_all();
                        this.show_doc_detail_modal(doc.doctype, doc.name);
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("更新采购入库单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;
        render_rows(d);

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            if (rows_data.length <= 1) {
                frappe.msgprint(__("入库单至少需保留一行明细，如无需入库请直接作废/删除整单。"));
                return;
            }
            rows_data.splice(idx, 1);
            render_rows(d);
        });

        $wrap.on("input change", ".modal-input-wh", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                rows_data[idx].warehouse = $(this).val().trim();
            }
        });

        $wrap.on("input change", ".modal-input-pr-qty", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                const q = flt($(this).val());
                rows_data[idx].qty = q;
                rows_data[idx].amount = flt(q * rows_data[idx].rate, 2);
                $(this).closest("tr").find(".picker-money-cell.font-bold").text(self.fmt_money(rows_data[idx].amount));
                update_bottom_summary($wrap);
            }
        });

        $wrap.on("input change", ".modal-input-pr-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const row = rows_data[idx];
            if (!row || row.material_request || row.material_request_item || $(this).prop("readonly")) {
                if (row) $(this).val(row.remarks || "");
                return;
            }
            row.remarks = $(this).val();
        });
    }

    resolve_tax_rate_pct(raw_rate, fallback_rate = 13.0) {
        return raw_rate !== undefined && raw_rate !== null && raw_rate !== ""
            ? flt(raw_rate)
            : flt(fallback_rate);
    }

    reconcile_rows_with_tax_invoice(rows_data, linked_ti, tiPicker, opts = {}) {
        const active = (rows_data || []).filter((r) => flt(r.qty) > 0);
        if (!active.length) return false;
        const mode = opts.mode || "auto";

        const findLargestRow = () =>
            active.reduce((best, r) => (flt(r.total_amount || r.amount) > flt(best.total_amount || best.amount) ? r : best), active[0]);

        const convertGrossRow = (r, grossVal, ratePct) => {
            const qty = flt(r.qty) || 1.0;
            const gross = flt(grossVal, 2);
            const net = ratePct > 0 ? flt(gross / (1.0 + ratePct / 100.0), 2) : gross;
            const tax = flt(gross - net, 2);
            r.tax_rate = ratePct;
            r.amount = net;
            r.tax_amount = tax;
            r.total_amount = gross;
            r.rate = flt(net / qty, 9);
            r.this_qty = qty;
            r._preserve_exact = true;
        };

        if (mode === "gross_to_net") {
            const fallbackRate = flt(opts.defaultTaxRate ?? 13.0);
            active.forEach((r) => {
                const ratePct = this.resolve_tax_rate_pct(r.tax_rate, fallbackRate);
                const gross = flt(r.amount) > 0 ? flt(r.amount, 2) : flt(r.total_amount, 2);
                convertGrossRow(r, gross, ratePct);
            });
            return true;
        }

        if (!linked_ti) return false;
        const tiRateRaw = tiPicker && typeof tiPicker.computeTaxRate === "function"
            ? tiPicker.computeTaxRate(linked_ti)
            : 0;
        const tiWo = flt(linked_ti.amount_without_tax, 2);
        const tiTax = flt(linked_ti.tax_amount, 2);
        const tiTotal = flt(linked_ti.payable_total || linked_ti.invoice_grand_total, 2);
        const targetRate = tiRateRaw > 0 ? tiRateRaw : (tiTax === 0 && tiTotal > 0 ? 0 : null);
        if (targetRate === null) return false;

        const netSum = flt(active.reduce((s, r) => s + flt(r.amount), 0), 2);
        const grossSum = flt(active.reduce((s, r) => s + flt(r.total_amount), 0), 2);

        if (tiTotal > 0 && targetRate > 0 && Math.abs(netSum - tiTotal) <= 0.5) {
            active.forEach((r) => convertGrossRow(r, flt(r.amount, 2), targetRate));
        } else if (tiTotal > 0 && Math.abs(grossSum - tiTotal) <= 0.5) {
            active.forEach((r) => convertGrossRow(r, flt(r.total_amount, 2), targetRate));
        } else {
            active.forEach((r) => {
                const qty = flt(r.qty) || 1.0;
                const net = r._preserve_exact && flt(r.amount) > 0 ? flt(r.amount, 2) : flt(qty * flt(r.rate), 2);
                const tax = flt(net * (targetRate / 100.0), 2);
                r.tax_rate = targetRate;
                r.amount = net;
                r.tax_amount = tax;
                r.total_amount = flt(net + tax, 2);
                r.this_qty = qty;
                r._preserve_exact = true;
            });
        }

        // 吸收 1-2 分尾差，确保与税局发票 不含税 / 税额 / 价税合计 0.00 元精准平账
        if (tiWo > 0 && tiTotal > 0) {
            const tailRow = findLargestRow();
            const sumGrossAfter = flt(active.reduce((s, r) => s + flt(r.total_amount), 0), 2);
            const diffGross = flt(tiTotal - sumGrossAfter, 2);
            if (Math.abs(diffGross) <= 0.05 && diffGross !== 0) {
                tailRow.total_amount = flt(flt(tailRow.total_amount) + diffGross, 2);
            }
            const sumNetAfter = flt(active.reduce((s, r) => s + flt(r.amount), 0), 2);
            const diffWo = flt(tiWo - sumNetAfter, 2);
            if (Math.abs(diffWo) <= 0.05 && diffWo !== 0) {
                tailRow.amount = flt(flt(tailRow.amount) + diffWo, 2);
                tailRow.rate = flt(tailRow.amount / (flt(tailRow.qty) || 1.0), 9);
            }
            tailRow.tax_amount = flt(flt(tailRow.total_amount) - flt(tailRow.amount), 2);
            tailRow._preserve_exact = true;
        }
        return true;
    }

    open_edit_pi_dialog(doc, parent_dialog) {
        const self = this;
        const default_company = doc.company || this.active_company;
        const default_supplier = doc.supplier || "";
        const default_posting_date = doc.posting_date || doc.date || (window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()));
        const default_bill_no = doc.bill_no || "";
        let linked_ti = null;
        let selected_bill_date = doc.bill_date || "";
        let selected_invoice_type = doc.custom_invoice_type || (default_supplier === "无票供应商" ? "无发票" : "专用发票");
        let tiPicker = null;
        let cleanupTiInput = null;
        const doc_total_taxes = flt(doc.total_taxes_and_charges);
        const doc_total = flt(doc.total);
        const doc_grand = flt(doc.grand_total);
        const is_zero_tax_inclusive_doc = selected_invoice_type !== "无发票" && doc_total_taxes <= 0.0001 && doc_grand <= doc_total + 0.01;

        let rows_data = (doc.items || []).map((it) => {
            const q = flt(it.qty) || 1.0;
            const r = flt(it.rate) || 0.0;
            const amt = it.amount !== undefined && it.amount !== null && it.amount !== "" ? flt(it.amount, 2) : flt(q * r, 2);
            const is_no_inv = selected_invoice_type === "无发票";
            const tx_pct = is_no_inv
                ? 0.0
                : (is_zero_tax_inclusive_doc && flt(it.tax_amount) <= 0 ? 0.0 : self.resolve_tax_rate_pct(it.tax_rate, 13.0));
            let tx_amt = is_no_inv
                ? 0.0
                : (it.tax_amount !== undefined && it.tax_amount !== null && it.tax_amount !== "" ? flt(it.tax_amount, 2) : flt(amt * (tx_pct / 100.0), 2));
            let tot = is_no_inv
                ? amt
                : (it.total_amount !== undefined && it.total_amount !== null && it.total_amount !== "" ? flt(it.total_amount, 2) : flt(amt + tx_amt, 2));
            if (is_zero_tax_inclusive_doc) {
                tx_amt = 0.0;
                tot = amt;
            } else if (!is_no_inv && tot > amt + 0.01 && Math.abs((amt + tx_amt) - tot) > 0.05) {
                // 若历史底账曾直接改写过行税额但主单未重算，编辑窗按主单真实总价与行不含税差额诚实展示实际税额
                tx_amt = flt(tot - amt, 2);
            }
            return {
                name: it.name || "",
                material_request: it.material_request || "",
                material_request_item: it.material_request_item || "",
                pr_detail: it.pr_detail || "",
                purchase_order_item: it.purchase_order_item || "",
                item_code: it.item_code || "",
                item_name: it.item_name || it.item_code || "",
                spec: it.spec || "",
                uom: it.uom || "个",
                warehouse: it.warehouse || "",
                qty: q,
                rate: r,
                amount: amt,
                tax_rate: is_zero_tax_inclusive_doc ? 0.0 : tx_pct,
                tax_amount: tx_amt,
                total_amount: tot,
                remarks: it.custom_line_remark || it.description || it.remarks || "",
                _preserve_exact: true,
            };
        });

        const init_amt_sum = flt(rows_data.reduce((s, r) => s + flt(r.amount), 0), 2);
        const init_tot_sum = flt(rows_data.reduce((s, r) => s + flt(r.total_amount), 0), 2);
        if (
            selected_invoice_type !== "无发票"
            && !is_zero_tax_inclusive_doc
            && doc_total_taxes > 0
            && Math.abs(init_tot_sum - doc_grand) > 0.05
            && Math.abs(doc_total - init_amt_sum) <= 0.05
        ) {
            // 若数据库行税额曾被旧版底账回填单边篡改导致与主单含税总额不一致，初始按当前税率真实重算每行税额以如实对齐主单总额
            rows_data.forEach((r) => {
                r.tax_amount = flt(flt(r.amount) * (flt(r.tax_rate) / 100.0), 2);
                r.total_amount = flt(flt(r.amount) + r.tax_amount, 2);
            });
        }

        const get_estimated_grand_total = () => {
            return flt(rows_data.reduce((s, r) => s + flt(r.total_amount), 0), 2);
        };

        let refreshEditTiBar = null;

        const update_bottom_summary = ($wrapper) => {
            let total_qty = 0;
            let total_amt = 0;
            let total_tax = 0;
            let grand_total = 0;
            rows_data.forEach((r) => {
                total_qty += flt(r.qty);
                total_amt += flt(r.amount);
                total_tax += flt(r.tax_amount);
                grand_total += flt(r.total_amount);
            });
            $wrapper.find("#modal-sum-pi-qty").text(total_qty.toFixed(2));
            $wrapper.find("#modal-sum-pi-amt").text(self.fmt_money(total_amt));
            $wrapper.find("#modal-sum-pi-tax").text(self.fmt_money(total_tax));
            $wrapper.find("#modal-sum-pi-total").text(self.fmt_money(grand_total));
            if (typeof refreshEditTiBar === "function") {
                refreshEditTiBar();
            }
        };

        const recalculate_and_sync_row = ($tr, field_changed, $wrapper) => {
            const idx = parseInt($tr.attr("data-idx"));
            const row = rows_data[idx];
            if (!row) return;
            const $qty = $tr.find(".modal-input-pi-qty");
            const $rate = $tr.find(".modal-input-pi-rate");
            const $amount = $tr.find(".modal-input-pi-amount");
            const $tax_rate = $tr.find(".modal-input-pi-tax-rate");
            const $tax_amount = $tr.find(".modal-input-pi-tax-amount");
            const $total_amount = $tr.find(".modal-input-pi-total-amount");

            let qty = flt($qty.val()) || 0.0;
            let rate = flt($rate.val()) || 0.0;
            let amount = flt($amount.val()) || 0.0;
            let tax_rate = selected_invoice_type === "无发票" ? 0.0 : (flt($tax_rate.val()) || 0.0);
            let tax_amount = selected_invoice_type === "无发票" ? 0.0 : (flt($tax_amount.val()) || 0.0);
            let total_amount = flt($total_amount.val()) || 0.0;

            if (field_changed === "qty" || field_changed === "rate") {
                amount = flt(qty * rate, 2);
                tax_amount = selected_invoice_type === "无发票" ? 0.0 : flt(amount * (tax_rate / 100.0), 2);
                total_amount = flt(amount + tax_amount, 2);
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_rate") {
                tax_amount = selected_invoice_type === "无发票" ? 0.0 : flt(amount * (tax_rate / 100.0), 2);
                total_amount = flt(amount + tax_amount, 2);
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "amount") {
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(rate);
                }
                tax_amount = selected_invoice_type === "无发票" ? 0.0 : flt(amount * (tax_rate / 100.0), 2);
                total_amount = flt(amount + tax_amount, 2);
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_amount") {
                total_amount = flt(amount + tax_amount, 2);
                $total_amount.val(total_amount.toFixed(2));
                if (amount > 0 && selected_invoice_type !== "无发票") {
                    tax_rate = flt((tax_amount / amount) * 100.0, 2);
                    $tax_rate.val(tax_rate);
                }
            } else if (field_changed === "total_amount") {
                amount = tax_rate > 0 ? flt(total_amount / (1.0 + tax_rate / 100.0), 2) : flt(total_amount, 2);
                tax_amount = flt(total_amount - amount, 2);
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(rate);
                }
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
            }

            row.qty = qty;
            row.rate = rate;
            row.amount = amount;
            row.tax_rate = tax_rate;
            row.tax_amount = tax_amount;
            row.total_amount = total_amount;
            row._preserve_exact = false;
            update_bottom_summary($wrapper);
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("content_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-pi-tbody");
            $tbody.empty();
            const is_no_inv_mode = selected_invoice_type === "无发票";

            rows_data.forEach((r, idx) => {
                if (is_no_inv_mode) {
                    r.tax_rate = 0.0;
                    r.tax_amount = 0.0;
                    r.total_amount = flt(r.amount, 2);
                } else if (r._preserve_exact) {
                    r._preserve_exact = false;
                } else {
                    r.amount = flt(flt(r.qty) * flt(r.rate), 2);
                    r.tax_amount = flt(r.amount * (flt(r.tax_rate) / 100.0), 2);
                    r.total_amount = flt(r.amount + r.tax_amount, 2);
                }
                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-modal-cell-center">${idx + 1}</td>
                        <td title="${frappe.utils.escape_html(r.item_code)}"><strong>${frappe.utils.escape_html(r.item_code)}</strong></td>
                        <td title="${frappe.utils.escape_html(r.item_name)}">${frappe.utils.escape_html(r.item_name)}</td>
                        <td title="${frappe.utils.escape_html(r.spec || '-')}">${frappe.utils.escape_html(r.spec || "-")}</td>
                        <td class="picker-modal-cell-center">${frappe.utils.escape_html(r.uom || "-")}</td>
                        <td>
                            <input type="number" step="any" min="0.0001" class="modal-input-qty modal-input-pi-qty" value="${r.qty}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-rate modal-input-pi-rate" value="${r.rate}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-amount modal-input-pi-amount" value="${flt(r.amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" max="100" class="modal-input-tax-rate modal-input-pi-tax-rate ${is_no_inv_mode ? 'modal-input-disabled' : ''}" value="${r.tax_rate}" ${is_no_inv_mode ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-tax-amount modal-input-pi-tax-amount ${is_no_inv_mode ? 'modal-input-disabled' : ''}" value="${flt(r.tax_amount).toFixed(2)}" ${is_no_inv_mode ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-total-amount modal-input-pi-total-amount" value="${flt(r.total_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-remarks modal-input-pi-remarks ${ (r.material_request || r.material_request_item) ? 'modal-input-readonly' : '' }" placeholder="开票备注..." value="${frappe.utils.escape_html(r.remarks || '')}" ${ (r.material_request || r.material_request_item) ? 'readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改"' : '' }>
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const status_txt = doc.docstatus === 1 ? __("已提交") : __("草稿");
        const inv_types = ["专用发票", "普通发票", "无发票"];
        const inv_type_options = inv_types
            .map((t) => `<option value="${t}" ${t === selected_invoice_type ? "selected" : ""}>${t}</option>`)
            .join("");

        const modal_body_html = `
            <div>
                <!-- 1. 严格法定要素对称卡片 (所属公司在最前面，2行3列) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pi-company" value="${frappe.utils.escape_html(default_company)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">采购发票号（${status_txt}）</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pi-name" value="${frappe.utils.escape_html(doc.name)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>发票类型</strong> <span class="ashan-req">*</span></label>
                            <select class="ashan-po-input" id="field-pi-invoice-type">${inv_type_options}</select>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>开票单位</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-pi-supplier" value="${frappe.utils.escape_html(selected_invoice_type === "无发票" ? "无票供应商" : default_supplier)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group" id="edit-pi-bill-no-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>发票号码</strong> <span class="ashan-req">*</span></label>
                                <span class="ashan-ti-btn-row">
                                    <span id="edit-pi-ti-upload-status" class="ashan-ti-upload-status"></span>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-edit-pi-pick-ti">筛选/选择</button>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-edit-pi-upload-ti">上传</button>
                                    <input type="file" id="edit-pi-ti-file-input" class="ashan-ti-hidden" accept=".pdf,.zip" multiple>
                                </span>
                            </div>
                            <div class="ashan-suggest-wrapper">
                                <input type="text" class="ashan-po-input" id="field-pi-bill-no" placeholder="输入发票尾号即时联想，或点击筛选/上传..." value="${frappe.utils.escape_html(default_bill_no)}" autocomplete="off">
                            </div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>发票入账日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-pi-posting-date" value="${default_posting_date}">
                        </div>
                    </div>
                </div>

                <div id="edit-pi-ti-bar" class="ashan-ti-bar-host ashan-ti-hidden"></div>

                <!-- 2. 发票商品明细工作表 (13列价税分离视图) -->
                <div class="picker-modal-item-table-wrap">
                    <table class="picker-modal-item-table picker-table-13cols">
                        <thead>
                            <tr>
                                <th>#</th>
                                <th>物料代码</th>
                                <th>物料名称</th>
                                <th>规格</th>
                                <th class="picker-modal-cell-center">单位</th>
                                <th class="picker-cell-right"><strong>开票数量</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right"><strong>不含税单价</strong> <span class="ashan-req">*</span></th>
                                <th class="picker-cell-right">不含税金额</th>
                                <th class="picker-cell-right">税率 %</th>
                                <th class="picker-cell-right">税额</th>
                                <th class="picker-cell-right">价税合计</th>
                                <th>备注</th>
                                <th class="picker-modal-cell-center">操作</th>
                            </tr>
                        </thead>
                        <tbody id="picker-modal-pi-tbody"></tbody>
                    </table>
                </div>

                <div class="picker-modal-table-toolbar">
                    <div class="picker-modal-tax-preset-group">
                        <span class="picker-tax-preset-lbl">统一税率:</span>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="13">13%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="9">9%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="6">6%</button>
                        <button type="button" class="ashan-btn-tax-tag" data-tax="0">0%</button>
                        <button type="button" class="ashan-btn-tax-tag" id="btn-edit-pi-gross-to-net">以当前金额作含税倒算</button>
                    </div>
                </div>

                <div class="picker-modal-summary-bar">
                    <span>发票合计:</span>
                    <div class="picker-modal-summary-items">
                        <span>开票总数: <strong id="modal-sum-pi-qty" class="picker-summary-highlight">0.00</strong></span>
                        <span>不含税金额: <strong id="modal-sum-pi-amt" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>税额: <strong id="modal-sum-pi-tax" class="picker-summary-highlight">¥ 0.00</strong></span>
                        <span>价税合计: <strong id="modal-sum-pi-total" class="picker-summary-highlight">¥ 0.00</strong></span>
                    </div>
                </div>
            </div>
        `;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("修改采购发票 · {0}", [doc.name]),
            size: "extra-large",
            static: true,
            onBack: parent_dialog ? () => this.show_doc_detail_modal(doc.doctype, doc.name) : undefined,
            onHide: () => {
                if (typeof cleanupTiInput === "function") cleanupTiInput();
            },
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ],
            primary_action_label: doc.docstatus === 1 ? __("保存修改并重新生效") : __("保存修改并正式发布"),
            primary_action: async () => {
                const is_no_inv = selected_invoice_type === "无发票";
                const bill_no = is_no_inv ? "" : ($wrap.find("#field-pi-bill-no").val() || "").trim();
                const posting_date = ($wrap.find("#field-pi-posting-date").val() || "").trim();
                if (!posting_date) {
                    frappe.msgprint(__("请选择发票入账日期。"));
                    return;
                }

                const valid_items = rows_data
                    .filter((r) => flt(r.qty) > 0)
                    .map((r) => ({
                        name: r.name,
                        material_request: r.material_request,
                        material_request_item: r.material_request_item,
                        pr_detail: r.pr_detail,
                        purchase_order_item: r.purchase_order_item,
                        item_code: r.item_code,
                        item_name: r.item_name,
                        spec: r.spec,
                        uom: r.uom,
                        warehouse: r.warehouse,
                        qty: flt(r.qty, 4),
                        rate: flt(r.rate, 9),
                        amount: flt(r.amount, 2),
                        tax_rate: is_no_inv ? 0.0 : flt(r.tax_rate, 2),
                        tax_amount: is_no_inv ? 0.0 : flt(r.tax_amount, 2),
                        total_amount: is_no_inv ? flt(r.amount, 2) : flt(r.total_amount, 2),
                        remarks: r.remarks,
                    }));
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行数量大于 0 的有效明细。"));
                    return;
                }

                if (bill_no && !is_no_inv && tiPicker) {
                    const ok = await tiPicker.verifyBeforeSubmit({
                        billNo: bill_no,
                        docname: doc.name,
                        linkedTi: linked_ti,
                        dialogTotal: get_estimated_grand_total(),
                        dialogSupplier: default_supplier,
                    });
                    if (!ok) return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_purchase_invoice",
                        args: {
                            name: doc.name,
                            bill_no: bill_no,
                            bill_date: selected_bill_date || undefined,
                            posting_date: posting_date,
                            invoice_type: selected_invoice_type || undefined,
                            remarks: doc.custom_doc_details || "",
                            items: valid_items,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        if (typeof cleanupTiInput === "function") cleanupTiInput();
                        frappe.show_alert({
                            message: (res.message && res.message.message) || __("成功修改采购发票：{0}", [doc.name]),
                            indicator: "green",
                        });
                        this.refresh_all();
                        this.show_doc_detail_modal(doc.doctype, doc.name);
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("更新采购发票失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            if (typeof cleanupTiInput === "function") cleanupTiInput();
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;
        const $billInput = $wrap.find("#field-pi-bill-no");
        const $tiBarHost = $wrap.find("#edit-pi-ti-bar");
        const $invTypeSelect = $wrap.find("#field-pi-invoice-type");
        const $supplierInput = $wrap.find("#field-pi-supplier");

        const syncNoInvoiceModeUi = (isNoInv) => {
            $billInput.prop("readonly", isNoInv).prop("disabled", isNoInv);
            $wrap.find("#btn-edit-pi-pick-ti, #btn-edit-pi-upload-ti, #btn-edit-pi-gross-to-net").prop("disabled", isNoInv);
            $wrap.find(".ashan-btn-tax-tag[data-tax]").prop("disabled", isNoInv);
            if (isNoInv) {
                $billInput.val("");
                $supplierInput.val("无票供应商");
            } else {
                $supplierInput.val(default_supplier);
            }
        };
        syncNoInvoiceModeUi(selected_invoice_type === "无发票");

        tiPicker = new AshanUI.TaxInvoicePicker({
            company: default_company,
            supplier: default_supplier,
        });
        tiPicker.preload();

        refreshEditTiBar = () => {
            tiPicker.renderComparisonBar($tiBarHost, linked_ti, {
                dialogTotal: get_estimated_grand_total(),
                dialogSupplier: selected_invoice_type === "无发票" ? "无票供应商" : default_supplier,
                showRecalc: true,
                onRecalc: () => {
                    if (!linked_ti) return;
                    if (self.reconcile_rows_with_tax_invoice(rows_data, linked_ti, tiPicker, { mode: "tax_invoice" })) {
                        const tiMapped = tiPicker.mapInvoiceType(linked_ti.invoice_type);
                        if (tiMapped && selected_invoice_type !== "无发票") {
                            selected_invoice_type = tiMapped;
                            $invTypeSelect.val(tiMapped);
                        }
                        render_rows(d);
                    }
                },
                onDetach: () => {
                    linked_ti = null;
                    refreshEditTiBar();
                },
            });
        };

        const applyTaxDocToEdit = (taxDoc) => {
            if (!taxDoc) return;
            linked_ti = taxDoc;
            $billInput.val(taxDoc.invoice_no || "");
            if (taxDoc.issue_date) {
                selected_bill_date = String(taxDoc.issue_date).slice(0, 10);
            }
            selected_invoice_type = tiPicker.mapInvoiceType(taxDoc.invoice_type);
            $invTypeSelect.val(selected_invoice_type);
            syncNoInvoiceModeUi(false);
            refreshEditTiBar();
            frappe.show_alert({
                message: __("已关联税局发票【{0}】（{1}）", [
                    taxDoc.invoice_no,
                    AshanUI.formatMoney ? AshanUI.formatMoney(flt(taxDoc.payable_total || 0)) : flt(taxDoc.payable_total || 0).toFixed(2),
                ]),
                indicator: "green",
            }, 4);
        };

        $invTypeSelect.on("change", function () {
            selected_invoice_type = $(this).val() || "专用发票";
            const isNoInv = selected_invoice_type === "无发票";
            if (isNoInv) {
                linked_ti = null;
            }
            syncNoInvoiceModeUi(isNoInv);
            render_rows(d);
        });

        cleanupTiInput = tiPicker.wireInput($billInput, {
            isDisabled: () => selected_invoice_type === "无发票",
            onManualChange: (val) => {
                if (linked_ti && val !== String(linked_ti.invoice_no || "").trim()) {
                    linked_ti = null;
                    refreshEditTiBar();
                }
            },
            onSelect: applyTaxDocToEdit,
        });

        $wrap.on("click", "#btn-edit-pi-pick-ti", () => {
            if (selected_invoice_type === "无发票") return;
            tiPicker.openPickerModal({ onSelect: applyTaxDocToEdit });
        });

        $wrap.on("click", "#btn-edit-pi-upload-ti", () => {
            if (selected_invoice_type === "无发票") return;
            $wrap.find("#edit-pi-ti-file-input").val("").trigger("click");
        });

        $wrap.on("change", "#edit-pi-ti-file-input", function () {
            if (this.files && this.files.length) {
                tiPicker.handleUpload(this.files, {
                    $status: $wrap.find("#edit-pi-ti-upload-status"),
                    onSelect: applyTaxDocToEdit,
                });
            }
        });

        // Silently load comparison bar if doc already carries an invoice number
        if (default_bill_no && /^\d{8,}$/.test(default_bill_no.trim())) {
            frappe.call({
                method: "ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoice_detail",
                args: { invoice_no: default_bill_no.trim() },
            }).then((r) => {
                if (r && r.message && $billInput.val().trim() === default_bill_no.trim()) {
                    linked_ti = r.message;
                    if (!selected_bill_date && r.message.issue_date) {
                        selected_bill_date = String(r.message.issue_date).slice(0, 10);
                    }
                    refreshEditTiBar();
                }
            }).catch(() => {});
        }

        render_rows(d);

        $wrap.on("click", ".ashan-btn-tax-tag[data-tax]", function () {
            if (selected_invoice_type === "无发票") return;
            const tax_val = flt($(this).attr("data-tax"));
            rows_data.forEach((r) => {
                r.tax_rate = tax_val;
                r._preserve_exact = false;
            });
            render_rows(d);
        });

        $wrap.on("click", "#btn-edit-pi-gross-to-net", function () {
            if (selected_invoice_type === "无发票") return;
            if (self.reconcile_rows_with_tax_invoice(rows_data, linked_ti, tiPicker, { mode: "gross_to_net", defaultTaxRate: 13.0 })) {
                render_rows(d);
            }
        });

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            if (rows_data.length <= 1) {
                frappe.msgprint(__("发票至少需保留一行明细，如无需开票请直接作废/删除整单。"));
                return;
            }
            rows_data.splice(idx, 1);
            render_rows(d);
        });

        $wrap.on("input change", ".modal-input-pi-qty", function () {
            recalculate_and_sync_row($(this).closest("tr"), "qty", $wrap);
        });
        $wrap.on("input change", ".modal-input-pi-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-pi-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-pi-tax-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-pi-tax-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-pi-total-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "total_amount", $wrap);
        });

        $wrap.on("input change", ".modal-input-pi-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const row = rows_data[idx];
            if (!row || row.material_request || row.material_request_item || $(this).prop("readonly")) {
                if (row) $(this).val(row.remarks || "");
                return;
            }
            row.remarks = $(this).val();
        });
    }

    async open_create_po_from_mr_dialog(selected_items, target_comp, source_doc = null) {
        const self = this;
        const version = this._table_request_id;
        if (!selected_items || !selected_items.length) return;

        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("采购订单明细"),
                subtitle: __("正在加载所选申请单物料明细..."),
                loading: true,
                static: true,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("采购订单明细"),
                subtitle: __("正在加载所选申请单物料明细..."),
                loading: true,
                static: true,
                hideFooter: true,
            });

        await new Promise((resolve) => {
            if (window.frappe && frappe.ui && frappe.ui.form && typeof frappe.ui.form.make_control === "function") {
                resolve();
            } else if (window.frappe && typeof frappe.require === "function") {
                frappe.require("form.bundle.js", resolve);
            } else {
                resolve();
            }
        });
        if (!ws.isCurrentSeq(opened.seq)) return;

        const direct_items = selected_items.filter((it) => Boolean(it.item_code));
        const doc_mr_names = Array.from(
            new Set(selected_items.filter((it) => !it.item_code).map((it) => it.mr_name || it.name).filter(Boolean))
        );

        let fetched_items = [];
        if (doc_mr_names.length) {
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_material_request_items",
                    args: {
                        company: target_comp,
                        filters: { mr_names: doc_mr_names, match_status: "pending" },
                    },
                });
                fetched_items = (res && res.message && (res.message.rows || res.message.items)) || [];
            } catch (e) {
                if (ws.isCurrentSeq(opened.seq)) {
                    ws.close();
                    frappe.msgprint(__("明细加载失败，请重新选择。"));
                }
                return;
            }
        }
        if (!ws.isCurrentSeq(opened.seq)) return;
        const returned = new Set(fetched_items.map(row => row.mr_name));
        if (this._table_request_id !== version || doc_mr_names.some(name => !returned.has(name)) ||
            fetched_items.some(row => row.company !== target_comp || !doc_mr_names.includes(row.mr_name))) {
            ws.close();
            frappe.msgprint(__("所选申请已变化，请刷新后重新选择。"));
            return;
        }

        const expanded_items = [...direct_items, ...fetched_items];

        if (!expanded_items.length) {
            if (source_doc) {
                self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
            } else {
                ws.close();
            }
            frappe.msgprint(__("所选采购申请单中没有待采购的物料明细（可能已全部生成采购订单）。"));
            return;
        }

        const sup_override = this.$body.find("#picker-opt-supplier").val() || "";
        const suppliers = new Set(expanded_items.map(row => row.supplier || ""));
        const default_supplier = sup_override || (suppliers.size === 1 ? expanded_items[0].supplier : "");
        const default_schedule_date = (expanded_items[0].schedule_date ? expanded_items[0].schedule_date.split(" ")[0] : null)
            || (typeof frappe !== "undefined" && frappe.datetime && frappe.datetime.add_months ? frappe.datetime.add_months(frappe.datetime.nowdate(), 1) : "");
        const todayStr = (window.AshanWorkContext && typeof window.AshanWorkContext.getWorkDate === "function" && window.AshanWorkContext.getWorkDate())
            || (window.frappe && window.frappe.datetime && window.frappe.datetime.get_today && window.frappe.datetime.get_today())
            || new Date().toISOString().split("T")[0];

        let rows_data = expanded_items.map((it) => {
            const q = flt(it.this_qty || it.pending_qty || it.qty || 1.0);
            const r = flt(it.rate || 0.0);
            const a = flt(it.amount) || (Math.round(q * r * 100) / 100);
            const tx_pct = this.resolve_tax_rate_pct(it.tax_rate, 13.0);
            const tx_amt = (it.tax_amount !== undefined && it.tax_amount !== null && it.tax_amount !== "")
                ? flt(it.tax_amount, 2)
                : (Math.round(a * (tx_pct / 100.0) * 100) / 100);
            const tot = (it.total_amount !== undefined && it.total_amount !== null && it.total_amount !== "")
                ? flt(it.total_amount, 2)
                : (Math.round((a + tx_amt) * 100) / 100);
            return {
                mri_name: it.mri_name || it.name,
                mr_name: it.mr_name || it.parent || "",
                remaining: flt(it.pending_qty ?? it.qty),
                item_code: it.item_code || "",
                item_name: it.item_name || "",
                spec: it.spec || it.custom_spec_model || it.custom_guige_xinghao || "",
                uom: it.uom || it.stock_uom || "Nos",
                qty: q,
                rate: r,
                amount: a,
                tax_rate: tx_pct,
                tax_amount: tx_amt,
                total_amount: tot,
                is_free_item: it.is_free_item ? 1 : 0,
                remarks: it.remarks || it.description || it.custom_line_remark || "",
            };
        });

        const update_summary = ($wrap) => {
            const unique_codes = new Set(rows_data.map(r => r.item_code).filter(Boolean)).size;
            const unique_mrs = new Set(rows_data.map(r => r.mr_name).filter(Boolean)).size;
            let total_qty = 0;
            let total_amount = 0;

            rows_data.forEach(r => {
                total_qty += flt(r.qty);
                total_amount += flt(r.total_amount);
            });

            $wrap.find("#foot-item-types").text(unique_codes || rows_data.length);
            $wrap.find("#foot-mr-count").text(unique_mrs || (unique_codes ? 1 : 0));
            const units = new Set(rows_data.map((row) => row.uom));
            const unit = units.size === 1 ? rows_data[0]?.uom : "";
            $wrap.find("#foot-total-qty").text(unit ? `${total_qty.toFixed(2)} ${unit}` : "—");
            $wrap.find("#foot-total-amount").text(self.fmt_money(total_amount));
        };

        const render_table_rows = ($wrap) => {
            const $tbody = $wrap.find("#ashan-po-tbody");
            $tbody.empty();

            rows_data.forEach((row, idx) => {
                const is_free = Boolean(row.is_free_item);
                const tr_html = `
                    <tr data-idx="${idx}">
                        <td class="ashan-cell-center col-seq-num">${idx + 1}</td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-code" readonly tabindex="-1" value="${frappe.utils.escape_html(row.item_code || '')}">
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-name" readonly tabindex="-1" value="${frappe.utils.escape_html(row.item_name || '')}">
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-spec" readonly tabindex="-1" value="${frappe.utils.escape_html(row.spec || '')}">
                        </td>
                        <td class="ashan-cell-center col-uom-text">${frappe.utils.escape_html(row.uom || 'Nos')}</td>
                        <td class="ashan-cell-center">
                            <input type="checkbox" class="modal-input-is-free" ${is_free ? 'checked' : ''} title="标记此物料为赠品/试样">
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0.0001" class="ashan-cell-input is-number modal-input-qty" value="${row.qty}" max="${row.remaining}" aria-label="订购数量 ${frappe.utils.escape_html(row.uom)}">
                            <small class="d-block">待采 ${row.remaining} ${frappe.utils.escape_html(row.uom)}</small>
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" class="ashan-cell-input is-number modal-input-rate ${is_free ? 'is-disabled' : ''}" value="${self.fmt_rate_val(row.rate)}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" class="ashan-cell-input is-number is-total modal-input-total ${is_free ? 'is-disabled' : ''}" value="${flt(row.total_amount).toFixed(2)}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td class="ashan-cell-right">
                            <input type="number" step="any" min="0" max="100" class="ashan-cell-input is-number modal-input-tax-rate ${is_free ? 'is-disabled' : ''}" value="${row.tax_rate !== undefined ? row.tax_rate : 13}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <span class="ashan-mr-link">${frappe.utils.escape_html(row.mr_name || '-')}</span>
                        </td>
                        <td>
                            <input type="text" class="ashan-cell-input is-readonly modal-input-remarks" readonly tabindex="-1" title="源自购买申请的明细备注已锁定不可修改" value="${frappe.utils.escape_html(row.remarks || '')}">
                        </td>
                        <td class="ashan-cell-center">
                            <button type="button" class="ashan-btn-row-del" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr_html);
            });

            update_summary($wrap);
        };

        const modal_body_html = `
            <div>
                <!-- 1. 严格 6 大法定要素对称卡片 (所属公司在最前面，2行3列) -->
                <div class="ashan-po-context-card">
                    <div class="ashan-po-form-grid">
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-company" value="${frappe.utils.escape_html(target_comp)}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">采购订单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-po-name" value="PO-新单待生成" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display is-new" id="field-docstatus">新建单据</div>
                        </div>
                        <div class="ashan-po-form-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>采购供应商</strong> <span class="ashan-req">*</span></label>
                                <button type="button" class="ashan-btn-quick-create-link" id="btn-quick-add-supplier">+ 添加新供应商</button>
                            </div>
                            <div class="ashan-link-control-wrap" id="field-supplier-wrap"></div>
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据日期</label>
                            <input type="date" class="ashan-po-input ashan-po-input-readonly" id="field-order-date" value="${todayStr}" readonly tabindex="-1">
                        </div>
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>期望日期</strong> <span class="ashan-req">*</span></label>
                            <input type="date" class="ashan-po-input" id="field-schedule-date" value="${default_schedule_date}">
                        </div>
                    </div>
                </div>

                <!-- 2. 一体化物理工作表 (单行表头 + 严格列宽 + 末行备注列内嵌增行) -->
                <div class="ashan-po-table-section">
                    <div class="ashan-po-table-wrap" id="ashan-table-scroll-wrap">
                        <table class="ashan-po-item-table">
                            <thead id="ashan-po-thead">
                                <tr>
                                    <th class="ashan-cell-center">#</th>
                                    <th>物料代码</th>
                                    <th>物料名称</th>
                                    <th>规格</th>
                                    <th class="ashan-cell-center">单位</th>
                                    <th class="ashan-cell-center">赠品</th>
                                    <th class="ashan-cell-right col-required"><strong>订购数量</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right">价格</th>
                                    <th class="ashan-cell-right">总金额</th>
                                    <th class="ashan-cell-right">税率 %</th>
                                    <th>来源申请单</th>
                                    <th>备注</th>
                                    <th class="ashan-cell-center">操作</th>
                                </tr>
                            </thead>
                            <tbody id="ashan-po-tbody"></tbody>
                            <tfoot id="ashan-po-tfoot">
                                <tr>
                                    <td colspan="6" class="ashan-cell-center">合计 (共 <span id="foot-item-types">0</span> 种物料 / <span id="foot-mr-count">0</span> 笔需求单)</td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="foot-total-qty">—</span></td>
                                    <td></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="foot-total-amount">¥ 0.00</span></td>
                                    <td></td>
                                    <td></td>
                                    <td></td>
                                    <td></td>
                                </tr>
                            </tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;

        const save_order = async (submit_doc) => {
            const supplier_val = (
                (supplier_ctrl && (supplier_ctrl.get_value() || supplier_ctrl.get_input_value()))
                || $wrap.find("#field-supplier").val()
                || ""
            ).trim();
            const sched_date_val = ($wrap.find("#field-schedule-date").val() || "").trim();

            if (!supplier_val) {
                if (supplier_ctrl && supplier_ctrl.$input) {
                    supplier_ctrl.$input.addClass("ashan-field-flash-error").focus();
                } else {
                    $wrap.find("#field-supplier").addClass("ashan-field-flash-error").focus();
                }
                frappe.msgprint(__("请选择或填写采购供应商。"));
                return;
            }
            if (!sched_date_val) {
                $wrap.find("#field-schedule-date").addClass("ashan-field-flash-error").focus();
                frappe.msgprint(__("请选择期望到货日期。"));
                return;
            }

            if (self.active_company !== "All" && self.active_company !== target_comp) {
                frappe.msgprint(__("当前公司已切换，请重新选择申请。"));
                return;
            }
            const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
            if (!valid_items.length) {
                frappe.msgprint(__("请至少保留一行有效的物料代码。"));
                return;
            }

            for (let i = 0; i < valid_items.length; i++) {
                const item = valid_items[i];
                const item_qty = flt(item.qty);
                if (item_qty <= 0 || item_qty > item.remaining + 0.0001) {
                    frappe.msgprint(__("第 {0} 行订购数量须大于零且不超过待采购数量。", [i + 1]));
                    return;
                }
                if (flt(item.rate) < 0 || flt(item.total_amount) < 0) {
                    frappe.msgprint(__("第 {0} 行物料 [{1}] 的单价与总金额不能小于0！", [i + 1, item.item_code]));
                    return;
                }
            }

            const $draftBtn = d.footer.find("#btn-dialog-draft");
            const $submitBtn = d.footer.find("#btn-dialog-submit");
            $draftBtn.prop("disabled", true);
            $submitBtn.prop("disabled", true);
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.make_purchase_orders_from_mr_items",
                    args: {
                        company: target_comp,
                        selected_items: valid_items,
                        supplier_override: supplier_val,
                        schedule_date: sched_date_val,
                        submit_doc: submit_doc ? 1 : 0,
                    },
                });
                if (res && res.message && res.message.success) {
                    const order_names = (res.message.orders || []).map((o) => o.name).filter(Boolean);
                    const first_po = order_names[0];
                    if (!submit_doc) {
                        self.filters[self.active_stage].match_status = "all";
                        self.filters[self.active_stage]._user_selected_match_status = true;
                        self.render_filter_bar();
                    }
                    self.refresh_all();
                    const alert_msg = submit_doc
                        ? __("成功生成并正式提交采购订单 <b>{0}</b>{1}", [
                            first_po || "",
                            order_names.length > 1 ? ` 等 ${order_names.length} 张单据` : "",
                        ])
                        : __("成功生成并保存采购订单草稿 <b>{0}</b>{1}，已为您切换并置顶显示于列表首行！", [
                            first_po || "",
                            order_names.length > 1 ? ` 等 ${order_names.length} 张单据` : "",
                        ]);
                    frappe.show_alert({
                        message: alert_msg,
                        indicator: "green",
                    }, 6);
                    if (first_po) {
                        self.show_doc_detail_modal("Purchase Order", first_po);
                    } else {
                        d.hide();
                    }
                }
            } catch (e) {
                frappe.msgprint(e.message || (submit_doc ? __("生成采购订单失败") : __("保存采购订单草稿失败")));
            } finally {
                $draftBtn.prop("disabled", false);
                $submitBtn.prop("disabled", false);
            }
        };

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("采购订单明细"),
            size: "extra-large",
            static: true,
            hasCustomFooter: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "content_html",
                    options: modal_body_html,
                }
            ]
        });

        d.$wrapper.addClass("ashan-dialog-abgs");
        d.show();

        const $wrap = d.get_field("content_html").$wrapper;

        // Custom Footer Buttons (取消 | 保存为草稿 | 保存为正式单据)
        d.footer.empty().append(`
            <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-dialog-cancel">取消</button>
            <button type="button" class="ashan-btn ashan-btn-draft" id="btn-dialog-draft">保存为草稿</button>
            <button type="button" class="ashan-btn ashan-btn-primary" id="btn-dialog-submit">保存为正式单据</button>
        `);

        d.footer.find("#btn-dialog-cancel").on("click", () => d.hide());
        d.footer.find("#btn-dialog-draft").on("click", () => save_order(false));
        d.footer.find("#btn-dialog-submit").on("click", () => save_order(true));

        render_table_rows($wrap);

        let supplier_ctrl = null;
        try {
            supplier_ctrl = frappe.ui.form.make_control({
                df: {
                    fieldtype: "Link",
                    options: "Supplier",
                    fieldname: "po_supplier",
                    placeholder: __("输入或选择供应商..."),
                    reqd: 1,
                },
                parent: $wrap.find("#field-supplier-wrap")[0],
                render_input: true,
                only_input: true,
            });
            supplier_ctrl.refresh();
            if (default_supplier) {
                supplier_ctrl.set_value(default_supplier);
            }
        } catch (e) {
            console.error("make_control error on supplier", e);
        }

        const update_supplier_awesomplete_pos = () => {
            if (!supplier_ctrl || !supplier_ctrl.$input) return;
            const input_el = supplier_ctrl.$input[0];
            if (input_el && supplier_ctrl.awesomplete && supplier_ctrl.awesomplete.ul && !supplier_ctrl.awesomplete.ul.hasAttribute("hidden")) {
                const rect = input_el.getBoundingClientRect();
                if (rect.bottom < 40 || rect.top > window.innerHeight - 40) {
                    supplier_ctrl.awesomplete.close();
                    return;
                }
                $(supplier_ctrl.awesomplete.ul).css({
                    position: "fixed",
                    top: (rect.bottom + 4) + "px",
                    left: rect.left + "px",
                    width: Math.max(rect.width, 360) + "px",
                    "z-index": 9999999,
                    "box-shadow": "0 8px 24px rgba(15, 23, 42, 0.2)",
                });
            }
        };

        if (supplier_ctrl && supplier_ctrl.$input) {
            supplier_ctrl.$input.on("awesomplete-open", update_supplier_awesomplete_pos);
            supplier_ctrl.$input.on("focus input", () => {
                setTimeout(update_supplier_awesomplete_pos, 50);
            });
            $wrap.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.awesomplete_po_supp").on("scroll.awesomplete_po_supp", update_supplier_awesomplete_pos);
        }

        const open_quick_create_supplier_dialog = () => {
            const dlg = new frappe.ui.Dialog({
                title: __("新建供应商"),
                fields: [
                    {
                        fieldtype: "Data",
                        fieldname: "supplier_name",
                        label: __("供应商名称"),
                        placeholder: __("输入供应商全称..."),
                        reqd: 1,
                    },
                    {
                        fieldtype: "Link",
                        options: "Supplier Group",
                        fieldname: "supplier_group",
                        label: __("供应商分类"),
                        default: "All Supplier Groups",
                    },
                    {
                        fieldtype: "Select",
                        fieldname: "supplier_type",
                        label: __("供应商类型"),
                        options: ["Company", "Individual"].join("\n"),
                        default: "Company",
                    },
                ],
                secondary_action_label: __("取消"),
                secondary_action: () => dlg.hide(),
                primary_action_label: __("保存并选中"),
                primary_action: async (values) => {
                    const name = (values.supplier_name || "").trim();
                    if (!name) {
                        frappe.msgprint(__("请输入供应商名称。"));
                        return;
                    }
                    try {
                        frappe.dom.freeze(__("正在创建供应商..."));
                        const res = await frappe.call({
                            method: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_supplier",
                            type: "POST",
                            args: {
                                supplier_name: name,
                            },
                        });
                        frappe.dom.unfreeze();
                        if (res && res.message && res.message.success) {
                            dlg.hide();
                            const new_sup_name = res.message.supplier || res.message.supplier_name;
                            if (supplier_ctrl) {
                                supplier_ctrl.set_value(new_sup_name);
                            }
                            frappe.show_alert({
                                message: __("供应商 [{0}] 已创建并成功选中", [new_sup_name]),
                                indicator: "green",
                            }, 4);
                        }
                    } catch (err) {
                        frappe.dom.unfreeze();
                        console.error("Failed to create supplier:", err);
                    }
                },
            });
            dlg.show();
        };

        $wrap.on("click", "#btn-quick-add-supplier", function (e) {
            e.preventDefault();
            e.stopPropagation();
            open_quick_create_supplier_dialog();
        });

        d.onhide = () => {
            $wrap.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.awesomplete_po_supp");
        };

        // Bind Table Cell Changes
        $wrap.on("input change", ".modal-input-qty", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.qty = Math.max(0.0001, flt($(this).val()) || 0);
            r.total_amount = Math.round(r.qty * r.rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            $(this).closest("tr").find(".modal-input-total").val(r.total_amount.toFixed(2));
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-rate", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.rate = Math.max(0, flt($(this).val()) || 0);
            r.total_amount = Math.round(r.qty * r.rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            $(this).closest("tr").find(".modal-input-total").val(r.total_amount.toFixed(2));
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-total", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.total_amount = Math.max(0, flt($(this).val()) || 0);
            if (r.qty > 0) {
                r.rate = Math.round((r.total_amount / r.qty) * 1e9) / 1e9;
                $(this).closest("tr").find(".modal-input-rate").val(self.fmt_rate_val(r.rate));
            }
            const tax_pct = flt(r.tax_rate) || 0;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
            update_summary($wrap);
        });

        $wrap.on("input change", ".modal-input-tax-rate", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.tax_rate = flt($(this).val()) || 0;
            const tax_pct = r.tax_rate;
            r.amount = Math.round((r.total_amount / (1 + tax_pct / 100)) * 100) / 100;
            r.tax_amount = Math.round((r.total_amount - r.amount) * 100) / 100;
        });

        $wrap.on("change", ".modal-input-is-free", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            const r = rows_data[idx];
            if (!r) return;
            r.is_free_item = $(this).is(":checked") ? 1 : 0;
            if (r.is_free_item) {
                r.rate = 0.0;
                r.amount = 0.0;
                r.tax_amount = 0.0;
                r.total_amount = 0.0;
            }
            render_table_rows($wrap);
        });

        $wrap.on("input change", ".modal-input-remarks", function () {
            const idx = parseInt($(this).closest("tr").attr("data-idx"));
            if (rows_data[idx]) {
                $(this).val(rows_data[idx].remarks || "");
            }
        });

        // Remove Row Button
        $wrap.on("click", ".ashan-btn-row-del", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) {
                rows_data.push({
                    item_code: "",
                    item_name: "",
                    spec: "",
                    uom: "Nos",
                    qty: 1.0,
                    rate: 0.0,
                    amount: 0.0,
                    tax_rate: 13.0,
                    tax_amount: 0.0,
                    total_amount: 0.0,
                    remarks: "",
                });
            }
            render_table_rows($wrap);
        });
    }

    async open_create_pr_from_po_dialog(selected_items, target_comp, source_doc = null) {
        const self = this;
        const version = this._table_request_id;
        if (!selected_items || !selected_items.length) return;

        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("核对收货"),
                subtitle: __("正在加载所选订单待收货明细..."),
                loading: true,
                static: true,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("核对收货"),
                subtitle: __("正在加载所选订单待收货明细..."),
                loading: true,
                static: true,
                hideFooter: true,
            });

        const direct_items = selected_items.filter((it) => Boolean(it.item_code));
        const doc_po_names = Array.from(
            new Set(selected_items.filter((it) => !it.item_code).map((it) => it.po_name || it.name).filter(Boolean))
        );

        let fetched_items = [];
        if (doc_po_names.length) {
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_order_items",
                    args: {
                        company: target_comp,
                        filters: { po_names: doc_po_names, match_status: "pending" },
                    },
                });
                fetched_items = (res && res.message && (res.message.rows || res.message.items)) || [];
            } catch (e) {
                if (ws.isCurrentSeq(opened.seq)) {
                    ws.close();
                    frappe.msgprint(__("明细加载失败，请重新选择。"));
                }
                return;
            }
        }
        if (!ws.isCurrentSeq(opened.seq)) return;
        const returned = new Set(fetched_items.map(row => row.po_name));
        if (this._table_request_id !== version || doc_po_names.some(name => !returned.has(name)) ||
            fetched_items.some(row => row.company !== target_comp || !doc_po_names.includes(row.po_name))) {
            ws.close();
            frappe.msgprint(__("所选订单已变化，请刷新后重新选择。"));
            return;
        }

        const expanded_items = [...direct_items, ...fetched_items];

        if (!expanded_items.length) {
            if (source_doc) {
                self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
            } else {
                ws.close();
            }
            frappe.msgprint(__("所选采购订单中没有待收货的物料明细（可能已全部收货）。"));
            return;
        }

        const wh_override = this.$body.find("#picker-opt-warehouse").val() || "";
        const suppliers = new Set(expanded_items.map(row => row.supplier || ""));
        const default_supplier = suppliers.size === 1 ? expanded_items[0].supplier : "";
        const warehouses = new Set(expanded_items.map(row => row.warehouse || ""));
        const default_warehouse = wh_override || (warehouses.size === 1 ? expanded_items[0].warehouse : "");

        let rows_data = expanded_items.map((it) => {
            const q = flt(it.this_qty || it.pending_qty || it.qty || 1.0);
            const r = flt(it.rate || 0.0);
            const a = Math.round(q * r * 100) / 100;
            const tx_pct = this.resolve_tax_rate_pct(it.tax_rate, 13.0);
            const tx_amt = Math.round(a * (tx_pct / 100.0) * 100) / 100;
            const tot = Math.round((a + tx_amt) * 100) / 100;
            return {
                poi_name: it.poi_name || it.name,
                po_name: it.po_name || it.parent,
                supplier: it.supplier || "",
                remaining: flt(it.pending_qty ?? it.qty),
                item_code: it.item_code || "",
                item_name: it.item_name || "",
                spec: it.spec || it.custom_spec_model || it.custom_guige_xinghao || "",
                uom: it.uom || it.stock_uom || "",
                qty: q,
                this_qty: q,
                rate: r,
                amount: a,
                tax_rate: tx_pct,
                tax_amount: tx_amt,
                total_amount: tot,
                warehouse: it.warehouse || default_warehouse,
                is_free_item: it.is_free_item ? 1 : 0,
                description: it.remarks || it.description || "",
            };
        });

        const recalculate_row_state = (r) => {
            const qty = flt(r.qty) || 0.0;
            const rate = flt(r.rate) || 0.0;
            r.amount = Math.round(qty * rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0.0;
            r.tax_amount = Math.round(r.amount * (tax_pct / 100.0) * 100) / 100;
            r.total_amount = Math.round((r.amount + r.tax_amount) * 100) / 100;
        };

        const update_bottom_summary = ($wrapper) => {
            let total_qty = 0;
            let total_amt = 0;
            let total_tax = 0;
            let grand_total = 0;
            $wrapper.find("#picker-modal-item-tbody tr").each(function () {
                const q = flt($(this).find(".modal-input-qty").val()) || 0;
                const a = flt($(this).find(".modal-input-amount").val()) || 0;
                const tx = flt($(this).find(".modal-input-tax-amount").val()) || 0;
                const tot = flt($(this).find(".modal-input-total-amount").val()) || 0;
                total_qty += q;
                total_amt += a;
                total_tax += tx;
                grand_total += tot;
            });
            const units = new Set(rows_data.map(row => row.uom));
            const unit = units.size === 1 ? rows_data[0]?.uom : "";
            $wrapper.find("#modal-sum-qty").text(unit ? `${total_qty.toFixed(2)} ${unit}` : "—");
            $wrapper.find("#modal-sum-amt").text(this.fmt_money(total_amt));
            $wrapper.find("#modal-sum-tax").text(this.fmt_money(total_tax));
            $wrapper.find("#modal-sum-total").text(this.fmt_money(grand_total));
        };

        const recalculate_and_sync_row = ($tr, field_changed, $wrapper) => {
            const idx = parseInt($tr.attr("data-idx"));
            const $qty = $tr.find(".modal-input-qty");
            const $rate = $tr.find(".modal-input-rate");
            const $amount = $tr.find(".modal-input-amount");
            const $tax_rate = $tr.find(".modal-input-tax-rate");
            const $tax_amount = $tr.find(".modal-input-tax-amount");
            const $total_amount = $tr.find(".modal-input-total-amount");

            let qty = flt($qty.val()) || 0.0;
            let rate = flt($rate.val()) || 0.0;
            let amount = flt($amount.val()) || 0.0;
            let tax_rate = flt($tax_rate.val()) || 0.0;
            let tax_amount = flt($tax_amount.val()) || 0.0;
            let total_amount = flt($total_amount.val()) || 0.0;

            if (field_changed === "qty" || field_changed === "rate") {
                amount = Math.round(qty * rate * 100) / 100;
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_rate") {
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "amount") {
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(self.fmt_rate_val(rate));
                }
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_amount") {
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $total_amount.val(total_amount.toFixed(2));
                if (amount > 0) {
                    tax_rate = Math.round((tax_amount / amount) * 10000) / 100;
                    $tax_rate.val(tax_rate);
                }
            } else if (field_changed === "total_amount") {
                amount = tax_rate > 0 ? Math.round((total_amount / (1 + tax_rate / 100.0)) * 100) / 100 : Math.round(total_amount * 100) / 100;
                tax_amount = Math.round((total_amount - amount) * 100) / 100;
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(self.fmt_rate_val(rate));
                }
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
            }

            $rate.toggleClass("modal-input-rate-required", !(rows_data[idx] && rows_data[idx].is_free_item) && flt(rate) <= 0);

            if (rows_data[idx]) {
                rows_data[idx].qty = qty;
                rows_data[idx].this_qty = qty;
                rows_data[idx].rate = rate;
                rows_data[idx].amount = amount;
                rows_data[idx].tax_rate = tax_rate;
                rows_data[idx].tax_amount = tax_amount;
                rows_data[idx].total_amount = total_amount;
                rows_data[idx]._preserve_exact = false;
            }

            update_bottom_summary($wrapper);
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("items_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-item-tbody");
            $tbody.empty();

            rows_data.forEach((r, idx) => {
                recalculate_row_state(r);
                const is_free = Boolean(r.is_free_item);
                const rate_input_html = is_free
                    ? `<input type="number" step="any" min="0" class="modal-input-rate modal-input-disabled" value="0.00" readonly disabled title="赠品单价为0">`
                    : `<input type="number" step="any" min="0" class="modal-input-rate ${flt(r.rate) <= 0 ? 'modal-input-rate-required' : ''}" value="${self.fmt_rate_val(r.rate)}" ${flt(r.rate) <= 0 ? 'placeholder="必填单价*" title="采购订单未定单价，入库时请录入实际到货单价"' : ''}>`;

                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-modal-cell-center">${idx + 1}</td>
                        <td>
                            <input type="text" class="modal-input-code modal-input-readonly" readonly tabindex="-1" placeholder="物料代码..." value="${frappe.utils.escape_html(r.item_code || '')}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-name modal-input-readonly" readonly tabindex="-1" placeholder="物料名称..." value="${frappe.utils.escape_html(r.item_name || '')}">
                            <small class="d-block">${frappe.utils.escape_html(r.po_name || "")} ${frappe.utils.escape_html(r.supplier)}</small>
                            ${is_free ? '<span class="ashan-free-item-badge">[赠品]</span>' : ''}
                        </td>
                        <td>
                            <input type="text" class="modal-input-spec modal-input-readonly" readonly tabindex="-1" placeholder="规格..." value="${frappe.utils.escape_html(r.spec || '')}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0.0001" class="modal-input-qty" value="${r.qty}" max="${r.remaining}" aria-label="实收数量 ${frappe.utils.escape_html(r.uom)}">
                            <small class="d-block">待收 ${r.remaining} ${frappe.utils.escape_html(r.uom)}</small>
                        </td>
                        <td>
                            ${rate_input_html}
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-amount ${is_free ? 'modal-input-disabled' : ''}" value="${flt(r.amount).toFixed(2)}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" max="100" class="modal-input-tax-rate ${is_free ? 'modal-input-disabled' : ''}" value="${r.tax_rate}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-tax-amount ${is_free ? 'modal-input-disabled' : ''}" value="${flt(r.tax_amount).toFixed(2)}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-total-amount ${is_free ? 'modal-input-disabled' : ''}" value="${flt(r.total_amount).toFixed(2)}" ${is_free ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="text" class="modal-input-remarks modal-input-readonly" readonly tabindex="-1" placeholder="备注说明..." value="${frappe.utils.escape_html(r.remarks || r.description || '')}">
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("核对收货"),
            size: "extra-large",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            fields: [
                {
                    fieldtype: "Select",
                    fieldname: "company",
                    label: __("所属公司"),
                    options: this.companies.join("\n"),
                    default: target_comp,
                    read_only: 1,
                },
                {
                    fieldtype: "Data",
                    fieldname: "supplier",
                    label: __("供应商"),
                    default: default_supplier || Array.from(suppliers).filter(Boolean).join("、"),
                    read_only: 1,
                },
                {
                    fieldtype: "Link",
                    options: "Warehouse",
                    fieldname: "warehouse",
                    label: warehouses.size > 1 ? __("统一入库仓库") : __("入库仓库"),
                    default: default_warehouse,
                    reqd: 1,
                },
                {
                    fieldtype: "Date",
                    fieldname: "posting_date",
                    label: __("过账日期"),
                    default: window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today(),
                    reqd: 1,
                },
                {
                    fieldtype: "Check",
                    fieldname: "no_invoice_supplier",
                    label: __("无票供应商（提交入库时同时生成无票发票）"),
                    default: default_supplier === "无票供应商" ? 1 : 0,
                },
                {
                    fieldtype: "Section Break",
                    label: __("收货明细"),
                },
                {
                    fieldtype: "HTML",
                    fieldname: "items_html",
                    options: `
                        <div>
                            <div class="ashan-po-table-section">
                                <div class="ashan-po-table-wrap">
                                    <table class="ashan-po-item-table">
                                        <colgroup>
                                            <col class="col-w-seq">
                                            <col class="col-w-code">
                                            <col class="col-w-name">
                                            <col class="col-w-spec">
                                            <col class="col-w-qty">
                                            <col class="col-w-rate">
                                            <col class="col-w-amount">
                                            <col class="col-w-tax-rate">
                                            <col class="col-w-tax-amount">
                                            <col class="col-w-total">
                                            <col class="col-w-remarks">
                                            <col class="col-w-action">
                                        </colgroup>
                                        <thead>
                                            <tr>
                                                <th class="ashan-cell-center">#</th>
                                                <th>物料代码</th>
                                                <th>物料名称</th>
                                                <th>规格</th>
                                                <th class="ashan-cell-right col-required"><strong>实收数量</strong> <span class="ashan-req">*</span></th>
                                                <th class="ashan-cell-right col-required"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                                <th class="ashan-cell-right">不含税金额</th>
                                                <th class="ashan-cell-center">税率 %</th>
                                                <th class="ashan-cell-right">税额</th>
                                                <th class="ashan-cell-right">总金额</th>
                                                <th>备注</th>
                                                <th class="ashan-cell-center">操作</th>
                                            </tr>
                                        </thead>
                                        <tbody id="picker-modal-item-tbody"></tbody>
                                        <tfoot>
                                            <tr>
                                                <td colspan="4" class="ashan-cell-center">合计汇总</td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="modal-sum-qty">0.00</span></td>
                                                <td></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-amt">¥ 0.00</span></td>
                                                <td></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-tax">¥ 0.00</span></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-total">¥ 0.00</span></td>
                                                <td></td>
                                                <td></td>
                                            </tr>
                                        </tfoot>
                                    </table>
                                </div>
                            </div>
                        </div>
                    `,
                },
            ],
            primary_action_label: __("提交入库"),
            primary_action: async () => {
                if (self.active_company !== "All" && self.active_company !== target_comp) {
                    frappe.msgprint(__("当前公司已切换，请重新选择订单。"));
                    return;
                }
                const vals = this.validate_and_get_dialog_values(d, [
                    { fieldname: "warehouse", label: "入库仓库" },
                    { fieldname: "posting_date", label: "过账日期" },
                ]);
                if (!vals) return;

                const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行有效的物料代码。"));
                    return;
                }

                for (let i = 0; i < valid_items.length; i++) {
                    const item = valid_items[i];
                    const item_qty = flt(item.qty);
                    if (item_qty <= 0 || item_qty > item.remaining + 0.0001) {
                        frappe.msgprint(__("第 {0} 行实收数量须大于零且不超过待收数量。", [i + 1]));
                        return;
                    }
                    // 赠品免除价格校验
                    if (item.is_free_item) continue;
                    // 非赠品入库单价格必须填写且大于0
                    if (flt(item.rate) <= 0 || flt(item.amount) <= 0) {
                        frappe.msgprint(__("第 {0} 行物料 [{1}] 在采购订单中单价为 0，入库时必须填写实际到货单价与金额！", [i + 1, item.item_code]));
                        return;
                    }
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_purchase_receipts_from_po_items",
                        args: {
                            company: target_comp,
                            selected_items: valid_items,
                            warehouse_override: vals.warehouse,
                            posting_date: vals.posting_date,
                            no_invoice_supplier: d.get_value("no_invoice_supplier") ? 1 : 0,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        const receipt_names = (res.message.receipts || []).map((r) => r.name).filter(Boolean);
                        const inv_names = res.message.generated_invoices || [];
                        const first_pr = receipt_names[0];
                        const inv_suffix = inv_names.length ? `，并自动生成无票发票 ${inv_names.join("、")}` : "";
                        frappe.show_alert({
                            message: __("成功生成并正式提交采购入库单 <b>{0}</b>{1}{2}", [
                                first_pr || "",
                                receipt_names.length > 1 ? ` 等 ${receipt_names.length} 张单据` : "",
                                inv_suffix,
                            ]),
                            indicator: "green",
                        }, 6);
                        self.refresh_all();
                        if (first_pr) {
                            self.show_doc_detail_modal("Purchase Receipt", first_pr);
                        } else {
                            d.hide();
                        }
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("生成采购入库单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();
        render_rows(d);

        const $wrap = d.get_field("items_html").$wrapper;

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) rows_data.push({ item_code: "", item_name: "", spec: "", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "" });
            render_rows(d);
        });

        $wrap.on("input change", ".modal-input-qty", function () {
            recalculate_and_sync_row($(this).closest("tr"), "qty", $wrap);
        });
        $wrap.on("input change", ".modal-input-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-tax-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-tax-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "tax_amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-total-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "total_amount", $wrap);
        });
    }

    async open_create_pi_from_pr_dialog(selected_items, target_comp, source_doc = null) {
        const self = this;
        if (!selected_items || !selected_items.length) return;

        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("新建采购发票 · 选单创建与明细核算"),
                subtitle: __("正在加载所选单据待开票明细..."),
                loading: true,
                static: true,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("新建采购发票 · 选单创建与明细核算"),
                subtitle: __("正在加载所选单据待开票明细..."),
                loading: true,
                static: true,
                hideFooter: true,
            });

        const direct_items = selected_items.filter((it) => Boolean(it.item_code));
        const doc_pr_names = Array.from(
            new Set(
                selected_items
                    .filter((it) => !it.item_code && it.source_doctype !== "Purchase Order")
                    .map((it) => it.pr_name || it.doc_name || it.name)
                    .filter(Boolean)
            )
        );
        const doc_po_names = Array.from(
            new Set(
                selected_items
                    .filter((it) => !it.item_code && (it.source_doctype === "Purchase Order" || it.po_name))
                    .map((it) => it.po_name || it.doc_name || it.name)
                    .filter(Boolean)
            )
        );

        let fetched_items = [];
        if (doc_pr_names.length || doc_po_names.length) {
            try {
                const req_filters = { match_status: "pending" };
                if (doc_pr_names.length) req_filters.pr_names = doc_pr_names;
                if (doc_po_names.length) req_filters.po_names = doc_po_names;
                if (doc_pr_names.length && doc_po_names.length) {
                    req_filters.source_type = "all";
                } else {
                    req_filters.source_type = doc_po_names.length ? "po" : "pr";
                }
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_receipt_items",
                    args: {
                        company: target_comp,
                        filters: req_filters,
                    },
                });
                fetched_items = (res && res.message && (res.message.rows || res.message.items)) || [];
            } catch (e) {
                console.error("Failed to fetch pending PR/PO items", e);
            }
        }
        if (!ws.isCurrentSeq(opened.seq)) return;

        const expanded_items = [...direct_items, ...fetched_items];

        if (!expanded_items.length) {
            if (source_doc) {
                self.show_doc_detail_modal(source_doc.doctype, source_doc.name);
            } else {
                ws.close();
            }
            frappe.msgprint(__("所选单据中没有待开票的物料明细（可能已全部开票，或属于免验赠品/无票供应商采购订单）。"));
            return;
        }

        const bill_no_val = this.$body.find("#picker-opt-bill-no").val() || "";
        const default_supplier = expanded_items[0].supplier || "";
        const default_pr_date = expanded_items[0].pr_date || expanded_items[0].po_date || (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today());
        let linked_ti = null;
        let user_modified_tax_rate = false;
        let refreshTiBarFn = null;
        let tiPicker = null;
        let cleanupTiInput = null;

        let rows_data = expanded_items.map((it) => {
            const is_po = it.source_doctype === "Purchase Order" || Boolean(it.poi_name && !it.pri_name);
            const q = flt(it.this_qty || it.pending_qty || it.qty || 1.0);
            const r = flt(it.rate || 0.0);
            const a = Math.round(q * r * 100) / 100;
            const tx_pct = this.resolve_tax_rate_pct(it.tax_rate, 13.0);
            const tx_amt = Math.round(a * (tx_pct / 100.0) * 100) / 100;
            const tot = Math.round((a + tx_amt) * 100) / 100;
            return {
                source_doctype: is_po ? "Purchase Order" : "Purchase Receipt",
                supplier: it.supplier || default_supplier,
                pri_name: is_po ? "" : (it.pri_name || it.name || ""),
                pr_name: is_po ? "" : (it.pr_name || it.parent || ""),
                poi_name: is_po ? (it.poi_name || it.name || "") : "",
                po_name: is_po ? (it.po_name || it.parent || "") : (it.purchase_order || ""),
                item_code: it.item_code || "",
                item_name: it.item_name || "",
                spec: it.spec || it.custom_spec_model || it.custom_guige_xinghao || "",
                qty: q,
                this_qty: q,
                rate: r,
                amount: a,
                tax_rate: tx_pct,
                tax_amount: tx_amt,
                total_amount: tot,
                description: it.remarks || it.description || "",
            };
        });

        const recalculate_row_state = (r) => {
            if (r._preserve_exact) {
                return;
            }
            const qty = flt(r.qty) || 0.0;
            const rate = flt(r.rate) || 0.0;
            r.amount = Math.round(qty * rate * 100) / 100;
            const tax_pct = flt(r.tax_rate) || 0.0;
            r.tax_amount = Math.round(r.amount * (tax_pct / 100.0) * 100) / 100;
            r.total_amount = Math.round((r.amount + r.tax_amount) * 100) / 100;
        };

        const update_bottom_summary = ($wrapper) => {
            let total_qty = 0;
            let total_amt = 0;
            let total_tax = 0;
            let grand_total = 0;
            $wrapper.find("#picker-modal-item-tbody tr").each(function () {
                const q = flt($(this).find(".modal-input-qty").val()) || 0;
                const a = flt($(this).find(".modal-input-amount").val()) || 0;
                const tx = flt($(this).find(".modal-input-tax-amount").val()) || 0;
                const tot = flt($(this).find(".modal-input-total-amount").val()) || 0;
                total_qty += q;
                total_amt += a;
                total_tax += tx;
                grand_total += tot;
            });
            $wrapper.find("#modal-sum-qty").text(total_qty.toFixed(2));
            $wrapper.find("#modal-sum-amt").text(this.fmt_money(total_amt));
            $wrapper.find("#modal-sum-tax").text(this.fmt_money(total_tax));
            $wrapper.find("#modal-sum-total").text(this.fmt_money(grand_total));
            if (typeof refreshTiBarFn === "function") {
                refreshTiBarFn(grand_total);
            }
        };

        const recalculate_and_sync_row = ($tr, field_changed, $wrapper) => {
            const idx = parseInt($tr.attr("data-idx"));
            const $qty = $tr.find(".modal-input-qty");
            const $rate = $tr.find(".modal-input-rate");
            const $amount = $tr.find(".modal-input-amount");
            const $tax_rate = $tr.find(".modal-input-tax-rate");
            const $tax_amount = $tr.find(".modal-input-tax-amount");
            const $total_amount = $tr.find(".modal-input-total-amount");

            let qty = flt($qty.val()) || 0.0;
            let rate = flt($rate.val()) || 0.0;
            let amount = flt($amount.val()) || 0.0;
            let tax_rate = flt($tax_rate.val()) || 0.0;
            let tax_amount = flt($tax_amount.val()) || 0.0;
            let total_amount = flt($total_amount.val()) || 0.0;

            if (field_changed === "qty" || field_changed === "rate") {
                amount = Math.round(qty * rate * 100) / 100;
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_rate") {
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "amount") {
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(self.fmt_rate_val(rate));
                }
                tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $tax_amount.val(tax_amount.toFixed(2));
                $total_amount.val(total_amount.toFixed(2));
            } else if (field_changed === "tax_amount") {
                total_amount = Math.round((amount + tax_amount) * 100) / 100;
                $total_amount.val(total_amount.toFixed(2));
                if (amount > 0) {
                    tax_rate = Math.round((tax_amount / amount) * 10000) / 100;
                    $tax_rate.val(tax_rate);
                }
            } else if (field_changed === "total_amount") {
                amount = tax_rate > 0 ? Math.round((total_amount / (1 + tax_rate / 100.0)) * 100) / 100 : Math.round(total_amount * 100) / 100;
                tax_amount = Math.round((total_amount - amount) * 100) / 100;
                if (qty > 0) {
                    rate = flt(amount / qty, 9);
                    $rate.val(self.fmt_rate_val(rate));
                }
                $amount.val(amount.toFixed(2));
                $tax_amount.val(tax_amount.toFixed(2));
            }

            $rate.toggleClass("modal-input-rate-required", flt(rate) <= 0);

            if (rows_data[idx]) {
                rows_data[idx].qty = qty;
                rows_data[idx].this_qty = qty;
                rows_data[idx].rate = rate;
                rows_data[idx].amount = amount;
                rows_data[idx].tax_rate = tax_rate;
                rows_data[idx].tax_amount = tax_amount;
                rows_data[idx].total_amount = total_amount;
                rows_data[idx]._preserve_exact = false;
            }

            update_bottom_summary($wrapper);
        };

        const render_rows = (dialog) => {
            const $wrapper = dialog.get_field("items_html").$wrapper;
            const $tbody = $wrapper.find("#picker-modal-item-tbody");
            $tbody.empty();

            const is_no_inv_mode = dialog && dialog.get_value && dialog.get_value("invoice_type") === "无发票";
            rows_data.forEach((r, idx) => {
                if (is_no_inv_mode) {
                    r.tax_rate = 0;
                    r.tax_amount = 0;
                    r.total_amount = r.amount;
                }
                recalculate_row_state(r);
                const tr = `
                    <tr data-idx="${idx}">
                        <td class="picker-modal-cell-center">${idx + 1}</td>
                        <td>
                            <input type="text" class="modal-input-code modal-input-readonly" readonly tabindex="-1" placeholder="物料代码..." value="${frappe.utils.escape_html(r.item_code || '')}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-name modal-input-readonly" readonly tabindex="-1" placeholder="物料名称..." value="${frappe.utils.escape_html(r.item_name || '')}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-spec modal-input-readonly" readonly tabindex="-1" placeholder="规格..." value="${frappe.utils.escape_html(r.spec || '')}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0.0001" class="modal-input-qty" value="${r.qty}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-rate ${flt(r.rate) <= 0 ? 'modal-input-rate-required' : ''}" value="${self.fmt_rate_val(r.rate)}" ${flt(r.rate) <= 0 ? 'placeholder="必填单价*" title="采购订单当前单价为 0，开票时请录入实际不含税单价，提交后将自动反填 PO 单价"' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-amount" value="${flt(r.amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="number" step="any" min="0" max="100" class="modal-input-tax-rate ${is_no_inv_mode ? 'modal-input-disabled' : ''}" value="${r.tax_rate}" ${is_no_inv_mode ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-tax-amount ${is_no_inv_mode ? 'modal-input-disabled' : ''}" value="${flt(r.tax_amount).toFixed(2)}" ${is_no_inv_mode ? 'readonly disabled' : ''}>
                        </td>
                        <td>
                            <input type="number" step="any" min="0" class="modal-input-total-amount" value="${flt(r.total_amount).toFixed(2)}">
                        </td>
                        <td>
                            <input type="text" class="modal-input-remarks modal-input-readonly" readonly tabindex="-1" placeholder="备注说明..." value="${frappe.utils.escape_html(r.remarks || r.description || '')}">
                        </td>
                        <td class="picker-modal-cell-center">
                            <button type="button" class="ashan-btn-row-del picker-modal-del-btn" data-idx="${idx}">移除</button>
                        </td>
                    </tr>
                `;
                $tbody.append(tr);
            });

            update_bottom_summary($wrapper);
        };

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("新建采购发票 · 选单创建与明细核算"),
            size: "extra-large",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            onHide: () => {
                if (typeof cleanupTiInput === "function") cleanupTiInput();
            },
            fields: [
                {
                    fieldtype: "Select",
                    fieldname: "company",
                    label: __("所属公司"),
                    options: this.companies.join("\n"),
                    default: target_comp,
                    read_only: 1,
                },
                {
                    fieldtype: "Link",
                    options: "Supplier",
                    fieldname: "supplier",
                    label: __("供应商"),
                    default: default_supplier,
                    read_only: 1,
                },
                {
                    fieldtype: "Select",
                    fieldname: "invoice_type",
                    label: __("发票类型"),
                    options: ["专用发票", "普通发票", "无发票"].join("\n"),
                    default: "专用发票",
                    reqd: 1,
                    onchange: () => {
                        const invType = d.get_value("invoice_type");
                        const $billWrap = d.get_field("bill_no_html")?.$wrapper;
                        if (invType === "无发票") {
                            linked_ti = null;
                            if (typeof refreshTiBarFn === "function") refreshTiBarFn();
                            d.set_value("supplier", "无票供应商");
                            if ($billWrap && $billWrap.length) {
                                $billWrap.find("#pi-bill-no-input").val("").prop("readonly", true).prop("disabled", true);
                                $billWrap.find("#btn-pi-pick-ti, #btn-pi-upload-ti").prop("disabled", true);
                            }
                            d.set_value("bill_date", default_pr_date);
                            rows_data.forEach((r) => {
                                r.tax_rate = 0;
                                r.tax_amount = 0;
                                r.total_amount = r.amount;
                                r._preserve_exact = false;
                            });
                        } else {
                            d.set_value("supplier", default_supplier);
                            if ($billWrap && $billWrap.length) {
                                $billWrap.find("#pi-bill-no-input").prop("readonly", false).prop("disabled", false);
                                $billWrap.find("#btn-pi-pick-ti, #btn-pi-upload-ti").prop("disabled", false);
                            }
                            rows_data.forEach((r) => {
                                if (flt(r.tax_rate) === 0) {
                                    r.tax_rate = 13.0;
                                }
                                r._preserve_exact = false;
                            });
                        }
                        render_rows(d);
                    },
                },
                {
                    fieldtype: "Date",
                    fieldname: "bill_date",
                    label: __("账单 / 开票日期"),
                    default: window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today(),
                    reqd: 1,
                },
                {
                    fieldtype: "HTML",
                    fieldname: "bill_no_html",
                    options: `
                        <div class="ashan-po-form-group" id="pi-bill-no-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>发票号码 (无发票账单可留空)</strong></label>
                                <span class="ashan-ti-btn-row">
                                    <span id="pi-ti-upload-status" class="ashan-ti-upload-status"></span>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-pi-pick-ti">筛选/选择税局发票</button>
                                    <button type="button" class="ashan-btn-quick-create-link" id="btn-pi-upload-ti">上传发票</button>
                                    <input type="file" id="pi-ti-file-input" class="ashan-ti-hidden" accept=".pdf,.zip" multiple>
                                </span>
                            </div>
                            <div class="ashan-suggest-wrapper">
                                <input type="text" id="pi-bill-no-input" class="ashan-po-input" value="${frappe.utils.escape_html(bill_no_val)}" placeholder="输入发票尾号/中间号段即时联想，或右侧筛选/上传..." autocomplete="off">
                            </div>
                        </div>
                    `,
                },
                {
                    fieldtype: "HTML",
                    fieldname: "ti_bar_html",
                    options: `<div id="pi-ti-bar" class="ashan-ti-bar-host ashan-ti-hidden"></div>`,
                },
                {
                    fieldtype: "Section Break",
                    label: __("发票物料明细与税额核算 (可核对开票数量与税额)"),
                },
                {
                    fieldtype: "HTML",
                    fieldname: "items_html",
                    options: `
                        <div>
                            <div class="ashan-po-table-section">
                                <div class="ashan-po-table-wrap">
                                    <table class="ashan-po-item-table">
                                        <colgroup>
                                            <col class="col-w-seq">
                                            <col class="col-w-code">
                                            <col class="col-w-name">
                                            <col class="col-w-spec">
                                            <col class="col-w-qty">
                                            <col class="col-w-rate">
                                            <col class="col-w-amount">
                                            <col class="col-w-tax-rate">
                                            <col class="col-w-tax-amount">
                                            <col class="col-w-total">
                                            <col class="col-w-remarks">
                                            <col class="col-w-action">
                                        </colgroup>
                                        <thead>
                                            <tr>
                                                <th class="ashan-cell-center">#</th>
                                                <th>物料代码</th>
                                                <th>物料名称</th>
                                                <th>规格</th>
                                                <th class="ashan-cell-right col-required"><strong>开票数量</strong> <span class="ashan-req">*</span></th>
                                                <th class="ashan-cell-right col-required"><strong>价格</strong> <span class="ashan-req">*</span></th>
                                                <th class="ashan-cell-right">不含税金额</th>
                                                <th class="ashan-cell-center">税率 %</th>
                                                <th class="ashan-cell-right">税额</th>
                                                <th class="ashan-cell-right">总金额</th>
                                                <th>备注</th>
                                                <th class="ashan-cell-center">操作</th>
                                            </tr>
                                        </thead>
                                        <tbody id="picker-modal-item-tbody"></tbody>
                                        <tfoot>
                                            <tr>
                                                <td colspan="4" class="ashan-cell-center">合计汇总</td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="modal-sum-qty">0.00</span></td>
                                                <td></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-amt">¥ 0.00</span></td>
                                                <td></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-tax">¥ 0.00</span></td>
                                                <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="modal-sum-total">¥ 0.00</span></td>
                                                <td></td>
                                                <td></td>
                                            </tr>
                                        </tfoot>
                                    </table>
                                </div>
                            </div>
                        </div>
                    `,
                },
            ],
            primary_action_label: __("立即生成并正式提交采购发票"),
            primary_action: async () => {
                const raw_values = d.get_values() || {};
                const required_fields = [{ fieldname: "bill_date", label: "账单 / 开票日期" }];
                const vals = this.validate_and_get_dialog_values(d, required_fields);
                if (!vals) return;

                const $billWrap = d.get_field("bill_no_html").$wrapper;
                const $billInput = $billWrap.find("#pi-bill-no-input");
                const billNo = ($billInput.val() || "").trim();
                const isNoInv = raw_values.invoice_type === "无发票";
                if (!isNoInv && !billNo) {
                    $billWrap.find("#pi-bill-no-group").addClass("ashan-field-flash-error");
                    setTimeout(() => $billWrap.find("#pi-bill-no-group").removeClass("ashan-field-flash-error"), 2600);
                    $billInput.focus();
                    frappe.msgprint(__("请填写或选择发票号码（无发票请选择“无发票”类型）。"));
                    return;
                }
                vals.bill_no = isNoInv ? "" : billNo;

                const valid_items = rows_data.filter((r) => (r.item_code || "").trim().length > 0);
                if (!valid_items.length) {
                    frappe.msgprint(__("请至少保留一行有效的物料代码。"));
                    return;
                }

                const distinct_suppliers = Array.from(new Set(valid_items.map((r) => (r.supplier || "").trim()).filter(Boolean)));
                if (!isNoInv && distinct_suppliers.length > 1) {
                    frappe.msgprint(__("专用发票 / 普通发票不能将多个不同供应商合并到同一张发票中（当前选中了：{0}）。请分开勾选或选择「无发票」。", [distinct_suppliers.join("、")]));
                    return;
                }

                for (let i = 0; i < valid_items.length; i++) {
                    const item = valid_items[i];
                    const item_qty = flt(item.qty || item.this_qty);
                    if (item_qty > 0) {
                        if (flt(item.rate) <= 0 || flt(item.amount) <= 0) {
                            frappe.msgprint(__("第 {0} 行物料 [{1}] 的开票数量大于0时，单价与金额必须大于0，不可为0！", [i + 1, item.item_code]));
                            return;
                        }
                    }
                }

                if (!isNoInv && tiPicker) {
                    const dialogTotal = valid_items.reduce((s, r) => s + flt(r.total_amount), 0);
                    const ok = await tiPicker.verifyBeforeSubmit({
                        billNo: vals.bill_no,
                        linkedTi: linked_ti,
                        dialogTotal,
                        dialogSupplier: d.get_value("supplier") || default_supplier,
                    });
                    if (!ok) return;
                }

                const items_payload = valid_items.map((r) => ({
                    source_doctype: r.source_doctype,
                    pri_name: r.pri_name || "",
                    pr_name: r.pr_name || "",
                    poi_name: r.poi_name || "",
                    po_name: r.po_name || "",
                    item_code: r.item_code,
                    item_name: r.item_name,
                    spec: r.spec,
                    qty: r.qty,
                    this_qty: r.qty,
                    rate: r.rate,
                    amount: r.amount,
                    tax_rate: r.tax_rate,
                    tax_amount: r.tax_amount,
                    total_amount: r.total_amount,
                }));

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_purchase_invoices_from_pr_items",
                        args: {
                            company: target_comp,
                            selected_items: items_payload,
                            bill_no: vals.bill_no,
                            bill_date: vals.bill_date,
                            invoice_type: vals.invoice_type || "专用发票",
                            no_invoice_supplier: vals.invoice_type === "无发票" ? 1 : 0,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        if (typeof cleanupTiInput === "function") cleanupTiInput();
                        const invoice_names = (res.message.invoices || []).map((i) => i.name).filter(Boolean);
                        const first_pi = invoice_names[0];
                        frappe.show_alert({
                            message: __("成功生成并正式提交采购发票 <b>{0}</b>{1}", [
                                first_pi || "",
                                invoice_names.length > 1 ? ` 等 ${invoice_names.length} 张单据` : "",
                            ]),
                            indicator: "green",
                        }, 6);
                        self.refresh_all();
                        if (first_pi) {
                            self.show_doc_detail_modal("Purchase Invoice", first_pi);
                        } else {
                            d.hide();
                        }
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("生成采购发票失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            if (typeof cleanupTiInput === "function") cleanupTiInput();
            d.hide();
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();

        const $wrap = d.get_field("items_html").$wrapper;
        const $billWrap = d.get_field("bill_no_html").$wrapper;
        const $billInput = $billWrap.find("#pi-bill-no-input");
        const $tiBarHost = d.get_field("ti_bar_html").$wrapper.find("#pi-ti-bar");

        tiPicker = new AshanUI.TaxInvoicePicker({
            company: target_comp,
            supplier: default_supplier,
        });
        tiPicker.preload();

        refreshTiBarFn = (overrideTotal) => {
            const dialogTotal = overrideTotal !== undefined
                ? flt(overrideTotal, 2)
                : rows_data.reduce((s, r) => s + flt(r.total_amount), 0);
            tiPicker.renderComparisonBar($tiBarHost, linked_ti, {
                dialogTotal,
                dialogSupplier: d.get_value("supplier") || default_supplier,
                showRecalc: true,
                onRecalc: () => {
                    if (!linked_ti) return;
                    if (self.reconcile_rows_with_tax_invoice(rows_data, linked_ti, tiPicker, { mode: "tax_invoice" })) {
                        user_modified_tax_rate = false;
                        render_rows(d);
                        rows_data.forEach((r) => { r._preserve_exact = false; });
                    }
                },
                onDetach: () => {
                    linked_ti = null;
                    refreshTiBarFn();
                },
            });
        };

        const applyTaxDocToDialog = (taxDoc) => {
            if (!taxDoc) return;
            linked_ti = taxDoc;
            $billInput.val(taxDoc.invoice_no || "");
            const mappedType = tiPicker.mapInvoiceType(taxDoc.invoice_type);
            if (d.get_value("invoice_type") === "无发票") {
                d.set_value("supplier", default_supplier);
                $billInput.prop("readonly", false).prop("disabled", false);
                $billWrap.find("#btn-pi-pick-ti, #btn-pi-upload-ti").prop("disabled", false);
            }
            d.set_value("invoice_type", mappedType);
            if (taxDoc.issue_date) {
                d.set_value("bill_date", String(taxDoc.issue_date).slice(0, 10));
            }
            if (!user_modified_tax_rate) {
                self.reconcile_rows_with_tax_invoice(rows_data, taxDoc, tiPicker, { mode: "tax_invoice" });
            }
            render_rows(d);
            rows_data.forEach((r) => { r._preserve_exact = false; });
            frappe.show_alert({
                message: __("已关联税局发票【{0}】（{1}）", [
                    taxDoc.invoice_no,
                    AshanUI.formatMoney ? AshanUI.formatMoney(flt(taxDoc.payable_total || 0)) : flt(taxDoc.payable_total || 0).toFixed(2),
                ]),
                indicator: "green",
            }, 4);
        };

        cleanupTiInput = tiPicker.wireInput($billInput, {
            isDisabled: () => d.get_value("invoice_type") === "无发票",
            onManualChange: (val) => {
                if (linked_ti && val !== String(linked_ti.invoice_no || "").trim()) {
                    linked_ti = null;
                    refreshTiBarFn();
                }
            },
            onSelect: applyTaxDocToDialog,
        });

        $billWrap.on("click", "#btn-pi-pick-ti", () => {
            if (d.get_value("invoice_type") === "无发票") return;
            tiPicker.openPickerModal({ onSelect: applyTaxDocToDialog });
        });

        $billWrap.on("click", "#btn-pi-upload-ti", () => {
            if (d.get_value("invoice_type") === "无发票") return;
            $billWrap.find("#pi-ti-file-input").val("").trigger("click");
        });

        $billWrap.on("change", "#pi-ti-file-input", function () {
            if (this.files && this.files.length) {
                tiPicker.handleUpload(this.files, {
                    $status: $billWrap.find("#pi-ti-upload-status"),
                    onSelect: applyTaxDocToDialog,
                });
            }
        });

        render_rows(d);

        $wrap.on("click", ".picker-modal-del-btn", function () {
            const idx = parseInt($(this).attr("data-idx"));
            rows_data.splice(idx, 1);
            if (!rows_data.length) rows_data.push({ item_code: "", item_name: "", spec: "", qty: 1.0, rate: 0.0, amount: 0.0, tax_rate: 13.0, tax_amount: 0.0, total_amount: 0.0, description: "" });
            render_rows(d);
        });

        $wrap.on("input change", ".modal-input-qty", function () {
            recalculate_and_sync_row($(this).closest("tr"), "qty", $wrap);
        });
        $wrap.on("input change", ".modal-input-rate", function () {
            recalculate_and_sync_row($(this).closest("tr"), "rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-tax-rate", function () {
            user_modified_tax_rate = true;
            recalculate_and_sync_row($(this).closest("tr"), "tax_rate", $wrap);
        });
        $wrap.on("input change", ".modal-input-tax-amount", function () {
            user_modified_tax_rate = true;
            recalculate_and_sync_row($(this).closest("tr"), "tax_amount", $wrap);
        });
        $wrap.on("input change", ".modal-input-total-amount", function () {
            recalculate_and_sync_row($(this).closest("tr"), "total_amount", $wrap);
        });
    }

    async hydrate_rr_selection_quota(selected_items, target_comp) {
        // 单据详情抽屉的「生成整算单」快捷入口只带单据主字段，缺 net_available_amount /
        // occupied_amount / invoice_type。这三项缺失会被前端兜底成 0，导致「剩余可用」显示 0.00，
        // 本次金额的 max 也是 0，整算单永远提交不了。这里统一按服务端权威额度补齐。
        const pi_names = Array.from(new Set(selected_items.map((item) => item && item.pi_name).filter(Boolean)));
        if (!pi_names.length) return selected_items;
        let cards = [];
        try {
            const response = await frappe.call({
                method: "ashan_cn_procurement.services.reimbursement_picker_service.get_purchase_invoice_cards_for_settlement",
                args: { company: target_comp, purchase_invoice_names: pi_names },
                freeze: true,
            });
            cards = (response.message && response.message.cards) || [];
        } catch (e) {
            frappe.msgprint(
                (e && e.message) || __("读取采购发票剩余额度失败，请回到「待整算」列表勾选后再生成整算单。"),
            );
            return null;
        }
        const card_by_pi = {};
        cards.forEach((card) => {
            if (card && card.source_pi) card_by_pi[card.source_pi] = card;
        });
        return selected_items.map((item) => {
            const card = card_by_pi[item && item.pi_name];
            if (!card) return item;
            const available = flt(card.available_amount, 2);
            return {
                ...item,
                company: item.company || card.company,
                supplier: item.supplier || card.supplier,
                bill_no: item.bill_no || card.invoice_no,
                bill_date: item.bill_date || card.invoice_date,
                posting_date: item.posting_date || card.invoice_date,
                grand_total: flt(card.grand_total, 2),
                invoice_grand_total: flt(card.tax_invoice_total, 2) || flt(card.grand_total, 2),
                occupied_amount: flt(card.occupied_amount, 2),
                net_available_amount: available,
                this_amount: available,
                invoice_type: card.invoice_type || item.invoice_type,
            };
        });
    }

    async open_create_rr_from_pi_dialog(selected_items, target_comp, source_doc = null) {
        const self = this;
        if (selected_items.some((item) => item && item.net_available_amount === undefined)) {
            selected_items = await this.hydrate_rr_selection_quota(selected_items, target_comp);
            if (!selected_items) return;
        }
        const applicant_val = this.$body.find("#picker-opt-applicant").val() || "";
        const invoice_names = Array.from(new Set(selected_items.map((item) => item.pi_name).filter(Boolean)));
        const invoice_item_names = Array.from(new Set(selected_items.map((item) => item.pii_name).filter(Boolean)));
        const is_item_selection = invoice_item_names.length > 0;
        const esc = frappe.utils.escape_html;
        const total_claim = selected_items.reduce(
            (sum, item) => sum + flt(item.this_amount || item.net_available_amount || item.outstanding_amount),
            0,
        );
        const settlement_rows = selected_items.map((item, index) => {
            const source_amount = flt(item.this_amount || item.net_available_amount || item.outstanding_amount, 2);
            const invoice_total = item.invoice_grand_total || item.grand_total || item.amount || 0;
            const occupied_amt = flt(item.occupied_amount || 0, 2);
            const invoice_type = item.invoice_type || "普通发票";
            const invoice_label = invoice_type === "无发票" ? "无发票账单" : invoice_type;
            const rowKey = item.pii_name || item.pi_name;
            return `
                <tr>
                    <td class="picker-modal-cell-center">${index + 1}</td>
                    <td><strong>${esc(item.pi_name || "-")}</strong>${item.bill_no ? ` <span class="ashan-text-muted">(${esc(item.bill_no)})</span>` : ""}</td>
                    <td>${esc(item.supplier || "-")}</td>
                    <td>${esc(invoice_label)}</td>
                    <td>${item.bill_date || item.posting_date || "-"}</td>
                    <td class="picker-money-cell">${this.fmt_money(invoice_total)}</td>
                    <td class="picker-money-cell">${this.fmt_money(occupied_amt)}</td>
                    <td class="picker-money-cell">${this.fmt_money(source_amount)}</td>
                    <td class="picker-money-cell cell-row-amt">
                        <input type="number" class="ashan-quota-split-input picker-rr-split-input" data-key="${esc(rowKey)}" data-max="${source_amount.toFixed(2)}" value="${source_amount.toFixed(2)}" min="0.01" max="${source_amount.toFixed(2)}" step="0.01" />
                    </td>
                </tr>
            `;
        }).join("");

        let cachedPayees = [];
        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("新建整算单 · 报销/直接支出确认"),
            size: "extra-large",
            static: true,
            onBack: source_doc ? () => self.show_doc_detail_modal(source_doc.doctype, source_doc.name) : undefined,
            fields: [
                {
                    fieldtype: "Select",
                    fieldname: "company",
                    label: __("所属公司"),
                    options: this.companies.join("\n"),
                    default: target_comp,
                    read_only: 1,
                },
                {
                    fieldtype: "Select",
                    fieldname: "settlement_method",
                    label: __("支出方式"),
                    options: ["报销", "现金", "电汇"].join("\n"),
                    default: "电汇",
                    reqd: 1,
                },
                {
                    fieldtype: "HTML",
                    fieldname: "reimbursement_payee_selector_html",
                    options: `
                        <div class="ashan-po-form-group ashan-hidden" id="picker-rr-payee-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>报销人</strong> <span class="ashan-req">*</span></label>
                                <button type="button" class="ashan-btn-quick-create-link" id="picker-rr-manage-payees-btn">报销人管理</button>
                            </div>
                            <div class="ashan-suggest-wrapper ashan-payee-suggest-wrap">
                                <input type="text" id="picker-rr-payee-input" class="ashan-po-input" placeholder="搜索或选择报销人（支持快捷新增）..." autocomplete="off" />
                            </div>
                        </div>
                    `,
                },
                {
                    fieldtype: "Data",
                    fieldname: "purpose",
                    label: __("整算事由"),
                    default: `采购发票整算 (${invoice_names.length} 张发票${is_item_selection ? "，按已选明细" : ""})`,
                    reqd: 1,
                },
                {
                    fieldtype: "Date",
                    fieldname: "posting_date",
                    label: __("单据日期"),
                    default: window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today(),
                    reqd: 1,
                },
                ...(frappe.boot && frappe.boot.ashan_can_manage_bill_folding ? [
                    {
                        fieldtype: "Check",
                        fieldname: "collapse_in_bill",
                        label: __("账单折叠（在祺富与吉众账单中不展开明细，仅展示整算标题）"),
                        default: 0,
                    },
                ] : []),
                {
                    fieldtype: "Section Break",
                    label: __("关联采购发票与本次分摊额度"),
                },
                {
                    fieldtype: "HTML",
                    fieldname: "invoices_html",
                    options: `
                        <div class="picker-modal-item-table-wrap">
                            <table class="picker-modal-item-table picker-table-invoices">
                                <thead>
                                    <tr>
                                        <th>#</th>
                                        <th>采购发票号</th>
                                        <th>供应商</th>
                                        <th>账单类型</th>
                                        <th>账单日期</th>
                                        <th>发票总额</th>
                                        <th>已占额度</th>
                                        <th>剩余可用</th>
                                        <th id="picker-rr-method-col-header">本次电汇金额</th>
                                    </tr>
                                </thead>
                                <tbody>${settlement_rows}</tbody>
                            </table>
                        </div>
                        <div class="picker-modal-summary-bar">
                            <span>合计汇总:</span>
                            <div class="picker-modal-summary-items">
                                <span>发票数: <strong class="picker-summary-highlight">${invoice_names.length} 张</strong></span>
                                <span><span id="picker-rr-method-amt-label">本次电汇总额</span>: <strong class="picker-summary-highlight" id="picker-rr-split-total">${this.fmt_money(total_claim)}</strong></span>
                            </div>
                        </div>
                    `,
                },
            ],
            primary_action_label: __("生成并正式提交整算单"),
            primary_action: async () => {
                const values = this.validate_and_get_dialog_values(d, [
                    { fieldname: "settlement_method", label: "支出方式" },
                    { fieldname: "purpose", label: "整算事由" },
                    { fieldname: "posting_date", label: "单据日期" },
                ]);
                if (!values) return;

                const isPayeeMode = values.settlement_method === "报销";
                const rawPayeeText = payeeSelector ? payeeSelector.getRawText() : "";
                const payeeVal = isPayeeMode && payeeSelector ? payeeSelector.getValue() : "";
                if (isPayeeMode) {
                    if (!rawPayeeText) {
                        frappe.msgprint(__("选择「报销」时请先选择已保存的报销人（可在输入框下拉底部快捷新增）。"));
                        return;
                    }
                    if (!payeeVal) {
                        frappe.msgprint(__("报销人【{0}】尚未保存到名录，请点击下拉底部「+ 新增报销人「{0}」」新增后再提交。", [rawPayeeText]));
                        return;
                    }
                }

                const requestedAmounts = {};
                let invalidInput = false;
                d.$wrapper.find(".picker-rr-split-input").each(function () {
                    const key = String($(this).attr("data-key") || "");
                    const maxVal = flt($(this).attr("data-max") || 0);
                    const val = flt($(this).val());
                    if (!val || val <= 0 || val > maxVal + 0.01) {
                        invalidInput = true;
                        frappe.msgprint(__("请填写有效的本次金额（须大于 0 且不超过剩余可用额度 {0}）。", [self.fmt_money(maxVal)]));
                        return false;
                    }
                    if (key) requestedAmounts[key] = flt(val, 2);
                });
                if (invalidInput) return;

                const collapseInBill = (frappe.boot && frappe.boot.ashan_can_manage_bill_folding && d.get_value("collapse_in_bill")) ? 1 : 0;
                const foldRemark = "";

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const response = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_reimbursement_from_invoices",
                        args: {
                            company: target_comp,
                            selected_invoices: invoice_names,
                            selected_invoice_items: is_item_selection ? invoice_item_names : [],
                            requested_amounts: requestedAmounts,
                            settlement_method: values.settlement_method,
                            reimbursement_payee: payeeVal,
                            applicant: applicant_val,
                            purpose: values.purpose,
                            posting_date: values.posting_date,
                            collapse_in_bill: collapseInBill,
                            fold_remark: foldRemark,
                        },
                    });
                    if (response?.message?.success) {
                        const settlement_name = response.message.reimbursement_name;
                        frappe.show_alert({
                            message: __("成功生成整算单 <b>{0}</b>，支出方式：{1}", [
                                settlement_name,
                                response.message.settlement_method || values.settlement_method,
                            ]),
                            indicator: "green",
                        }, 6);
                        self.refresh_all();
                        if (settlement_name) {
                            self.show_doc_detail_modal("Reimbursement Request", settlement_name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (error) {
                    const handled = window.AshanUI && typeof AshanUI.tryShowQuotaErrorModal === "function"
                        ? AshanUI.tryShowQuotaErrorModal(error, {
                            pi_name: invoice_names[0] || "",
                            onOpenDoc: (dt, nm) => self.show_doc_detail_modal(dt, nm),
                        })
                        : false;
                    if (!handled) {
                        frappe.msgprint(error.message || __("生成整算单失败"));
                    }
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("关闭"));
        d.set_secondary_action(() => d.hide());
        d.$wrapper.addClass("picker-create-mr-modal");
        let payeeSelector = null;
        d.show();
        payeeSelector = AshanUI.mountReimbursementPayeeSelector({
            $input: d.$wrapper.find("#picker-rr-payee-input"),
            getPayees: () => cachedPayees,
            setPayees: (list) => {
                cachedPayees = Array.isArray(list) ? list : [];
            },
            initialValue: "",
        });

        const syncPayeeSelectOptions = (list, selectedName = null) => {
            cachedPayees = Array.isArray(list) ? list : [];
            if (payeeSelector) {
                payeeSelector.setPayees(cachedPayees);
                if (selectedName !== null) {
                    payeeSelector.setValue(selectedName);
                }
            }
        };

        frappe.call({
            method: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_payees",
            args: { txt: "", limit: 200 },
        }).then((r) => {
            syncPayeeSelectOptions((r && r.message) || []);
        }).catch(() => {});

        d.$wrapper.on("click", "#picker-rr-manage-payees-btn", () => {
            AshanUI.openReimbursementPayeeManagerDialog({
                initialPayees: cachedPayees,
                onChanged: (list) => syncPayeeSelectOptions(list),
                onSelect: (nm) => syncPayeeSelectOptions(cachedPayees, nm),
            });
        });

        const syncMethodLabels = () => {
            const m = d.get_value("settlement_method") || "电汇";
            const isPayeeMode = m === "报销";
            const word = isPayeeMode ? "报销" : (m === "现金" ? "现金" : "电汇");
            d.$wrapper.find("#picker-rr-method-col-header").text(`本次${word}金额`);
            d.$wrapper.find("#picker-rr-method-amt-label").text(`本次${word}总额`);
            d.$wrapper.find("#picker-rr-payee-group").toggleClass("ashan-hidden", !isPayeeMode);
            if (!isPayeeMode && payeeSelector) {
                payeeSelector.setValue("");
            }
        };
        d.$wrapper.on("change", 'select[data-fieldname="settlement_method"]', syncMethodLabels);
        d.$wrapper.on("input change", ".picker-rr-split-input", () => {
            let sum = 0;
            d.$wrapper.find(".picker-rr-split-input").each(function () {
                sum += flt($(this).val());
            });
            d.$wrapper.find("#picker-rr-split-total").text(self.fmt_money(sum));
        });
        syncMethodLabels();
    }

    async open_rr_payment_dialog(selected_items, target_comp) {
        const self = this;
        const rrs = selected_items.filter((i) => i.rr_name);
        if (!rrs.length) return;

        const rowsHtml = rrs.map((r) => `
            <tr data-rr="${frappe.utils.escape_html(r.rr_name)}">
                <td>${frappe.utils.escape_html(r.rr_name)}</td>
                <td>${r.posting_date || "-"}</td>
                <td>${frappe.utils.escape_html(r.supplier || "-")}</td>
                <td class="ashan-text-right">${self.fmt_money(r.grand_total)}</td>
                <td class="ashan-text-right">${self.fmt_money(r.outstanding_amount)}</td>
                <td><input type="number" class="picker-rr-pay-input" data-rr="${frappe.utils.escape_html(r.rr_name)}" value="${r.outstanding_amount}" min="0.01" max="${r.outstanding_amount}" step="0.01"></td>
            </tr>`).join("");

        const d = new frappe.ui.Dialog({
            title: __("按整算单付款"),
            size: "large",
            fields: [
                {
                    fieldtype: "Link",
                    fieldname: "paid_from",
                    label: __("付款账户"),
                    options: "Account",
                    reqd: 1,
                    get_query: () => ({
                        filters: {
                            company: target_comp,
                            is_group: 0,
                            account_type: ["in", ["Cash", "Bank"]],
                            disabled: 0,
                        },
                    }),
                },
                { fieldtype: "Date", fieldname: "posting_date", label: __("付款日期"), default: frappe.datetime.get_today(), reqd: 1 },
                { fieldtype: "Small Text", fieldname: "remarks", label: __("付款备注（可选）") },
                {
                    fieldtype: "HTML",
                    fieldname: "rr_table",
                    options: `<div class="picker-doc-table-box"><table class="picker-doc-modal-table">
                        <thead><tr><th>整算单</th><th>单据日期</th><th>供应商</th><th class="ashan-text-right">单据总额</th><th class="ashan-text-right">待付</th><th class="ashan-text-right">本次付款</th></tr></thead>
                        <tbody>${rowsHtml}</tbody></table>
                        <p class="ashan-cell-muted picker-rr-modal-note">说明：一张整算单生成一张付款单（跨供应商时按供应商拆成多张，同一供应商的多张发票进同一张凭证核销）。</p>
                        </div>`,
                },
            ],
            primary_action_label: __("生成付款单"),
            primary_action: async (vals) => {
                const payload = [];
                let total = 0;
                d.$wrapper.find(".picker-rr-pay-input").each(function () {
                    const rr = $(this).attr("data-rr");
                    const amt = flt($(this).val());
                    if (amt > 0) {
                        payload.push({ rr_name: rr, paid_amount: amt });
                        total += amt;
                    }
                });
                if (!payload.length) {
                    frappe.msgprint(__("本次付款总额必须大于 0 元。"));
                    return;
                }
                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                const created = [];
                try {
                    for (const p of payload) {
                        const res = await frappe.call({
                            method: "ashan_cn_procurement.services.reimbursement_picker_service.create_reimbursement_payment_entry",
                            args: {
                                rr_name: p.rr_name,
                                paid_amount: p.paid_amount,
                                paid_from_account: vals.paid_from,
                                posting_date: vals.posting_date,
                                remarks: vals.remarks,
                            },
                        });
                        if (res && res.message && res.message.success) {
                            (res.message.pe_names || []).forEach((n) => created.push(n));
                        }
                    }
                    frappe.show_alert({
                        message: __("已按整算单生成付款单：{0} 张（{1}）", [created.length, created.join("、")]),
                        indicator: "green",
                    }, 8);
                    d.hide();
                    self.refresh_all();
                } catch (e) {
                    frappe.msgprint(e.message || __("生成付款单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });
        d.show();
    }

    async open_create_payment_entry_dialog(selected_items, target_comp) {
        const self = this;
        const inv_names = Array.from(new Set(selected_items.map((i) => i.pi_name).filter(Boolean)));
        if (!inv_names.length) return;

        const first_sup = selected_items[0].supplier || "";
        const multi_sups = Array.from(new Set(selected_items.map((i) => i.supplier).filter(Boolean)));
        if (multi_sups.length > 1) {
            frappe.msgprint({
                title: __("供应商不一致"),
                indicator: "orange",
                message: __("单笔对公电汇付款单仅支持同一供应商的发票合并结算。<br><br>您勾选的发票包含以下 {0} 个不同供应商：<br>{1}<br><br>请按同一供应商分别勾选并生成付款单。", [multi_sups.length, multi_sups.map(s => `• <strong>${frappe.utils.escape_html(s)}</strong>`).join("<br>")])
            });
            return;
        }

        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("新建对公电汇付款单 · 银行转账与发票核销"),
                subtitle: __("正在加载公司银行与供应商信息..."),
                loading: true,
                static: true,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("新建对公电汇付款单 · 银行转账与发票核销"),
                subtitle: __("正在加载公司银行与供应商信息..."),
                loading: true,
                static: true,
                hideFooter: true,
            });

        let payment_accounts = [];
        let supplier_bank = {};

        try {
            const acc_res = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_company_payment_accounts",
                args: { company: target_comp }
            });
            payment_accounts = (acc_res && acc_res.message) || [];

            const sup_res = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_supplier_bank_details",
                args: { supplier: first_sup, company: target_comp }
            });
            supplier_bank = (sup_res && sup_res.message) || {};
        } catch (e) {
            console.error(e);
        }
        if (!ws.isCurrentSeq(opened.seq)) return;

        const account_options = payment_accounts.map(a => ({
            label: `${a.account_name} (${a.name})`,
            value: a.name
        }));

        let total_pay_sum = 0;
        let rows_html = selected_items.map((it, idx) => {
            const out_amt = flt(it.outstanding_amount || it.net_available_amount || it.grand_total);
            const this_pay = flt(it.this_amount !== undefined ? it.this_amount : out_amt);
            total_pay_sum += this_pay;

            return `
                <tr data-name="${frappe.utils.escape_html(it.pi_name)}">
                    <td class="picker-modal-cell-center">${idx + 1}</td>
                    <td><strong>${frappe.utils.escape_html(it.pi_name)}</strong></td>
                    <td><span class="ashan-tag-badge ashan-tag-blue">${frappe.utils.escape_html(it.bill_no || '-')}</span></td>
                    <td>${it.bill_date || it.posting_date || "-"}</td>
                    <td class="picker-money-cell">${this.fmt_money(it.grand_total)}</td>
                    <td class="picker-money-cell">${this.fmt_money(out_amt)}</td>
                    <td class="picker-money-cell">
                        <input type="number" class="modal-input-pay-amt" data-pi="${frappe.utils.escape_html(it.pi_name)}" value="${this_pay.toFixed(2)}" min="0.01" max="${out_amt}" step="0.01">
                    </td>
                </tr>
            `;
        }).join("");

        const bank_info_html = supplier_bank.bank || supplier_bank.bank_account_no
            ? `<div class="ashan-callout-info"><strong>供应商开户行信息:</strong> ${frappe.utils.escape_html(supplier_bank.bank || '')} ｜ <strong>账号:</strong> <code>${frappe.utils.escape_html(supplier_bank.bank_account_no || '')}</code></div>`
            : `<div class="ashan-callout-warning">提示：该供应商档案中暂未配置银行开户账号信息，提交后可在付款凭证中核对。</div>`;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("新建对公电汇付款单 · 银行转账与发票核销"),
            size: "extra-large",
            static: true,
            fields: [
                {
                    fieldtype: "Select",
                    fieldname: "company",
                    label: __("所属公司"),
                    options: this.companies.join("\n"),
                    default: target_comp,
                    read_only: 1,
                },
                {
                    fieldtype: "Data",
                    fieldname: "supplier",
                    label: __("收款供应商"),
                    default: first_sup,
                    read_only: 1,
                },
                {
                    fieldtype: "Select",
                    fieldname: "paid_from",
                    label: __("付款银行账户"),
                    options: account_options.length ? account_options.map(o => o.value).join("\n") : "",
                    default: account_options.length ? account_options[0].value : "",
                    reqd: 1,
                },
                {
                    fieldtype: "Date",
                    fieldname: "posting_date",
                    label: __("付款日期"),
                    default: window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()),
                    reqd: 1,
                },
                {
                    fieldtype: "Data",
                    fieldname: "remarks",
                    label: __("电汇附言 / 用途备注"),
                    default: `采购发票对公电汇结算 (${inv_names.length}张发票)`,
                },
                {
                    fieldtype: "Section Break",
                    label: __("关联待付采购发票清单 (下级账单)"),
                },
                {
                    fieldtype: "HTML",
                    fieldname: "invoices_html",
                    options: `
                        <div>
                            ${bank_info_html}
                            <div class="picker-modal-item-table-wrap">
                                <table class="picker-modal-item-table picker-table-pay-invoices">
                                    <thead>
                                        <tr>
                                            <th>#</th>
                                            <th>采购发票号</th>
                                            <th>发票号码</th>
                                            <th>开票日期</th>
                                            <th>发票总额</th>
                                            <th>待付余额</th>
                                            <th>本次电汇金额</th>
                                        </tr>
                                    </thead>
                                    <tbody>${rows_html}</tbody>
                                </table>
                            </div>

                            <div class="picker-modal-summary-bar">
                                <span>合计汇总:</span>
                                <div class="picker-modal-summary-items">
                                    <span>结算发票: <strong class="picker-summary-highlight">${inv_names.length} 张</strong></span>
                                    <span>电汇总额: <strong class="picker-summary-highlight modal-pay-total">${this.fmt_money(total_pay_sum)}</strong></span>
                                </div>
                            </div>
                        </div>
                    `,
                },
            ],
            primary_action_label: __("立即生成并正式提交对公电汇付款单"),
            primary_action: async () => {
                const vals = this.validate_and_get_dialog_values(d, [
                    { fieldname: "paid_from", label: "付款银行账户" },
                    { fieldname: "posting_date", label: "付款日期" },
                ]);
                if (!vals) return;

                const invoices_payload = {};
                let calculated_total = 0;
                d.$wrapper.find(".modal-input-pay-amt").each(function () {
                    const pi = $(this).attr("data-pi");
                    const amt = flt($(this).val());
                    invoices_payload[pi] = amt;
                    calculated_total += amt;
                });

                if (calculated_total <= 0) {
                    frappe.msgprint(__("本次付款总额必须大于 0 元。"));
                    return;
                }

                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const res = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_wire_transfer_payment_from_invoices",
                        args: {
                            company: target_comp,
                            selected_invoices: inv_names,
                            paid_from_account: vals.paid_from,
                            posting_date: vals.posting_date,
                            remarks: vals.remarks,
                            invoices_payload: invoices_payload,
                        },
                    });
                    if (res && res.message && res.message.success) {
                        const pe_name = res.message.payment_entry_name;
                        frappe.show_alert({
                            message: __("成功生成并提交对公电汇付款单 <b>{0}</b>！", [pe_name]),
                            indicator: "green",
                        }, 6);
                        self.refresh_all();
                        if (pe_name) {
                            self.show_doc_detail_modal("Payment Entry", pe_name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (e) {
                    frappe.msgprint(e.message || __("生成电汇付款单失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });

        d.set_secondary_action_label(__("✕ 关闭"));
        d.set_secondary_action(() => {
            d.hide();
        });

        d.$wrapper.off("input.payAmt change.payAmt");
        d.$wrapper.on("input.payAmt change.payAmt", ".modal-input-pay-amt", function () {
            let sum = 0;
            d.$wrapper.find(".modal-input-pay-amt").each(function () {
                sum += flt($(this).val());
            });
            d.$wrapper.find(".modal-pay-total").text(self.fmt_money(sum));
        });

        d.$wrapper.addClass("picker-create-mr-modal");
        d.show();
    }

    async handle_document_deletion(doctype, name, parent_dialog) {
        frappe.dom.freeze(__("正在分析单据依赖与权限..."));
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.preview_document_cascade_deletion",
                args: { doctype: doctype, name: name },
            });
            frappe.dom.unfreeze();
            if (!r || !r.message) return;
            const preview = r.message;

            if (preview.has_downstream) {
                this.show_cascade_delete_dialog(preview, parent_dialog);
                return;
            }

            if (!preview.can_delete) {
                frappe.msgprint({
                    title: __("权限不足，无法删除"),
                    indicator: "red",
                    message: __("您缺少以下删除权限：<br><br>") + preview.missing_permissions.map(p => `• <strong>${frappe.utils.escape_html(p)}</strong>`).join("<br>")
                });
                return;
            }

            const isSubmittedDoc = Number(preview.target_doc?.docstatus || 0) >= 1;
            const delHint = isSubmittedDoc
                ? __("警告：该单据已提交，物理删除后系统将自动写入删除审计日志供追溯。")
                : __("警告：草稿删除后将无法恢复！");
            frappe.confirm(__("确定要删除单据 <strong>{0}</strong> ({1}) 吗？<br><br><span class='picker-danger-confirm-hint'>{2}</span>", [name, preview.target_doc.doctype_label, delHint]), async () => {
                await this.execute_document_deletion(doctype, name, false, parent_dialog);
            });
        } catch (e) {
            frappe.dom.unfreeze();
            frappe.msgprint(e.message || __("删除预检失败"));
        }
    }

    show_cascade_delete_dialog(preview, parent_dialog) {
        const downstreamItems = (preview.cascade_list || []).filter(
            (item) => !(item.doctype === preview.target_doc.doctype && item.name === preview.target_doc.name)
        );
        let tree_items_html = "";
        downstreamItems.forEach((item, idx) => {
            tree_items_html += `
                <li class="picker-cascade-tree-item">
                    <div>
                        <span>${idx + 1}. </span>
                        <strong>${frappe.utils.escape_html(item.doctype_label)}</strong>:
                        <span class="picker-cascade-item-code">${frappe.utils.escape_html(item.name)}</span>
                        <span class="picker-cascade-item-comp">(${frappe.utils.escape_html(item.company || '')})</span>
                    </div>
                    <div class="picker-cascade-tree-item-actions">
                        <span class="picker-cascade-item-status">${frappe.utils.escape_html(item.status_text || "")}</span>
                    </div>
                </li>
            `;
        });

        const block_dialog = new frappe.ui.Dialog({
            title: __("存在下级单据，禁止直接删除"),
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "cascade_html",
                    options: `
                        <div class="picker-cascade-box">
                            <div class="picker-cascade-warning-alert">
                                <strong>拦截提示：检测到单据【${frappe.utils.escape_html(preview.target_doc.name)}】已生成下级关联业务单据！</strong><br>
                                根据单据追踪与内控规范，存在下级单据时禁止直接删除上游单据。请先逐级处理或删除下级单据后再执行删除。
                            </div>
                            <div class="picker-cascade-target-heading">
                                以下 ${downstreamItems.length} 张下级关联单据正在阻塞删除：
                            </div>
                            <ul class="picker-cascade-tree-list">
                                ${tree_items_html}
                            </ul>
                        </div>
                    `,
                }
            ],
            primary_action_label: __("✕ 我知道了"),
            primary_action: () => {
                block_dialog.hide();
            }
        });

        block_dialog.show();
    }

    async execute_document_deletion(doctype, name, cascade, parent_dialog) {
        frappe.dom.freeze(__("正在执行安全删除..."));
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.delete_procurement_document",
                args: {
                    doctype: doctype,
                    name: name,
                    cascade: cascade ? 1 : 0
                }
            });
            frappe.dom.unfreeze();
            if (r && r.message && r.message.success) {
                frappe.show_alert({
                    message: r.message.message || __("删除成功"),
                    indicator: "green"
                }, 5);
                if (parent_dialog) {
                    parent_dialog.hide();
                }
                this.selected_map.clear();
                this.locked_company = null;
                this.update_company_lock_ui();
                await this.refresh_all();
            }
        } catch (e) {
            frappe.dom.unfreeze();
            frappe.msgprint(e.message || __("删除失败"));
        }
    }

    async batch_delete_selected() {
        const selected_items = Array.from(this.selected_map.values());
        if (!selected_items.length) {
            frappe.msgprint(__("请先勾选需要删除的单据/明细。"));
            return;
        }

        const stage = this.active_stage;
        const is_all_view = this.filters[stage]?.match_status === "all";
        let doctype = "Material Request";
        let docnames = new Set();

        if (stage === "item_to_mr") {
            doctype = "Material Request";
            selected_items.forEach(i => { if (i.mr_name || i.name) docnames.add(i.mr_name || i.name); });
        } else if (stage === "mr_to_po") {
            if (is_all_view) {
                doctype = "Purchase Order";
                selected_items.forEach(i => { if (i.po_name || i.name) docnames.add(i.po_name || i.name); });
            } else {
                doctype = "Material Request";
                selected_items.forEach(i => { if (i.mr_name || i.name) docnames.add(i.mr_name || i.name); });
            }
        } else if (stage === "po_to_pr") {
            if (is_all_view) {
                doctype = "Purchase Receipt";
                selected_items.forEach(i => { if (i.pr_name || i.name) docnames.add(i.pr_name || i.name); });
            } else {
                doctype = "Purchase Order";
                selected_items.forEach(i => { if (i.po_name || i.name) docnames.add(i.po_name || i.name); });
            }
        } else if (stage === "pr_to_pi") {
            if (is_all_view) {
                doctype = "Purchase Invoice";
                selected_items.forEach(i => { if (i.pi_name || i.name) docnames.add(i.pi_name || i.name); });
            } else {
                const selected_dts = new Set(selected_items.map(i => i.source_doctype === "Purchase Order" ? "Purchase Order" : "Purchase Receipt"));
                if (selected_dts.size > 1) {
                    frappe.msgprint(__("批量删除不能同时混合选中采购入库单与采购订单，请分开选择后重试。"));
                    return;
                }
                doctype = selected_dts.values().next().value || "Purchase Receipt";
                if (doctype === "Purchase Order") {
                    selected_items.forEach(i => { if (i.po_name || i.doc_name || i.name) docnames.add(i.po_name || i.doc_name || i.name); });
                } else {
                    selected_items.forEach(i => { if (i.pr_name || i.doc_name || i.name) docnames.add(i.pr_name || i.doc_name || i.name); });
                }
            }
        } else if (stage === "pi_to_rr") {
            if (is_all_view) {
                doctype = "Reimbursement Request";
                selected_items.forEach(i => { if (i.rr_name || i.name) docnames.add(i.rr_name || i.name); });
            } else {
                doctype = "Purchase Invoice";
                selected_items.forEach(i => { if (i.pi_name || i.name) docnames.add(i.pi_name || i.name); });
            }
        } else if (stage === "pi_to_pay") {
            doctype = (this.view_modes[stage] === "doc" && selected_items[0] && selected_items[0].pe_name) ? "Payment Entry" : "Purchase Invoice";
            selected_items.forEach(i => { if (i.pe_name || i.pi_name || i.name) docnames.add(i.pe_name || i.pi_name || i.name); });
        }

        const docname_list = Array.from(docnames);
        if (!docname_list.length) {
            frappe.msgprint(__("未找到可删除的单据编号。"));
            return;
        }

        if (docname_list.length === 1) {
            this.handle_document_deletion(doctype, docname_list[0]);
        } else {
            frappe.confirm(__("确定要删除勾选的 <strong>{0}</strong> 张单据吗？<br><br>{1}<br><br><span class='picker-danger-confirm-hint'>提示：仅无下级单据且当前账号拥有删除权限的单据可执行物理删除（已提交单据删除后自动留痕审计）；存在下级单据将被自动拦截。</span>", [docname_list.length, docname_list.map(n => `• ${frappe.utils.escape_html(n)}`).join("<br>")]), async () => {
                frappe.dom.freeze(__("正在核验依赖并执行安全删除..."));
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.batch_delete_procurement_documents",
                        args: { doctype: doctype, names: docname_list, cascade: 0 }
                    });
                    frappe.dom.unfreeze();
                    if (r && r.message) {
                        const res = r.message;
                        frappe.show_alert({
                            message: __("已原子化删除 {0} 张单据", [res.success_count]),
                            indicator: "green",
                        });
                        this.selected_map.clear();
                        this.locked_company = null;
                        this.update_company_lock_ui();
                        await this.refresh_all();
                    }
                } catch (e) {
                    frappe.dom.unfreeze();
                    frappe.msgprint({
                        title: __("批量删除已回滚"),
                        indicator: "red",
                        message: e.message || __("未删除任何单据。请检查单据状态、权限或下游依赖。")
                    });
                }
            });
        }
    }

    async batch_cancel_material_requests() {
        const selected_items = Array.from(this.selected_map.values());
        if (!selected_items.length) {
            frappe.msgprint(__("请先勾选需要撤单的物料申请。"));
            return;
        }

        const docnames = Array.from(new Set(selected_items.map(i => i.mr_name || i.name).filter(Boolean)));
        if (!docnames.length) {
            frappe.msgprint(__("未找到对应的采购申请单号。"));
            return;
        }

        const draft_docs = [];
        selected_items.forEach(i => {
            const nm = i.mr_name || i.name;
            if ((i.docstatus === 0 || i.status === "Draft") && !draft_docs.includes(nm)) {
                draft_docs.push(nm);
            }
        });

        if (draft_docs.length === docnames.length) {
            frappe.msgprint({
                title: __("无需撤单"),
                indicator: "orange",
                message: __("所选申请单均为【草稿】状态，尚未正式提交，无需撤单。<br><br>如需移除草稿，请直接点击【<strong>删除单据</strong>】。")
            });
            return;
        }

        const submitted_names = docnames.filter(n => !draft_docs.includes(n));
        let confirm_msg = __("确定要对所选的 <strong>{0}</strong> 张采购申请单执行<strong>撤单</strong>吗？<br><br>{1}<br><br><span class='text-muted'>规则提示：仅限尚未生成下游采购订单等关联单据的申请单允许撤单。撤单后单据状态将变更为【已作废】。</span>", [
            submitted_names.length,
            submitted_names.map(n => `• <strong>${frappe.utils.escape_html(n)}</strong>`).join("<br>")
        ]);

        if (draft_docs.length > 0) {
            confirm_msg += `<br><br><span class="ashan-hint-amber">提示：所选单据中包含草稿（${draft_docs.join('、')}），撤单将仅对已提交的正式申请单生效。</span>`;
        }

        frappe.confirm(confirm_msg, async () => {
            frappe.dom.freeze(__("正在执行采购申请撤单..."));
            try {
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.batch_cancel_material_requests",
                    args: { names: submitted_names },
                });
                frappe.dom.unfreeze();
                if (r && r.message) {
                    frappe.show_alert({
                        message: r.message.message || __("撤单成功"),
                        indicator: "green"
                    }, 5);
                    this.selected_map.clear();
                    this.locked_company = null;
                    this.update_company_lock_ui();
                    await this.refresh_all();
                }
            } catch (e) {
                frappe.dom.unfreeze();
                frappe.msgprint({
                    title: __("撤单失败"),
                    indicator: "red",
                    message: e.message || __("撤单执行失败，请检查单据是否已生成下游关联单据。")
                });
            }
        });
    }

    async batch_delete_material_requests() {
        const selected_items = Array.from(this.selected_map.values());
        if (!selected_items.length) {
            frappe.msgprint(__("请先勾选需要删除的采购申请。"));
            return;
        }

        const docnames = Array.from(new Set(selected_items.map(i => i.mr_name || i.name).filter(Boolean)));
        if (!docnames.length) {
            frappe.msgprint(__("未找到对应的采购申请单号。"));
            return;
        }

        const confirm_msg = __(
            "确定要彻底删除所选的 <strong>{0}</strong> 张采购申请单吗？<br><br>{1}<br><br><span class='picker-danger-confirm-hint'>规则提示：根据管理规范，<strong>仅限没有关联单据情况允许删除</strong>！若单据已关联下游采购订单、询价单等，系统将严格拒绝删除。</span>",
            [docnames.length, docnames.map(n => `• <strong>${frappe.utils.escape_html(n)}</strong>`).join("<br>")]
        );

        frappe.confirm(confirm_msg, async () => {
            frappe.dom.freeze(__("正在校验并执行删除..."));
            try {
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.batch_delete_material_requests",
                    args: { names: docnames },
                });
                frappe.dom.unfreeze();
                if (r && r.message) {
                    frappe.show_alert({
                        message: r.message.message || __("删除成功"),
                        indicator: "green"
                    }, 5);
                    this.selected_map.clear();
                    this.locked_company = null;
                    this.update_company_lock_ui();
                    await this.refresh_all();
                }
            } catch (e) {
                frappe.dom.unfreeze();
                frappe.msgprint({
                    title: __("无法删除"),
                    indicator: "red",
                    message: e.message || __("删除失败，请检查是否存在关联单据。")
                });
            }
        });
    }
}

window.AshanProcurementWorkbench = Object.freeze({
    mount(wrapper, profile_key) {
        if (wrapper.ashan_procurement_workbench) {
            wrapper.ashan_procurement_workbench.show();
            return wrapper.ashan_procurement_workbench;
        }
        const profile = PROCUREMENT_WORKBENCH_PROFILES[profile_key];
        if (!profile) {
            frappe.throw(__("未知的采购工作台类型。"));
        }
        const page = frappe.ui.make_app_page({
            parent: wrapper,
            title: __(profile.title),
            single_column: true,
        });
        $(page.wrapper).find(".page-head").hide();
        wrapper.ashan_procurement_workbench = new ProcurementOrderPickerCenter(page, profile);
        if (frappe.pages && frappe.pages[profile.route] && !frappe.pages[profile.route]._ashanHideHooked) {
            frappe.pages[profile.route]._ashanHideHooked = true;
            const prevHide = frappe.pages[profile.route].on_page_hide;
            frappe.pages[profile.route].on_page_hide = function (w) {
                if (typeof prevHide === "function") prevHide(w);
                if (w && w.ashan_procurement_workbench) {
                    w.ashan_procurement_workbench.destroy();
                }
            };
        }
        return wrapper.ashan_procurement_workbench;
    },
});
})();
