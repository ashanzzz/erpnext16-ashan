// ASHAN-UNIFIED-V2: completed-module refactor
// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.pages["reimbursement-picker"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("整算申请"),
        single_column: true,
    });

    $(page.wrapper).find(".page-head").hide();
    wrapper.reim_picker = new ReimbursementPicker(page);
    wrapper.reim_picker._skipInitialShow = true;
};

frappe.pages["reimbursement-picker"].on_page_show = function (wrapper) {
    if (wrapper.reim_picker) {
        if (wrapper.reim_picker._skipInitialShow) {
            wrapper.reim_picker._skipInitialShow = false;
            return;
        }
        if (typeof wrapper.reim_picker.show === "function") {
            wrapper.reim_picker.show();
        } else if (typeof wrapper.reim_picker.refresh_all === "function") {
            wrapper.reim_picker.refresh_all();
        }
    }
};

frappe.pages["reimbursement-picker"].on_page_hide = function (wrapper) {
    const picker = wrapper && wrapper.reim_picker;
    if (picker) {
        picker._skipInitialShow = false;
        if (picker._filterTimer) {
            clearTimeout(picker._filterTimer);
            picker._filterTimer = null;
        }
    }
    $(document).off("click.reim_suggest");
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === "function") {
        window.AshanUI.cleanupScopedListeners(wrapper, "reimPicker");
    }
};

const REIM_API = {
    overview_kpis: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_picker_overview_kpis",
    doc_summary: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_picker_doc_summary_rows",
    item_rows: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_picker_rows",
    companies: "ashan_cn_procurement.services.procurement_picker_service.get_user_procurement_companies",
    create_manual: "ashan_cn_procurement.services.reimbursement_picker_service.create_manual_multi_invoice_reimbursement",
    search_items: "ashan_cn_procurement.services.reimbursement_picker_service.search_items_for_reimbursement",
    search_suppliers: "ashan_cn_procurement.services.reimbursement_picker_service.get_suppliers_for_reimbursement",
    search_tax_invoices: "ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoices",
    get_tax_invoice_detail: "ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoice_detail",
    quick_create_item: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_item",
    quick_create_supp: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_supplier",
    get_payees: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_payees",
    create_payee: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_payee",
    delete_payee: "ashan_cn_procurement.services.reimbursement_picker_service.delete_reimbursement_payee",
    get_detail: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_detail_for_edit",
    delete_bundle: "ashan_cn_procurement.services.reimbursement_picker_service.delete_reimbursement_bundle",
    batch_delete: "ashan_cn_procurement.services.reimbursement_picker_service.batch_delete_reimbursements",
    resolve_tax_cards: "ashan_cn_procurement.services.reimbursement_picker_service.resolve_tax_invoices_for_settlement",
    unsettled_pis: "ashan_cn_procurement.services.reimbursement_picker_service.get_unsettled_purchase_invoices_for_picker",
    pi_cards: "ashan_cn_procurement.services.reimbursement_picker_service.get_purchase_invoice_cards_for_settlement",
};

function format_currency(val) {
    return `¥ ${flt(val || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

function format_rate_value(val, maxDecimals = 9) {
    if (window.AshanUI && typeof AshanUI.formatRateValue === "function") {
        return AshanUI.formatRateValue(val, maxDecimals);
    }
    const num = parseFloat(val);
    if (isNaN(num) || Math.abs(num) < 1e-12) return "0.00";
    let s = num.toFixed(maxDecimals);
    s = s.replace(/0+$/, "");
    const parts = s.split(".");
    return `${parts[0]}.${(parts[1] || "").padEnd(2, "0")}`;
}

function format_rate_display(val, maxDecimals = 9) {
    if (window.AshanUI && typeof AshanUI.formatRate === "function") {
        return AshanUI.formatRate(val, true, maxDecimals);
    }
    const raw = format_rate_value(val, maxDecimals);
    const parts = raw.split(".");
    const grouped = parts[0].replace(/\B(?=(\d{3})+(?!\d))/g, ",");
    return `¥ ${grouped}.${parts[1] || "00"}`;
}

function flash_field_error($el, msg) {
    if (!$el || !$el.length) return;
    $el.addClass("reim-field-flash-error");
    $el.focus();
    frappe.show_alert({ message: __(msg), indicator: "orange" });
    setTimeout(() => {
        $el.removeClass("reim-field-flash-error");
    }, 2000);
}

class ReimbursementPicker {
    constructor(page) {
        this.page = page;
        this.active_company = window.AshanWorkContext?.getCompany?.() || "All";
        this.companies = [];
        this.view_mode = "doc";
        this.request_scope = "mine";
        this.match_status = "pending";
        this.expense_mode = "all";
        this._user_selected_match_status = false;
        this.cached_rows = [];
        this.selected_map = new Map();
        this.kpis = {};
        this.cached_items = [];
        this.cached_suppliers = [];
        this.cached_payees = [];
        this.cached_tax_invoices = [];
        this._tax_cache_loaded = false;

        this.creation = {
            dialog: null,
            is_edit: false,
            current_rr_name: null,
            can_delete: false,
            company: null,
            posting_date: null,
            title: "",
            expense_mode: "报销",
            reimbursement_payee: "",
            auto_receive_stock: 1,
            auto_issue_stock: 0,
            collapse_in_bill: 0,
            fold_remark: "",
            mode: "invoice", // "invoice" (有发票整算) | "no_invoice" (无发票整算)
            invoices: [],
            invoice_counter: 0,
            $wrapper: null,
        };

        this.init();
    }

    show() {
        const globalComp = window.AshanWorkContext ? (window.AshanWorkContext.getCompany() || "All") : "";
        if (globalComp && (this.companies.includes(globalComp) || globalComp === "All") && this.active_company !== globalComp) {
            this.active_company = globalComp;
            this._user_selected_match_status = false;
            $(this.page.body).find("#reim-company-select").val(globalComp);
        }
        this.refresh_all();
        this.handle_incoming_route_options();
    }

    async init() {
        this.render_layout();
        await this.load_companies();
        this.preload_master_data();
        this.bind_global_events();
        this.refresh_all();
        this.handle_incoming_route_options();
    }

    async handle_incoming_route_options() {
        if (this._consuming_incoming_route) return;

        let ro = (frappe.route_options && frappe.route_options.action) ? frappe.route_options : null;
        let consumedFromStorage = false;
        let consumedFromQuery = false;

        if (!ro) {
            try {
                const rawStore = window.sessionStorage.getItem("ashan_pending_reimbursement_prefill");
                if (rawStore) {
                    window.sessionStorage.removeItem("ashan_pending_reimbursement_prefill");
                    const parsedStore = JSON.parse(rawStore);
                    if (parsedStore && parsedStore.action && (!parsedStore.ts || (Date.now() - parsedStore.ts) < 300000)) {
                        ro = parsedStore;
                        consumedFromStorage = true;
                    }
                }
            } catch (e) { /* ignore malformed storage */ }
        }

        if (!ro && window.location && window.location.search) {
            try {
                const sp = new URLSearchParams(window.location.search);
                const qAction = String(sp.get("action") || "").trim();
                if (qAction) {
                    ro = {
                        action: qAction,
                        company: sp.get("company") || "",
                        cards: sp.get("cards") || "",
                        purchase_invoice_names: sp.get("purchase_invoice_names") || "",
                        tax_invoice_nos: sp.get("tax_invoice_nos") || "",
                    };
                    consumedFromQuery = true;
                }
            } catch (e) { /* ignore query parse error */ }
        }

        if (!ro || !ro.action) return;
        const action = String(ro.action || "").trim();
        if (!["create_from_resolved_cards", "create_from_purchase_invoices", "create_from_tax_invoices"].includes(action)) {
            return;
        }
        frappe.route_options = null;
        if (consumedFromQuery && window.history && window.history.replaceState) {
            try {
                window.history.replaceState({}, document.title, window.location.pathname);
            } catch (e) { /* ignore */ }
        }

        const parseJsonList = (val) => {
            if (Array.isArray(val)) return val;
            if (typeof val === "string" && val.trim()) {
                try {
                    const parsed = JSON.parse(val);
                    return Array.isArray(parsed) ? parsed : [];
                } catch (e) {
                    return [];
                }
            }
            return [];
        };

        this._consuming_incoming_route = true;
        try {
            let targetCompany = ro.company || "";
            let cards = parseJsonList(ro.cards);
            if (action === "create_from_purchase_invoices") {
                const res = await frappe.call({
                    method: REIM_API.pi_cards,
                    args: {
                        company: targetCompany,
                        purchase_invoice_names: JSON.stringify(parseJsonList(ro.purchase_invoice_names)),
                    },
                });
                const msg = res && res.message ? res.message : {};
                targetCompany = msg.company || targetCompany;
                cards = msg.cards || [];
            } else if (action === "create_from_tax_invoices") {
                const res = await frappe.call({
                    method: REIM_API.resolve_tax_cards,
                    args: {
                        company: targetCompany,
                        tax_invoice_nos: JSON.stringify(parseJsonList(ro.tax_invoice_nos)),
                    },
                });
                const msg = res && res.message ? res.message : {};
                targetCompany = msg.company || targetCompany;
                cards = msg.cards || [];
            }

            if (cards.length) {
                this.open_create_modal_with_cards(targetCompany, cards);
            }
        } catch (err) {
            console.error("Failed to consume incoming settlement route options:", err);
            this.show_tax_resolve_error(err, __("预加载整算数据失败"));
        } finally {
            this._consuming_incoming_route = false;
        }
    }

    extract_server_error_message(err) {
        if (err && err.message) return String(err.message);
        const raw = (err && err._server_messages) || (err && err.responseJSON && err.responseJSON._server_messages);
        if (!raw) return "";
        try {
            const arr = typeof raw === "string" ? JSON.parse(raw) : raw;
            if (!Array.isArray(arr)) return String(raw);
            return arr
                .map((item) => {
                    try {
                        const obj = typeof item === "string" ? JSON.parse(item) : item;
                        return (obj && obj.message) ? obj.message : String(item);
                    } catch (e) {
                        return String(item);
                    }
                })
                .filter(Boolean)
                .join("\n");
        } catch (e) {
            return String(raw);
        }
    }

    show_tax_resolve_error(err, fallbackMsg) {
        const msgText = this.extract_server_error_message(err) || fallbackMsg;
        if (/整算设置|油号|物料映射|Tax Invoice Settings/.test(msgText)) {
            frappe.msgprint({
                title: __("缺少成品油物料映射"),
                indicator: "orange",
                message: msgText,
                primary_action_label: __("前往油号物料设置"),
                primary_action: () => {
                    if (frappe.msg_dialog) frappe.msg_dialog.hide();
                    if (window.AshanUI?.workspaceDrawer?.isOpen?.()) {
                        window.AshanUI.workspaceDrawer.close();
                    }
                    frappe.set_route("Form", "Tax Invoice Settings");
                },
            });
            return;
        }
        const hasServerMsgs = Boolean(
            (err && err._server_messages) || (err && err.responseJSON && err.responseJSON._server_messages)
        );
        if (!hasServerMsgs) {
            frappe.msgprint(msgText);
        }
    }

    open_create_modal_with_cards(company, cards) {
        this.reset_creation_state(false, null);
        if (company) {
            this.creation.company = company;
        }
        const firstIsNoInv = (cards || []).length > 0 && (cards || []).every((c) => c.invoice_type === "无发票");
        this.creation.mode = firstIsNoInv ? "no_invoice" : "invoice";
        this.show_reimbursement_dialog(__("整算申请明细"));
        const $wrap = this.creation.$wrapper;
        if ($wrap && company) {
            const $compSel = $wrap.find("#modal-reim-company");
            if (!$compSel.find(`option[value="${frappe.utils.escape_html(company)}"]`).length) {
                $compSel.append(`<option value="${frappe.utils.escape_html(company)}">${frappe.utils.escape_html(company)}</option>`);
            }
            $compSel.val(company);
        }
        (cards || []).forEach((card) => {
            this.add_invoice_card(card);
        });
        if (!cards || !cards.length) {
            this.add_invoice_card();
        }
        this.sync_modal_settlement_toolbar_visibility();
        this.recalculate_all();
        if ($wrap) {
            const $bodyScroll = $wrap.closest(".ashan-ws-drawer-body, .modal-body");
            if ($bodyScroll.length) {
                $bodyScroll.scrollTop(0);
                requestAnimationFrame(() => $bodyScroll.scrollTop(0));
            }
        }
    }

    async preload_master_data() {
        try {
            const [itemRes, suppRes, payeeRes] = await Promise.all([
                frappe.call({ method: REIM_API.search_items, args: { txt: "", limit: 1000 } }),
                frappe.call({ method: REIM_API.search_suppliers, args: { txt: "", limit: 500 } }),
                frappe.call({ method: REIM_API.get_payees, args: { txt: "", limit: 200 } }),
            ]);
            if (itemRes.message) this.cached_items = itemRes.message;
            if (suppRes.message) this.cached_suppliers = suppRes.message;
            if (Array.isArray(payeeRes.message)) {
                this.cached_payees = payeeRes.message;
                this.populate_payee_dropdown(this.creation.$wrapper);
            }
        } catch (e) {
            console.error("Failed to preload master data:", e);
        }
        this.preload_tax_invoices();
    }

    has_tax_invoice_access() {
        if (this._tax_invoice_no_perm) return false;
        if (window.AshanUI && typeof AshanUI.canReadTaxInvoices === "function") {
            return AshanUI.canReadTaxInvoices();
        }
        return Boolean(
            window.frappe &&
            frappe.model &&
            typeof frappe.model.can_read === "function" &&
            frappe.model.can_read("Tax Invoice")
        );
    }

    async preload_tax_invoices(force = false) {
        if (!this.has_tax_invoice_access()) {
            this._tax_invoice_no_perm = true;
            return;
        }
        if (this._tax_cache_loading && !force) return;
        this._tax_cache_loading = true;
        try {
            const res = await frappe.call({
                method: REIM_API.search_tax_invoices,
                args: {
                    filters: JSON.stringify({ workflow_only: 1 }),
                    start: 0,
                    page_length: 500,
                },
            });
            const rows = (res && res.message && res.message.invoices) || [];
            this.cached_tax_invoices = rows.filter((inv) => {
                if (Number(inv.is_red_invoice || 0) !== 0) return false;
                return inv.business_status === "待录入" || Boolean(inv.can_settle);
            });
            this._tax_cache_loaded = true;
        } catch (err) {
            const msg = String((err && err.message) || "");
            if (err && (err.status === 403 || msg.includes("Permission") || msg.includes("权限"))) {
                this._tax_invoice_no_perm = true;
            }
        } finally {
            this._tax_cache_loading = false;
        }
    }

    render_layout() {
        const html = `
            <div class="picker-page-container" data-reim-progress>
                <!-- Top Header (Unified Unboxed Standard) -->
                <div class="reim-progress-row" id="reim-header">
                    <div class="picker-title-group">
                        <h2>整算申请</h2>
                    </div>
                    <div class="ashan-title-reminder-wrap" id="reim-title-reminder-wrap"></div>
                    <div id="reim-scope-control">
                        <select id="reim-scope" class="picker-filter-select" aria-label="申请范围" disabled>
                            <option value="mine">我的申请</option>
                            <option value="authorized">授权范围</option>
                        </select>
                        <input type="search" id="reim-number" class="picker-filter-input" aria-label="整算单号" placeholder="整算单号">
                    </div>
                </div>

                <!-- Filter Controls Bar -->
                <div class="reim-progress-row" id="reim-filter-bar">
                    <div class="picker-filter-group">

                        <div class="picker-status-btn-group" id="reim-status-btn-group" role="group" aria-label="付款状态">
                            <button type="button" class="picker-status-btn active" data-status="pending">
                                <span>待结款</span>
                                <span class="ashan-btn-count-badge is-hidden" id="reim-tab-count-pending">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-status="draft">
                                <span>草稿</span>
                                <span class="ashan-btn-count-badge is-hidden" id="reim-tab-count-draft">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-status="completed">已结清</button>
                            <button type="button" class="picker-status-btn" data-status="all">全部整算</button>
                        </div>
                    </div>
                    <div class="picker-filter-group">

                        <div class="picker-status-btn-group" id="reim-expense-mode-btn-group" role="group" aria-label="支出方式">
                            <button type="button" class="picker-status-btn active" data-expense-mode="all">全部</button>
                            <button type="button" class="picker-status-btn" data-expense-mode="现金">现金</button>
                            <button type="button" class="picker-status-btn" data-expense-mode="报销">报销</button>
                            <button type="button" class="picker-status-btn" data-expense-mode="电汇">电汇</button>
                        </div>
                    </div>
                    <details id="reim-extra-filters">
                        <summary>更多筛选</summary>
                        <div class="reim-progress-row">
                    <div class="picker-filter-group">
                        <label>供应商</label>
                        <input type="text" class="picker-input picker-filter-input" data-filter="supplier" placeholder="搜索供应商..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>发票号码</label>
                        <input type="text" class="picker-input picker-filter-input" data-filter="invoice_no" placeholder="发票号码..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>物料</label>
                        <input type="text" class="picker-input picker-filter-input" data-filter="item_code" placeholder="搜索物料..." />
                    </div>
                    <div class="picker-filter-group">
                        <label>报销人或制单人</label>
                        <input type="text" class="picker-input picker-filter-input" data-filter="owner" placeholder="报销人或制单人..." />
                    </div>
                        </div>
                    </details>
                </div>

                <!-- Action Bar -->
                <div class="reim-progress-row" id="reim-actions">
                    <div class="reim-progress-row">
                        <div class="picker-view-switch-group">
                            <button type="button" class="picker-view-btn active" data-mode="doc">单号视图</button>
                            <button type="button" class="picker-view-btn" data-mode="detail">明细视图</button>
                        </div>
                        <span>已加载: <strong class="picker-summary-highlight" id="reim-loaded-count">0</strong> 笔</span>
                        <span><span id="reim-total-label">整算总额</span> <strong class="picker-summary-highlight" id="reim-sum-total-amt">¥ 0.00</strong></span>
                        <span>整单待付 <strong class="picker-summary-highlight" id="reim-sum-outstanding-amt">¥ 0.00</strong></span>
                        <span class="picker-selected-summary reim-v2-hidden" id="reim-selected-summary-wrap">
                            <span>已选: <strong id="reim-selected-count">0</strong></span>
                            <span id="reim-selected-amt-wrap">(金额: <strong id="reim-selected-total-amt">¥ 0.00</strong>)</span>
                        </span>
                    </div>

                    <div class="reim-progress-row">
                        <button type="button" class="picker-btn-secondary" id="reim-select-all-btn">全选本页</button>
                        <button type="button" class="picker-btn-secondary reim-v2-hidden" id="reim-clear-sel-btn">清空选择</button>
                        <button type="button" class="picker-btn-secondary reim-v2-hidden" id="reim-batch-delete-btn">
                            <span>批量删除</span>
                        </button>
                        <details id="reim-settings">
                            <summary>设置</summary>
                            <button type="button" class="picker-btn-secondary" id="reim-fuel-settings-btn">油号物料设置</button>
                            <button type="button" class="picker-btn-secondary" id="reim-manage-payees-btn">报销人管理</button>
                        </details>
                        <button type="button" class="picker-btn-secondary" id="reim-refresh-btn">刷新</button>
                        <button type="button" class="picker-btn-primary" id="reim-open-create-modal-btn">
                            <span>新建整算</span>
                        </button>
                    </div>
                </div>

                <!-- Table Container (Canonical ashan-table-card Architecture) -->
                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="reim-main-scroll">
                        <table class="picker-data-table ashan-data-table" id="reim-data-table">
                            <thead id="reim-table-head"></thead>
                            <tbody id="reim-table-body">
                                <tr>
                                    <td colspan="16" class="picker-empty-box ashan-empty-cell">
                                        <div class="ashan-empty-state-inner">
                                            <div class="si-empty-desc">正在加载整算单据...</div>
                                        </div>
                                    </td>
                                </tr>
                            </tbody>
                            <tfoot id="reim-table-foot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `;
        this.page.main.html(html);
        if (this.view_mode === "detail") {
            this.render_item_view([]);
        } else {
            this.render_doc_view([]);
        }
    }

    async load_companies() {
        try {
            const r = await frappe.call({ method: REIM_API.companies });
            if (r.message && r.message.companies) {
                const esc = frappe.utils.escape_html;
                this.companies = r.message.companies;
                const $sel = $("#reim-company-select");
                $sel.empty();
                if (this.companies.length > 1) {
                    $sel.append(`<option value="All">全部公司</option>`);
                }
                this.companies.forEach((comp) => {
                    $sel.append(`<option value="${esc(comp)}">${esc(comp)}</option>`);
                });
                if (this.companies.length === 1) {
                    this.active_company = this.companies[0];
                    $sel.val(this.active_company);
                }
            }
        } catch (e) {
            console.error("Failed to load companies:", e);
        }
    }

    bind_global_events() {
        const me = this;

        this.get_table_runtime().bindCompanySync({
            namespace: "reim",
            selectEl: "#reim-company-select",
            onSelectCompany: (val) => {
                me.active_company = val;
                me._user_selected_match_status = false;
                me.clear_selection();
                me.refresh_all();
            },
            onContextChange: (selectedCompany, detail) => {
                if (detail && detail.work_date) {
                    me.creation.posting_date = detail.work_date;
                    if (me.creation.$wrapper && me.creation.$wrapper.find("#modal-reim-date").length) {
                        me.creation.$wrapper.find("#modal-reim-date").val(detail.work_date);
                    }
                }
                if (selectedCompany === me.active_company) return;
                if (selectedCompany !== "All" && !me.companies.includes(selectedCompany)) return;
                me.active_company = selectedCompany;
                me._user_selected_match_status = false;
                me.clear_selection();
                me.refresh_all();
            },
            onWorkDateChange: (workDate) => {
                me.creation.posting_date = workDate;
                if (me.creation.$wrapper && me.creation.$wrapper.find("#modal-reim-date").length) {
                    me.creation.$wrapper.find("#modal-reim-date").val(workDate);
                }
            },
        });
        this.get_table_runtime().bindResize();


        const $root = $(this.page.body);
        $root.find("#reim-scope").on("change", function () {
            me.request_scope = this.value;
            me.refresh_all();
        });
        $root.on("click", "#reim-retry", () => me.refresh_all());
        $root.find("#reim-status-btn-group").on("click", ".picker-status-btn", function () {
            $(this).addClass("active").siblings().removeClass("active");
            me.match_status = $(this).data("status");
            me._user_selected_match_status = true;
            me.clear_selection();
            me.load_rows();
        });

        $("#reim-expense-mode-btn-group").on("click", ".picker-status-btn", function () {
            $(this).addClass("active").siblings().removeClass("active");
            me.expense_mode = $(this).attr("data-expense-mode") || "all";
            me.clear_selection();
            me.load_rows();
        });

        $(this.page.body).find(".picker-view-switch-group").on("click", ".picker-view-btn", function () {
            $(this).addClass("active").siblings().removeClass("active");
            me.view_mode = $(this).data("mode");
            me.clear_selection();
            me.load_rows();
        });

        $root.find("#reim-extra-filters, #reim-settings").on("toggle", () => this.sync_scrollbars());
        $root.on("input", "#reim-number, #reim-filter-bar input.picker-filter-input", function () {
            const count = $root.find("#reim-extra-filters input").filter((_, input) => input.value.trim()).length;
            $root.find("#reim-extra-filters summary").text(count ? `更多筛选（${count}）` : "更多筛选");
            me.clear_rows();
            clearTimeout(me._filterTimer);
            me._filterTimer = setTimeout(() => {
                me.clear_selection();
                me.load_rows();
            }, 300);
        });

        $("#reim-title-reminder-wrap").on("click", ".ashan-title-reminder-pill[data-target-status]", function () {
            const targetStatus = $(this).data("target-status");
            if (!targetStatus) return;
            me.match_status = targetStatus;
            me._user_selected_match_status = true;
            me.sync_status_btn_ui();
            me.clear_selection();
            me.load_rows();
        });

        $("#reim-fuel-settings-btn").on("click", () => {
            frappe.set_route("Form", "Tax Invoice Settings");
        });

        $("#reim-manage-payees-btn").on("click", () => {
            this.open_payee_manager_dialog();
        });

        $("#reim-refresh-btn").on("click", () => {
            this.clear_selection();
            this.refresh_all({ syncSidebar: true });
        });

        $("#reim-open-create-modal-btn").on("click", () => {
            this.open_create_reimbursement_modal();
        });

        $("#reim-select-all-btn").on("click", () => {
            this.select_all_visible();
        });

        $("#reim-clear-sel-btn").on("click", () => {
            this.clear_selection();
        });

        $("#reim-batch-delete-btn").on("click", () => {
            this.confirm_batch_delete();
        });

        $("#reim-data-table").on("change", "#reim-select-all-header", function () {
            if ($(this).is(":checked")) {
                me.select_all_visible();
            } else {
                me.clear_selection();
            }
        });

        $("#reim-data-table").on("change", ".picker-row-checkbox", function (e) {
            e.stopPropagation();
            const key = String($(this).data("key"));
            const isChecked = $(this).is(":checked");
            const row = me.cached_rows.find((r) => String(me.get_row_key(r)) === key);
            if (!row) return;

            if (isChecked) {
                me.selected_map.set(key, row);
                $(this).closest("tr").addClass("row-selected");
            } else {
                me.selected_map.delete(key);
                $(this).closest("tr").removeClass("row-selected");
            }
            me.update_selection_summary();
        });

        $("#reim-data-table").on("click", ".reim-btn-delete-doc", function (e) {
            e.stopPropagation();
            const rrName = $(this).data("rr-name");
            const isDraft = Number($(this).data("is-draft")) === 1;
            me.confirm_delete_reimbursement(rrName, isDraft);
        });

        $("#reim-data-table").on("click", ".picker-clickable-doc, .picker-doc-clickable-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const rrName = $(this).data("rr-name");
            const docstatus = $(this).closest("tr").data("docstatus");
            me.open_reimbursement_row(rrName, docstatus);
        });

        $("#reim-data-table").on("click", "#reim-table-body tr[data-rr-name]", function (e) {
            if ($(e.target).closest("input, button, a").length) {
                return;
            }
            me.open_reimbursement_row($(this).data("rr-name"), $(this).data("docstatus"));
        });

        $("#reim-data-table").on("click", ".reim-quick-pay-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const rrName = $(this).attr("data-rr-name");
            const supplier = $(this).attr("data-supplier");
            const amt = $(this).attr("data-amt");
            const total = $(this).attr("data-total");
            const rowMeta = (me.cached_rows || []).find((r) => r.rr_name === rrName) || null;
            if (rrName) {
                me.open_reimbursement_payment_modal(rrName, supplier, amt, total, null, rowMeta);
            }
        });

        $("#reim-data-table").on("click", ".reim-btn-quota-inspect", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const key = String($(this).closest("tr").data("key") || "");
            const row = me.cached_rows.find((r) => String(me.get_row_key(r)) === key);
            if (row && row.quota_snapshot) {
                AshanUI.showInvoiceQuotaOccupancyModal(row.quota_snapshot, {
                    onOpenDoc: (dt, nm) => me.open_doc_in_drawer(dt, nm),
                });
                return;
            }
            const piName = $(this).attr("data-pi") || "";
            const billNo = $(this).attr("data-bill-no") || "";
            AshanUI.inspectInvoiceQuota({
                pi_name: piName,
                bill_no: billNo,
                onOpenDoc: (dt, nm) => me.open_doc_in_drawer(dt, nm),
            });
        });

        this.sync_scrollbars();
    }

    get_row_key(r) {
        if (this.view_mode === "doc") {
            return r.rr_name;
        }
        return r.item_row_name || `${r.rr_name}__${r.idx}`;
    }

    get_selected_rr_names() {
        const names = new Set();
        this.selected_map.forEach((r) => {
            if (r.rr_name) names.add(r.rr_name);
        });
        return Array.from(names);
    }

    update_selection_summary() {
        const selectedCount = this.selected_map.size;
        const rrNames = this.get_selected_rr_names();
        let totalAmt = 0;
        let hasSubmitted = false;
        let hasDraft = false;

        this.selected_map.forEach((r) => {
            totalAmt += flt(r.total_amount || r.amount || 0);
            if (r.docstatus === 0 || r.is_draft) {
                hasDraft = true;
            } else {
                hasSubmitted = true;
            }
        });

        const $summaryWrap = $("#reim-selected-summary-wrap");
        const $clearBtn = $("#reim-clear-sel-btn");
        const $batchDelBtn = $("#reim-batch-delete-btn");
        const $selectAllHeader = $("#reim-select-all-header");

        if (selectedCount > 0) {
            $summaryWrap.removeClass("reim-v2-hidden");
            $clearBtn.removeClass("reim-v2-hidden");
            $batchDelBtn.toggleClass("reim-v2-hidden", !Array.from(this.selected_map.values()).every(row => row.can_delete === true));

            const countText = this.view_mode === "doc"
                ? `${selectedCount} 笔`
                : `${selectedCount} 条明细 (${rrNames.length} 张单)`;
            $("#reim-selected-count").text(countText);
            $("#reim-selected-total-amt").text(format_currency(totalAmt));

            if (hasSubmitted && hasDraft) {
                $batchDelBtn.html(`<span>批量删除 (${rrNames.length})</span>`);
            } else if (hasSubmitted) {
                $batchDelBtn.html(`<span>批量删除单据 (${rrNames.length})</span>`);
            } else {
                $batchDelBtn.html(`<span>批量删除草稿 (${rrNames.length})</span>`);
            }
        } else {
            $summaryWrap.addClass("reim-v2-hidden");
            $clearBtn.addClass("reim-v2-hidden");
            $batchDelBtn.addClass("reim-v2-hidden");
        }

        $batchDelBtn.prop("hidden", $batchDelBtn.hasClass("reim-v2-hidden"));
        $clearBtn.prop("hidden", !selectedCount);
        const visibleRows = this.cached_rows || [];
        if (visibleRows.length === 0 || selectedCount === 0) {
            $selectAllHeader.prop("checked", false).prop("indeterminate", false);
        } else {
            const allSelected = visibleRows.every((r) => this.selected_map.has(this.get_row_key(r)));
            if (allSelected) {
                $selectAllHeader.prop("checked", true).prop("indeterminate", false);
            } else {
                $selectAllHeader.prop("checked", false).prop("indeterminate", true);
            }
        }
    }

    select_all_visible() {
        if (!this.cached_rows || this.cached_rows.length === 0) return;
        this.selected_map.clear();
        this.cached_rows.forEach((r) => {
            const key = this.get_row_key(r);
            this.selected_map.set(key, r);
        });
        $(this.page.body).find(".picker-row-checkbox").prop("checked", true);
        $("#reim-table-body tr").addClass("row-selected");
        this.update_selection_summary();
    }

    clear_selection() {
        this.selected_map.clear();
        $(this.page.body).find(".picker-row-checkbox").prop("checked", false);
        $("#reim-table-body tr").removeClass("row-selected");
        $("#reim-select-all-header").prop("checked", false).prop("indeterminate", false);
        this.update_selection_summary();
    }

    confirm_batch_delete() {
        const rrNames = this.get_selected_rr_names();
        if (!rrNames.length) {
            frappe.msgprint(__("请先勾选需要删除的整算单。"));
            return;
        }

        let draftCount = 0;
        let submittedCount = 0;
        this.selected_map.forEach((r) => {
            if (r.docstatus === 0 || r.is_draft) {
                draftCount++;
            } else {
                submittedCount++;
            }
        });

        let confirmMsg = "";
        if (submittedCount > 0) {
            confirmMsg = __(`所选包含 <strong>${submittedCount}</strong> 笔已提交整算单（共勾选 <strong>${rrNames.length}</strong> 张整算单）。<br><br><span class="text-danger font-bold">合规操作说明：</span>已过账整算单将执行作废并红字冲销关联发票与入库单分录，<strong>单据永久保留作为官方审计底稿（不跳号、不漏号），支持后续修订</strong>。<br><span class="text-muted text-xs">注意：已发生付款的整算单将被系统安全拦截。</span><br><br>确定要执行批量作废冲销吗？`);
        } else {
            confirmMsg = __(`确定要删除所选的 <strong>${rrNames.length}</strong> 张草稿整算单及其关联草稿发票和入库单吗？<br><span class="text-muted text-xs">提示：草稿单据尚未过账入账，删除后不留底稿。</span>`);
        }

        const me = this;
        frappe.confirm(confirmMsg, async () => {
            try {
                const r = await frappe.call({
                    method: REIM_API.batch_delete,
                    type: "POST",
                    args: { rr_names: JSON.stringify(rrNames) },
                    freeze: true,
                    freeze_message: __("正在批量作废/处理整算单及关联单据..."),
                });
                if (r.message && r.message.success) {
                    frappe.show_alert({
                        message: r.message.message || __(`已成功处理 ${r.message.count || rrNames.length} 张整算单`),
                        indicator: "green",
                    }, 5);
                    me.clear_selection();
                    me.refresh_all({ syncSidebar: true });
                }
            } catch (e) {
                console.error("Batch delete failed:", e);
                frappe.msgprint((e && e.message) || __("批量删除整算单失败，请重试"));
            }
        });
    }

    open_reimbursement_row(rrName, docstatus) {
        if (!rrName) return;
        this.open_doc_in_drawer("Reimbursement Request", rrName);
    }

    open_doc_in_drawer(doctype, name, navStack = []) {
        if (!doctype || !name) return;
        if (doctype === "Reimbursement Request") {
            return this.show_reimbursement_detail_by_name(name, navStack);
        }
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack,
            onAfterMutate: () => this.refresh_all({ syncSidebar: true }),
            onNavigate: (nextDt, nextName, nextStack) => this.open_doc_in_drawer(nextDt, nextName, nextStack),
        });
    }

    get_table_runtime() {
        if (this._tableRuntime) return this._tableRuntime;
        const me = this;
        this._tableRuntime = AshanUI.createTableProfileRuntime({
            name: "reimbursement_picker",
            bottomMargin: 24,
            minHeight: 200,
            getSelectors: () => ({
                scrollEl: $(me.page.body).find("#reim-main-scroll")[0],
                thead: $(me.page.body).find("#reim-table-head")[0],
                tbody: $(me.page.body).find("#reim-table-body")[0],
                tfoot: $(me.page.body).find("#reim-table-foot")[0],
            }),
            getRowKey: (r) => me.get_row_key(r),
            getHeaderSpec: () => ({
                key: `${me.view_mode}`,
                html: me.build_header_html(),
            }),
            buildRowHtml: (r, idx) => (me.view_mode === "doc" ? me.build_doc_row_html(r, idx) : me.build_detail_row_html(r, idx)),
            getEmptySpec: () => {
                const total_cols = me.view_mode === "doc" ? 16 : 22;
                const msg = me.view_mode === "doc" ? "暂无匹配的整算申请" : "暂无匹配的明细";
                return {
                    key: `${me.view_mode}|${total_cols}`,
                    html: `
                        <tr>
                            <td colspan="${total_cols}" class="picker-empty-state">
                                <div class="picker-empty-text">${msg}</div>
                            </td>
                        </tr>
                    `,
                };
            },
            getFooterSpec: (rows) => me.build_footer_spec(rows),
            onAfterRender: () => {
                me.sync_progress_layout();
                me.update_selection_summary();
            },
        });
        return this._tableRuntime;
    }

    sync_progress_layout() {
        const table = $(this.page.body).find("#reim-data-table")[0];
        table.classList.toggle("reim-compact", this.view_mode === "doc");
    }

    sync_scrollbars() {
        this.get_table_runtime().bindWheel();
        this.get_table_runtime().adjustHeight();
    }

    sync_status_btn_ui() {
        const $group = $("#reim-status-btn-group");
        $group.find(".picker-status-btn").removeClass("active");
        $group.find(`.picker-status-btn[data-status="${this.match_status}"]`).addClass("active");
    }

    auto_adapt_default_match_status() {
        if (this._user_selected_match_status) return;
        const canPay = Boolean(this.kpis?.can_pay);
        const unpaidCount = Number(this.kpis?.unpaid_rr_count ?? this.kpis?.pending_rr_count ?? 0);
        const draftCount = Number(this.kpis?.draft_rr_count || 0);
        if (canPay && unpaidCount > 0) {
            this.match_status = "pending";
        } else if (!canPay && draftCount > 0) {
            this.match_status = "draft";
        } else {
            this.match_status = "all";
        }
        this.sync_status_btn_ui();
    }

    clear_rows() {
        this._rows_request_id = (this._rows_request_id || 0) + 1;
        this.cached_rows = [];
        this.clear_selection();
        const $root = $(this.page.body);
        $root.find("#reim-sum-total-amt, #reim-sum-outstanding-amt, #reim-loaded-count").text("—");
        $root.find("#reim-data-table").attr("aria-busy", "true");
        $root.find("#reim-table-foot").empty();
        AshanUI.keyedTable.reconcileBody($root.find("#reim-table-body")[0], [], {
            emptyKey: "loading", emptyHtml: '<tr><td colspan="3" role="status">加载中…</td></tr>',
        });
    }

    async refresh_all(options = {}) {
        const seq = this._scopeSequence = (this._scopeSequence || 0) + 1;
        clearTimeout(this._filterTimer);
        this.clear_rows();
        this.kpis = {};
        $(this.page.body).find("#reim-title-reminder-wrap").empty();
        $(this.page.body).find("#reim-tab-count-pending, #reim-tab-count-draft").addClass("is-hidden");
        await this.load_kpis(seq);
        if (this.request_scope === "mine" && !this._user_selected_match_status) this.match_status = "all";
        if (seq !== this._scopeSequence) return;
        if (this.request_scope === "authorized") this.auto_adapt_default_match_status();
        this.sync_status_btn_ui();
        await this.load_rows();
        if (options && options.syncSidebar) {
            window.AshanUI?.refreshSidebarBadges?.();
        }
    }

    async load_kpis(seq = this._scopeSequence) {
        try {
            const r = await frappe.call({
                method: REIM_API.overview_kpis,
                args: { company: this.active_company },
            });
            if (seq !== this._scopeSequence) return;
            if (r.message) {
                this.kpis = r.message;
                if (this.request_scope === "authorized") this.render_kpis_reminder();
            }
        } catch (e) {
            console.error("Failed to load reimbursement KPIs:", e);
        }
    }

    render_kpis_reminder() {
        const kpis = this.kpis || {};
        const canPay = Boolean(kpis.can_pay);
        const unpaidCount = Number(kpis.unpaid_rr_count ?? kpis.pending_rr_count ?? 0);
        const draftCount = Number(kpis.draft_rr_count || 0);
        const ownDraftCount = Number(kpis.own_draft_rr_count || 0);
        const outAmtText = window.AshanUI?.formatMoney
            ? AshanUI.formatMoney(kpis.rr_outstanding || 0)
            : format_currency(kpis.rr_outstanding || 0);

        const $pendingBadge = $("#reim-tab-count-pending");
        if (unpaidCount > 0) {
            $pendingBadge.text(unpaidCount).removeClass("is-hidden").toggleClass("is-amber", canPay);
        } else {
            $pendingBadge.text("0").addClass("is-hidden").removeClass("is-amber");
        }

        const $draftBadge = $("#reim-tab-count-draft");
        if (draftCount > 0) {
            $draftBadge.text(draftCount).removeClass("is-hidden").toggleClass("is-amber", !canPay);
        } else {
            $draftBadge.text("0").addClass("is-hidden").removeClass("is-amber");
        }

        const $reminderWrap = $("#reim-title-reminder-wrap");
        if (!$reminderWrap.length) return;

        if (canPay && unpaidCount > 0) {
            $reminderWrap.html(`
                <button type="button" class="ashan-title-reminder-pill is-amber" data-target-status="pending" title="点击筛选待结款整算单">
                    <span>待付款</span>
                    <strong>${unpaidCount}</strong>
                    <span>笔</span>
                    <span class="ashan-title-reminder-sep">·</span>
                    <span>待结 ${frappe.utils.escape_html(outAmtText)}</span>
                </button>
            `);
        } else if (!canPay && ownDraftCount > 0) {
            $reminderWrap.html(`
                <button type="button" class="ashan-title-reminder-pill is-amber" data-target-status="draft" title="点击查看草稿整算单">
                    <span>本人草稿</span>
                    <strong>${ownDraftCount}</strong>
                    <span>笔待提交</span>
                </button>
            `);
        } else if (canPay) {
            $reminderWrap.html(`<span class="ashan-title-reminder-pill is-done">暂无待付款整算</span>`);
        } else {
            $reminderWrap.empty();
        }
    }

    get_filter_params() {
        const p = { match_status: this.match_status, request_scope: this.request_scope };
        const number = $(this.page.body).find("#reim-number").val()?.trim();
        if (number) p.rr_name = number;
        if (this.expense_mode && this.expense_mode !== "all") {
            p.expense_mode = this.expense_mode;
        }
        $("#reim-filter-bar input.picker-input, #reim-filter-bar input.picker-filter-input").each(function () {
            const key = $(this).data("filter");
            const val = $(this).val().trim();
            if (val) p[key] = val;
        });
        return p;
    }

    async load_rows() {
        clearTimeout(this._filterTimer);
        this.clear_rows();
        const request_id = this._rows_request_id;
        const filters = this.get_filter_params();
        const method = this.view_mode === "doc" ? REIM_API.doc_summary : REIM_API.item_rows;

        try {
            const r = await frappe.call({
                method: method,
                args: {
                    company: this.active_company,
                    filters: filters,
                },
            });
            if (request_id !== this._rows_request_id) return;

            const data = r.message;
            if (!Array.isArray(data?.rows)) throw new Error("整算申请加载失败");
            this.cached_rows = data.rows;
            this.request_scope = data.request_scope || "mine";
            if (this.request_scope === "mine") {
                $(this.page.body).find("#reim-title-reminder-wrap").empty();
                $(this.page.body).find("#reim-tab-count-pending, #reim-tab-count-draft").addClass("is-hidden");
            }
            $(this.page.body).find("#reim-scope").val(this.request_scope).prop("disabled", !data.can_view_others);
            $(this.page.body).find("#reim-total-label").text(this.view_mode === "doc" ? "整算总额" : "明细金额");

            $("#reim-loaded-count").text(data.total_count || 0);

            $("#reim-sum-total-amt").text(format_currency(data.total_amount || 0));
            $("#reim-sum-outstanding-amt").text(format_currency(data.total_outstanding || 0));

            this.get_table_runtime().render(this.cached_rows, { resetSort: true });
        } catch (e) {
            if (request_id !== this._rows_request_id) return;
            this.clear_rows();
            $(this.page.body).find("#reim-data-table").attr("aria-busy", "false");
            $(this.page.body).find("#reim-table-body").html('<tr><td colspan="5" role="alert">加载失败 <button type="button" class="btn btn-default" id="reim-retry">重试</button></td></tr>');
        } finally {
            if (request_id === this._rows_request_id) $(this.page.body).find("#reim-data-table").attr("aria-busy", "false");
        }
    }

    build_header_html() {
        let ths = `
            <th class="picker-col-sticky-1">#</th>
            <th class="picker-col-sticky-2 picker-col-checkbox-th col-w-check">
                <input type="checkbox" id="reim-select-all-header" class="picker-header-checkbox" title="全选/取消全选" />
            </th>
            <th class="picker-col-company col-w-company-badge">所属公司</th>
        `;
        if (this.view_mode === "doc") {
            ths += `
                <th class="picker-col-docname col-w-docname">单据编号</th>
                <th class="picker-col-date col-w-date">单据日期</th>
                <th class="picker-col-status col-w-status">单据状态</th>
                <th class="picker-col-money col-w-total">待付金额</th>
                <th class="picker-col-money col-w-total">单据总额</th>
                <th class="picker-col-status col-w-status">支出方式</th>
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                <th class="picker-col-doc-details col-w-fluid">单据明细</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                <th class="picker-col-user col-w-user text-center">报销人</th>
                <th class="picker-col-user col-w-user text-center">制单人</th>
                <th class="picker-col-action col-w-action text-center">操作</th>
            `;
        } else {
            ths += `
                <th class="picker-col-docname col-w-docname">单据编号</th>
                <th class="picker-col-date col-w-date">单据日期</th>
                <th class="picker-col-status col-w-status">单据状态</th>
                <th class="picker-col-status col-w-status">支出方式</th>
                <th class="picker-col-supplier col-w-supplier">供应商</th>
                <th class="picker-col-bill-no col-w-bill-no">发票号码</th>
                <th class="picker-col-status col-w-status">发票类型</th>
                <th class="picker-col-name col-w-fluid">物料名称</th>
                <th class="picker-col-spec">规格型号</th>
                <th class="picker-col-qty-val col-w-qty">数量</th>
                <th class="picker-col-uom col-w-uom">单位</th>
                <th class="picker-col-rate col-w-rate">单价</th>
                <th class="picker-col-status col-w-tax-rate">税率 %</th>
                <th class="picker-col-money col-w-tax-amount">税额</th>
                <th class="picker-col-money col-w-money">单据总额</th>
                <th class="picker-col-linked-doc col-w-linked-doc">关联采购发票</th>
                <th class="picker-col-user col-w-user text-center">报销人</th>
                <th class="picker-col-user col-w-user text-center">制单人</th>
                <th class="picker-col-action col-w-action text-center">操作</th>
            `;
        }
        return `<tr>${ths}</tr>`;
    }

    render_doc_view(rows) {
        if (rows) this.cached_rows = rows;
        this.get_table_runtime().render(this.cached_rows || []);
    }

    render_detail_view(rows) {
        if (rows) this.cached_rows = rows;
        this.get_table_runtime().render(this.cached_rows || []);
    }

    build_doc_row_html(r, idx) {
        const detailText = r.doc_details || r.auto_items_summary || "-";
        const key = this.get_row_key(r);
        const isSelected = this.selected_map.has(key);
        const compMeta = window.AshanUI?.formatCompanyShort
            ? AshanUI.formatCompanyShort(r.company)
            : { html: `<span class="picker-company-badge">${frappe.utils.escape_html(r.company || "-")}</span>` };

        const esc = frappe.utils.escape_html;
        let actionHtml = "-";
        if (r.is_draft) {
            if (r.can_delete) {
                actionHtml = `<button type="button" class="btn btn-xs btn-default reim-btn-delete-doc" data-rr-name="${esc(r.rr_name)}" data-is-draft="1" title="删除草稿及关联草稿单据">删除</button>`;
            }
        } else {
            const btns = [];
            if (flt(r.outstanding_amount) > 0 && r.can_pay !== false) {
                btns.push(`<button type="button" class="btn btn-default btn-xs reim-quick-pay-btn" data-rr-name="${esc(r.rr_name)}" data-supplier="${esc(r.supplier_preview || r.suppliers || "")}" data-amt="${esc(r.outstanding_amount)}" data-total="${esc(r.total_amount)}" title="为此整算单快速执行比例付款">付款</button>`);
            }
            if (r.can_delete) {
                btns.push(`<button type="button" class="btn btn-xs btn-default reim-btn-delete-doc" data-rr-name="${esc(r.rr_name)}" data-is-draft="0" title="作废已提交整算单并冲销凭证（保留审计底稿）">作废</button>`);
            }
            actionHtml = btns.length ? btns.join(" ") : "-";
        }
        const suppTooltipLines = r.supplier_tooltip && r.supplier_tooltip !== "-"
            ? String(r.supplier_tooltip).split("\n").map((s) => s.trim()).filter(Boolean)
            : null;
        const suppSummary = (window.AshanUI && AshanUI.formatCompactSummary)
            ? AshanUI.formatCompactSummary(r.suppliers || r.primary_supplier, {
                label: "供应商",
                unit: "家",
                tooltipLines: suppTooltipLines,
            })
            : { attrs: "", html: esc(r.primary_supplier || r.supplier_preview || r.suppliers || "-") };
        const invSummary = (window.AshanUI && AshanUI.formatCompactSummary)
            ? AshanUI.formatCompactSummary(r.invoice_tooltip || r.invoice_nos, {
                delimiter: /\|\||\n|[、,]/,
                label: "发票号码",
                unit: "张",
                mono: true,
                noInvoiceText: "无发票",
                emptyText: "无发票",
            })
            : { attrs: "", html: esc(r.primary_invoice || r.invoice_preview || "-") };
        const linkedPiSummary = (window.AshanUI && AshanUI.formatCompactSummary)
            ? AshanUI.formatCompactSummary(r.linked_pis, {
                delimiter: /[、,]/,
                label: "关联采购发票",
                unit: "张",
                mono: true,
            })
            : { attrs: "", html: esc(r.linked_pis || "-") };
        const detailSummary = (window.AshanUI && AshanUI.formatDocDetailsCell)
            ? AshanUI.formatDocDetailsCell(detailText, r.doc_details_full, r.doc_details_count || r.item_count, "单据明细")
            : { attrs: "", html: esc(detailText) };

        const overclaimedBadge = r.is_overclaimed
            ? `<span class="ashan-quota-overclaimed-badge reim-btn-quota-inspect" data-pi="${esc(r.overclaimed_pi || '')}" data-bill-no="${esc(r.overclaimed_bill_no || r.primary_invoice || '')}" title="该发票存在重复/超额占用，点击查看全部占用单据">超额占用</span>`
            : "";

        const rawBizMode = String(r.custom_biz_mode || "").trim();
        const isWireMode = rawBizMode.includes("电汇");
        const expModeLabel = r.expense_mode_label || (isWireMode ? "电汇" : (rawBizMode === "现金" || rawBizMode === "现金支付" ? "现金" : "报销"));
        const expModeBadgeCls = isWireMode ? "ashan-status-blue" : (expModeLabel === "现金" ? "ashan-status-amber" : "ashan-status-gray");
        const expModeHtml = `<span class="ashan-status-badge ${expModeBadgeCls}">${esc(expModeLabel)}</span>`;

        const printCount = Math.max(0, parseInt(r.print_count || 0, 10) || 0);
        const listPrintTagHtml = printCount > 0
            ? `<span class="ashan-reim-list-print-tag" title="已打印 ${printCount} 次${r.last_printed_at ? " · 最近: " + esc(r.last_printed_at) : ""}">已打 ${printCount} 次</span>`
            : "";
        const payeeCellText = (expModeLabel === "报销" && r.reimbursement_payee) ? esc(r.reimbursement_payee) : "-";

        return `
            <tr class="ashan-row-clickable ${r.is_draft ? "reim-row-draft" : ""} ${isSelected ? "row-selected" : ""}" data-rr-name="${esc(r.rr_name)}" data-docstatus="${esc(r.docstatus)}" data-key="${esc(key)}">
                <td class="picker-col-sticky-1">${idx + 1}</td>
                <td class="picker-col-sticky-2">
                    <input type="checkbox" class="picker-row-checkbox" data-key="${esc(key)}" ${isSelected ? "checked" : ""} />
                </td>
                <td class="picker-col-company">${compMeta.html}</td>
                <td class="picker-col-docname">
                    <a class="picker-linked-badge picker-doc-clickable-link" href="/desk/reimbursement-request/${encodeURIComponent(r.rr_name)}" data-rr-name="${esc(r.rr_name)}">${esc(r.rr_name)}</a>${listPrintTagHtml}
                </td>
                <td class="picker-col-date">${esc(r.posting_date || "-")}</td>
                <td class="picker-col-status">
                    <span class="ashan-status-badge ${r.is_draft || flt(r.outstanding_amount) > 0.0001 ? "ashan-status-amber" : "ashan-status-green"}">${esc(r.status_label || (r.is_draft ? "草稿" : "已生效"))}</span>${overclaimedBadge}
                </td>
                <td class="picker-col-money picker-money-cell" data-label="待付"><strong>${r.is_draft ? "—" : AshanUI.formatMoney(r.outstanding_amount)}</strong></td>
                <td class="picker-col-money picker-money-cell" data-label="总额">${AshanUI.formatMoney(r.total_amount)}</td>
                <td class="picker-col-status">${expModeHtml}</td>
                <td class="picker-col-supplier"${suppSummary.attrs}>${suppSummary.html}</td>
                <td class="picker-col-bill-no col-w-bill-no"${invSummary.attrs}>${invSummary.html}</td>
                <td class="picker-col-doc-details col-w-fluid"${detailSummary.attrs}>${detailSummary.html}</td>
                <td class="picker-col-linked-doc"${linkedPiSummary.attrs}>${linkedPiSummary.html}</td>
                <td class="picker-col-user text-center text-xs">${payeeCellText}</td>
                <td class="picker-col-user text-center text-xs">${esc(window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-"))}</td>
                <td class="picker-col-action col-w-action text-center">${actionHtml}</td>
            </tr>
        `;
    }

    build_detail_row_html(r, idx) {
        const isDraft = r.docstatus === 0;
        const key = this.get_row_key(r);
        const isSelected = this.selected_map.has(key);
        const compMeta = window.AshanUI?.formatCompanyShort
            ? AshanUI.formatCompanyShort(r.company)
            : { html: `<span class="picker-company-badge">${frappe.utils.escape_html(r.company || "-")}</span>` };
        const esc = frappe.utils.escape_html;
        const actionHtml = r.can_delete ? `<button type="button" class="btn btn-xs btn-default reim-btn-delete-doc" data-rr-name="${esc(r.rr_name)}" data-is-draft="${isDraft ? 1 : 0}" title="${isDraft ? "删除草稿及关联草稿单据" : "作废整算单并冲销凭证（保留审计底稿）"}">${isDraft ? "删除" : "作废"}</button>` : "-";
        const rawBizMode = String(r.custom_biz_mode || "").trim();
        const isWireMode = rawBizMode.includes("电汇");
        const expModeLabel = r.expense_mode_label || (isWireMode ? "电汇" : (rawBizMode === "现金" || rawBizMode === "现金支付" ? "现金" : "报销"));
        const expModeBadgeCls = isWireMode ? "ashan-status-blue" : (expModeLabel === "现金" ? "ashan-status-amber" : "ashan-status-gray");
        const expModeHtml = `<span class="ashan-status-badge ${expModeBadgeCls}">${esc(expModeLabel)}</span>`;
        const payeeCellText = (expModeLabel === "报销" && r.reimbursement_payee) ? esc(r.reimbursement_payee) : "-";
        const rawInv = String(r.invoice_no || "").trim();
        const isNoInv = !rawInv || rawInv === "-" || rawInv === "0" || rawInv === "无票" || rawInv === "无发票" || r.invoice_type === "无发票";
        const invCellHtml = isNoInv
            ? `<span class="ashan-cell-no-inv">无发票</span>`
            : `<span class="font-mono">${esc(rawInv)}</span>`;
        const invAttrs = (!isNoInv && window.AshanUI && AshanUI.buildTooltipAttrs)
            ? AshanUI.buildTooltipAttrs(rawInv, "发票号码", false)
            : "";
        const invTypeText = r.invoice_type || (isNoInv ? "无发票" : "专用发票");
        const invTypeHtml = invTypeText === "无发票"
            ? `<span class="ashan-cell-no-inv">无发票</span>`
            : `<span class="picker-plain-invoice-type">${esc(invTypeText)}</span>`;
        const linkedPi = r.source_pi || r.pi_name || "-";
        const overclaimedBadge = r.is_overclaimed
            ? `<span class="ashan-quota-overclaimed-badge reim-btn-quota-inspect" data-pi="${esc(r.source_pi || '')}" data-bill-no="${esc(rawInv)}" title="该发票存在重复/超额占用，点击查看全部占用单据">超额占用</span>`
            : "";

        return `
            <tr class="ashan-row-clickable ${isDraft ? "reim-row-draft" : ""} ${isSelected ? "row-selected" : ""}" data-rr-name="${esc(r.rr_name)}" data-docstatus="${esc(r.docstatus)}" data-key="${esc(key)}">
                <td class="picker-col-sticky-1">${idx + 1}</td>
                <td class="picker-col-sticky-2">
                    <input type="checkbox" class="picker-row-checkbox" data-key="${esc(key)}" ${isSelected ? "checked" : ""} />
                </td>
                <td class="picker-col-company">${compMeta.html}</td>
                <td class="picker-col-docname">
                    <a class="picker-linked-badge picker-doc-clickable-link" href="/desk/reimbursement-request/${encodeURIComponent(r.rr_name)}" data-rr-name="${esc(r.rr_name)}">${esc(r.rr_name)}</a>
                </td>
                <td class="picker-col-date">${esc(r.posting_date || "-")}</td>
                <td class="picker-col-status">
                    <span class="ashan-status-badge ${isDraft || flt(r.outstanding_amount) > 0.0001 ? "ashan-status-amber" : "ashan-status-green"}">${esc(r.status_label || (isDraft ? "草稿" : "已生效"))}</span>${overclaimedBadge}
                </td>
                <td class="picker-col-status">${expModeHtml}</td>
                <td class="picker-col-supplier">${esc(r.supplier || "-")}</td>
                <td class="picker-col-bill-no col-w-bill-no"${invAttrs}>${invCellHtml}</td>
                <td class="picker-col-status">${invTypeHtml}</td>
                <td class="picker-col-name col-w-item-name"><strong>${esc(r.item_name || r.item_code || "-")}</strong></td>
                <td class="picker-col-spec col-w-spec">${esc(r.spec || "-")}</td>
                <td class="picker-col-qty-val picker-qty-cell"><strong>${flt(r.qty).toFixed(2)}</strong></td>
                <td class="picker-col-uom ashan-cell-center">${esc(r.uom || "个")}</td>
                <td class="picker-col-rate picker-money-cell">${format_rate_display(r.rate)}</td>
                <td class="picker-col-status ashan-cell-center">${flt(r.tax_rate)}%</td>
                <td class="picker-col-money picker-money-cell">${format_currency(r.tax_amount)}</td>
                <td class="picker-col-money picker-money-cell"><strong>${format_currency(r.total_amount || r.amount)}</strong></td>
                <td class="picker-col-linked-doc"><span class="font-mono">${esc(linkedPi)}</span></td>
                <td class="picker-col-user text-center text-xs">${payeeCellText}</td>
                <td class="picker-col-user text-center text-xs">${esc(window.AshanUI ? window.AshanUI.formatUser(r.owner) : (r.owner || "-"))}</td>
                <td class="picker-col-action col-w-action text-center">${actionHtml}</td>
            </tr>
        `;
    }

    build_footer_spec(rows) {
        const list = rows || [];
        if (!list.length) return { key: "__EMPTY__", html: "" };
        const prefix_cols = 3;
        if (this.view_mode === "doc") {
            let totalAmt = 0;
            let totalOut = 0;
            list.forEach((r) => {
                totalAmt += flt(r.total_amount);
                totalOut += flt(r.outstanding_amount);
            });
            return {
                key: `doc|${list.length}|${totalAmt.toFixed(2)}|${totalOut.toFixed(2)}`,
                html: `
                    <tr>
                        <td colspan="${prefix_cols}" class="picker-col-sticky-foot">合计 (共 ${list.length} 笔)</td>
                        <td colspan="3"></td>
                        <td class="picker-money-cell"><strong>${AshanUI.formatMoney(totalOut)}</strong></td>
                        <td class="picker-money-cell"><strong>${AshanUI.formatMoney(totalAmt)}</strong></td>
                        <td colspan="8"></td>
                    </tr>
                `,
            };
        }
        let totalQty = 0;
        let totalTax = 0;
        let totalGrand = 0;
        list.forEach((r) => {
            totalQty += flt(r.qty);
            totalTax += flt(r.tax_amount || 0);
            totalGrand += flt(r.total_amount || r.amount || 0);
        });
        return {
            key: `detail|${list.length}|${totalQty.toFixed(2)}|${totalTax.toFixed(2)}|${totalGrand.toFixed(2)}`,
            html: `
                <tr>
                    <td colspan="${prefix_cols}" class="picker-col-sticky-foot">合计 (共 ${list.length} 笔)</td>
                    <td colspan="9"></td>
                    <td class="picker-qty-cell"><strong>${totalQty.toFixed(2)}</strong></td>
                    <td></td>
                    <td></td>
                    <td></td>
                    <td class="picker-money-cell"><strong>${format_currency(totalTax)}</strong></td>
                    <td class="picker-money-cell"><strong>${format_currency(totalGrand)}</strong></td>
                    <td colspan="4"></td>
                </tr>
            `,
        };
    }
    // =========================================================================
    // Multi-Invoice Manual Entry & Edit Modal Engine
    // =========================================================================

    open_create_reimbursement_modal() {
        this.reset_creation_state(false, null);
        this.show_reimbursement_dialog(__("整算申请明细"));
        this.add_invoice_card();
    }

    populate_reimbursement_editor(data, onBackCb) {
        const isDraft = Number(data.docstatus) === 0;
        const rrName = data.rr_name;
        this.reset_creation_state(true, rrName);
        this.creation.can_delete = Boolean(data.can_delete);
        this.creation.can_create_supplier = data.can_create_supplier !== false;
        const rawEditBizMode = String(data.custom_biz_mode || "").trim();
        this.creation.expense_mode = rawEditBizMode.includes("电汇")
            ? "电汇申请"
            : (rawEditBizMode === "现金" || rawEditBizMode === "现金支付" ? "现金" : "报销");
        this.creation.reimbursement_payee = this.creation.expense_mode === "报销"
            ? String(data.reimbursement_payee || "").trim()
            : "";
        this.show_reimbursement_dialog(
            isDraft ? __("编辑整算草稿 · {0}", [rrName]) : __("修改整算单 · {0}", [rrName]),
            onBackCb
        );
        this.creation.company = data.company;
        this.creation.posting_date = data.posting_date;
        this.creation.title = data.title;
        this.creation.collapse_in_bill = Number(data.collapse_in_bill || 0) ? 1 : 0;
        this.creation.fold_remark = String(data.fold_remark || "").trim();

        if (this.creation.$wrapper) {
            const $compSel = this.creation.$wrapper.find("#modal-reim-company");
            if (data.company && !$compSel.find(`option[value="${frappe.utils.escape_html(data.company)}"]`).length) {
                const escComp = frappe.utils.escape_html(data.company);
                $compSel.append(`<option value="${escComp}">${escComp}</option>`);
            }
            this.creation.$wrapper.find("#field-reim-name").val(rrName);
            this.creation.$wrapper.find("#field-reim-docstatus").text(isDraft ? "草稿" : "已提交修改").removeClass("is-new").addClass("is-draft");
            $compSel.val(data.company || "");
            this.creation.$wrapper.find("#modal-reim-date").val(data.posting_date);
            this.creation.$wrapper.find("#modal-reim-title").val(data.title);
            this.creation.$wrapper.find("#modal-reim-collapse-in-bill").prop("checked", Boolean(this.creation.collapse_in_bill));
            this.creation.$wrapper.find("#modal-reim-collapse-bill-wrap").toggleClass("is-checked", Boolean(this.creation.collapse_in_bill));
            this.creation.$wrapper.find("#modal-reim-fold-remark").val(this.creation.fold_remark);
            this.creation.$wrapper.find("#modal-reim-fold-remark-wrap").toggleClass("ashan-hidden", !Boolean(this.creation.collapse_in_bill));
            this.populate_payee_dropdown(this.creation.$wrapper, this.creation.reimbursement_payee);
            this.sync_expense_mode_ui(this.creation.$wrapper, this.creation.expense_mode);
        }

        if (data.invoices && data.invoices.length) {
            const hasNoInv = data.invoices.some((inv) => inv.invoice_type === "无发票");
            this.creation.mode = hasNoInv ? "no_invoice" : "invoice";
            if (this.creation.$wrapper) {
                const isNo = this.creation.mode === "no_invoice";
                this.creation.$wrapper.find("#modal-reim-mode-segmented .reim-segment-btn").removeClass("active");
                this.creation.$wrapper.find(`#modal-reim-mode-segmented .reim-segment-btn[data-mode="${this.creation.mode}"]`).addClass("active");
                this.sync_mode_banner_ui(this.creation.$wrapper, isNo);
                const $collapseWrap = this.creation.$wrapper.find("#modal-reim-collapse-bill-wrap");
                $collapseWrap.toggleClass("is-checked", Boolean(this.creation.collapse_in_bill));
            }
            data.invoices.forEach((inv) => {
                this.add_invoice_card(inv);
            });
        } else {
            this.add_invoice_card();
        }
        this.recalculate_all();
    }

    async open_manage_reimbursement_modal(rrName, sourceDoc = null) {
        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("整算申请明细 · {0}", [rrName]),
                subtitle: __("正在加载单据详情..."),
                loading: true,
                static: true,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("整算申请明细 · {0}", [rrName]),
                subtitle: __("正在加载单据详情..."),
                loading: true,
                static: true,
                hideFooter: true,
            });
        try {
            const r = await frappe.call({
                method: REIM_API.get_detail,
                args: { rr_name: rrName },
            });
            if (!ws.isCurrentSeq(opened.seq)) return;
            if (r.message) {
                const data = r.message;
                // Current draft editing replaces the old draft bundle atomically;
                // it therefore requires both write and delete permission.
                if (Number(data.docstatus) !== 0 || !data.can_write || !data.can_delete) {
                    this.show_reimbursement_detail_dialog(data);
                    return;
                }
                this.populate_reimbursement_editor(
                    data,
                    sourceDoc ? () => this.show_reimbursement_detail_by_name(rrName) : undefined
                );
            } else {
                ws.close();
            }
        } catch (e) {
            if (ws.isCurrentSeq(opened.seq)) ws.close();
            console.error("Failed to load reimbursement detail:", e);
            frappe.msgprint(e.message || __("加载报销单失败"));
        }
    }

    async show_reimbursement_detail_by_name(rrName, navStack = []) {
        if (!rrName) return;
        const ws = AshanUI.workspaceDrawer;
        const opened = ws.isOpen()
            ? ws.update({
                title: __("报销申请明细 · {0}", [rrName]),
                subtitle: __("正在读取报销单据与发票明细..."),
                loading: true,
                static: false,
                hideFooter: true,
                bumpSeq: true,
            })
            : ws.open({
                title: __("报销申请明细 · {0}", [rrName]),
                subtitle: __("正在读取报销单据与发票明细..."),
                loading: true,
                static: false,
                hideFooter: true,
            });
        try {
            const r = await frappe.call({
                method: REIM_API.get_detail,
                args: { rr_name: rrName },
            });
            if (!ws.isCurrentSeq(opened.seq)) return;
            if (r.message) {
                this.show_reimbursement_detail_dialog(r.message, navStack);
            } else {
                ws.close();
            }
        } catch (e) {
            if (!ws.isCurrentSeq(opened.seq)) return;
            console.error("Failed to load reimbursement detail:", e);
            const { $drawer } = ws.update({
                title: __("报销申请明细 · {0}", [rrName]),
                subtitle: __("加载失败"),
                loading: false,
                bodyHtml: `<div class="ashan-ws-error-box"><span>加载失败：${frappe.utils.escape_html((e && e.message) || "请稍后重试")}</span><button type="button" class="btn btn-xs btn-default" id="reim-ws-retry-btn">重试</button></div>`,
                hideFooter: true,
            });
            $drawer.on("click.wsContent", "#reim-ws-retry-btn", () => {
                this.show_reimbursement_detail_by_name(rrName, navStack);
            });
        }
    }

    show_reimbursement_detail_dialog(data, navStack = []) {
        const isDraft = Number(data.docstatus) === 0;
        const isCancelled = Number(data.docstatus) === 2;
        const self = this;
        const canPay = !isDraft && !isCancelled && flt(data.outstanding_amount) > 0 && data.can_pay !== false;
        const canPrint = data.can_print !== false;
        const navList = Array.isArray(navStack) ? navStack : [];
        const esc = frappe.utils.escape_html;

        const invoiceHtml = (data.invoices || []).map((invoice, invoiceIndex) => {
            const invoiceSubtotal = (invoice.items || []).reduce((acc, it) => acc + flt(it.line_total || 0), 0);
            const itemRows = (invoice.items || []).map((item, itemIndex) => `
                <tr>
                    <td class="ashan-cell-center font-bold text-muted">${itemIndex + 1}</td>
                    <td class="ashan-cell-center font-mono text-muted">${esc(item.item_code || "-")}</td>
                    <td>${esc(item.item_name || "-")}</td>
                    <td>${esc(item.spec || "-")}</td>
                    <td class="ashan-cell-center">${esc(item.uom || "-")}</td>
                    <td class="ashan-cell-right">${flt(item.qty).toFixed(2)}</td>
                    <td class="ashan-cell-right">${format_rate_display(item.rate)}</td>
                    <td class="ashan-cell-center">${flt(item.tax_rate).toFixed(2)}%</td>
                    <td class="ashan-cell-right">${format_currency(item.amount)}</td>
                    <td class="ashan-cell-right">${format_currency(item.tax_amount)}</td>
                    <td class="ashan-cell-right font-bold">${format_currency(item.line_total)}</td>
                    <td>${esc(item.remarks || "-")}</td>
                </tr>
            `).join("") || '<tr><td colspan="12" class="ashan-cell-center text-muted">无物料明细</td></tr>';

            const suppDisplay = invoice.supplier === "其他供应商" && invoice.tax_seller_name
                ? `${invoice.supplier}（原票销方：${invoice.tax_seller_name}）`
                : (invoice.supplier || "-");
            const isNoInvCard = Boolean(invoice.is_no_invoice || invoice.invoice_type === "无发票");
            let invPdfControlHtml = "";
            if (!isNoInvCard) {
                if (invoice.has_pdf && invoice.tax_invoice_pdf) {
                    invPdfControlHtml = `<button type="button" class="reim-btn-inline-pdf reim-detail-view-pdf" data-pdf="${esc(invoice.tax_invoice_pdf)}" data-inv="${esc(invoice.invoice_no || "")}" title="点击预览税局原始发票 PDF">查看原票</button>`;
                } else {
                    const missHint = invoice.pdf_missing_reason || "缺少发票 PDF 原件";
                    invPdfControlHtml = `<span class="reim-inv-pdf-missing-tag" title="${esc(missHint)}">缺原票PDF</span>`;
                }
            }

            return `
                <div class="reim-inv-card">
                    <div class="reim-inv-card-header">
                        <div class="reim-inv-card-title-group">
                            <span class="reim-inv-badge">发票 #${invoiceIndex + 1}</span>
                            <span class="font-bold text-slate-800 text-sm">${esc(invoice.invoice_no || "无发票")}</span>
                        </div>
                        <div class="reim-inv-card-header-right">
                            ${invPdfControlHtml}
                            <span class="ashan-reim-inv-header-total">小计 ${format_currency(invoiceSubtotal)}</span>
                        </div>
                    </div>
                    <div class="ashan-reim-inv-meta-strip">
                        <span class="ashan-reim-inv-meta-pair">
                            <span class="ashan-reim-inv-meta-k">发票类型</span>
                            <span class="ashan-reim-inv-meta-v">${esc(invoice.invoice_type || "-")}</span>
                        </span>
                        <span class="ashan-reim-inv-meta-pair">
                            <span class="ashan-reim-inv-meta-k">发票号码</span>
                            <span class="ashan-reim-inv-meta-v is-mono">${esc(invoice.invoice_no || "无发票")}</span>
                        </span>
                        <span class="ashan-reim-inv-meta-pair">
                            <span class="ashan-reim-inv-meta-k">开票日期</span>
                            <span class="ashan-reim-inv-meta-v is-mono">${esc(invoice.invoice_date || "-")}</span>
                        </span>
                        <span class="ashan-reim-inv-meta-pair">
                            <span class="ashan-reim-inv-meta-k">往来主体</span>
                            <span class="ashan-reim-inv-meta-v">${esc(suppDisplay)}</span>
                        </span>
                    </div>
                    <div class="ashan-po-table-section">
                        <div class="ashan-po-table-wrap">
                            <table class="reim-inv-table ashan-po-item-table">
                                <thead>
                                    <tr>
                                        <th class="ashan-cell-center">#</th>
                                        <th class="ashan-cell-center">物料编号</th>
                                        <th>物料名称</th>
                                        <th>规格</th>
                                        <th class="ashan-cell-center">单位</th>
                                        <th class="ashan-cell-right">数量</th>
                                        <th class="ashan-cell-right">单价</th>
                                        <th class="ashan-cell-center">税率 %</th>
                                        <th class="ashan-cell-right">不含税金额</th>
                                        <th class="ashan-cell-right">税额</th>
                                        <th class="ashan-cell-right">价税合计</th>
                                        <th>备注</th>
                                    </tr>
                                </thead>
                                <tbody>${itemRows}</tbody>
                            </table>
                        </div>
                    </div>
                </div>
            `;
        }).join("") || '<div class="ashan-smart-section text-center text-muted">无发票明细</div>';

        const rawBizDetail = String(data.custom_biz_mode || "").trim();
        const isWireDetail = rawBizDetail.includes("电汇");
        const expModeDetailLabel = data.expense_mode_label || (isWireDetail ? "电汇" : (rawBizDetail === "现金" || rawBizDetail === "现金支付" ? "现金" : "报销"));
        const expModeDetailCls = isWireDetail ? "ashan-status-blue" : (expModeDetailLabel === "现金" ? "ashan-status-amber" : "ashan-status-gray");
        const detailPayeeText = (expModeDetailLabel === "报销" && data.reimbursement_payee) ? String(data.reimbursement_payee).trim() : "-";
        const docStatusText = isDraft
            ? "草稿"
            : (isCancelled ? "已作废" : (flt(data.outstanding_amount) <= 0.0001 ? "已结清" : flt(data.paid_amount) > 0.0001 ? "部分付款" : "待结款"));
        const printCountVal = Math.max(0, parseInt(data.print_count || 0, 10) || 0);
        const printBadgeHtml = AshanUI.formatPrintCountBadge(printCountVal, data.docstatus);
        const statusBadge = (isDraft
            ? '<span class="ashan-status-badge ashan-status-yellow">草稿</span>'
            : (isCancelled
                ? '<span class="ashan-status-badge ashan-status-gray">已作废</span>'
                : (flt(data.outstanding_amount) <= 0.0001
                    ? '<span class="ashan-status-badge ashan-status-green">已结清</span>'
                    : '<span class="ashan-status-badge ashan-status-blue">已提交</span>')))
            + `<span class="ashan-status-badge ${expModeDetailCls}">${esc(expModeDetailLabel)}</span>`
            + `<span class="ashan-detail-print-badge">${printBadgeHtml}</span>`;

        const buildPrintMetaText = (meta) => {
            const cnt = Math.max(0, parseInt(meta.print_count || 0, 10) || 0);
            if (cnt <= 0) {
                return Number(data.docstatus) === 0 ? "草稿预览不计正式打印次数" : "尚未执行正式打印";
            }
            const who = meta.last_printed_by_fullname || meta.last_printed_by || "-";
            const when = meta.last_printed_at || "-";
            return `已打印 ${cnt} 次 · 最近: ${when} (${who})`;
        };

        const flowSectionHtml = AshanUI.buildFlowTraceabilityHtml(
            data.flow_trace,
            data.linked_upstream,
            data.linked_downstream,
            { formatMoney: format_currency }
        );

        let navBannerHtml = "";
        if (navList.length > 0) {
            const crumbsHtml = navList.map((item, idx) => `
                ${idx > 0 ? '<span class="ashan-nav-breadcrumb-sep">❯</span>' : ""}
                <span class="ashan-nav-breadcrumb-item ${idx === 0 ? "is-root" : ""} picker-nav-crumb-jump" data-idx="${idx}">
                    ${idx === 0 ? "起点: " : ""}${esc(item.label || item.doctype)} ${esc(item.name)}
                </span>
            `).join("") + `
                <span class="ashan-nav-breadcrumb-sep">❯</span>
                <span class="ashan-nav-breadcrumb-current">当前: 整算单 ${esc(data.rr_name)}</span>
            `;
            const prevItem = navList[navList.length - 1];
            navBannerHtml = `
                <div class="ashan-doc-nav-banner">
                    <div class="ashan-nav-breadcrumb">
                        <span class="ashan-nav-breadcrumb-prefix">足迹:</span>
                        ${crumbsHtml}
                    </div>
                    <button type="button" class="ashan-nav-back-btn" id="picker-nav-back-btn">
                        ↩ 返回上一单 (${esc(prevItem.label || prevItem.doctype)} ${esc(prevItem.name)})
                    </button>
                </div>
            `;
        }

        const bundle = data.invoice_print_bundle || {};
        const hasRealInvoices = Boolean(bundle.has_real_invoices);
        const canPrintWithInvoices = Boolean(canPrint && hasRealInvoices && bundle.can_print_with_invoices);
        let bundleHeaderStatusHtml = "";
        let bundleAlertHtml = "";
        if (hasRealInvoices) {
            if (bundle.can_print_with_invoices) {
                const noInvSuffix = Number(bundle.no_invoice_count || 0) > 0
                    ? `（另有 ${bundle.no_invoice_count} 项无发票明细）`
                    : "";
                bundleHeaderStatusHtml = `<span class="reim-inv-bundle-status is-ready">原票已齐备：${bundle.unique_pdf_count || bundle.ready_invoice_count || 0} 张 PDF 可连同打印${esc(noInvSuffix)}</span>`;
            } else {
                const missCnt = Number(bundle.missing_invoice_count || 0);
                const statusLabel = bundle.permission_denied ? "缺少税局发票权限（禁止连同打印）" : `缺 ${missCnt} 张原票（禁止连同打印）`;
                bundleHeaderStatusHtml = `<span class="reim-inv-bundle-status is-missing">${esc(statusLabel)}</span>`;
                bundleAlertHtml = `<div class="reim-inv-bundle-alert" role="alert">${esc(bundle.blocked_reason || "缺少发票原件，禁止连同发票打印。")}</div>`;
            }
        }

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("整算申请明细 · {0}", [data.rr_name]),
            badgesHtml: statusBadge,
            subtitle: data.company ? `${data.company} · ${data.posting_date || "-"}` : (data.posting_date || ""),
            size: "extra-large",
            static: false,
            hasCustomFooter: true,
            fields: [{
                fieldtype: "HTML",
                fieldname: "detail_html",
                options: `
                    <div class="reim-v2-modal-container picker-doc-modal-container">
                        ${navBannerHtml}
                        <!-- 1. 打印统计提示 + 审计履历入口 -->
                        <div class="ashan-reim-audit-strip">
                            <div class="ashan-reim-print-meta-bar">
                                <span id="detail-strip-print-badge">${printBadgeHtml}</span>
                                <span id="detail-strip-print-meta">${esc(buildPrintMetaText(data))}</span>
                            </div>
                            <div class="picker-meta-audit-capsule" id="picker-meta-audit-capsule-btn" title="点击查看单据完整操作流转与修改履历">
                                <span class="picker-audit-capsule-icon"></span>
                                <span>创建: ${esc(data.creation || data.posting_date || "-")} (${esc(data.owner_fullname || data.owner || "-")})</span>
                                <span class="picker-audit-sep">·</span>
                                <span>修改: ${esc(data.modified || data.posting_date || "-")} (${esc(data.modified_by_fullname || data.modified_by || "-")})</span>
                                <span class="picker-audit-capsule-hint">履历 ❯</span>
                            </div>
                        </div>

                        <!-- 2. 统一只读信息网格（告别只读输入框，金额与打印信息清晰拆分） -->
                        <div class="ashan-reim-overview-card">
                            <div class="ashan-reim-overview-grid">
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">所属公司</span>
                                    <span class="ashan-reim-overview-val">${esc(data.company || "-")}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">整算申请单号</span>
                                    <span class="ashan-reim-overview-val is-mono">${esc(data.rr_name || "-")}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">支出方式</span>
                                    <span class="ashan-reim-overview-val">${esc(expModeDetailLabel)}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">单据日期</span>
                                    <span class="ashan-reim-overview-val is-mono">${esc(data.posting_date || "-")}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">整算标题</span>
                                    <span class="ashan-reim-overview-val">${esc(data.title || "整算申请")}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">报销人</span>
                                    <span class="ashan-reim-overview-val">${esc(detailPayeeText)}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">制单人</span>
                                    <span class="ashan-reim-overview-val">${esc(data.owner_fullname || data.owner || "-")}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">单据状态</span>
                                    <span class="ashan-reim-overview-val">${esc(docStatusText)}</span>
                                </div>
                            </div>
                            <div class="ashan-reim-finance-strip">
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">整算总额</span>
                                    <span class="ashan-reim-overview-val is-primary">${format_currency(data.total_amount)}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">已付金额</span>
                                    <span class="ashan-reim-overview-val is-paid">${format_currency(data.paid_amount)}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">待付金额</span>
                                    <span class="ashan-reim-overview-val ${flt(data.outstanding_amount) > 0.0001 ? "is-outstanding" : "is-mono"}">${format_currency(data.outstanding_amount)}</span>
                                </div>
                                <div class="ashan-reim-overview-item">
                                    <span class="ashan-reim-overview-label">打印统计</span>
                                    <span class="ashan-reim-overview-val is-mono" id="detail-overview-print-val">${printCountVal > 0 ? `已打印 ${printCountVal} 次` : "未打印"}</span>
                                </div>
                            </div>
                            ${data.can_toggle_bill_folding ? `
                            <div class="ashan-option-strip">
                                <span class="ashan-option-strip-label">账单展示</span>
                                ${AshanUI.buildOptionPill({
                                    wrapId: "detail-reim-collapse-bill-wrap",
                                    inputId: "detail-reim-collapse-in-bill",
                                    label: "账单折叠",
                                    checked: Boolean(Number(data.collapse_in_bill)),
                                    tooltip: "在祺富与吉众月度账单中只显示报销标题和总金额，不逐条展开明细。",
                                    tooltipLabel: "账单折叠说明",
                                    hint: "即时生效",
                                })}
                            </div>
                            ` : ""}
                        </div>

                        <!-- 3. 发票列表 -->
                        <div class="reim-invoice-section">
                            <div class="reim-invoice-section-header">
                                <div class="reim-invoice-section-title">
                                    <strong>发票明细（共 ${(data.invoices || []).length} 张）</strong>
                                </div>
                                ${bundleHeaderStatusHtml}
                            </div>
                            ${bundleAlertHtml}
                            <div class="reim-inv-flow-container">
                                ${invoiceHtml}
                            </div>
                        </div>

                        <!-- 4. 上下游全链路追溯 -->
                        ${flowSectionHtml}
                    </div>
                `,
            }],
        });

        d.$wrapper.addClass("ashan-dialog-abgs");
        d.show();

        const auditHtml = AshanUI.buildEmbeddedAuditDrawerHtml({
            name: data.rr_name,
            creation: data.creation || data.posting_date || "-",
            owner: data.owner_fullname || data.owner || "-",
            modified: data.modified || data.posting_date || "-",
            modifier: data.modified_by_fullname || data.modified_by || "-",
            statusHtml: statusBadge,
        });
        const $auditNodes = $(auditHtml);
        AshanUI.workspaceDrawer.mountAuditDrawer(
            $auditNodes.filter("#picker-audit-drawer-overlay"),
            $auditNodes.filter("#picker-audit-drawer")
        );
        AshanUI.bindFlowTraceEvents(d.$wrapper);

        // 规范底部操作栏（保证可见态最多一个 Primary 高强调按钮）
        const canEdit = (isDraft || (!isCancelled && flt(data.paid_amount) <= 0.0001)) && Boolean(data.can_write);
        const printBtnVariant = (!canPay && !isDraft) ? "ashan-btn-primary" : "ashan-btn-secondary";
        d.footerLeft.empty();
        if (data.can_delete) {
            d.footerLeft.append(`
                <button type="button" class="ashan-btn ashan-btn-row-del" id="btn-detail-delete">
                    ${isDraft ? "删除草稿" : "作废单据"}
                </button>
            `);
        }
        d.footer.empty().append(`
            <button type="button" class="ashan-btn ashan-btn-secondary" id="picker-modal-audit-btn">操作履历</button>
            ${canPrint ? `
                <button type="button" class="ashan-btn ${printBtnVariant}" id="btn-detail-print">打印单据</button>
            ` : ""}
            ${(canPrint && hasRealInvoices) ? `
                <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-detail-print-with-invoices" title="${esc(canPrintWithInvoices ? `合并打印整算单与 ${bundle.unique_pdf_count || bundle.ready_invoice_count || 0} 张发票原件` : (bundle.blocked_reason || "缺少发票原件，禁止连同发票打印"))}" ${canPrintWithInvoices ? "" : "disabled"}>连同发票打印</button>
                <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-detail-print-invoices-only" title="${esc(canPrintWithInvoices ? `单独合并打印本单内 ${bundle.unique_pdf_count || bundle.ready_invoice_count || 0} 张发票原件（不计入整算单打印次数）` : (bundle.blocked_reason || "缺少发票原件，禁止打印发票合集"))}" ${canPrintWithInvoices ? "" : "disabled"}>仅打印发票</button>
            ` : ""}
            ${canEdit ? `
                <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-detail-edit">${isDraft ? "编辑草稿" : "修改单据"}</button>
            ` : ""}
            ${canPay ? `
                <button type="button" class="ashan-btn ashan-btn-primary" id="btn-detail-pay">执行比例付款</button>
            ` : ""}
            <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-detail-close">关闭</button>
        `);

        d.footer.find("#btn-detail-close").on("click", () => d.hide());
        if (canPrint) {
            const handlePrintedUpdate = (printRes) => {
                const updatedBadge = AshanUI.formatPrintCountBadge(printRes.print_count, data.docstatus);
                d.$wrapper.find(".ashan-detail-print-badge").html(updatedBadge);
                d.$wrapper.find("#detail-strip-print-badge").html(updatedBadge);
                d.$wrapper.find("#detail-strip-print-meta").text(buildPrintMetaText(printRes));
                const cnt = Math.max(0, parseInt(printRes.print_count || 0, 10) || 0);
                d.$wrapper.find("#detail-overview-print-val").text(cnt > 0 ? `已打印 ${cnt} 次` : "未打印");
                self.refresh_all({ syncSidebar: false });
            };
            d.footer.find("#btn-detail-print").on("click", () => {
                AshanUI.openReimbursementPrintPreview(data, {
                    onPrinted: handlePrintedUpdate,
                });
            });
            if (canPrintWithInvoices) {
                d.footer.find("#btn-detail-print-with-invoices").on("click", () => {
                    AshanUI.openReimbursementPrintPreview(data, {
                        includeInvoices: true,
                        onPrinted: handlePrintedUpdate,
                    });
                });
                d.footer.find("#btn-detail-print-invoices-only").on("click", () => {
                    AshanUI.openReimbursementPrintPreview(data, {
                        invoicesOnly: true,
                        onPrinted: handlePrintedUpdate,
                    });
                });
            }
        }
        if (canEdit) {
            d.footer.find("#btn-detail-edit").on("click", () => {
                self.populate_reimbursement_editor(data, () => self.show_reimbursement_detail_by_name(data.rr_name));
            });
        }
        if (canPay) {
            d.footer.find("#btn-detail-pay").on("click", () => {
                const firstSupp = (data.invoices && data.invoices[0]) ? data.invoices[0].supplier : "";
                self.open_reimbursement_payment_modal(data.rr_name, firstSupp, data.outstanding_amount, data.total_amount, data);
            });
        }
        if (data.can_delete) {
            d.footerLeft.find("#btn-detail-delete").on("click", () => {
                self.confirm_delete_reimbursement(data.rr_name, isDraft, () => {
                    d.hide();
                });
            });
        }

        const $drawer = d.$wrapper;
        AshanUI.bindHoverTooltip($drawer);
        $drawer.on("click.wsContent", ".reim-detail-view-pdf", function () {
            const pdfUrl = $(this).attr("data-pdf") || "";
            const invNo = $(this).attr("data-inv") || "";
            if (pdfUrl && window.AshanUI && typeof AshanUI.openPdfPreviewDialog === "function") {
                AshanUI.openPdfPreviewDialog(pdfUrl, `发票原件 · ${invNo || "PDF"}`);
            }
        });
        $drawer.on("change.wsContent", "#detail-reim-collapse-in-bill", function () {
            const $chk = $(this);
            const nextVal = $chk.is(":checked") ? 1 : 0;
            $chk.prop("disabled", true);
            $drawer.find("#detail-reim-collapse-bill-wrap").toggleClass("is-checked", Boolean(nextVal));
            AshanUI.toggleBillFoldingWithRemark({
                rrName: data.rr_name,
                nextVal: nextVal,
                onSuccess(res) {
                    $chk.prop("disabled", false);
                    data.collapse_in_bill = res.collapse_in_bill;
                    $chk.prop("checked", Boolean(res.collapse_in_bill));
                    $drawer.find("#detail-reim-collapse-bill-wrap").toggleClass("is-checked", Boolean(res.collapse_in_bill));
                    frappe.show_alert({
                        message: res.collapse_in_bill ? __("已开启账单折叠：账单将仅展示整算标题") : __("已关闭账单折叠：账单将展开明细"),
                        indicator: "green",
                    }, 4);
                },
                onCancel() {
                    $chk.prop("disabled", false).prop("checked", !nextVal);
                    $drawer.find("#detail-reim-collapse-bill-wrap").toggleClass("is-checked", !nextVal);
                },
            });
        });
        $drawer.on("click.wsContent", "#picker-meta-audit-capsule-btn, #picker-modal-audit-btn", function () {
            AshanUI.workspaceDrawer.openAudit();
            AshanUI.workspaceDrawer.loadAuditTimeline("Reimbursement Request", data.rr_name, $drawer);
        });
        $drawer.on("click.wsContent", "#picker-audit-drawer-close-btn, #picker-audit-drawer-overlay", function () {
            AshanUI.workspaceDrawer.closeAudit();
        });
        $drawer.on("click.wsContent", "#picker-nav-back-btn", function () {
            if (!navList.length) return;
            const prev = navList[navList.length - 1];
            const nextStack = navList.slice(0, -1);
            self.open_doc_in_drawer(prev.doctype, prev.name, nextStack);
        });
        $drawer.on("click.wsContent", ".picker-nav-crumb-jump", function () {
            const targetIdx = parseInt($(this).attr("data-idx"), 10);
            if (isNaN(targetIdx) || targetIdx < 0 || targetIdx >= navList.length) return;
            const target = navList[targetIdx];
            const nextStack = navList.slice(0, targetIdx);
            self.open_doc_in_drawer(target.doctype, target.name, nextStack);
        });
        $drawer.on("click.wsContent", ".picker-doc-modal-link", function () {
            const targetDt = $(this).attr("data-doctype");
            const targetName = $(this).attr("data-name");
            if (!targetDt || !targetName) return;
            const rootStack = [...navList, {
                doctype: "Reimbursement Request",
                name: data.rr_name,
                label: "整算单",
            }];
            self.open_doc_in_drawer(targetDt, targetName, rootStack);
        });
    }

    async open_reimbursement_payment_modal(rr_name, supplier, default_amt, grand_total = 0, source_doc = null, row_meta = null) {
        const self = this;
        const outstandingAmt = flt(default_amt) > 0 ? flt(default_amt) : 0;
        const totalOrderAmt = flt(grand_total) > 0 ? flt(grand_total) : (outstandingAmt > 0 ? outstandingAmt : 0);
        const alreadyPaidAmt = Math.max(0, flt(totalOrderAmt - outstandingAmt, 2));

        let targetCompany = source_doc?.company || row_meta?.company || "";
        let bizMode = source_doc?.custom_biz_mode || row_meta?.custom_biz_mode || "";
        let isNoInvoice = false;
        if (source_doc && Array.isArray(source_doc.invoices) && source_doc.invoices.length) {
            isNoInvoice = source_doc.invoices.every((inv) => inv.invoice_type === "无发票");
        } else if (row_meta && row_meta.is_no_invoice !== undefined) {
            isNoInvoice = Boolean(row_meta.is_no_invoice);
        }

        if (!targetCompany || !bizMode) {
            try {
                const detailRes = await frappe.call({
                    method: REIM_API.get_detail,
                    args: { rr_name: rr_name },
                });
                const detailDoc = detailRes && detailRes.message;
                if (detailDoc) {
                    if (!targetCompany) targetCompany = detailDoc.company || "";
                    if (!bizMode) bizMode = detailDoc.custom_biz_mode || "";
                    if (Array.isArray(detailDoc.invoices) && detailDoc.invoices.length) {
                        isNoInvoice = detailDoc.invoices.every((inv) => inv.invoice_type === "无发票");
                    }
                }
            } catch (err) {
                console.warn("Failed to resolve reimbursement detail before payment:", err);
            }
        }
        const isWireMode = String(bizMode || "").includes("电汇");

        let accounts = [];
        if (targetCompany) {
            try {
                const accRes = await frappe.call({
                    method: "ashan_cn_procurement.reimbursement.api.get_quick_pay_accounts",
                    args: { company: targetCompany },
                });
                accounts = (accRes && accRes.message && accRes.message.accounts) || [];
            } catch (err) {
                console.error("Failed to load payment ledger accounts:", err);
            }
        }

        if (!accounts.length) {
            frappe.msgprint(__("未能获取公司【{0}】的可用付款账单科目，请先在会计科目中核对现金/银行科目。", [targetCompany || "-"]));
            return;
        }

        const accountOptions = accounts.map((a) => ({
            label: a.account_name || a.label || a.paid_from_account,
            value: a.paid_from_account,
        }));

        const findAccount = (predicate) => accounts.find(predicate)?.paid_from_account || "";
        const defaultAccount = isWireMode
            ? (findAccount((a) => (a.account_name || "") === "银行")
                || findAccount((a) => a.account_type === "Bank")
                || accounts[0].paid_from_account)
            : (isNoInvoice
                ? (findAccount((a) => (a.account_name || "") === "无票支出")
                    || findAccount((a) => (a.account_name || "").includes("无票"))
                    || accounts[0].paid_from_account)
                : (findAccount((a) => (a.account_name || "") === "现金-孟祥山")
                    || findAccount((a) => (a.account_name || "").includes("孟祥山"))
                    || findAccount((a) => a.account_type === "Cash")
                    || accounts[0].paid_from_account));

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("整算付款 · 智能分期付款"),
            size: "medium",
            static: true,
            onBack: source_doc ? () => self.show_reimbursement_detail_by_name(rr_name) : undefined,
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
                    label: __("付款方式 / 出账账单"),
                    fieldtype: "Select",
                    options: accountOptions,
                    default: defaultAccount,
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
                    label: __("银行交易流水号 / 付款参考号"),
                    fieldtype: "Data",
                    placeholder: "选填，例如：WT-BANK-20260829-001 或 银行回单号",
                },
                {
                    fieldname: "remarks",
                    label: __("付款备注"),
                    fieldtype: "Small Text",
                    default: `整算付款出账（${isWireMode ? "电汇" : (String(bizMode || "").trim() === "现金" ? "现金" : "报销")}） · 整算单: ${rr_name} · 收款方: ${supplier || "-"}`,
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
                    frappe.msgprint(__("本次付款金额 (¥ {0}) 不能大于待结款余额 (¥ {1})！", [payAmt.toFixed(2), outstandingAmt.toFixed(2)]));
                    return;
                }
                if (!values.paid_from_account) {
                    frappe.msgprint(__("请选择出账账单科目！"));
                    return;
                }
                const selectedOpt = accountOptions.find((o) => o.value === values.paid_from_account);
                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.reimbursement_picker_service.create_reimbursement_payment_entry",
                        args: {
                            rr_name: rr_name,
                            paid_amount: values.paid_amount,
                            paid_from_account: values.paid_from_account,
                            mode_of_payment: selectedOpt ? selectedOpt.label : "",
                            posting_date: values.posting_date,
                            reference_no: values.reference_no,
                            remarks: values.remarks,
                        },
                    });
                    if (r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("报销付款单生成成功！"),
                            indicator: "green",
                        }, 5);
                        self.refresh_all({ syncSidebar: true });
                        if (source_doc) {
                            self.show_reimbursement_detail_by_name(rr_name);
                        } else {
                            d.hide();
                        }
                    }
                } catch (err) {
                    console.error("Failed to create reimbursement payment entry:", err);
                    frappe.msgprint(err.message || __("生成付款单失败"));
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

            d.$wrapper.find("#smart-rr-pay-current-amt").text(format_currency(currentPay));
            d.$wrapper.find("#smart-rr-pay-current-pct").text(`${currentPct}%`);
            d.$wrapper.find("#smart-rr-pay-remain-amt").text(format_currency(remainAfter));
            d.$wrapper.find("#smart-rr-pay-remain-pct").text(`${remainPct}%`);

            d.$wrapper.find("#smart-rr-bar-paid").css("width", `${Math.min(100, flt(paidPct))}%`);
            d.$wrapper.find("#smart-rr-bar-current").css("width", `${Math.min(100, flt(currentPct))}%`);

            if (currentPay > outstandingAmt + 0.01) {
                d.$wrapper.find("#smart-rr-pay-remain-badge").addClass("warning").html(`超出待结款欠款 ¥ ${format_currency(currentPay - outstandingAmt)}`);
            } else {
                d.$wrapper.find("#smart-rr-pay-remain-badge").removeClass("warning").html(`付款后剩余待结: <strong>${format_currency(remainAfter)}</strong> (${remainPct}%)`);
            }
        };

        const pay_info_html = `
            <div class="ashan-payment-calc-card">
                <div class="ashan-smart-grid-3">
                    <div><span class="text-xs text-muted">整算单号:</span> <span class="font-mono text-primary font-bold">${frappe.utils.escape_html(rr_name)}</span></div>
                    <div><span class="text-xs text-muted">涉及商户:</span> <span class="font-bold text-slate-800">${frappe.utils.escape_html(supplier || '-')}</span></div>
                    <div><span class="text-xs text-muted">整算总额:</span> <span class="font-mono text-slate-700 font-bold">${format_currency(totalOrderAmt)}</span></div>
                </div>

                <div class="ashan-payment-divider">
                    <div class="ashan-payment-preset-header">
                        <span class="text-xs font-bold text-slate-700">快捷比例分期付款:</span>
                        <span class="ashan-remain-badge" id="smart-rr-pay-remain-badge">付款后剩余待结: <strong>${format_currency(0)}</strong></span>
                    </div>
                    <div class="ashan-percent-pill-group">
                        <button type="button" class="ashan-percent-pill" data-pct="20">20% 预付/定金</button>
                        <button type="button" class="ashan-percent-pill" data-pct="30">30% 进度款</button>
                        <button type="button" class="ashan-percent-pill" data-pct="50">50% 中期款</button>
                        <button type="button" class="ashan-percent-pill" data-pct="80">80% 阶段款</button>
                        <button type="button" class="ashan-percent-pill active" data-pct="100">100% 全额结清</button>
                    </div>
                </div>

                <div class="ashan-payment-progress-wrap">
                    <div class="ashan-payment-progress-labels">
                        <span>已结累计: ${format_currency(alreadyPaidAmt)}</span>
                        <span>本次实付: <strong class="text-blue-600 font-mono" id="smart-rr-pay-current-amt">${format_currency(outstandingAmt)}</strong> (<span id="smart-rr-pay-current-pct">100%</span>)</span>
                    </div>
                    <div class="ashan-payment-progress-bar">
                        <div class="ashan-progress-paid ashan-progress-init-0" id="smart-rr-bar-paid"></div>
                        <div class="ashan-progress-current ashan-progress-init-100" id="smart-rr-bar-current"></div>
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
        d.$wrapper.off("input.reimPay change.reimPay");
        d.$wrapper.on("input.reimPay change.reimPay", 'input[data-fieldname="paid_amount"]', function () {
            $payWrap.find(".ashan-percent-pill").removeClass("active");
            const val = flt($(this).val());
            update_calculations(val);
        });

        update_calculations(outstandingAmt);
    }

    can_auto_issue_stock() {
        if (this.kpis && typeof this.kpis.can_auto_issue_stock === "boolean") {
            return this.kpis.can_auto_issue_stock;
        }
        return Boolean(
            frappe.model
            && typeof frappe.model.can_create === "function"
            && frappe.model.can_create("Stock Entry")
            && typeof frappe.model.can_submit === "function"
            && frappe.model.can_submit("Stock Entry")
        );
    }

    resolve_default_company() {
        const comps = this.companies.length
            ? this.companies
            : (window.AshanWorkContext?.getCompanies?.() || []);
        if (window.AshanWorkContext?.resolveDefaultCompany) {
            return window.AshanWorkContext.resolveDefaultCompany(comps) || null;
        }
        if (comps.length === 1) return comps[0];
        return this.active_company && this.active_company !== "All" ? this.active_company : null;
    }

    reset_creation_state(isEdit = false, rrName = null) {
        if (this.creation.payee_selector && typeof this.creation.payee_selector.destroy === "function") {
            try { this.creation.payee_selector.destroy(); } catch (e) {}
        }
        this.creation.payee_selector = null;
        this.creation.is_edit = isEdit;
        this.creation.current_rr_name = rrName;
        this.creation.can_delete = false;
        this.creation.company = this.resolve_default_company();
        this.creation.posting_date = window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today());
        this.creation.title = "";
        this.creation.expense_mode = "报销";
        this.creation.reimbursement_payee = "";
        this.creation.auto_receive_stock = 1;
        this.creation.auto_issue_stock = 0;
        this.creation.collapse_in_bill = 0;
        this.creation.fold_remark = "";
        this.creation.mode = "invoice";
        this.creation.invoices = [];
        this.creation.invoice_counter = 0;
        this.creation.$wrapper = null;
    }

    populate_payee_dropdown($wrapper, preferredPayee = null) {
        if (!$wrapper || !$wrapper.length) return;
        const $inp = $wrapper.find("#modal-reim-payee");
        if (!$inp.length) return;
        const targetVal = preferredPayee !== null
            ? String(preferredPayee || "").trim()
            : String(this.creation.reimbursement_payee || $inp.val() || "").trim();

        const me = this;
        if (!this.creation.payee_selector || !$inp.data("ashanPayeeMounted")) {
            $inp.data("ashanPayeeMounted", 1);
            this.creation.payee_selector = AshanUI.mountReimbursementPayeeSelector({
                $input: $inp,
                getPayees: () => me.cached_payees || [],
                setPayees: (list) => {
                    me.cached_payees = Array.isArray(list) ? list : [];
                },
                initialValue: targetVal,
                onChange: (nm, isUserAction) => {
                    me.creation.reimbursement_payee = String(nm || "").trim();
                    if (isUserAction) {
                        me.mark_creation_dirty();
                    }
                },
            });
        } else {
            this.creation.payee_selector.setPayees(this.cached_payees || []);
            if (preferredPayee !== null) {
                this.creation.payee_selector.setValue(targetVal);
            }
        }
        if (preferredPayee !== null) {
            this.creation.reimbursement_payee = targetVal;
        }
    }

    open_payee_manager_dialog(opts = {}) {
        const me = this;
        return AshanUI.openReimbursementPayeeManagerDialog({
            initialPayees: me.cached_payees || [],
            onChanged: (list) => {
                me.cached_payees = Array.isArray(list) ? list : [];
                me.populate_payee_dropdown(me.creation.$wrapper);
            },
            onSelect: typeof opts.onSelect === "function"
                ? opts.onSelect
                : (me.creation.$wrapper ? (nm) => {
                    me.creation.reimbursement_payee = nm;
                    me.populate_payee_dropdown(me.creation.$wrapper, nm);
                    me.mark_creation_dirty();
                } : undefined),
        });
    }

    show_reimbursement_dialog(title, onBackCb = null) {
        this.creation.dialog = null;

        const isEdit = this.creation.is_edit;
        const me = this;

        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: title || __("整算申请明细"),
            size: "extra-large",
            static: true,
            hasCustomFooter: true,
            onBack: onBackCb,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "root_html",
                },
            ],
        });

        d.$wrapper.addClass("ashan-dialog-abgs");
        this.creation.dialog = d;
        d.show();

        // 规范三阶操作按钮：删除草稿(左) | 取消 | 保存为草稿 | 保存为正式单据
        if (isEdit && this.creation.can_delete) {
            d.footerLeft.append(`
                <button type="button" class="ashan-btn ashan-btn-row-del" id="btn-reim-dialog-delete">删除草稿</button>
            `);
            d.footerLeft.find("#btn-reim-dialog-delete").on("click", () => {
                me.confirm_delete_reimbursement(me.creation.current_rr_name, true, () => {
                    me.close_dialog();
                });
            });
        }
        d.footer.empty().append(`
            <button type="button" class="ashan-btn ashan-btn-secondary" id="btn-reim-dialog-cancel">取消</button>
            <button type="button" class="ashan-btn ashan-btn-draft" id="btn-reim-dialog-draft">保存为草稿</button>
            <button type="button" class="ashan-btn ashan-btn-primary" id="btn-reim-dialog-submit">保存为正式单据</button>
            <button type="button" class="ashan-btn ashan-btn-secondary ashan-hidden" id="btn-reim-picker-back">返回整算明细</button>
            <button type="button" class="ashan-btn ashan-btn-primary ashan-hidden" id="btn-reim-picker-confirm">确认导入选中发票 (0)</button>
        `);

        d.footer.find("#btn-reim-dialog-cancel").on("click", () => me.close_dialog());
        d.footer.find("#btn-reim-dialog-draft").on("click", () => me.submit_manual_reimbursement(1));
        d.footer.find("#btn-reim-dialog-submit").on("click", () => me.submit_manual_reimbursement(0));
        d.footer.find("#btn-reim-picker-back").on("click", () => me.close_invoice_picker_view());
        d.footer.find("#btn-reim-picker-confirm").on("click", () => me.confirm_invoice_picker_selection());

        const $wrapper = d.fields_dict.root_html.$wrapper;
        this.creation.$wrapper = $wrapper;
        $wrapper.html(this.get_creation_dialog_html());

        this.populate_company_dropdown($wrapper);
        this.populate_payee_dropdown($wrapper, this.creation.reimbursement_payee);
        if (!this.cached_payees || !this.cached_payees.length) {
            frappe.call({ method: REIM_API.get_payees, args: { txt: "", limit: 200 } }).then((res) => {
                if (Array.isArray(res.message)) {
                    me.cached_payees = res.message;
                    me.populate_payee_dropdown(me.creation.$wrapper, me.creation.reimbursement_payee);
                }
            }).catch(() => {});
        }
        this.bind_creation_dialog_events($wrapper);
        AshanUI.bindHoverTooltip(d.$wrapper);
        this.preload_tax_invoices(true);
    }

    close_dialog() {
        if (this.creation.payee_selector && typeof this.creation.payee_selector.destroy === "function") {
            try { this.creation.payee_selector.destroy(); } catch (e) {}
        }
        this.creation.payee_selector = null;
        if (this.creation.dialog) {
            try {
                this.creation.dialog.hide();
            } catch (e) {}
            this.creation.dialog = null;
        }
        this.creation.$wrapper = null;
    }

    populate_company_dropdown($wrapper) {
        const $sel = $wrapper.find("#modal-reim-company");
        $sel.empty();
        const fallbackComps = window.AshanWorkContext?.getCompanies?.() || [];
        const comps = this.companies.length
            ? this.companies
            : (fallbackComps.length ? fallbackComps : [this.creation.company].filter(Boolean));
        if (comps.length === 1 && !this.creation.company) {
            this.creation.company = comps[0];
        }
        if (!this.creation.company || !comps.includes(this.creation.company)) {
            this.creation.company = comps.length === 1 ? comps[0] : null;
        }
        if (!this.creation.company) {
            $sel.append('<option value="" selected>请选择所属公司...</option>');
        }
        comps.forEach((c) => {
            const escComp = frappe.utils.escape_html(c);
            $sel.append(`<option value="${escComp}">${escComp}</option>`);
        });
        $sel.val(this.creation.company || "");
    }

    get_creation_dialog_html() {
        const isEdit = Boolean(this.creation.is_edit);
        const curName = this.creation.current_rr_name || "RR-新单待生成";
        const todayStr = window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today());
        const applicantName = frappe.user ? frappe.user.full_name() : (frappe.session.user_fullname || frappe.session.user || "当前用户");
        const isDirectMode = this.creation.expense_mode === "现金" || this.creation.expense_mode === "电汇申请";

        return `
            <div class="reim-v2-modal-container">
                <div id="modal-reim-form-view" class="reim-modal-form-view">
                <!-- 1. 支出方式前置切换 + 核心要素对称卡片 -->
                <div class="ashan-po-context-card">
                    <div class="ashan-option-strip ashan-option-strip--lead" id="modal-reim-expense-mode-bar">
                        <span class="ashan-option-strip-label"><strong>支出方式</strong> <span class="ashan-req">*</span></span>
                        <div class="reim-segmented-control" id="modal-reim-expense-mode-segmented">
                            <button type="button" class="reim-segment-btn ${this.creation.expense_mode === '现金' ? 'active' : ''}" data-expense-mode="现金">现金</button>
                            <button type="button" class="reim-segment-btn ${!isDirectMode ? 'active' : ''}" data-expense-mode="报销">报销</button>
                            <button type="button" class="reim-segment-btn ${this.creation.expense_mode === '电汇申请' ? 'active' : ''}" data-expense-mode="电汇申请">电汇</button>
                        </div>
                        <span class="ashan-option-strip-hint" id="modal-reim-expense-mode-hint">
                            ${this.creation.expense_mode === '电汇申请'
                                ? '公司银行直接电汇支出，默认录入税务发票，无需填写报销人。'
                                : (this.creation.expense_mode === '现金'
                                    ? '公司现金直接支出，支持有发票与无发票，无需填写报销人。'
                                    : '个人垫付后公司报销，须选择已保存的报销人；支持有发票与无发票。')}
                        </span>
                    </div>
                    <div class="ashan-po-form-grid">
                        <!-- 1. 所属公司* -->
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                            <select id="modal-reim-company" class="ashan-po-input"></select>
                        </div>

                        <!-- 2. 整算申请单号 -->
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">整算申请单号</label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="field-reim-name" value="${curName}" readonly tabindex="-1" />
                        </div>

                        <!-- 3. 单据状态 (新建单据 / 草稿 / 已提交) -->
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据状态</label>
                            <div class="ashan-status-display ${isEdit ? 'is-draft' : 'is-new'}" id="field-reim-docstatus">
                                ${isEdit ? '草稿' : '新建单据'}
                            </div>
                        </div>

                        <!-- 4. 单据日期 -->
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label">单据日期</label>
                            <input type="date" class="ashan-po-input ashan-po-input-readonly" id="modal-reim-date" value="${todayStr}" readonly tabindex="-1" />
                        </div>

                        <!-- 5. 报销人* (仅选择「报销」时显示并必填；支持搜索选择及下拉底部快捷新增) -->
                        <div class="ashan-po-form-group ${isDirectMode ? 'reim-v2-hidden' : ''}" id="modal-reim-payee-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>报销人</strong> <span class="ashan-req">*</span></label>
                                <button type="button" class="ashan-btn-quick-create-link" id="modal-reim-manage-payee-btn">报销人管理</button>
                            </div>
                            <div class="ashan-suggest-wrapper ashan-payee-suggest-wrap">
                                <input type="text" id="modal-reim-payee" class="ashan-po-input" placeholder="搜索或选择报销人（支持快捷新增）..." autocomplete="off" />
                            </div>
                        </div>

                        <!-- 6. 制单人* -->
                        <div class="ashan-po-form-group">
                            <label class="ashan-po-label"><strong>制单人</strong> <span class="ashan-req">*</span></label>
                            <input type="text" class="ashan-po-input ashan-po-input-readonly" id="modal-reim-applicant" value="${frappe.utils.escape_html(applicantName)}" readonly tabindex="-1" />
                        </div>

                        <!-- 7. 整算标题*（通栏整行，输入实时同步无流程明细备注） -->
                        <div class="ashan-po-form-group reim-title-full-row" id="modal-reim-title-group">
                            <div class="ashan-po-label-row">
                                <label class="ashan-po-label"><strong>整算标题</strong> <span class="ashan-req">*</span></label>
                                <button type="button" class="ashan-btn-quick-create-link" id="modal-reim-sync-title-remark-btn" title="立即将当前标题覆盖同步到全部未锁定的无采购流程明细备注">同步标题至备注</button>
                            </div>
                            <input type="text" id="modal-reim-title" class="ashan-po-input" placeholder="输入整算事由与标题（自动填充无采购流程行备注，如：2026年11月轿车ETC）..." value="${frappe.utils.escape_html(this.creation.title || '')}" />
                        </div>
                    </div>

                    <div class="ashan-option-strip" id="modal-reim-options-strip">
                        <span class="ashan-option-strip-label">入库与账单</span>
                        ${AshanUI.buildOptionPill({
                            wrapId: "modal-reim-auto-stock-wrap",
                            inputId: "modal-reim-auto-stock",
                            label: "自动入库",
                            checked: Boolean(this.creation.auto_receive_stock),
                            tooltip: "如果整算的物料是库存类型，提交后系统会自动入库；餐费、杂费等非库存项不会入库。",
                            tooltipLabel: "自动入库说明",
                        })}
                        ${this.can_auto_issue_stock() ? AshanUI.buildOptionPill({
                            wrapId: "modal-reim-auto-issue-wrap",
                            inputId: "modal-reim-auto-issue",
                            label: "自动出库",
                            checked: Boolean(this.creation.auto_issue_stock),
                            disabled: !this.creation.auto_receive_stock,
                            tooltip: "自动入库后，顺便把库存物料全部领用出库（需先开启自动入库）。",
                            tooltipLabel: "自动出库说明",
                        }) : ""}
                        ${(frappe.boot && frappe.boot.ashan_can_manage_bill_folding) ? AshanUI.buildOptionPill({
                            wrapId: "modal-reim-collapse-bill-wrap",
                            inputId: "modal-reim-collapse-in-bill",
                            label: "账单折叠",
                            checked: Boolean(this.creation.collapse_in_bill),
                            tooltip: "在祺富账单与吉众账单中只显示整算标题和总金额，不逐条展开明细。",
                            tooltipLabel: "账单折叠说明",
                        }) : ""}
                    </div>
                </div>

                <!-- 2. 发票明细工作区 (纯净单行表头与官方新增发票) -->
                <div class="reim-invoice-section">
                    <div class="reim-invoice-section-header">
                        <div class="reim-invoice-section-title-wrap">
                            <span class="reim-invoice-section-title">整算明细</span>
                            <div class="reim-segmented-control modal-reim-mode-segmented" id="modal-reim-mode-segmented">
                                <button type="button" class="reim-segment-btn ${this.creation.mode === 'invoice' ? 'active' : ''}" data-mode="invoice">有发票整算</button>
                                <button type="button" class="reim-segment-btn ${this.creation.mode === 'no_invoice' ? 'active' : ''}" data-mode="no_invoice">无发票整算</button>
                            </div>
                        </div>
                        <div class="reim-invoice-section-actions">
                            <button type="button" class="reim-btn-secondary-inline ${this.creation.mode === 'no_invoice' ? 'reim-v2-hidden' : ''}" id="modal-reim-select-invoice-btn">
                                选择发票
                            </button>
                            <button type="button" class="reim-btn-add-inv-card" id="modal-reim-add-inv-btn">
                                ${this.creation.mode === 'no_invoice' ? '添加支出明细' : '添加发票'}
                            </button>
                        </div>
                    </div>

                    <!-- 模式单行提示区 (严格区隔有发票与无发票) -->
                    <div class="ashan-mode-note-strip ${this.creation.mode === 'no_invoice' ? 'is-neutral' : ''}" id="modal-reim-mode-banner">
                        <span class="ashan-mode-note-tag" id="modal-reim-banner-title">
                            ${this.creation.mode === 'no_invoice' ? '无发票模式' : '有发票模式'}
                        </span>
                        <span class="ashan-mode-note-sep">|</span>
                        <span id="modal-reim-banner-desc">
                            ${this.creation.mode === 'no_invoice'
                                ? '系统自动编号，税率锁定 0%；若有税务发票请切换至「有发票整算」单独建单。'
                                : '仅录入专票或普票，必须填真实发票号（禁止填“无发票”）；无票支出请切至「无发票整算」单独建单。'}
                        </span>
                    </div>

                    <!-- 批量统一物料与多卡快捷控制区 -->
                    <div class="reim-batch-toolbar" id="reim-batch-toolbar">
                        <div class="reim-batch-item-controls">
                            <span class="reim-batch-label">统一物料</span>
                            <span class="reim-batch-code-pill is-empty" id="reim-batch-item-code-display">未选</span>
                            <div class="picker-suggest-wrapper reim-batch-item-wrap">
                                <input type="text" id="reim-batch-item-input" class="reim-v2-input-control reim-batch-item-input" placeholder="输入物料编号、名称或规格..." autocomplete="off" />
                                <div class="picker-suggest-dropdown" id="reim-batch-item-dd"></div>
                                <input type="hidden" id="reim-batch-item-code" />
                                <input type="hidden" id="reim-batch-item-name" />
                                <input type="hidden" id="reim-batch-item-spec" />
                                <input type="hidden" id="reim-batch-item-uom" />
                            </div>
                            <span class="reim-batch-spec-hint is-hidden" id="reim-batch-item-spec-hint"></span>
                            <button type="button" class="reim-btn-secondary-inline" id="reim-btn-batch-fill-empty-item" title="仅填入当前尚未选择物料的无采购流程明细行">填入未选物料行</button>
                            <button type="button" class="reim-btn-secondary-inline" id="reim-btn-batch-overwrite-item" title="将全部无采购流程明细行替换为所选物料（已关联采购发票明细保持锁定）">覆盖全部无流程行</button>
                        </div>
                        <div class="reim-batch-quick-actions">
                            <button type="button" class="reim-btn-secondary-inline" id="reim-btn-batch-sync-remark" title="将上方整算标题覆盖同步到全部未锁定的无采购流程明细行备注">同步标题至备注</button>
                            <button type="button" class="reim-btn-secondary-inline reim-v2-hidden" id="reim-btn-toggle-all-cards" title="全部折叠或展开当前发票卡片">全部折叠</button>
                        </div>
                    </div>

                    <!-- Invoices List Container -->
                    <div class="reim-inv-flow-container" id="modal-reim-invoices-container"></div>
                </div>

                <!-- 3. 底部纯净汇总条 (左侧草稿状态 + 右侧汇总数字) -->
                <div class="reim-v2-summary-bar">
                    <div class="reim-draft-status-pill ${isEdit ? 'is-saved' : ''}" id="modal-reim-draft-status">
                        <span>${isEdit ? `已保存草稿 · ${frappe.utils.escape_html(curName)}` : '新建未保存'}</span>
                    </div>
                    <div class="reim-v2-summary-stats">
                        <div class="reim-v2-stat-item">
                            <span class="reim-v2-stat-label">已录发票</span>
                            <span class="reim-v2-stat-val" id="modal-reim-sum-inv-count">0 张</span>
                        </div>
                        <div class="reim-v2-stat-item">
                            <span class="reim-v2-stat-label">涉及商户</span>
                            <span class="reim-v2-stat-val" id="modal-reim-sum-supp-count">0 个</span>
                        </div>
                        <div class="reim-v2-stat-item">
                            <span class="reim-v2-stat-label">本次整算总额 (应付)</span>
                            <span class="reim-v2-stat-val primary" id="modal-reim-sum-grand-total">¥ 0.00</span>
                        </div>
                    </div>
                </div>
                </div>
                <div id="modal-reim-invoice-picker-view" class="reim-modal-picker-view reim-v2-hidden"></div>
            </div>
        `;
    }

    bind_creation_dialog_events($wrapper) {
        const me = this;

        $wrapper.on("change", "#modal-reim-company", function () {
            me.creation.company = $(this).val();
        });

        $wrapper.on("change", "#modal-reim-auto-stock", function () {
            const receiveChecked = $(this).is(":checked");
            me.creation.auto_receive_stock = receiveChecked ? 1 : 0;
            $wrapper.find("#modal-reim-auto-stock-wrap").toggleClass("is-checked", receiveChecked);
            const $issue = $wrapper.find("#modal-reim-auto-issue");
            const $issueWrap = $wrapper.find("#modal-reim-auto-issue-wrap");
            if ($issue.length) {
                if (!receiveChecked) {
                    $issue.prop("checked", false).prop("disabled", true);
                    $issueWrap.removeClass("is-checked").addClass("is-disabled");
                    me.creation.auto_issue_stock = 0;
                } else {
                    $issue.prop("disabled", false);
                    $issueWrap.removeClass("is-disabled");
                }
            }
        });

        $wrapper.on("change", "#modal-reim-auto-issue", function () {
            const issueChecked = $(this).is(":checked");
            me.creation.auto_issue_stock = issueChecked ? 1 : 0;
            $wrapper.find("#modal-reim-auto-issue-wrap").toggleClass("is-checked", issueChecked);
            if (issueChecked) {
                const $receive = $wrapper.find("#modal-reim-auto-stock");
                if ($receive.length && !$receive.is(":checked")) {
                    $receive.prop("checked", true);
                    $wrapper.find("#modal-reim-auto-stock-wrap").addClass("is-checked");
                    me.creation.auto_receive_stock = 1;
                }
            }
        });

        $wrapper.on("change", "#modal-reim-collapse-in-bill", function () {
            const checked = $(this).is(":checked");
            me.creation.collapse_in_bill = checked ? 1 : 0;
            $wrapper.find("#modal-reim-collapse-bill-wrap").toggleClass("is-checked", checked);
        });

        $wrapper.on("click", "#modal-reim-add-inv-btn", async function () {
            await me.handle_add_next_invoice_card();
        });

        $wrapper.on("click", "#modal-reim-select-invoice-btn", function () {
            me.open_invoice_picker_view({ mode: "batch", initialTab: "purchase" });
        });

        $wrapper.on("click", ".reim-btn-pick-card-tax", function () {
            const $card = $(this).closest(".reim-inv-card");
            me.open_invoice_picker_view({ mode: "single_tax", initialTab: "tax", targetCard: $card });
        });

        $wrapper.on("click", ".reim-btn-toggle-card", function () {
            const $card = $(this).closest(".reim-inv-card");
            me.set_card_collapsed($card, !$card.hasClass("is-collapsed"));
            me.sync_toggle_all_cards_btn();
        });

        $wrapper.on("click", "#reim-btn-toggle-all-cards", function () {
            const $cards = $wrapper.find(".reim-inv-card");
            if ($cards.length < 2) return;
            const collapseAll = $cards.toArray().some((el) => !$(el).hasClass("is-collapsed"));
            $cards.each(function () {
                me.set_card_collapsed($(this), collapseAll);
            });
            me.sync_toggle_all_cards_btn();
        });

        $wrapper.on("click", ".reim-btn-unlink-tax", function () {
            const $card = $(this).closest(".reim-inv-card");
            const wasUnmatched = $card.attr("data-tax-seller-matched") === "0";
            const wasAddChecked = $card.find(".reim-add-tax-supp-check").is(":checked");
            me.set_card_tax_lock_state($card, false);
            if (wasUnmatched && wasAddChecked) {
                $card.find(".modal-inv-supplier-input").val("其他供应商");
            }
            me.recalculate_all();
            me.mark_creation_dirty();
            frappe.show_alert({
                message: __("已解除税局发票关联，可手动调整或重新匹配尾号。"),
                indicator: "blue",
            }, 4);
        });

        $wrapper.on("change", ".reim-add-tax-supp-check", function () {
            const $chk = $(this);
            const $card = $chk.closest(".reim-inv-card");
            const $wrapPill = $card.find(".reim-add-tax-supp-wrap");
            const $suppInput = $card.find(".modal-inv-supplier-input");
            const checked = $chk.is(":checked");
            const sellerName = ($card.attr("data-tax-seller-name") || "").trim();

            $wrapPill.toggleClass("is-checked", checked);
            $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");

            if (checked && sellerName) {
                $suppInput.val(sellerName).prop("readonly", true).addClass("is-tax-locked");
            } else {
                $suppInput.val("其他供应商").prop("readonly", false).removeClass("is-tax-locked");
            }
            me.refresh_card_tax_lock_banner($card);
            me.recalculate_all();
            me.mark_creation_dirty();
        });

        // 顶层支出方式切换：【现金】 vs 【报销】 vs 【电汇】
        $wrapper.on("click", "#modal-reim-expense-mode-segmented .reim-segment-btn", function () {
            const $btn = $(this);
            if ($btn.hasClass("active")) return;
            const targetExpMode = $btn.attr("data-expense-mode") || "报销";
            me.sync_expense_mode_ui($wrapper, targetExpMode);
            if (targetExpMode === "电汇申请" && me.creation.mode === "no_invoice") {
                me.handle_mode_switch("invoice");
            }
            me.mark_creation_dirty();
        });

        $wrapper.on("click", "#modal-reim-manage-payee-btn", function () {
            me.open_payee_manager_dialog();
        });

        // 顶层模式切换：【有发票整算】 vs 【无发票整算】
        $wrapper.on("click", "#modal-reim-mode-segmented .reim-segment-btn", function () {
            const $btn = $(this);
            if ($btn.hasClass("active")) return;
            const targetMode = $btn.data("mode");
            me.handle_mode_switch(targetMode);
            me.sync_modal_settlement_toolbar_visibility();
        });

        $wrapper.on("click", ".reim-btn-delete-inv", function () {
            const invId = $(this).closest(".reim-inv-card").data("inv-id");
            me.remove_invoice_card(invId);
        });

        // 整算标题联动自动同步无采购流程行备注；手改某行备注后锁定该行不再被自动覆盖
        $wrapper.on("input", "#modal-reim-title", function () {
            me.creation.title = $(this).val() || "";
            me.sync_auto_remarks_from_title({ onlyAutoTracked: true });
        });

        $wrapper.on("input", ".modal-row-remarks", function () {
            const $input = $(this);
            if ($input.prop("readonly")) return;
            $input.attr("data-remark-auto", "0");
        });

        $wrapper.on("click", "#modal-reim-sync-title-remark-btn, #reim-btn-batch-sync-remark", function () {
            me.sync_auto_remarks_from_title({ onlyAutoTracked: false, alertOnEmptyTitle: true, showResultAlert: true });
        });

        $wrapper.on("click", "#reim-btn-batch-fill-empty-item", function () {
            me.apply_batch_item_to_rows({ overwriteExisting: false });
        });

        $wrapper.on("click", "#reim-btn-batch-overwrite-item", function () {
            me.apply_batch_item_to_rows({ overwriteExisting: true });
        });

        // 标记未保存修改
        $wrapper.on("input change", "#modal-reim-company, #modal-reim-title, #modal-reim-payee, .reim-inv-card input", function () {
            me.mark_creation_dirty();
        });

        $wrapper.on("input change", ".modal-inv-supplier-input, .modal-inv-no-input", function () {
            const $card = $(this).closest(".reim-inv-card");
            if ($card.length) {
                me.update_card_summary($card);
            }
        });

        // 发票号码实时防呆、动态极速检索（任意位数尾号/中间数字/销方名，跨公司智能切换）与自动选中
        let taxSuggestTimer = null;
        let taxAutoSelectTimer = null;
        $wrapper.on("keydown", ".modal-inv-no-input", function (evt) {
            const $input = $(this);
            const $card = $input.closest(".reim-inv-card");
            if ($card.attr("data-tax-invoice")) return;
            const $taxDd = $input.closest(".picker-suggest-wrapper").find(".reim-tax-suggest-dropdown");
            if (!$taxDd.hasClass("is-open")) return;

            const $items = $taxDd.find(".reim-tax-suggest-item:not(.is-disabled)");
            if (evt.key === "Escape") {
                $taxDd.removeClass("is-open");
                return;
            }
            if (!$items.length) return;

            if (evt.key === "ArrowDown" || evt.key === "ArrowUp") {
                evt.preventDefault();
                const curIdx = $items.index($items.filter(".is-focused").first());
                const nextIdx = evt.key === "ArrowDown"
                    ? (curIdx + 1) % $items.length
                    : (curIdx <= 0 ? $items.length - 1 : curIdx - 1);
                $items.removeClass("is-focused");
                const $target = $items.eq(nextIdx).addClass("is-focused");
                if ($target[0]) $target[0].scrollIntoView({ block: "nearest" });
            } else if (evt.key === "Enter") {
                const $target = $items.filter(".is-focused").first();
                const $pick = $target.length ? $target : $items.first();
                if ($pick.length) {
                    evt.preventDefault();
                    clearTimeout(taxAutoSelectTimer);
                    $pick.trigger("click");
                }
            }
        });

        $wrapper.on("input focusin click focusout change", ".modal-inv-no-input", function (evt) {
            const $input = $(this);
            const $card = $input.closest(".reim-inv-card");
            const invType = $card.find(".modal-inv-type-value").val();
            if (invType === "无发票") return;

            const $taxWrap = $input.closest(".picker-suggest-wrapper");
            const $taxDd = $taxWrap.find(".reim-tax-suggest-dropdown");
            const isTaxLocked = Boolean($card.attr("data-tax-invoice"));
            if (isTaxLocked) {
                clearTimeout(taxAutoSelectTimer);
                $taxDd.removeClass("is-open");
                return;
            }

            const val = $input.val().trim();
            const invalidKeywords = ["无发票", "无票", "暂无", "没有", "未开", "null", "none"];
            const hasInvalid = invalidKeywords.some(kw => val.includes(kw)) || val === "0" || val === "无";

            let $err = $card.find(".modal-inv-no-error");
            if (!$err.length) {
                $err = $('<div class="modal-inv-no-error"></div>');
                $taxWrap.after($err);
            }

            if (hasInvalid) {
                clearTimeout(taxAutoSelectTimer);
                $input.addClass("reim-field-flash-error");
                $err.text("当前为【有发票报销模式】，禁止输入“无发票”等占位符！若无发票请切换至【无发票报销】。").show();
                $card.find(".reim-quota-hint-slot").empty();
                $taxDd.removeClass("is-open");
                return;
            }
            $input.removeClass("reim-field-flash-error");
            $err.hide();

            if (evt.type === "input" || evt.type === "focus" || evt.type === "focusin" || evt.type === "click") {
                if (evt.type === "input" && $card.attr("data-checked-bill-no") !== val) {
                    $card.attr("data-source-pi", "");
                    $card.find(".reim-quota-hint-slot").empty();
                }
                if (me._tax_invoice_no_perm || !val) {
                    clearTimeout(taxSuggestTimer);
                    clearTimeout(taxAutoSelectTimer);
                    $taxDd.removeClass("is-open").empty();
                    if (evt.type === "input" && !val) {
                        $card.attr("data-source-pi", "");
                        $card.find(".reim-quota-hint-slot").empty();
                    }
                    return;
                }
                clearTimeout(taxSuggestTimer);
                clearTimeout(taxAutoSelectTimer);
                me.run_dynamic_tax_invoice_search($card, $input, $taxDd, val, {
                    allowAutoSelect: evt.type === "input",
                    onFallbackQuery: () => {
                        taxSuggestTimer = setTimeout(() => {
                            me.search_tax_invoices_by_query($card, $input, $taxDd, val);
                        }, 160);
                    },
                });
                return;
            }

            if (evt.type === "blur" || evt.type === "focusout") {
                clearTimeout(taxAutoSelectTimer);
            }

            if (!val) {
                $card.attr("data-source-pi", "");
                $card.find(".reim-quota-hint-slot").empty();
                return;
            }
            me.check_card_existing_bill_no($card, val);
        });

        $wrapper.on("click", ".reim-tax-suggest-item", async function (e) {
            e.stopPropagation();
            const $item = $(this);
            const $card = $item.closest(".reim-inv-card");
            const $taxDd = $card.find(".reim-tax-suggest-dropdown");
            const invNo = String($item.attr("data-invoice-no") || "").trim();
            if (!invNo) return;

            if ($item.hasClass("is-disabled")) {
                const reason = $item.attr("data-disabled-reason") || "不可重复选择";
                const linkedRr = String($item.attr("data-linked-rr") || "").trim();
                const linkedPi = String($item.attr("data-linked-pi") || "").trim();
                $taxDd.removeClass("is-open");
                if (linkedRr || linkedPi) {
                    await me.check_card_existing_bill_no($card, invNo);
                    AshanUI.inspectInvoiceQuota({
                        bill_no: invNo,
                        pi_name: linkedPi,
                        exclude_rr_name: me.creation.current_rr_name || "",
                        error_message: `税局发票【${invNo}】${reason}`,
                        onOpenDoc: (dt, nm) => me.open_doc_in_drawer(dt, nm),
                    });
                } else {
                    frappe.show_alert({ message: __("税局发票【{0}】{1}", [invNo, reason]), indicator: "orange" }, 4);
                }
                return;
            }

            // 禁止同一报销单重复选择同一张税局发票
            let duplicatedInModal = false;
            $wrapper.find(".reim-inv-card").each(function () {
                const $other = $(this);
                if ($other[0] !== $card[0]) {
                    const otherTax = String($other.attr("data-tax-invoice") || "").trim();
                    const otherNo = String($other.find(".modal-inv-no-input").val() || "").trim();
                    if (otherTax === invNo || otherNo === invNo) {
                        duplicatedInModal = true;
                        return false;
                    }
                }
            });
            if (duplicatedInModal) {
                frappe.show_alert({ message: __("发票号码【{0}】已在当前报销单的其他卡片中录入，请勿重复添加。", [invNo]), indicator: "orange" }, 5);
                return;
            }

            $taxDd.removeClass("is-open");
            await me.select_and_apply_tax_invoice($card, invNo);
        });

        $wrapper.on("click", ".reim-card-view-occ-btn", function () {
            const $card = $(this).closest(".reim-inv-card");
            const snap = $card.data("quotaSnapshot");
            if (snap) {
                AshanUI.showInvoiceQuotaOccupancyModal(snap, {
                    onOpenDoc: (dt, nm) => me.open_doc_in_drawer(dt, nm),
                });
            }
        });

        $wrapper.on("click", ".reim-quota-doc-jump-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                me.open_doc_in_drawer(dt, nm);
            }
        });

        $wrapper.on("click", ".reim-card-link-pi-btn", function () {
            const $card = $(this).closest(".reim-inv-card");
            const snap = $card.data("quotaSnapshot");
            if (!snap || !snap.pi_name) return;
            $card.attr("data-source-pi", snap.pi_name);
            if (snap.supplier) {
                $card.find(".modal-inv-supplier-input").val(snap.supplier);
            }
            // 关联既有采购发票后，发票类型必须跟随后端权威来源（税局发票 > 采购发票类型 > 发票号码）。
            // 「无发票」同样要把类型胶囊重置过去：否则界面会保留上一个「专用发票」，
            // 客户端声明的类型就会与权威来源冲突（有票/无票混装的入口）。
            const authoritativeType = String(snap.invoice_type || snap.custom_invoice_type || "").trim();
            if (["普通发票", "专用发票", "无发票"].includes(authoritativeType)) {
                const $typeBtn = $card.find(
                    `.modal-inv-type-segmented .reim-segment-btn[data-value="${authoritativeType}"]`
                );
                if ($typeBtn.length && !$typeBtn.hasClass("active")) {
                    $typeBtn.trigger("click");
                }
            }
            if (snap.invoice_group) {
                $card.attr("data-invoice-group", snap.invoice_group);
                $card.find(".modal-inv-type-segmented .reim-segment-btn").addClass("is-locked");
            }
            if (snap.bill_date) {
                $card.find(".modal-inv-date-input").val(snap.bill_date);
            }
            me.render_card_quota_hint($card, snap);
            frappe.show_alert({
                message: __("已关联原采购发票 {0}（剩余可用额度 {1}）", [snap.pi_name, format_currency(snap.available_amount)]),
                indicator: "blue",
            }, 5);
        });

        // 分段控件切换发票类型与默认税率联动
        $wrapper.on("click", ".modal-inv-type-segmented .reim-segment-btn", function () {
            const $btn = $(this);
            const $card = $btn.closest(".reim-inv-card");
            if ($card.attr("data-tax-invoice") || $btn.hasClass("is-locked")) {
                return;
            }
            const $control = $btn.closest(".reim-segmented-control");
            const invId = $control.data("inv-id");
            const val = $btn.data("value");

            $control.find(".reim-segment-btn").removeClass("active");
            $btn.addClass("active");
            $control.siblings(".modal-inv-type-value").val(val);

            const $noInput = $card.find(".modal-inv-no-input");
            const $noReq = $card.find(".modal-inv-no-req");

            if (val === "无发票") {
                $noInput.val("").prop("placeholder", "无发票 (系统自动编号)").prop("disabled", true);
                $noReq.addClass("reim-v2-hidden");
                $card.find(".modal-inv-tbody tr").each(function () {
                    if (!me.is_row_fuel_locked($(this)) && $(this).attr("data-is-free-item") !== "1") {
                        $(this).find(".modal-row-tax-rate").val("0").prop("disabled", true);
                    }
                });
            } else if (val === "普通发票") {
                $noInput.prop("placeholder", "输入发票号码 (必填)...").prop("disabled", false);
                $noReq.removeClass("reim-v2-hidden");
                // 普通发票允许填写税率，默认设为 1%
                $card.find(".modal-inv-tbody tr").each(function () {
                    if (me.is_row_fuel_locked($(this)) || $(this).attr("data-is-free-item") === "1") return;
                    const $trInput = $(this).find(".modal-row-tax-rate").prop("disabled", false);
                    if ($trInput.val() === "0" || $trInput.val() === "13" || !$trInput.val()) {
                        $trInput.val("1");
                    }
                });
            } else {
                $noInput.prop("placeholder", "输入发票号码 (必填)...").prop("disabled", false);
                $noReq.removeClass("reim-v2-hidden");
                // 专用发票默认 13%
                $card.find(".modal-inv-tbody tr").each(function () {
                    if (me.is_row_fuel_locked($(this)) || $(this).attr("data-is-free-item") === "1") return;
                    const $trInput = $(this).find(".modal-row-tax-rate").prop("disabled", false);
                    if ($trInput.val() === "0" || $trInput.val() === "1" || !$trInput.val()) {
                        $trInput.val("13");
                    }
                });
            }

            $card.find(".modal-inv-tbody tr").each(function () {
                if (!me.is_row_fuel_locked($(this)) && $(this).attr("data-is-free-item") !== "1") {
                    me.handle_row_calc("tax_rate", $(this), invId);
                }
            });
            me.recalculate_invoice(invId);
        });

        $wrapper.on("click", ".reim-btn-add-item-row", function () {
            const $card = $(this).closest(".reim-inv-card");
            const invId = $card.data("inv-id");
            me.add_item_row(invId);
        });

        $wrapper.on("click", ".reim-btn-delete-row", function () {
            const $card = $(this).closest(".reim-inv-card");
            const $row = $(this).closest("tr");
            if (me.is_row_fuel_locked($row) || $row.find(".modal-row-item-input").prop("disabled")) {
                frappe.show_alert({ message: __("税局成品油发票明细已锁定，不能移除。"), indicator: "orange" });
                return;
            }
            const invId = $card.data("inv-id");
            $row.remove();
            me.recalculate_invoice(invId);
        });

        // 1. 物料模糊搜索与智能下拉（明细行与统一物料工具条共用同一检索与建档管道）
        let itemSuggestTimer = null;
        function rawInputChanged(curVal, selName, selCode) {
            if (!selCode && !selName) return false;
            return curVal !== selName && curVal !== selCode;
        }

        $wrapper.on("keydown", ".modal-row-item-input, #reim-batch-item-input", function (evt) {
            const $input = $(this);
            const $dd = $input.closest(".picker-suggest-wrapper").find(".picker-suggest-dropdown");
            if (!$dd.hasClass("is-open")) return;
            const $items = $dd.find(".reim-suggest-item-entry");
            if (evt.key === "Escape") {
                $dd.removeClass("is-open");
                return;
            }
            if (!$items.length) return;
            if (evt.key === "ArrowDown" || evt.key === "ArrowUp") {
                evt.preventDefault();
                const curIdx = $items.index($items.filter(".is-focused").first());
                const nextIdx = evt.key === "ArrowDown"
                    ? (curIdx + 1) % $items.length
                    : (curIdx <= 0 ? $items.length - 1 : curIdx - 1);
                $items.removeClass("is-focused");
                const $target = $items.eq(nextIdx).addClass("is-focused");
                if ($target[0]) $target[0].scrollIntoView({ block: "nearest" });
            } else if (evt.key === "Enter") {
                const $target = $items.filter(".is-focused").first();
                const $pick = $target.length ? $target : $items.first();
                if ($pick.length) {
                    evt.preventDefault();
                    $pick.trigger("click");
                }
            }
        });

        $wrapper.on("input focus", ".modal-row-item-input, #reim-batch-item-input", function (e) {
            const $input = $(this);
            const isBatch = $input.is("#reim-batch-item-input");
            const $row = isBatch ? $() : $input.closest("tr");
            const $wrap = $input.closest(".picker-suggest-wrapper");
            const $dd = $wrap.find(".picker-suggest-dropdown");
            const rawVal = $input.val().trim();
            const val = rawVal.toLowerCase();

            // 用户手动修改文本时，若与已选物料不一致则同步清空已绑定编码与显示胶囊
            if (e.type === "input") {
                if (isBatch) {
                    const selectedName = ($wrap.find("#reim-batch-item-name").val() || "").trim();
                    const selectedCode = ($wrap.find("#reim-batch-item-code").val() || "").trim();
                    if (rawInputChanged(rawVal, selectedName, selectedCode)) {
                        me.clear_batch_selected_item();
                    }
                } else {
                    const selectedName = ($row.find(".modal-row-item-name").val() || "").trim();
                    const selectedCode = ($row.find(".modal-row-item-code").val() || "").trim();
                    if (rawInputChanged(rawVal, selectedName, selectedCode)) {
                        me.clear_row_catalog_item($row);
                    }
                }
            }

            const renderItemDropdown = (list) => {
                let ddHtml = "";
                (list || []).slice(0, 25).forEach((it) => {
                    ddHtml += window.AshanUI?.renderItemSuggestEntry
                        ? window.AshanUI.renderItemSuggestEntry(it, {
                            entryClass: "reim-suggest-item-entry",
                            formatRate: format_rate_display,
                        })
                        : `
                            <div class="picker-suggest-item reim-suggest-item-entry"
                                 data-code="${frappe.utils.escape_html(it.item_code)}"
                                 data-name="${frappe.utils.escape_html(it.item_name)}"
                                 data-spec="${frappe.utils.escape_html(it.spec || '')}"
                                 data-uom="${frappe.utils.escape_html(it.uom || '个')}"
                                 data-rate="${it.rate || 0}">
                                <div class="picker-suggest-main">
                                    <div class="picker-suggest-main-row">
                                        <span class="picker-suggest-code">${frappe.utils.escape_html(it.item_code)}</span>
                                        <span class="picker-suggest-name">${frappe.utils.escape_html(it.item_name)} (${frappe.utils.escape_html(it.uom || '个')})</span>
                                    </div>
                                    <div class="picker-suggest-spec-row">
                                        <span class="picker-suggest-spec-label">规格：</span>
                                        <span class="picker-suggest-spec-val">${frappe.utils.escape_html(it.spec || '未维护规格')}</span>
                                    </div>
                                </div>
                                <div class="picker-suggest-price">${format_rate_display(it.rate || 0)}</div>
                            </div>
                        `;
                });

                ddHtml += `
                    <div class="picker-suggest-create-btn reim-suggest-create-item-btn">
                        <span>新建物料</span>
                    </div>
                `;

                $dd.addClass("is-item-suggest").html(ddHtml).addClass("is-open");

                if (window.AshanUI?.positionFloatingDropdown) {
                    window.AshanUI.positionFloatingDropdown($input, $dd, { minWidth: 460, maxWidth: 640, preferredMaxHeight: 260 });
                } else {
                    const rect = $input[0].getBoundingClientRect();
                    const desiredWidth = Math.max(rect.width, 460);
                    const maxLeft = Math.max(8, window.innerWidth - desiredWidth - 12);
                    const spaceBelow = window.innerHeight - rect.bottom - 12;
                    const spaceAbove = rect.top - 12;
                    if (spaceBelow < 180 && spaceAbove > spaceBelow) {
                        $dd.css({
                            top: "auto",
                            bottom: (window.innerHeight - rect.top + 2) + "px",
                            left: Math.min(rect.left, maxLeft) + "px",
                            width: desiredWidth + "px",
                            maxHeight: Math.max(120, Math.min(260, spaceAbove - 4)) + "px",
                        });
                    } else {
                        $dd.css({
                            top: (rect.bottom + 2) + "px",
                            bottom: "auto",
                            left: Math.min(rect.left, maxLeft) + "px",
                            width: desiredWidth + "px",
                            maxHeight: Math.max(120, Math.min(260, spaceBelow - 4)) + "px",
                        });
                    }
                }
            };

            const scoreCatalogItem = (it, queryLower) => {
                if (!it) return 0;
                const code = String(it.item_code || "").toLowerCase();
                const name = String(it.item_name || "").toLowerCase();
                const spec = String(it.spec || "").toLowerCase();
                const combined = `${code} ${name} ${spec}`.replace(/[\s()（）\-_·]+/g, "");
                if (!queryLower) return 1;
                if (code === queryLower) return 120;
                if (code.includes(queryLower)) return 90;
                if (name.includes(queryLower)) return 75;
                if (spec.includes(queryLower)) return 70;
                const cleanQuery = queryLower.replace(/[\s()（）\-_·]+/g, "");
                if (cleanQuery && combined.includes(cleanQuery)) return 65;
                // Tokenize across CJK runs and ASCII/digit model words (e.g. "浸渗剂（含固化剂）95-2000RS")
                const tokens = queryLower.match(/[a-z0-9]+(?:-[a-z0-9]+)*|[\u4e00-\u9fa5]{2,}/g) || [];
                if (!tokens.length) return 0;
                let hits = 0;
                for (const tk of tokens) {
                    if (code.includes(tk) || name.includes(tk) || spec.includes(tk)) {
                        hits += 1;
                    }
                }
                return hits > 0 ? (hits === tokens.length ? 60 : hits * 20) : 0;
            };

            clearTimeout(itemSuggestTimer);
            itemSuggestTimer = setTimeout(async () => {
                const scoredLocal = [];
                (me.cached_items || []).forEach((it) => {
                    const s = scoreCatalogItem(it, val);
                    if (s > 0) scoredLocal.push({ it, score: s });
                });
                scoredLocal.sort((a, b) => b.score - a.score || String(a.it.item_code || "").localeCompare(String(b.it.item_code || "")));
                const localMatched = scoredLocal.map((x) => x.it);

                if (rawVal && localMatched.length < 5) {
                    try {
                        const res = await frappe.call({
                            method: REIM_API.search_items,
                            args: { txt: rawVal, limit: 25 },
                        });
                        if ($input.val().trim() !== rawVal) return;
                        if (res && Array.isArray(res.message) && res.message.length) {
                            res.message.forEach((it) => {
                                if (!me.cached_items.some((c) => c.item_code === it.item_code)) {
                                    me.cached_items.push(it);
                                }
                            });
                            renderItemDropdown(res.message);
                            return;
                        }
                    } catch (err) {
                        console.warn("Live item search failed, fallback to cache:", err);
                    }
                }
                renderItemDropdown(localMatched);
            }, 150);
        });

        $wrapper.on("click", ".reim-suggest-item-entry", function (e) {
            e.stopPropagation();
            const $wrap = $(this).closest(".picker-suggest-wrapper");
            const itemData = {
                item_code: $(this).data("code"),
                item_name: $(this).data("name"),
                spec: $(this).data("spec"),
                uom: $(this).data("uom"),
            };

            if ($wrap.hasClass("reim-batch-item-wrap")) {
                me.set_batch_selected_item(itemData);
            } else {
                const $row = $wrap.closest("tr");
                me.apply_catalog_item_to_row($row, itemData);
                me.mark_creation_dirty();
            }

            $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");
        });

        $wrapper.on("click", ".reim-suggest-create-item-btn", function (e) {
            e.stopPropagation();
            const $wrap = $(this).closest(".picker-suggest-wrapper");
            $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");
            const typed_name = (
                $wrap.find("#reim-batch-item-input, .modal-row-item-input, input[type='text']").first().val() || ""
            ).trim();
            me.open_quick_create_item_dialog(
                $wrap.hasClass("reim-batch-item-wrap") ? $wrap : $wrap.closest("tr"),
                typed_name
            );
        });

        // 2. 供应商模糊搜索与智能下拉（无发票模式下锁定为「无票供应商」，禁止切换）
        let suppSuggestTimer = null;
        $wrapper.on("input focus", ".modal-inv-supplier-input", function () {
            const $input = $(this);
            const $card = $input.closest(".reim-inv-card");
            if (me.creation.mode === "no_invoice" || $card.find(".modal-inv-type-value").val() === "无发票" || $input.prop("disabled") || $input.prop("readonly")) {
                if (me.creation.mode === "no_invoice" || $card.find(".modal-inv-type-value").val() === "无发票") {
                    $input.val("无票供应商");
                }
                $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");
                return;
            }
            const $wrap = $input.closest(".picker-suggest-wrapper");
            const $dd = $wrap.find(".picker-suggest-dropdown");
            const rawVal = $input.val().trim();
            const val = rawVal.toLowerCase();

            const renderSupplierDropdown = (list) => {
                const seen = new Set();
                const normalized = [];
                (list || []).forEach((s) => {
                    const code = (s.supplier || "").trim();
                    const nm = (s.supplier_name || code).trim();
                    if (!code || code === "其它供应商" || seen.has(code)) return;
                    seen.add(code);
                    normalized.push({ supplier: code, supplier_name: nm });
                });
                if ((!val || "其他供应商".includes(val)) && !seen.has("其他供应商")) {
                    normalized.unshift({ supplier: "其他供应商", supplier_name: "其他供应商" });
                }

                let ddHtml = "";
                normalized.slice(0, 15).forEach((s) => {
                    ddHtml += `
                        <div class="picker-suggest-item reim-suggest-supp-entry"
                             data-code="${frappe.utils.escape_html(s.supplier)}"
                             data-name="${frappe.utils.escape_html(s.supplier_name || s.supplier)}">
                            <div class="picker-suggest-main">
                                <span class="picker-suggest-code">${frappe.utils.escape_html(s.supplier)}</span>
                                <span class="picker-suggest-name">${frappe.utils.escape_html(s.supplier_name || s.supplier)}</span>
                            </div>
                        </div>
                    `;
                });

                ddHtml += `
                    <div class="picker-suggest-create-btn reim-suggest-create-supp-btn">
                        <span>新建供应商</span>
                    </div>
                `;

                $dd.html(ddHtml).addClass("is-open");

                if (window.AshanUI?.positionFloatingDropdown) {
                    window.AshanUI.positionFloatingDropdown($input, $dd, { minWidth: 360, maxWidth: 520, preferredMaxHeight: 240 });
                } else {
                    const rect = $input[0].getBoundingClientRect();
                    $dd.css({
                        top: (rect.bottom + 2) + "px",
                        bottom: "auto",
                        left: rect.left + "px",
                        width: Math.max(rect.width, 360) + "px",
                    });
                }
            };

            clearTimeout(suppSuggestTimer);
            suppSuggestTimer = setTimeout(async () => {
                const localMatched = me.cached_suppliers.filter((s) => {
                    if (!val) return true;
                    return (s.supplier && s.supplier.toLowerCase().includes(val)) ||
                           (s.supplier_name && s.supplier_name.toLowerCase().includes(val));
                });

                if (rawVal && localMatched.length < 5) {
                    try {
                        const res = await frappe.call({
                            method: REIM_API.search_suppliers,
                            args: { txt: rawVal, limit: 20 },
                        });
                        if ($input.val().trim() !== rawVal) return;
                        if (res && Array.isArray(res.message)) {
                            renderSupplierDropdown(res.message);
                            return;
                        }
                    } catch (err) {
                        console.warn("Live supplier search failed, fallback to cache:", err);
                    }
                }
                renderSupplierDropdown(localMatched);
            }, 150);
        });

        $wrapper.on("click", ".reim-suggest-supp-entry", function (e) {
            e.stopPropagation();
            const $card = $(this).closest(".reim-inv-card");
            const suppName = $(this).data("name") || $(this).data("code");
            $card.find(".modal-inv-supplier-input").val(suppName);
            const $addChk = $card.find(".reim-add-tax-supp-check");
            if ($addChk.length && $addChk.is(":checked")) {
                $addChk.prop("checked", false);
                $card.find(".reim-add-tax-supp-wrap").removeClass("is-checked");
            }
            $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");
            if ($card.attr("data-tax-invoice")) {
                me.refresh_card_tax_lock_banner($card);
            }
            me.recalculate_all();
            me.mark_creation_dirty();
        });

        $wrapper.on("click", ".reim-suggest-create-supp-btn", function (e) {
            e.stopPropagation();
            const $card = $(this).closest(".reim-inv-card");
            $wrapper.find(".picker-suggest-dropdown").removeClass("is-open");
            me.open_quick_create_supplier_dialog($card);
        });

        $(document).off("click.reim_suggest").on("click.reim_suggest", (e) => {
            if (!$(e.target).closest(".picker-suggest-wrapper").length && !$(e.target).closest(".picker-suggest-dropdown").length) {
                $wrapper.find(".picker-suggest-dropdown.is-open").removeClass("is-open");
            }
        });

        $wrapper.closest(".ashan-ws-drawer-body, .modal-body").off("scroll.reim_suggest").on("scroll.reim_suggest", () => {
            $wrapper.find(".picker-suggest-dropdown.is-open").removeClass("is-open");
        });

        // Calculation Handlers
        $wrapper.on("input", ".modal-row-qty, .modal-row-rate, .modal-row-tax-rate, .modal-row-amount-input, .modal-row-tax-amount-input, .modal-row-line-total-input", function () {
            const $row = $(this).closest("tr");
            if (me.is_row_fuel_locked($row) || $row.find(".modal-row-item-input").prop("disabled")) {
                frappe.show_alert({ message: __("税局成品油发票明细已锁定，不能修改。"), indicator: "orange" });
                return;
            }
            if ($row.attr("data-is-free-item") === "1" && !$(this).hasClass("modal-row-qty")) {
                return;
            }
            const invId = $(this).closest(".reim-inv-card").data("inv-id");
            const field = $(this).hasClass("modal-row-qty") ? "qty"
                : ($(this).hasClass("modal-row-rate") ? "rate"
                    : ($(this).hasClass("modal-row-tax-rate") ? "tax_rate"
                        : ($(this).hasClass("modal-row-amount-input") ? "amount"
                            : ($(this).hasClass("modal-row-tax-amount-input") ? "tax_amount" : "line_total"))));
            me.handle_row_calc(field, $row, invId);
        });
    }

    open_quick_create_item_dialog($target, default_item_name = "") {
        const me = this;
        const clean_default_name = (default_item_name || "").trim();
        const prefill_name = clean_default_name && clean_default_name !== "WL-######" ? clean_default_name : "";
        const d = new frappe.ui.Dialog({
            title: __("新建物料"),
            static: true,
            fields: [
                { fieldtype: "Data", fieldname: "item_code", label: __("物料代码 / 编号"), default: "WL-######", read_only: 1 },
                { fieldtype: "Data", fieldname: "item_name", label: __("物料名称"), default: prefill_name, reqd: 1 },
                { fieldtype: "Data", fieldname: "stock_uom", label: __("计量单位"), default: "个", reqd: 1 },
                { fieldtype: "Data", fieldname: "spec", label: __("规格") },
                { fieldtype: "Check", fieldname: "is_stock_item", label: __("允许维护库存品 (Stock Item)"), default: 0 },
            ],
            primary_action_label: __("保存并选中"),
            primary_action: async (values) => {
                const $btn = d.get_primary_btn();
                $btn && $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: REIM_API.quick_create_item,
                        type: "POST",
                        args: {
                            item_code: "",
                            item_name: values.item_name,
                            stock_uom: values.stock_uom,
                            spec: values.spec || "",
                            is_stock_item: values.is_stock_item ? 1 : 0,
                        },
                    });
                    if (r.message && r.message.success) {
                        d.hide();
                        const it = r.message;
                        me.cached_items.unshift(it);

                        if ($target && $target.hasClass("reim-batch-item-wrap")) {
                            me.set_batch_selected_item(it);
                        } else if ($target && $target.length) {
                            me.apply_catalog_item_to_row($target, it);
                            me.mark_creation_dirty();
                        }

                        frappe.show_alert({ message: __(`物料 [${it.item_code}] ${it.item_name} 已成功创建并回填！`), indicator: "green" });
                    }
                } catch (err) {
                    console.error("Quick create item error:", err);
                    frappe.msgprint((err && err.message) || __("创建物料失败，请重试"));
                } finally {
                    $btn && $btn.prop("disabled", false);
                }
            },
        });
        d.set_secondary_action_label(__("取消"));
        d.set_secondary_action(() => d.hide());
        d.$wrapper.addClass("ashan-modal-above-drawer");
        d.show();
        setTimeout(() => d.fields_dict.item_name && d.fields_dict.item_name.set_focus && d.fields_dict.item_name.set_focus(), 60);
    }

    open_quick_create_supplier_dialog($card) {
        const me = this;
        const taxSeller = ($card.attr("data-tax-seller-name") || "").trim();
        const taxSellerId = ($card.attr("data-tax-seller-tax-id") || "").trim();
        const typedVal = ($card.find(".modal-inv-supplier-input").val() || "").trim();
        const defaultName = (taxSeller && $card.attr("data-tax-seller-matched") === "0")
            ? taxSeller
            : (typedVal && typedVal !== "其他供应商" ? typedVal : "");
        const d = new frappe.ui.Dialog({
            title: __("新建供应商"),
            fields: [
                { fieldtype: "Data", fieldname: "supplier_name", label: __("供应商 / 商户全称"), reqd: 1, default: defaultName },
                { fieldtype: "Data", fieldname: "tax_id", label: __("纳税人识别号 / 税号"), default: taxSellerId },
            ],
            primary_action_label: __("保存并选中"),
            primary_action: async (values) => {
                const $btn = d.get_primary_btn && d.get_primary_btn();
                $btn && $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: REIM_API.quick_create_supp,
                        type: "POST",
                        args: values,
                    });
                    if (r.message && r.message.success) {
                        d.hide();
                        const supp = r.message;
                        me.cached_suppliers.unshift(supp);
                        const $suppInput = $card.find(".modal-inv-supplier-input");
                        $suppInput.val(supp.supplier_name);
                        if ($card.attr("data-tax-invoice") && taxSeller && supp.supplier_name === taxSeller) {
                            $card.attr("data-tax-seller-matched", "1");
                            $suppInput.prop("readonly", true).addClass("is-tax-locked");
                            $card.find(".reim-add-tax-supp-check").prop("checked", false);
                            $card.find(".reim-add-tax-supp-wrap").addClass("is-hidden").removeClass("is-checked");
                            me.refresh_card_tax_lock_banner($card);
                        }
                        me.recalculate_all();
                        me.mark_creation_dirty();
                        frappe.show_alert({ message: __(`供应商 [${supp.supplier_name}] 已成功创建并回填！`), indicator: "green" });
                    }
                } catch (err) {
                    console.error("Quick create supplier error:", err);
                    frappe.msgprint((err && err.message) || __("创建供应商失败，请重试"));
                } finally {
                    $btn && $btn.prop("disabled", false);
                }
            },
        });
        d.$wrapper.addClass("ashan-modal-above-drawer");
        d.show();
    }

    handle_row_calc(triggerField, $row, invId) {
        if ($row.attr("data-is-free-item") === "1") {
            $row.find(".modal-row-rate").val("0");
            $row.find(".modal-row-tax-rate").val("0");
            $row.find(".modal-row-amount-input").val("0.00");
            $row.find(".modal-row-tax-amount-input").val("0.00");
            $row.find(".modal-row-line-total-input").val("0.00");
            this.recalculate_invoice(invId);
            return;
        }
        let qty = flt($row.find(".modal-row-qty").val() || 0);
        let rate = flt($row.find(".modal-row-rate").val() || 0);
        let taxRate = flt($row.find(".modal-row-tax-rate").val() || 0);
        let amount = flt($row.find(".modal-row-amount-input").val() || 0);
        let taxAmount = flt($row.find(".modal-row-tax-amount-input").val() || 0);
        let lineTotal = flt($row.find(".modal-row-line-total-input").val() || 0);

        if (triggerField === "qty" || triggerField === "rate") {
            amount = flt(qty * rate, 2);
            taxAmount = flt(amount * (taxRate / 100.0), 2);
            lineTotal = flt(amount + taxAmount, 2);
        } else if (triggerField === "tax_rate") {
            taxAmount = flt(amount * (taxRate / 100.0), 2);
            lineTotal = flt(amount + taxAmount, 2);
        } else if (triggerField === "amount") {
            if (qty > 0) rate = flt(amount / qty, 9);
            taxAmount = flt(amount * (taxRate / 100.0), 2);
            lineTotal = flt(amount + taxAmount, 2);
        } else if (triggerField === "tax_amount") {
            lineTotal = flt(amount + taxAmount, 2);
            if (amount > 0) taxRate = flt((taxAmount / amount) * 100, 2);
        } else if (triggerField === "line_total") {
            amount = flt(lineTotal / (1 + (taxRate / 100.0)), 2);
            taxAmount = flt(lineTotal - amount, 2);
            if (qty > 0) rate = flt(amount / qty, 9);
        }

        if (triggerField !== "qty") $row.find(".modal-row-qty").val(qty ? qty : "");
        if (triggerField !== "rate") $row.find(".modal-row-rate").val(rate > 0 ? format_rate_value(rate) : "");
        if (triggerField !== "tax_rate") $row.find(".modal-row-tax-rate").val(taxRate);
        if (triggerField !== "amount") $row.find(".modal-row-amount-input").val(amount ? amount.toFixed(2) : "");
        if (triggerField !== "tax_amount") $row.find(".modal-row-tax-amount-input").val(taxAmount ? taxAmount.toFixed(2) : "");
        if (triggerField !== "line_total") $row.find(".modal-row-line-total-input").val(lineTotal ? lineTotal.toFixed(2) : "");

        this.recalculate_invoice(invId);
    }

    sync_expense_mode_ui($wrapper, expenseMode) {
        const raw = String(expenseMode || "").trim();
        const resolved = raw.includes("电汇")
            ? "电汇申请"
            : (raw === "现金" || raw === "现金支付" ? "现金" : "报销");
        this.creation.expense_mode = resolved;
        if (!$wrapper || !$wrapper.length) return;
        const $seg = $wrapper.find("#modal-reim-expense-mode-segmented");
        $seg.find(".reim-segment-btn").removeClass("active");
        $seg.find(`.reim-segment-btn[data-expense-mode="${resolved}"]`).addClass("active");
        const isDirectMode = resolved === "现金" || resolved === "电汇申请";
        const $payeeGroup = $wrapper.find("#modal-reim-payee-group");
        if ($payeeGroup.length) {
            $payeeGroup.toggleClass("reim-v2-hidden", isDirectMode);
            if (isDirectMode) {
                this.creation.reimbursement_payee = "";
                if (this.creation.payee_selector) {
                    this.creation.payee_selector.setValue("");
                } else {
                    $wrapper.find("#modal-reim-payee").val("");
                }
            } else {
                this.populate_payee_dropdown($wrapper, this.creation.reimbursement_payee);
            }
        }
        const $hint = $wrapper.find("#modal-reim-expense-mode-hint");
        if ($hint.length) {
            $hint.text(
                resolved === "电汇申请"
                    ? "公司银行直接电汇支出，默认录入税务发票，无需填写报销人。"
                    : (resolved === "现金"
                        ? "公司现金直接支出，支持有发票与无发票，无需填写报销人。"
                        : "个人垫付后公司报销，须选择已保存的报销人；支持有发票与无发票。")
            );
        }
    }

    sync_mode_banner_ui($wrapper, isNoInv) {
        if (!$wrapper || !$wrapper.length) return;
        const $banner = $wrapper.find("#modal-reim-mode-banner");
        const $title = $wrapper.find("#modal-reim-banner-title");
        const $desc = $wrapper.find("#modal-reim-banner-desc");
        const $addBtn = $wrapper.find("#modal-reim-add-inv-btn");
        if (isNoInv) {
            $banner.addClass("is-neutral");
            $title.text("无发票模式");
            $desc.text("系统自动编号，税率锁定 0%；若有税务发票请切换至「有发票整算」单独建单。");
            $addBtn.text("添加支出明细");
        } else {
            $banner.removeClass("is-neutral");
            $title.text("有发票模式");
            $desc.text("仅录入专票或普票，必须填真实发票号（禁止填“无发票”）；无票支出请切至「无发票整算」单独建单。");
            $addBtn.text("添加发票");
        }
    }

    handle_mode_switch(targetMode) {
        if (this.creation.mode === targetMode) return;
        this.creation.mode = targetMode;

        const $wrapper = this.creation.$wrapper;
        if (!$wrapper) return;

        // 1. 更新模式分段控制器样式
        const $modeSeg = $wrapper.find("#modal-reim-mode-segmented");
        $modeSeg.find(".reim-segment-btn").removeClass("active");
        $modeSeg.find(`.reim-segment-btn[data-mode="${targetMode}"]`).addClass("active");

        // 2. 更新模式单行提示条与按钮文本
        const isNoInv = targetMode === "no_invoice";
        this.sync_mode_banner_ui($wrapper, isNoInv);

        // 3. 联动刷新所有现存卡片
        const me = this;
        $wrapper.find(".reim-inv-card").each(function () {
            const $card = $(this);
            if ($card.attr("data-tax-invoice")) {
                me.set_card_tax_lock_state($card, false);
            }
            const invId = $card.data("inv-id");
            const $seg = $card.find(".modal-inv-type-segmented");
            const $typeVal = $card.find(".modal-inv-type-value");
            const $suppInput = $card.find(".modal-inv-supplier-input");
            const $noInput = $card.find(".modal-inv-no-input");
            const $noReq = $card.find(".modal-inv-no-req");
            const $cardTitle = $card.find(".reim-inv-card-subtitle");
            const $cardBadge = $card.find(".reim-inv-badge");
            const $delBtn = $card.find(".reim-btn-delete-inv");
            const $err = $card.find(".modal-inv-no-error");

            $err.hide();
            $noInput.removeClass("reim-field-flash-error");

            if (isNoInv) {
                // 切换为无发票模式
                $typeVal.val("无发票");
                $seg.html('<button type="button" class="reim-segment-btn active" data-value="无发票">无发票</button>');
                if ($suppInput.val() && $suppInput.val().trim() !== "无票供应商") {
                    $suppInput.data("prev-supplier", $suppInput.val().trim());
                }
                $suppInput.val("无票供应商").prop("disabled", true).prop("readonly", true).addClass("ashan-po-input-readonly");
                $noInput.val("0").prop("placeholder", "无发票 (系统自动归零)").prop("disabled", true).prop("readonly", true).addClass("ashan-po-input-readonly");
                $noReq.addClass("reim-v2-hidden");
                $cardTitle.text("支出信息与明细");
                $cardBadge.text(`支出 #${invId}`);
                $delBtn.text("移除明细").attr("title", "移除该项明细");
                $card.find(".modal-row-tax-rate").val("0").prop("disabled", true);
            } else {
                // 切换为有发票模式
                $typeVal.val("专用发票");
                $seg.html(`
                    <button type="button" class="reim-segment-btn active" data-value="专用发票">专用发票</button>
                    <button type="button" class="reim-segment-btn" data-value="普通发票">普通发票</button>
                `);
                const prevSupp = $suppInput.data("prev-supplier") || "";
                $suppInput.val($suppInput.val() === "无票供应商" ? prevSupp : $suppInput.val()).prop("disabled", false).prop("readonly", false).removeClass("ashan-po-input-readonly");
                $noInput.val("").prop("placeholder", "输入至少 5 位发票数字（支持尾号或中间号段）...").prop("disabled", false).prop("readonly", false).removeClass("ashan-po-input-readonly");
                $noReq.removeClass("reim-v2-hidden");
                $cardTitle.text("发票信息与采购明细");
                $cardBadge.text(`发票 #${invId}`);
                $delBtn.text("移除发票").attr("title", "移除该张发票");
                $card.find(".modal-row-tax-rate").val("13").prop("disabled", false);
            }

            $card.find(".modal-inv-tbody tr").each(function () {
                me.handle_row_calc("tax_rate", $(this), invId);
            });
            me.recalculate_invoice(invId);
        });

        me.sync_card_remove_buttons();
        me.recalculate_all();
    }

    sync_card_remove_buttons() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $cards = $wrap.find(".reim-inv-card");
        const isSingle = $cards.length <= 1;
        const isNoInvMode = this.creation.mode === "no_invoice";
        $cards.each(function () {
            const $btn = $(this).find(".reim-btn-delete-inv");
            if (isSingle) {
                const label = isNoInvMode ? "清空明细" : "清空发票";
                $btn.text(label).attr("title", "清空当前卡片内容并重新录入");
            } else {
                const label = isNoInvMode ? "移除明细" : "移除发票";
                $btn.text(label).attr("title", isNoInvMode ? "移除该项明细" : "移除该张发票");
            }
        });
        this.sync_toggle_all_cards_btn();
    }

    get_current_title_value() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        return ($wrap.find("#modal-reim-title").val() || "").trim();
    }

    is_row_fuel_locked($row) {
        if (!$row || !$row.length) return false;
        return $row.attr("data-fuel-locked") === "1";
    }

    is_row_po_locked($row) {
        if (!$row || !$row.length) return false;
        const $card = $row.closest(".reim-inv-card");
        const rowPi = ($row.attr("data-source-pi") || "").trim();
        const rowPiItem = ($row.attr("data-source-pi-item") || "").trim();
        const cardPi = ($card.attr("data-source-pi") || "").trim();
        return Boolean(rowPi || rowPiItem || cardPi);
    }

    apply_catalog_item_to_row($row, item) {
        if (!$row || !$row.length || !item) return;
        const code = String(item.item_code || "").trim();
        const name = String(item.item_name || code).trim();
        const spec = String(item.spec || "-").trim() || "-";
        const uom = String(item.uom || "个").trim() || "个";

        $row.find(".modal-row-item-input").val(name);
        $row.find(".modal-row-item-code").val(code);
        $row.find(".modal-row-item-name").val(name);
        $row.find(".modal-row-item-code-display")
            .text(code || "待选")
            .attr("title", code || "待选")
            .toggleClass("is-empty", !code);
        const hasSpec = Boolean(code && spec && spec !== "-");
        $row.find(".reim-row-item-spec-hint")
            .text(hasSpec ? `规格：${spec}` : "")
            .attr("title", hasSpec ? spec : "")
            .toggleClass("is-hidden", !hasSpec);
        $row.find(".modal-row-spec").val(spec);
        $row.find(".modal-row-uom").val(uom);
    }

    clear_row_catalog_item($row) {
        if (!$row || !$row.length) return;
        $row.find(".modal-row-item-code").val("");
        $row.find(".modal-row-item-name").val("");
        $row.find(".modal-row-item-code-display").text("待选").attr("title", "待选").addClass("is-empty");
        $row.find(".reim-row-item-spec-hint").text("").attr("title", "").addClass("is-hidden");
    }

    set_batch_selected_item(item) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        if (!$wrap.length || !item) return;
        const code = String(item.item_code || "").trim();
        const name = String(item.item_name || code).trim();
        const spec = String(item.spec || "-").trim() || "-";
        const uom = String(item.uom || "个").trim() || "个";

        $wrap.find("#reim-batch-item-input").val(name);
        $wrap.find("#reim-batch-item-code").val(code);
        $wrap.find("#reim-batch-item-name").val(name);
        $wrap.find("#reim-batch-item-spec").val(spec);
        $wrap.find("#reim-batch-item-uom").val(uom);
        $wrap.find("#reim-batch-item-code-display")
            .text(code || "未选")
            .attr("title", code || "未选")
            .toggleClass("is-empty", !code);
        const hasSpec = Boolean(code && spec && spec !== "-");
        $wrap.find("#reim-batch-item-spec-hint")
            .text(hasSpec ? `规格：${spec}` : "")
            .attr("title", hasSpec ? `规格：${spec}` : "")
            .toggleClass("is-hidden", !hasSpec);
    }

    clear_batch_selected_item() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        if (!$wrap.length) return;
        $wrap.find("#reim-batch-item-code").val("");
        $wrap.find("#reim-batch-item-name").val("");
        $wrap.find("#reim-batch-item-spec").val("");
        $wrap.find("#reim-batch-item-uom").val("");
        $wrap.find("#reim-batch-item-code-display").text("未选").attr("title", "未选").addClass("is-empty");
        $wrap.find("#reim-batch-item-spec-hint").text("").attr("title", "").addClass("is-hidden");
    }

    resolve_batch_selected_item() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const inputVal = ($wrap.find("#reim-batch-item-input").val() || "").trim();
        const codeVal = ($wrap.find("#reim-batch-item-code").val() || "").trim();
        const nameVal = ($wrap.find("#reim-batch-item-name").val() || "").trim();
        const specVal = ($wrap.find("#reim-batch-item-spec").val() || "-").trim();
        const uomVal = ($wrap.find("#reim-batch-item-uom").val() || "个").trim();

        if (!inputVal && !codeVal) return null;
        if (codeVal && (!inputVal || inputVal === nameVal || inputVal === codeVal)) {
            return { item_code: codeVal, item_name: nameVal || codeVal, spec: specVal, uom: uomVal };
        }
        const byCode = (this.cached_items || []).find(
            (it) => it && String(it.item_code || "").trim() === inputVal
        );
        if (byCode) {
            this.set_batch_selected_item(byCode);
            return byCode;
        }
        const nameMatches = (this.cached_items || []).filter(
            (it) => it && String(it.item_name || "").trim() === inputVal
        );
        if (nameMatches.length === 1) {
            this.set_batch_selected_item(nameMatches[0]);
            return nameMatches[0];
        }
        return null;
    }

    sync_auto_remarks_from_title({ onlyAutoTracked = true, alertOnEmptyTitle = false, showResultAlert = false } = {}) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        if (!$wrap.length) return 0;
        const $titleInput = $wrap.find("#modal-reim-title");
        const titleText = ($titleInput.val() || "").trim();

        if (alertOnEmptyTitle && !titleText) {
            flash_field_error($titleInput, "请先填写整算标题");
            return 0;
        }

        let updatedCount = 0;
        let skippedPoCount = 0;
        const me = this;
        $wrap.find(".reim-inv-card .modal-inv-tbody tr").each(function () {
            const $row = $(this);
            const $remarks = $row.find(".modal-row-remarks");
            if (!$remarks.length) return;
            if (me.is_row_po_locked($row) || $remarks.prop("readonly") || $remarks.prop("disabled")) {
                skippedPoCount++;
                return;
            }
            const isAuto = $remarks.attr("data-remark-auto") === "1";
            const curVal = ($remarks.val() || "").trim();
            if (onlyAutoTracked && !isAuto && curVal) {
                return;
            }
            $remarks.val(titleText);
            $remarks.attr("data-remark-auto", "1");
            updatedCount++;
        });

        if (!onlyAutoTracked && updatedCount > 0) {
            this.mark_creation_dirty();
        }
        if (showResultAlert) {
            if (updatedCount > 0) {
                const skippedMsg = skippedPoCount > 0 ? `（保留 ${skippedPoCount} 行采购流程锁定备注）` : "";
                frappe.show_alert({
                    message: __("已将标题同步至 {0} 行无采购流程明细备注{1}", [updatedCount, skippedMsg]),
                    indicator: "green",
                }, 4);
            } else {
                frappe.show_alert({
                    message: __("当前无可同步的无采购流程明细行"),
                    indicator: "blue",
                }, 4);
            }
        }
        return updatedCount;
    }

    apply_batch_item_to_rows({ overwriteExisting = false } = {}) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        if (!$wrap.length) return;
        const $batchInput = $wrap.find("#reim-batch-item-input");
        const selected = this.resolve_batch_selected_item();
        if (!selected) {
            flash_field_error($batchInput, "请先从统一物料下拉列表中选择物料，或点击「新建物料」建档");
            return;
        }

        let updatedCount = 0;
        let skippedPoCount = 0;
        const me = this;
        $wrap.find(".reim-inv-card .modal-inv-tbody tr").each(function () {
            const $row = $(this);
            if (me.is_row_po_locked($row) || me.is_row_fuel_locked($row)) {
                skippedPoCount++;
                return;
            }
            const $itemInput = $row.find(".modal-row-item-input");
            const curCode = ($row.find(".modal-row-item-code").val() || "").trim();
            const curText = ($itemInput.val() || "").trim();
            if (!overwriteExisting && (curCode || curText)) {
                return;
            }
            me.apply_catalog_item_to_row($row, selected);
            updatedCount++;
        });

        if (updatedCount > 0) {
            this.recalculate_all();
            this.mark_creation_dirty();
            const skippedMsg = skippedPoCount > 0 ? `（已跳过 ${skippedPoCount} 行采购流程锁定明细）` : "";
            frappe.show_alert({
                message: __("已将 [{0}] {1} 填入 {2} 行明细{3}", [selected.item_code, selected.item_name, updatedCount, skippedMsg]),
                indicator: "green",
            }, 4);
        } else {
            frappe.show_alert({
                message: overwriteExisting ? __("当前无可替换的无采购流程明细行") : __("所有无采购流程明细行均已填写物料；如需统一替换请点「覆盖全部无流程行」"),
                indicator: "blue",
            }, 4);
        }
    }

    set_card_collapsed($card, collapsed) {
        if (!$card || !$card.length) return;
        const shouldCollapse = Boolean(collapsed);
        $card.toggleClass("is-collapsed", shouldCollapse);
        const $btn = $card.find(".reim-btn-toggle-card");
        if ($btn.length) {
            $btn.text(shouldCollapse ? "展开" : "收起").attr("aria-expanded", shouldCollapse ? "false" : "true");
        }
    }

    sync_toggle_all_cards_btn() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $btn = $wrap.find("#reim-btn-toggle-all-cards");
        if (!$btn.length) return;
        const $cards = $wrap.find(".reim-inv-card");
        if ($cards.length < 2) {
            $btn.addClass("reim-v2-hidden");
            return;
        }
        $btn.removeClass("reim-v2-hidden");
        const allCollapsed = $cards.toArray().every((el) => $(el).hasClass("is-collapsed"));
        $btn.text(allCollapsed ? "全部展开" : "全部折叠");
    }

    update_card_summary($card) {
        if (!$card || !$card.length) return;
        const $sum = $card.find(".reim-inv-card-summary");
        if (!$sum.length) return;
        const supp = ($card.find(".modal-inv-supplier-input").val() || "").trim() || "待填销方";
        const rawNo = ($card.find(".modal-inv-no-input").val() || "").trim();
        const shortNo = rawNo.length > 10 ? `尾号${rawNo.slice(-6)}` : rawNo;
        const rowCount = $card.find(".modal-inv-tbody tr").length;
        const invId = $card.data("inv-id");
        const totalText = ($card.find(`#reim-inv-total-${invId}`).text() || "¥ 0.00").trim();
        const parts = [supp];
        if (shortNo && shortNo !== "0") parts.push(shortNo);
        parts.push(`${rowCount}行`);
        parts.push(totalText);
        $sum.text(parts.join(" · "));
    }

    is_row_effectively_empty($row) {
        const inputVal = ($row.find(".modal-row-item-input").val() || "").trim();
        const rate = flt($row.find(".modal-row-rate").val() || 0);
        const amount = flt($row.find(".modal-row-amount-input").val() || 0);
        const $remarksInput = $row.find(".modal-row-remarks");
        const remarks = ($remarksInput.val() || "").trim();
        const isAutoRemarkOnly = $remarksInput.attr("data-remark-auto") === "1";
        return !inputVal && rate <= 0 && amount <= 0 && (!remarks || isAutoRemarkOnly);
    }

    add_invoice_card(initData = null) {
        this.creation.invoice_counter++;
        const invId = this.creation.invoice_counter;
        const esc = frappe.utils.escape_html;

        const isCurrentNoInv = this.creation.mode === "no_invoice";
        let initType = initData ? (initData.invoice_type || (isCurrentNoInv ? "无发票" : "专用发票")) : (isCurrentNoInv ? "无发票" : "专用发票");
        if (isCurrentNoInv) {
            initType = "无发票";
        } else if (initType === "无发票") {
            initType = "专用发票";
        }

        const isNoInv = isCurrentNoInv || initType === "无发票";
        const initSourcePi = initData ? (initData.source_pi || "") : "";
        const initSupp = isNoInv ? "无票供应商" : (initData ? (initData.supplier || "") : "");
        const initNo = isNoInv ? "0" : (initData ? (initData.invoice_no === "0" ? "" : (initData.invoice_no || "")) : "");
        const initDate = initData ? (initData.invoice_date || "") : (window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()));

        const cardBadgeText = isNoInv ? `支出 #${invId}` : `发票 #${invId}`;
        const cardTitleText = isNoInv ? "支出信息与明细" : "发票信息与采购明细";
        const removeBtnText = isNoInv ? "移除明细" : "移除发票";
        const initTaxNo = initData ? (initData.tax_invoice_no || "") : "";
        const initTaxAmt = initData ? flt(initData.tax_invoice_tax_amount || 0, 2) : 0;
        const initTaxTotal = initData ? flt(initData.tax_invoice_total || 0, 2) : 0;
        const initTaxPdf = initData ? (initData.tax_invoice_pdf || "") : "";
        const initTaxSellerName = initData ? (initData.tax_seller_name || "") : "";
        const initTaxSellerTaxId = initData ? (initData.tax_seller_tax_id || "") : "";
        const initTaxMatchedSupp = initData ? (initData.tax_matched_supplier || "") : "";
        const addSuppHelpBadge = AshanUI.buildHelpBadge(
            "发票销方不在供应商目录中，当前暂填「其他供应商」；勾选后将于保存时自动写入供应商目录并同步税号，取消勾选可退回「其他供应商」。",
            "添为新供应商说明"
        );
        const pickTaxBtnHtml = isNoInv
            ? ""
            : `<button type="button" class="reim-btn-pick-card-tax" title="打开税局发票筛选器匹配原票">选税票</button>`;

        const cardHtml = `
            <div class="reim-inv-card" id="reim-inv-card-${invId}" data-inv-id="${invId}" data-source-pi="${frappe.utils.escape_html(initSourcePi)}">
                <!-- Invoice Header -->
                <div class="reim-inv-card-header">
                    <div class="reim-inv-card-title-group">
                        <span class="reim-inv-badge">${cardBadgeText}</span>
                        <span class="reim-inv-card-subtitle font-bold text-slate-800 text-sm">${cardTitleText}</span>
                        <span class="reim-inv-card-summary" id="reim-inv-card-summary-${invId}"></span>
                    </div>
                    <div class="reim-v2-tool-btns">
                        ${pickTaxBtnHtml}
                        <button type="button" class="reim-btn-upload-attach">
                            <span>上传附件</span>
                        </button>
                        <input type="file" id="reim-inv-file-${invId}" class="modal-inv-file-input reim-v2-hidden" data-inv-id="${invId}" accept=".pdf,.png,.jpg,.jpeg,.xml,.ofd,.zip" />
                        <span id="reim-inv-attach-wrap-${invId}"></span>
                        <button type="button" class="reim-btn-secondary-inline reim-btn-toggle-card" aria-expanded="true" title="收起或展开当前卡片明细">收起</button>
                        <button type="button" class="ashan-btn-row-del reim-btn-delete-inv" title="${removeBtnText}">
                            ${removeBtnText}
                        </button>
                    </div>
                </div>

                <div class="reim-inv-card-body">
                <!-- Invoice Fields -->
                <div class="reim-inv-fields-grid">
                    <div class="reim-v2-field-group">
                        <label class="ashan-po-label"><strong>发票类型</strong> <span class="ashan-req">*</span></label>
                        <div class="reim-segmented-control modal-inv-type-segmented" data-inv-id="${invId}">
                            ${isNoInv ? `
                                <button type="button" class="reim-segment-btn active" data-value="无发票">无发票</button>
                            ` : `
                                <button type="button" class="reim-segment-btn ${initType === '专用发票' ? 'active' : ''}" data-value="专用发票">专用发票</button>
                                <button type="button" class="reim-segment-btn ${initType === '普通发票' ? 'active' : ''}" data-value="普通发票">普通发票</button>
                            `}
                        </div>
                        <input type="hidden" class="modal-inv-type-value" value="${initType}" />
                    </div>
                    <div class="reim-v2-field-group">
                        <label class="ashan-po-label"><strong>供应商</strong> <span class="ashan-req">*</span></label>
                        <div class="ashan-input-action-row">
                            <div class="picker-suggest-wrapper">
                                <input type="text" class="reim-v2-input-control modal-inv-supplier-input ${isNoInv ? 'ashan-po-input-readonly' : ''}" placeholder="${isNoInv ? '无票供应商（系统自动锁定）' : '输入或选择供应商...'}" value="${esc(initSupp)}" ${isNoInv ? 'disabled readonly' : ''} />
                                <div class="picker-suggest-dropdown" id="reim-supp-dd-${invId}"></div>
                            </div>
                            <label class="ashan-inline-check-action reim-add-tax-supp-wrap is-hidden">
                                <input type="checkbox" class="reim-add-tax-supp-check" />
                                <span>添为新供应商</span>
                                ${addSuppHelpBadge}
                            </label>
                        </div>
                    </div>
                    <div class="reim-v2-field-group">
                        <label class="ashan-po-label"><strong>发票号码</strong> <span class="ashan-req modal-inv-no-req ${isNoInv ? 'reim-v2-hidden' : ''}">*</span></label>
                        <div class="picker-suggest-wrapper">
                            <input type="text" class="reim-v2-input-control modal-inv-no-input ${isNoInv ? 'ashan-po-input-readonly' : ''}" placeholder="${isNoInv ? '无发票 (系统自动归零)' : '输入至少 5 位发票数字（支持尾号或中间号段）...'}" value="${esc(initNo)}" ${isNoInv ? 'disabled readonly' : ''} />
                            <div class="picker-suggest-dropdown reim-tax-suggest-dropdown" id="reim-tax-dd-${invId}"></div>
                        </div>
                        <div class="modal-inv-no-error"></div>
                    </div>
                    <div class="reim-v2-field-group">
                        <label class="ashan-po-label"><strong>开票日期</strong> <span class="ashan-req">*</span></label>
                        <input type="date" class="reim-v2-input-control modal-inv-date-input" value="${esc(initDate)}" />
                    </div>
                </div>
                <div class="reim-tax-lock-banner"></div>
                <div class="reim-quota-hint-slot"></div>

                <!-- Item Rows Table (The Integrated Sheet & Ledger) -->
                <div class="ashan-po-table-section">
                    <div class="ashan-po-table-wrap">
                        <table class="reim-inv-table ashan-po-item-table">
                            <colgroup>
                                <col class="col-w-seq">
                                <col class="col-w-item-code">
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
                                    <th class="ashan-cell-center">物料编号</th>
                                    <th><strong>物料名称</strong> <span class="ashan-req">*</span></th>
                                    <th>规格</th>
                                    <th class="ashan-cell-center">单位</th>
                                    <th class="ashan-cell-right col-required"><strong>数量</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-right col-required"><strong>单价</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-center">税率 %</th>
                                    <th class="ashan-cell-right">不含税金额</th>
                                    <th class="ashan-cell-right">税额</th>
                                    <th class="ashan-cell-right">价税合计</th>
                                    <th><strong>备注</strong> <span class="ashan-req">*</span></th>
                                    <th class="ashan-cell-center">操作</th>
                                </tr>
                            </thead>
                            <tbody class="modal-inv-tbody"></tbody>
                            <tfoot>
                                <tr>
                                    <td colspan="5" class="ashan-cell-center">发票费用合计</td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-qty-val" id="reim-inv-qty-${invId}">0.00</span></td>
                                    <td></td>
                                    <td></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="reim-inv-subtotal-${invId}">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="reim-inv-tax-${invId}">¥ 0.00</span></td>
                                    <td class="ashan-cell-right"><span class="ashan-foot-total-val" id="reim-inv-total-${invId}">¥ 0.00</span></td>
                                    <td class="ashan-cell-center">
                                        <button type="button" class="ashan-btn-add-row reim-btn-add-item-row">+ 添加费用行</button>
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

        const $container = this.creation.$wrapper ? this.creation.$wrapper.find("#modal-reim-invoices-container") : $("#modal-reim-invoices-container");
        $container.append(cardHtml);

        if (initData && initData.items && initData.items.length) {
            initData.items.forEach((item) => {
                this.add_item_row(invId, item);
            });
        } else {
            this.add_item_row(invId);
        }

        const $addedCard = $container.find(`#reim-inv-card-${invId}`);
        if (initSourcePi && $addedCard.length) {
            $addedCard.find(".modal-inv-type-segmented .reim-segment-btn").addClass("is-locked");
            $addedCard.find(".modal-inv-supplier-input, .modal-inv-no-input, .modal-inv-date-input").prop("readonly", true).addClass("is-tax-locked");
            if (initNo && !initTaxNo) {
                this.check_card_existing_bill_no($addedCard, initNo);
            }
        }
        if (initTaxNo && $addedCard.length) {
            this.set_card_tax_lock_state($addedCard, true, {
                invoice_no: initTaxNo,
                tax_amount_total: initTaxAmt,
                payable_total: initTaxTotal,
                invoice_pdf: initTaxPdf,
                seller_name: initTaxSellerName,
                seller_tax_id: initTaxSellerTaxId,
                seller_matched: Boolean(initTaxMatchedSupp),
                can_create_supplier: this.creation.can_create_supplier !== false,
                discount_notice: initData ? (initData.discount_notice || "") : "",
            });
            if (initSourcePi && initNo) {
                this.check_card_existing_bill_no($addedCard, initNo);
            }
        }

        this.sync_card_remove_buttons();
        this.recalculate_invoice(invId);
        return $addedCard;
    }

    reset_invoice_card($card) {
        if (!$card || !$card.length) return;
        const invId = $card.data("inv-id");
        const isNoInvMode = this.creation.mode === "no_invoice";
        const todayStr = window.AshanUI?.getWorkDate
            ? window.AshanUI.getWorkDate()
            : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today());

        this.set_card_tax_lock_state($card, false);
        this.set_card_collapsed($card, false);
        this.sync_toggle_all_cards_btn();
        $card.attr("data-source-pi", "");
        $card.removeData("quotaSnapshot");
        $card.removeAttr("data-checked-bill-no");
        $card.find(".reim-quota-hint-slot").empty();
        $card.find(".modal-inv-no-error").hide();
        $card.find(".modal-inv-file-input").val("");
        $card.find(`#reim-inv-attach-wrap-${invId}`).empty();

        if (isNoInvMode) {
            $card.find(".modal-inv-type-value").val("无发票");
            $card.find(".modal-inv-supplier-input").val("无票供应商").prop("disabled", true).prop("readonly", true);
            $card.find(".modal-inv-no-input").val("0").prop("disabled", true).prop("readonly", true);
        } else {
            $card.find(".modal-inv-type-value").val("专用发票");
            $card.find(".modal-inv-type-segmented").html(`
                <button type="button" class="reim-segment-btn active" data-value="专用发票">专用发票</button>
                <button type="button" class="reim-segment-btn" data-value="普通发票">普通发票</button>
            `);
            $card.find(".modal-inv-supplier-input").val("").data("prev-supplier", "").prop("disabled", false).prop("readonly", false).removeClass("is-tax-locked ashan-po-input-readonly");
            $card.find(".modal-inv-no-input").val("").prop("disabled", false).prop("readonly", false).removeClass("is-tax-locked ashan-po-input-readonly reim-field-flash-error");
        }
        $card.find(".modal-inv-date-input").val(todayStr).prop("readonly", false).removeClass("is-tax-locked");

        const $tbody = $card.find(".modal-inv-tbody");
        $tbody.empty();
        this.add_item_row(invId);
        this.recalculate_invoice(invId);
        this.sync_card_remove_buttons();
        this.mark_creation_dirty();
        if (!isNoInvMode) {
            $card.find(".modal-inv-no-input").focus();
        }
        frappe.show_alert({ message: __("已清空当前发票卡片，可重新录入"), indicator: "blue" }, 3);
    }

    remove_invoice_card(invId) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $cards = $wrap.find(".reim-inv-card");
        const $target = $wrap.find(`#reim-inv-card-${invId}`);
        if ($cards.length <= 1) {
            this.reset_invoice_card($target.length ? $target : $cards.first());
            return;
        }
        $target.remove();
        this.sync_card_remove_buttons();
        this.recalculate_all();
    }

    add_item_row(invId, initItem = null) {
        const esc = frappe.utils.escape_html;
        const $card = this.creation.$wrapper ? this.creation.$wrapper.find(`#reim-inv-card-${invId}`) : $(`#reim-inv-card-${invId}`);
        const $tbody = $card.find(".modal-inv-tbody");
        const rowIdx = $tbody.find("tr").length + 1;
        const invType = $card.find(".modal-inv-type-value").val() || "专用发票";
        const defaultTaxRate = invType === "专用发票" ? "13" : (invType === "普通发票" ? "1" : "0");
        const isTaxDisabled = invType === "无发票" ? "disabled" : "";
        const cardSourcePi = ($card.attr("data-source-pi") || "").trim();
        const rowSourcePi = ((initItem && initItem.source_pi) || cardSourcePi || "").trim();
        const rowSourcePiItem = ((initItem && initItem.source_pi_item) || "").trim();
        const fuelLocked = Boolean(initItem && initItem.fuel_locked);
        const isFreeItem = Boolean(initItem && initItem.is_free_item);
        const isRemarkLocked = Boolean(rowSourcePi || rowSourcePiItem || (initItem && initItem.remark_locked));
        const lockClass = fuelLocked ? " fuel-line-locked" : "";
        const freeReadonlyAttr = isFreeItem ? " readonly" : "";

        const nameVal = initItem ? (initItem.item_name || "") : "";
        const codeVal = initItem ? (initItem.item_code || "") : "";
        const specVal = initItem ? (initItem.spec || "-") : "自动带出";
        const uomVal = initItem ? (initItem.uom || "个") : "个";
        const qtyVal = initItem ? (fuelLocked ? flt(initItem.qty, 4) : initItem.qty) : 1;
        const rawRate = isFreeItem ? 0 : (initItem ? flt(initItem.rate, 9) : 0);
        const rateVal = isFreeItem
            ? "0"
            : (initItem ? (fuelLocked ? String(flt(rawRate, 6)) : format_rate_value(rawRate)) : "");
        const taxRateVal = isFreeItem ? "0" : (initItem ? initItem.tax_rate : defaultTaxRate);
        const amtVal = isFreeItem ? "0.00" : (initItem ? (flt(initItem.amount).toFixed(2)) : "");
        const taxAmtVal = isFreeItem ? "0.00" : (initItem ? (flt(initItem.tax_amount).toFixed(2)) : "");
        const lineTotalVal = isFreeItem ? "0.00" : (initItem ? (flt(initItem.line_total).toFixed(2)) : "");
        const curTitle = this.get_current_title_value();
        const rawRemarksVal = initItem ? (initItem.remarks || "") : "";
        const isDefaultOrEmptyRemark = !initItem || Boolean(initItem.remark_is_default) || !rawRemarksVal.trim() || (curTitle && rawRemarksVal.trim() === curTitle);
        const remarksVal = isRemarkLocked
            ? rawRemarksVal
            : (isFreeItem
                ? (rawRemarksVal.trim() || "随单赠品（全额折让）")
                : ((curTitle && (!initItem || initItem.remark_is_default || !rawRemarksVal.trim())) ? curTitle : rawRemarksVal));
        const remarkAutoAttr = (!isRemarkLocked && !isFreeItem && isDefaultOrEmptyRemark) ? "1" : "0";
        const lockTitle = "源自关联采购发票明细，备注已锁定不可修改";
        const hasSelectedSpecHint = Boolean(codeVal && specVal && specVal !== "-");

        const rowHtml = `
            <tr data-row-idx="${rowIdx}" data-source-pi="${esc(rowSourcePi)}" data-source-pi-item="${esc(rowSourcePiItem)}" data-fuel-locked="${fuelLocked ? "1" : "0"}" data-is-free-item="${isFreeItem ? "1" : "0"}" data-source-tax-invoice="${esc((initItem && initItem.source_tax_invoice) || "")}" data-source-tax-item="${esc((initItem && initItem.source_tax_item) || "")}">
                <td class="text-center font-bold text-muted reim-row-seq-td">${rowIdx}</td>
                <td class="ashan-cell-center reim-col-item-code-td">
                    <span class="modal-row-item-code-display${codeVal ? '' : ' is-empty'}" title="${esc(codeVal || '待选')}">${esc(codeVal || "待选")}</span>
                    <div class="ashan-free-gift-badge${isFreeItem ? '' : ' is-hidden'}">赠品</div>
                </td>
                <td>
                    <div class="picker-suggest-wrapper">
                        <input type="text" class="reim-cell-input modal-row-item-input${lockClass}" placeholder="输入编码、名称或规格..." value="${esc(nameVal)}"${fuelLocked ? ` disabled readonly title="${esc(nameVal)}"` : ""} />
                        <div class="picker-suggest-dropdown" id="reim-item-dd-${invId}-${rowIdx}"></div>
                        <input type="hidden" class="modal-row-item-code" value="${esc(codeVal)}" />
                        <input type="hidden" class="modal-row-item-name" value="${esc(nameVal)}" />
                    </div>
                    <div class="reim-row-item-spec-hint${hasSelectedSpecHint ? '' : ' is-hidden'}" title="${esc(hasSelectedSpecHint ? specVal : '')}">${hasSelectedSpecHint ? `规格：${esc(specVal)}` : ""}</div>
                </td>
                <td>
                    <input type="text" class="reim-cell-input readonly modal-row-spec${lockClass}" placeholder="自动带出" value="${esc(specVal)}" readonly${fuelLocked ? " disabled" : ""} />
                </td>
                <td>
                    <input type="text" class="reim-cell-input text-center readonly modal-row-uom${lockClass}" value="${esc(uomVal)}" readonly${fuelLocked ? " disabled" : ""} />
                </td>
                <td>
                    <input type="number" step="any" min="0.0001" class="reim-cell-input number ashan-no-spin modal-row-qty" value="${qtyVal}"${fuelLocked ? " disabled readonly" : ""} />
                </td>
                <td>
                    <input type="number" step="any" min="0" class="reim-cell-input number ashan-no-spin modal-row-rate" placeholder="0.00" value="${rateVal}"${fuelLocked ? " disabled readonly" : freeReadonlyAttr} />
                </td>
                <td>
                    <input type="number" step="any" class="reim-cell-input number ashan-no-spin modal-row-tax-rate" value="${taxRateVal}" ${isTaxDisabled}${fuelLocked ? " disabled readonly" : freeReadonlyAttr} />
                </td>
                <td>
                    <input type="number" step="any" class="reim-cell-input number ashan-no-spin modal-row-amount-input" placeholder="0.00" value="${amtVal}"${fuelLocked ? " disabled readonly" : freeReadonlyAttr} />
                </td>
                <td>
                    <input type="number" step="any" class="reim-cell-input number ashan-no-spin modal-row-tax-amount-input" placeholder="0.00" value="${taxAmtVal}"${fuelLocked ? " disabled readonly" : freeReadonlyAttr} />
                </td>
                <td>
                    <input type="number" step="any" class="reim-cell-input number ashan-no-spin font-bold text-primary modal-row-line-total-input" placeholder="0.00" value="${lineTotalVal}"${fuelLocked ? " disabled readonly" : freeReadonlyAttr} />
                </td>
                <td>
                    <input type="text" class="reim-cell-input modal-row-remarks${isRemarkLocked ? ' ashan-po-input-readonly' : ''}" data-remark-auto="${remarkAutoAttr}" placeholder="必填用途/说明..." value="${esc(remarksVal)}" ${isRemarkLocked ? `readonly tabindex="-1" title="${esc(lockTitle)}"` : ''} />
                </td>
                <td class="text-center">
                    <button type="button" class="ashan-btn-row-del reim-btn-delete-row" title="移除此行"${fuelLocked ? " disabled" : ""}>移除</button>
                </td>
            </tr>
        `;

        $tbody.append(rowHtml);
    }

    recalculate_invoice(invId) {
        const $card = this.creation.$wrapper ? this.creation.$wrapper.find(`#reim-inv-card-${invId}`) : $(`#reim-inv-card-${invId}`);
        let totalQty = 0;
        let subtotal = 0;
        let totalTax = 0;

        $card.find(".modal-inv-tbody tr").each(function (idx) {
            $(this).attr("data-row-idx", idx + 1);
            $(this).find(".reim-row-seq-td").text(idx + 1);
            const qty = flt($(this).find(".modal-row-qty").val() || 0);
            const rate = flt($(this).find(".modal-row-rate").val() || 0);
            let amt = flt($(this).find(".modal-row-amount-input").val() || 0);
            if (!amt && qty && rate) {
                amt = flt(qty * rate, 2);
            }
            const taxAmt = flt($(this).find(".modal-row-tax-amount-input").val() || 0);
            totalQty += qty;
            subtotal += amt;
            totalTax += taxAmt;
        });

        const totalAmt = flt(subtotal + totalTax, 2);

        $card.find(`#reim-inv-qty-${invId}`).text(totalQty.toFixed(2));
        $card.find(`#reim-inv-subtotal-${invId}`).text(format_currency(subtotal));
        $card.find(`#reim-inv-tax-${invId}`).text(format_currency(totalTax));
        $card.find(`#reim-inv-total-${invId}`).text(format_currency(totalAmt));

        if ($card.attr("data-tax-invoice")) {
            this.refresh_card_tax_lock_banner($card);
        }

        this.update_card_summary($card);
        this.recalculate_all();
    }

    recalculate_all() {
        let invCount = 0;
        const suppliers = new Set();
        let grandTotal = 0;
        const $wrap = this.creation.$wrapper || $("body");
        const $cards = $wrap.find(".reim-inv-card").length ? $wrap.find(".reim-inv-card") : $(".reim-inv-card");

        const me = this;
        $cards.each(function () {
            invCount++;
            const invId = $(this).attr("id") ? $(this).attr("id").replace("reim-inv-card-", "") : "";
            let subtotal = 0;
            let totalTax = 0;

            const supp = $(this).find(".modal-inv-supplier-input").val()?.trim() || "";
            if (supp) suppliers.add(supp);

            $(this).find(".modal-inv-tbody tr").each(function () {
                const qty = flt($(this).find(".modal-row-qty").val() || 0);
                const rate = flt($(this).find(".modal-row-rate").val() || 0);
                let amt = flt($(this).find(".modal-row-amount-input").val() || 0);
                if (!amt && qty && rate) {
                    amt = flt(qty * rate, 2);
                }
                const taxAmt = flt($(this).find(".modal-row-tax-amount-input").val() || 0);
                const lineTotal = flt($(this).find(".modal-row-line-total-input").val() || (amt + taxAmt));
                subtotal += amt;
                totalTax += taxAmt;
                grandTotal += lineTotal;
            });

            if (invId) {
                const totalAmt = flt(subtotal + totalTax, 2);
                $(this).find(`#reim-inv-subtotal-${invId}`).text(format_currency(subtotal));
                $(this).find(`#reim-inv-tax-${invId}`).text(format_currency(totalTax));
                $(this).find(`#reim-inv-total-${invId}`).text(format_currency(totalAmt));
                me.update_card_summary($(this));
            }
        });

        $wrap.find("#modal-reim-sum-inv-count").text(`${invCount} 张`);
        $wrap.find("#modal-reim-sum-supp-count").text(`${suppliers.size} 个`);
        $wrap.find("#modal-reim-sum-grand-total").text(format_currency(grandTotal));
        $("#modal-reim-sum-inv-count").text(`${invCount} 张`);
        $("#modal-reim-sum-supp-count").text(`${suppliers.size} 个`);
        $("#modal-reim-sum-grand-total").text(format_currency(grandTotal));
    }

    confirm_delete_reimbursement(rrName, isDraft = true, onSuccess = null) {
        if (typeof isDraft === "function") {
            onSuccess = isDraft;
            isDraft = true;
        }
        const me = this;
        const escRr = frappe.utils.escape_html(rrName || "");
        let confirmMsg = "";
        if (isDraft) {
            confirmMsg = __(`确定要删除草稿整算申请单 <strong>${escRr}</strong> 及其关联草稿单据吗？`);
        } else {
            confirmMsg = __(`确定要作废整算申请单 <strong>${escRr}</strong> 及其关联已过账单据（采购发票、入库单）吗？<br><span class="text-muted text-xs">注意：ERPNext 官方规范要求保留作废历史作为审计底稿。单据作废后可通过【修订 (Amend)】重新生成。</span>`);
        }

        frappe.confirm(
            confirmMsg,
            async () => {
                try {
                    const r = await frappe.call({
                        method: REIM_API.delete_bundle,
                        type: "POST",
                        args: { rr_name: rrName },
                        freeze: true,
                        freeze_message: __(isDraft ? "正在删除整算草稿及关联草稿单据..." : "正在作废整算单并冲销凭证..."),
                    });
                    if (r.message && r.message.success) {
                        const alertMsg = isDraft
                            ? __(`草稿整算单 ${rrName} 已删除`)
                            : __(`整算单 ${rrName} 已作废，凭证已红字冲销并保留审计底稿`);
                        frappe.show_alert({ message: alertMsg, indicator: "green" });
                        if (me.selected_map.has(rrName)) {
                            me.selected_map.delete(rrName);
                        }
                        for (const [k, v] of me.selected_map.entries()) {
                            if (v.rr_name === rrName) {
                                me.selected_map.delete(k);
                            }
                        }
                        me.update_selection_summary();
                        if (onSuccess) onSuccess();
                        me.refresh_all({ syncSidebar: true });
                    }
                } catch (e) {
                    console.error("Delete failed:", e);
                    frappe.msgprint((e && e.message) || __("删除整算单失败，请重试"));
                }
            }
        );
    }

    set_draft_status(state, text) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $pill = $wrap.find("#modal-reim-draft-status");
        if (!$pill.length) return;
        $pill.removeClass("is-saved is-dirty is-saving");
        if (state === "saved") $pill.addClass("is-saved");
        else if (state === "dirty") $pill.addClass("is-dirty");
        else if (state === "saving") $pill.addClass("is-saving");
        $pill.find("span").text(text);
    }

    mark_creation_dirty() {
        if (!this.creation.$wrapper) return;
        const rrName = this.creation.current_rr_name;
        this.set_draft_status("dirty", rrName ? `有未保存修改 · ${rrName}` : "有未保存内容");
    }

    parse_tax_rate_num(taxRateText) {
        const raw = String(taxRateText || "").trim();
        if (!raw || raw.includes("免") || raw === "*") return 0;
        const m = raw.match(/-?\d+(?:\.\d+)?/);
        return m ? flt(m[0]) : 0;
    }

    get_locked_company_from_other_cards($currentCard) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const curComp = ($wrap.find("#modal-reim-company").val() || "").trim();
        if (!curComp) return "";
        let hasOtherLocked = false;
        $wrap.find(".reim-inv-card").each(function () {
            const $other = $(this);
            if ($other[0] !== $currentCard[0]) {
                if ($other.attr("data-tax-invoice") || $other.attr("data-source-pi")) {
                    hasOtherLocked = true;
                    return false;
                }
            }
        });
        return hasOtherLocked ? curComp : "";
    }

    get_used_tax_invoice_nos($currentCard) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const used = new Set();
        $wrap.find(".reim-inv-card").each(function () {
            const $other = $(this);
            if ($other[0] !== $currentCard[0]) {
                const tNo = String($other.attr("data-tax-invoice") || "").trim();
                const iNo = String($other.find(".modal-inv-no-input").val() || "").trim();
                if (tNo) used.add(tNo);
                if (iNo) used.add(iNo);
            }
        });
        return used;
    }

    format_short_company_label(companyName) {
        const raw = String(companyName || "").trim();
        if (!raw) return "";
        if (raw.includes("吉众")) return "吉众";
        if (raw.includes("祺富")) return "祺富";
        return raw.slice(0, 4);
    }

    position_tax_dropdown($input, $taxDd) {
        if (window.AshanUI?.positionFloatingDropdown) {
            window.AshanUI.positionFloatingDropdown($input, $taxDd, { minWidth: 470, maxWidth: 640, preferredMaxHeight: 260 });
            return;
        }
        const rect = $input[0].getBoundingClientRect();
        $taxDd.css({
            top: (rect.bottom + 2) + "px",
            bottom: "auto",
            left: rect.left + "px",
            width: Math.max(rect.width, 470) + "px",
        });
    }

    render_tax_suggest_rows($card, $input, $taxDd, rows, query, customEmptyHint = "") {
        const esc = frappe.utils.escape_html;
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const curComp = ($wrap.find("#modal-reim-company").val() || "").trim();
        const lockedComp = this.get_locked_company_from_other_cards($card);
        const usedNos = this.get_used_tax_invoice_nos($card);
        const q = String(query || "").trim();
        const lowerQ = q.toLowerCase();

        if (!rows || !rows.length) {
            const hintMsg = customEmptyHint || (q
                ? `未找到匹配 “${esc(q)}” 的税局发票，您可继续手动录入。`
                : "当前暂无待录入的税局发票，您可直接手动录入。");
            $taxDd.html(`<div class="reim-tax-suggest-hint">${hintMsg}</div>`).addClass("is-open");
            this.position_tax_dropdown($input, $taxDd);
            return [];
        }

        const selectableRows = [];
        let focusedAssigned = false;

        const html = rows.map((inv) => {
            const fullNo = String(inv.invoice_no || "");
            const lowerFull = fullNo.toLowerCase();
            let noHtml = esc(fullNo);
            if (lowerQ && lowerFull.endsWith(lowerQ)) {
                const splitAt = fullNo.length - q.length;
                noHtml = `<span class="reim-tax-no-prefix">${esc(fullNo.slice(0, splitAt))}</span><span class="reim-tax-no-tail">${esc(fullNo.slice(splitAt))}</span>`;
            } else if (lowerQ && lowerFull.includes(lowerQ)) {
                const matchAt = lowerFull.indexOf(lowerQ);
                const endAt = matchAt + q.length;
                noHtml = `<span class="reim-tax-no-prefix">${esc(fullNo.slice(0, matchAt))}</span><span class="reim-tax-no-tail">${esc(fullNo.slice(matchAt, endAt))}</span><span class="reim-tax-no-prefix">${esc(fullNo.slice(endAt))}</span>`;
            }

            const isRed = Number(inv.is_red_invoice || 0) === 1;
            const statusText = inv.business_status || "待录入";
            const invComp = String(inv.company || "").trim();
            const isDupInModal = usedNos.has(fullNo);
            const isCompLockedOut = Boolean(lockedComp && invComp && invComp !== lockedComp);
            const canImportLinkedPi = Boolean(inv.can_settle && inv.settle_mode === "import_existing_pi");
            const isAvailable = !isRed && !isDupInModal && !isCompLockedOut && (statusText === "待录入" || canImportLinkedPi);

            const linkedPi = String(inv.matched_purchase_invoice || "").trim();
            const linkedRr = String(inv.linked_rr_name || "").trim();
            const linkedRrList = Array.isArray(inv.linked_rr_names) && inv.linked_rr_names.length
                ? inv.linked_rr_names
                : (linkedRr ? [linkedRr] : []);
            let tagCls = "is-blocked";
            let tagText = statusText;
            let disabledReason = `当前状态为【${statusText}】，不可重复录入`;
            if (isRed) {
                tagCls = "is-red";
                tagText = "红字发票";
                disabledReason = "为红字发票，不能用于常规报销";
            } else if (isDupInModal) {
                tagText = "本单已录";
                disabledReason = "已在当前整算单的其他卡片中录入，请勿重复添加";
            } else if (isCompLockedOut) {
                tagText = `限${this.format_short_company_label(lockedComp)}`;
                disabledReason = `本单其他卡片已绑定【${lockedComp}】，不能混入【${invComp}】的发票`;
            } else if (canImportLinkedPi) {
                tagCls = "is-available";
                tagText = `待整算PI · ${linkedPi}`;
                selectableRows.push(inv);
            } else if (isAvailable) {
                tagCls = "is-available";
                tagText = "待录入 · 可选";
                selectableRows.push(inv);
            } else if (linkedRrList.length || linkedPi) {
                tagText = linkedRrList.length ? `${statusText} · ${linkedRrList[0]}` : `${statusText} · ${linkedPi}`;
                disabledReason = linkedRrList.length
                    ? `当前状态为【${statusText}】，已被整算单【${linkedRrList.join("、")}】占用，点击可查看单据`
                    : `当前状态为【${statusText}】，已关联采购发票【${linkedPi}】，点击可查看占用明细`;
            }

            const isFocused = isAvailable && !focusedAssigned;
            if (isFocused) focusedAssigned = true;

            const typeShort = String(inv.invoice_type || "").includes("专") ? "专票" : "普票";
            const totalAmt = flt(inv.payable_total != null ? inv.payable_total : inv.invoice_grand_total, 2);
            const compShort = this.format_short_company_label(invComp);
            const isOtherComp = Boolean(curComp && invComp && invComp !== curComp);
            const compTagHtml = compShort
                ? `<span class="reim-tax-company-tag ${isOtherComp ? "is-other-comp" : ""}">${esc(compShort)}</span>`
                : "";

            return `
                <div class="reim-tax-suggest-item ${isAvailable ? "" : "is-disabled"} ${isFocused ? "is-focused" : ""}"
                     data-invoice-no="${esc(fullNo)}"
                     data-linked-rr="${esc(linkedRr)}"
                     data-linked-pi="${esc(linkedPi)}"
                     data-disabled-reason="${esc(disabledReason)}">
                    <div class="reim-tax-suggest-top">
                        <span class="reim-tax-suggest-no">${noHtml}</span>
                        <span class="reim-tax-suggest-right">
                            ${compTagHtml}
                            <span class="reim-tax-status-tag ${tagCls}">${esc(tagText)}</span>
                            <span class="reim-tax-suggest-amt">${typeShort} · ${format_currency(totalAmt)}</span>
                        </span>
                    </div>
                    <div class="reim-tax-suggest-sub">
                        <span class="reim-tax-suggest-seller">${esc(inv.seller_name || "-")}</span>
                        <span>${esc(inv.issue_date || "-")}</span>
                    </div>
                </div>
            `;
        }).join("");

        $taxDd.html(html).addClass("is-open");
        this.position_tax_dropdown($input, $taxDd);
        return selectableRows;
    }

    run_dynamic_tax_invoice_search($card, $input, $taxDd, rawQuery, opts = {}) {
        const q = String(rawQuery || "").trim();
        const lowerQ = q.toLowerCase();
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const curComp = ($wrap.find("#modal-reim-company").val() || "").trim();
        const lockedComp = this.get_locked_company_from_other_cards($card);
        const usedNos = this.get_used_tax_invoice_nos($card);

        if (!this._tax_cache_loaded) {
            this.preload_tax_invoices().then(() => {
                if ($input.val().trim() === q && !$card.attr("data-tax-invoice") && $input.is(":focus")) {
                    this.run_dynamic_tax_invoice_search($card, $input, $taxDd, q, opts);
                }
            });
        }

        // 空输入时不自动弹出筛选列表（防止新增第二张发票自动聚焦时弹窗），必须输入至少 5 位数字
        if (!q) {
            $taxDd.removeClass("is-open").empty();
            return;
        }
        if (!/^\d{5,}$/.test(q)) {
            const guideMsg = /^\d+$/.test(q)
                ? `请至少输入 5 位发票数字再筛选（支持尾号或中间号段，已输入 ${q.length} 位）。`
                : "仅支持输入至少 5 位发票号码数字进行匹配（不支持汉字）。";
            this.render_tax_suggest_rows($card, $input, $taxDd, [], q, guideMsg);
            return;
        }

        // 屏蔽连续全零等无效同质号段
        if (q && /^0{4,}/.test(q) && q.length < 14) {
            this.render_tax_suggest_rows($card, $input, $taxDd, [], q, "当前输入为连续零位占位号段，请输入有效尾号或中间号段（至少 5 位）。");
            return;
        }

        const pool = Array.isArray(this.cached_tax_invoices) ? this.cached_tax_invoices : [];
        const scored = [];
        let prefixOnlyCount = 0;

        for (const inv of pool) {
            const fullNo = String(inv.invoice_no || "");
            const lowerNo = fullNo.toLowerCase();
            const invComp = String(inv.company || "").trim();
            const isDup = usedNos.has(fullNo);
            const isCompBlocked = Boolean(lockedComp && invComp && invComp !== lockedComp);

            let matchScore = 0;
            let isPrefixOnly = false;
            if (!lowerQ) {
                if (isDup || isCompBlocked) continue;
                matchScore = 10;
            } else if (lowerNo === lowerQ) {
                matchScore = 100;
            } else if (lowerNo.endsWith(lowerQ)) {
                matchScore = 90;
            } else if (lowerNo.includes(lowerQ)) {
                const firstPos = lowerNo.indexOf(lowerQ);
                const laterPos = lowerNo.indexOf(lowerQ, 1);
                if (firstPos === 0 && laterPos === -1 && lowerQ.length < 14) {
                    isPrefixOnly = true;
                    prefixOnlyCount++;
                }
                matchScore = isPrefixOnly ? 55 : 75;
            }

            if (matchScore === 0) continue;

            const availBonus = (!isDup && !isCompBlocked) ? 1000 : 0;
            const compBonus = (curComp && invComp === curComp) ? 200 : 0;
            scored.push({
                inv,
                isPrefixOnly,
                rank: availBonus + matchScore * 10 + compBonus,
                matchScore,
                dateKey: String(inv.issue_date || ""),
            });
        }

        // 屏蔽多张发票共有相同开头前缀（如 26122 / 261220000），避免刷屏干扰
        if (lowerQ && lowerQ.length < 14 && scored.length >= 4 && prefixOnlyCount === scored.length) {
            this.render_tax_suggest_rows(
                $card,
                $input,
                $taxDd,
                [],
                q,
                "当前输入为多张发票共用的开头前缀，请输入中间号段或末尾数字，或补全完整发票号。"
            );
            return;
        }

        scored.sort((a, b) => {
            if (b.rank !== a.rank) return b.rank - a.rank;
            if (b.dateKey !== a.dateKey) return b.dateKey.localeCompare(a.dateKey);
            return String(b.inv.invoice_no || "").localeCompare(String(a.inv.invoice_no || ""));
        });

        const topRows = scored.slice(0, 15).map((x) => x.inv);
        if (topRows.length > 0) {
            const selectable = this.render_tax_suggest_rows($card, $input, $taxDd, topRows, q);
            // 严格仅当输入完整发票号（全码完全相等）时自动选中；任何部分尾号/中间号段均留待用户点击或按 Enter 确认
            if (opts.allowAutoSelect && selectable.length === 1) {
                const onlyInv = selectable[0];
                const onlyNo = String(onlyInv.invoice_no || "");
                if (onlyNo.toLowerCase() === lowerQ) {
                    $taxDd.removeClass("is-open");
                    this.select_and_apply_tax_invoice($card, onlyNo);
                }
            }
            return;
        }

        if (/^\d{5,}$/.test(q) && typeof opts.onFallbackQuery === "function") {
            opts.onFallbackQuery();
        } else {
            this.render_tax_suggest_rows($card, $input, $taxDd, [], q);
        }
    }

    async search_tax_invoices_by_query($card, $input, $taxDd, query) {
        const q = String(query || "").trim();
        if (!/^\d{5,}$/.test(q) || !this.has_tax_invoice_access()) {
            if (!this.has_tax_invoice_access()) this._tax_invoice_no_perm = true;
            $taxDd.removeClass("is-open");
            return;
        }
        $taxDd.html('<div class="reim-tax-suggest-hint">正在检索税局发票...</div>').addClass("is-open");
        this.position_tax_dropdown($input, $taxDd);

        try {
            const res = await frappe.call({
                method: REIM_API.search_tax_invoices,
                args: {
                    filters: JSON.stringify({ invoice_no_contains: q }),
                    start: 0,
                    page_length: 12,
                },
            });
            if ($input.val().trim() !== q) return;

            const rows = (res && res.message && res.message.invoices) || [];
            this.render_tax_suggest_rows($card, $input, $taxDd, rows, q);
        } catch (err) {
            const msg = String((err && err.message) || "");
            if (err && (err.status === 403 || msg.includes("Permission") || msg.includes("权限"))) {
                this._tax_invoice_no_perm = true;
            }
            $taxDd.removeClass("is-open");
        }
    }

    async select_and_apply_tax_invoice($card, invoiceNo) {
        try {
            const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
            const curComp = ($wrap.find("#modal-reim-company").val() || this.creation.company || "").trim();
            const lockedComp = this.get_locked_company_from_other_cards($card);
            const resolveRes = await frappe.call({
                method: REIM_API.resolve_tax_cards,
                args: {
                    company: lockedComp || curComp || "",
                    tax_invoice_nos: JSON.stringify([invoiceNo]),
                },
            });
            const msg = resolveRes && resolveRes.message ? resolveRes.message : {};
            const resolvedCards = Array.isArray(msg.cards) ? msg.cards : [];
            const conflicts = Array.isArray(msg.conflicts) ? msg.conflicts : [];
            if (!resolvedCards.length) {
                const reason = (conflicts[0] && conflicts[0].reason) || __("该税局发票当前不可选用。");
                frappe.msgprint(reason);
                return;
            }

            const cardData = resolvedCards[0];
            if (cardData.mode === "import_existing_pi" && cardData.source_pi) {
                this.apply_resolved_card_to_card($card, cardData);
                if (cardData.notice) {
                    frappe.show_alert({ message: cardData.notice, indicator: "blue" }, 6);
                }
                return;
            }

            this.apply_resolved_card_to_card($card, cardData);
            return;
        } catch (err) {
            console.error("Failed to fetch tax invoice detail:", err);
            this.show_tax_resolve_error(err, __("读取税局发票详情失败"));
        }
    }

    sync_modal_settlement_toolbar_visibility() {
        const $wrap = this.creation.$wrapper;
        if (!$wrap || !$wrap.length) return;
        const isNoInv = this.creation.mode === "no_invoice";
        $wrap.find("#modal-reim-select-invoice-btn").toggleClass("reim-v2-hidden", isNoInv);
    }

    apply_resolved_card_to_card($card, cardData) {
        if (!$card || !$card.length) {
            return this.add_invoice_card(cardData);
        }
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const invId = $card.data("inv-id");
        const $compSel = $wrap.find("#modal-reim-company");
        if (cardData.company && ($compSel.val() || "") !== cardData.company) {
            if (!$compSel.find(`option[value="${frappe.utils.escape_html(cardData.company)}"]`).length) {
                $compSel.append(`<option value="${frappe.utils.escape_html(cardData.company)}">${frappe.utils.escape_html(cardData.company)}</option>`);
            }
            $compSel.val(cardData.company);
            this.creation.company = cardData.company;
        }
        const mappedType = cardData.invoice_type === "普通发票" ? "普通发票" : "专用发票";
        $card.attr("data-source-pi", cardData.source_pi || "");
        $card.find(".modal-inv-type-value").val(mappedType);
        $card.find(".modal-inv-type-segmented .reim-segment-btn").removeClass("active").addClass("is-locked");
        $card.find(`.modal-inv-type-segmented .reim-segment-btn[data-value="${mappedType}"]`).addClass("active");
        $card.find(".modal-inv-supplier-input").val(cardData.supplier || "").prop("readonly", true).addClass("is-tax-locked");
        $card.find(".modal-inv-no-input").val(cardData.invoice_no || "").prop("readonly", true).addClass("is-tax-locked").removeClass("reim-field-flash-error");
        $card.find(".modal-inv-no-error").hide();
        if (cardData.invoice_date) {
            $card.find(".modal-inv-date-input").val(cardData.invoice_date).prop("readonly", true).addClass("is-tax-locked");
        }
        const $tbody = $card.find(".modal-inv-tbody");
        $tbody.empty();
        (cardData.items || []).forEach((it) => this.add_item_row(invId, it));
        if (cardData.tax_invoice_no) {
            this.set_card_tax_lock_state($card, true, {
                invoice_no: cardData.tax_invoice_no,
                tax_amount_total: cardData.tax_invoice_tax_amount || 0,
                payable_total: cardData.tax_invoice_total || cardData.grand_total || 0,
                invoice_pdf: cardData.tax_invoice_pdf || "",
                seller_name: cardData.tax_seller_name || "",
                seller_tax_id: cardData.tax_seller_tax_id || "",
                seller_matched: Boolean(cardData.tax_matched_supplier || cardData.supplier),
                can_create_supplier: this.creation.can_create_supplier !== false,
                discount_notice: cardData.discount_notice || "",
            });
        } else {
            this.set_card_tax_lock_state($card, false);
        }
        this.set_card_collapsed($card, false);
        this.sync_toggle_all_cards_btn();
        if (cardData.invoice_no) {
            this.check_card_existing_bill_no($card, cardData.invoice_no);
        }
        this.recalculate_invoice(invId);
        this.mark_creation_dirty();
        return $card;
    }

    get_existing_reim_invoice_refs($excludeCard = null) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const existingPis = new Set();
        const existingTaxNos = new Set();
        $wrap.find(".reim-inv-card").each(function () {
            const $c = $(this);
            if ($excludeCard && $excludeCard.length && $c[0] === $excludeCard[0]) return;
            const sp = ($c.attr("data-source-pi") || "").trim();
            const tn = ($c.attr("data-tax-invoice") || "").trim();
            if (sp) existingPis.add(sp);
            if (tn) existingTaxNos.add(tn);
        });
        return { existingPis, existingTaxNos };
    }

    toggle_drawer_invoice_picker_mode(isPicker, opts = {}) {
        const $wrap = this.creation.$wrapper;
        const d = this.creation.dialog;
        if (!$wrap || !$wrap.length) return;
        const $formView = $wrap.find("#modal-reim-form-view");
        const $pickerView = $wrap.find("#modal-reim-invoice-picker-view");
        $formView.toggleClass("reim-v2-hidden", Boolean(isPicker));
        $pickerView.toggleClass("reim-v2-hidden", !isPicker);

        if (d && d.footer) {
            const showBatchConfirm = Boolean(isPicker) && opts.mode !== "single_tax";
            d.footer.find("#btn-reim-dialog-cancel, #btn-reim-dialog-draft, #btn-reim-dialog-submit").toggleClass("ashan-hidden", Boolean(isPicker));
            d.footer.find("#btn-reim-picker-back").toggleClass("ashan-hidden", !isPicker);
            d.footer.find("#btn-reim-picker-confirm").toggleClass("ashan-hidden", !showBatchConfirm);
            if (d.footerLeft) {
                d.footerLeft.find("#btn-reim-dialog-delete").toggleClass("ashan-hidden", Boolean(isPicker));
            }
        }

        const $scroll = $wrap.closest(".ashan-ws-drawer-body, .modal-body");
        if ($scroll.length) {
            $scroll.scrollTop(0);
            requestAnimationFrame(() => $scroll.scrollTop(0));
        }
    }

    close_invoice_picker_view() {
        const $wrap = this.creation.$wrapper;
        if ($wrap && $wrap.length) {
            $wrap.find("#modal-reim-invoice-picker-view").empty();
        }
        this._invoice_picker_state = null;
        this.toggle_drawer_invoice_picker_mode(false);
    }

    async open_invoice_picker_view(opts = {}) {
        const me = this;
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $pickerView = $wrap.find("#modal-reim-invoice-picker-view");
        if (!$pickerView.length) return;

        const mode = opts.mode === "single_tax" ? "single_tax" : "batch";
        const $targetCard = mode === "single_tax" ? opts.targetCard : null;
        const lockedComp = this.get_locked_company_from_other_cards($targetCard || $());
        let company = ($wrap.find("#modal-reim-company").val() || this.creation.company || "").trim();
        if (!company && this.companies.length === 1) {
            company = this.companies[0];
        }

        const esc = frappe.utils.escape_html;
        const { existingPis, existingTaxNos } = this.get_existing_reim_invoice_refs($targetCard);
        const companyOptions = (this.companies && this.companies.length)
            ? this.companies
            : (company ? [company] : []);

        this._invoice_picker_state = {
            mode,
            activeTab: mode === "single_tax" ? "tax" : (opts.initialTab === "tax" ? "tax" : "purchase"),
            targetCard: $targetCard,
            company,
            lockedComp,
            search: "",
            taxStatusFilter: "settleable",
            piRows: [],
            taxRows: [],
            selectedPiSet: new Set(),
            selectedTaxSet: new Set(),
        };
        const st = this._invoice_picker_state;

        const compSelectOptions = [
            `<option value="">${lockedComp ? esc(lockedComp) : "全部公司（按所选单据自动锁定）"}</option>`,
            ...companyOptions.map((c) => `<option value="${esc(c)}" ${c === company ? "selected" : ""}>${esc(c)}</option>`),
        ].join("");

        $pickerView.html(`
            <div class="reim-picker-subview-header">
                <div class="reim-picker-subview-nav">
                    <button type="button" class="ashan-nav-back-btn" id="reim-picker-inline-back">↩ 返回整算明细</button>
                    <span class="reim-picker-subview-title">${mode === "single_tax" ? "为当前发票卡片匹配税局原票" : "选择发票导入整算单"}</span>
                </div>
                ${mode === "single_tax" ? "" : `
                    <div class="reim-segmented-control" id="reim-picker-source-tabs">
                        <button type="button" class="reim-segment-btn ${st.activeTab === "purchase" ? "active" : ""}" data-tab="purchase">
                            采购发票 <span class="ashan-btn-count-badge" id="reim-pick-tab-pi-cnt">0</span>
                        </button>
                        <button type="button" class="reim-segment-btn ${st.activeTab === "tax" ? "active" : ""}" data-tab="tax">
                            税局发票 <span class="ashan-btn-count-badge" id="reim-pick-tab-tax-cnt">0</span>
                        </button>
                    </div>
                    <div class="reim-picker-sel-summary">
                        <span>已勾选：</span>
                        <span>采购发票 <strong id="reim-pick-sel-pi-cnt">0</strong> 张</span>
                        <span class="reim-picker-sel-sep">·</span>
                        <span>税局发票 <strong id="reim-pick-sel-tax-cnt">0</strong> 张</span>
                    </div>
                `}
            </div>

            <div class="reim-picker-subview-filters">
                <select id="reim-picker-company-filter" class="reim-v2-input-control reim-picker-comp-select" ${lockedComp ? "disabled" : ""}>
                    ${compSelectOptions}
                </select>
                <input type="text" id="reim-picker-search-input" class="reim-v2-input-control reim-picker-search-input" placeholder="搜索采购发票号 / 发票号码 / 供应商 / 销方 / 摘要 / 录入人 / 录入日期..." />
                <select id="reim-picker-tax-status" class="reim-v2-input-control reim-picker-tax-status-select ${st.activeTab === "tax" ? "" : "reim-v2-hidden"}">
                    <option value="settleable" selected>仅显示可导入税局发票</option>
                    <option value="all">全部工作流税局发票</option>
                </select>
                <button type="button" class="reim-btn-secondary-inline" id="reim-picker-refresh-btn">刷新列表</button>
            </div>

            <div id="reim-picker-inline-pdf" class="reim-picker-inline-pdf reim-v2-hidden">
                <div class="reim-picker-pdf-bar">
                    <span class="reim-picker-pdf-title" id="reim-picker-pdf-title">原票 PDF 预览</span>
                    <div class="reim-picker-pdf-tools">
                        <div class="ashan-tax-pdf-zoom-group">
                            <button type="button" class="ashan-tax-pdf-zoom-btn active" data-frag="view=FitH&navpanes=0&toolbar=1">适应宽度</button>
                            <button type="button" class="ashan-tax-pdf-zoom-btn" data-frag="zoom=100&navpanes=0&toolbar=1">100%</button>
                            <button type="button" class="ashan-tax-pdf-zoom-btn" data-frag="zoom=125&navpanes=0&toolbar=1">125%</button>
                            <button type="button" class="ashan-tax-pdf-zoom-btn" data-frag="zoom=150&navpanes=0&toolbar=1">150%</button>
                        </div>
                        <a id="reim-picker-pdf-ext" class="reim-tax-pdf-link" href="#" target="_blank" rel="noopener">新窗口打开</a>
                        <button type="button" class="reim-btn-secondary-inline" id="reim-picker-pdf-close">收起预览</button>
                    </div>
                </div>
                <iframe id="reim-picker-pdf-frame" class="reim-picker-pdf-frame" title="税局原票 PDF 预览"></iframe>
            </div>

            <div class="ashan-table-scroll-box reim-picker-table-box" id="reim-picker-table-wrap">
                <table class="ashan-data-table ashan-modal-table" id="reim-picker-table">
                    <thead id="reim-picker-thead"></thead>
                    <tbody id="reim-picker-tbody">
                        <tr><td colspan="12" class="ashan-empty-cell">正在加载发票数据...</td></tr>
                    </tbody>
                </table>
            </div>
        `);

        this.toggle_drawer_invoice_picker_mode(true, { mode });

        const syncFooterCounts = () => {
            const totalCnt = st.selectedPiSet.size + st.selectedTaxSet.size;
            $pickerView.find("#reim-pick-sel-pi-cnt").text(st.selectedPiSet.size);
            $pickerView.find("#reim-pick-sel-tax-cnt").text(st.selectedTaxSet.size);
            if (me.creation.dialog && me.creation.dialog.footer) {
                me.creation.dialog.footer.find("#btn-reim-picker-confirm").text(`确认导入选中发票 (${totalCnt})`);
            }
        };

        const renderTaxReason = (inv) => {
            if (existingTaxNos.has(inv.invoice_no)) return "已在当前单内";
            if (Number(inv.is_red_invoice || 0) === 1) return "红字发票不可整算";
            if ((inv.parse_warning || "").includes("【购买方错误】")) return "购买方异常";
            if (inv.can_settle) {
                if (inv.settle_mode === "import_existing_pi" && inv.matched_purchase_invoice) {
                    return `可导入 · 关联 ${inv.matched_purchase_invoice}`;
                }
                return "待录入 · 可新建导入";
            }
            if (inv.purchase_invoice_docstatus === "草稿" && inv.matched_purchase_invoice) {
                return `已关联草稿 ${inv.matched_purchase_invoice}`;
            }
            if ((inv.linked_rr_names || []).length) {
                return `已整算 (${inv.linked_rr_names[0]})`;
            }
            return inv.business_status || "不可导入";
        };

        const renderTable = () => {
            const q = String(st.search || "").trim().toLowerCase();
            const $thead = $pickerView.find("#reim-picker-thead");
            const $tbody = $pickerView.find("#reim-picker-tbody");

            if (st.activeTab === "purchase") {
                $thead.html(`
                    <tr>
                        <th class="col-w-check ashan-cell-center"><input type="checkbox" id="reim-picker-check-all" title="全选当前列表" /></th>
                        <th>采购发票号</th>
                        <th>发票号码</th>
                        <th>供应商</th>
                        <th>类型</th>
                        <th>开票日期</th>
                        <th>摘要</th>
                        <th>录入人</th>
                        <th>录入日期</th>
                        <th class="ashan-th-right">税额</th>
                        <th class="ashan-th-right">剩余可整算</th>
                        <th>状态</th>
                    </tr>
                `);
                const rows = (st.piRows || []).filter((r) => {
                    if (st.company && r.company && r.company !== st.company) return false;
                    if (!q) return true;
                    return String(r.pi_name || "").toLowerCase().includes(q)
                        || String(r.bill_no || "").toLowerCase().includes(q)
                        || String(r.supplier_name || r.supplier || "").toLowerCase().includes(q)
                        || String(r.item_summary || "").toLowerCase().includes(q)
                        || String(r.owner_name || r.owner || "").toLowerCase().includes(q)
                        || String(r.entry_date || "").toLowerCase().includes(q);
                });
                $pickerView.find("#reim-pick-tab-pi-cnt").text(rows.length);
                if (!rows.length) {
                    const msg = st.company ? `【${esc(st.company)}】暂无可导入的未整算采购发票` : "请先选择所属公司或暂无未整算采购发票";
                    $tbody.html(`<tr><td colspan="12" class="ashan-empty-cell">${msg}</td></tr>`);
                    return;
                }
                $tbody.html(rows.map((r) => {
                    const alreadyAdded = existingPis.has(r.pi_name);
                    const checked = !alreadyAdded && st.selectedPiSet.has(r.pi_name) ? "checked" : "";
                    const compHint = (!st.company && r.company) ? ` <span class="ashan-text-muted">(${esc(r.company)})</span>` : "";
                    const ownerDisplay = r.owner_name || (window.AshanUI && AshanUI.formatUser ? AshanUI.formatUser(r.owner) : (r.owner || "-"));
                    const entryDate = r.entry_date || r.posting_date || "-";
                    const entryTitle = r.creation_time
                        ? `系统录入时间：${r.creation_time}${r.posting_date ? " | 记账日期：" + r.posting_date : ""}${r.biz_mode ? " | 方式：" + r.biz_mode : ""}`
                        : (r.posting_date ? `记账日期：${r.posting_date}` : "");
                    return `
                        <tr class="reim-picker-row ${alreadyAdded ? "is-disabled" : ""}" data-kind="purchase" data-key="${esc(r.pi_name)}">
                            <td class="ashan-cell-center">
                                <input type="checkbox" class="reim-pick-pi-chk" data-pi="${esc(r.pi_name)}" ${alreadyAdded ? 'disabled title="已在当前整算单内"' : checked} />
                            </td>
                            <td class="font-mono">${esc(r.pi_name)}</td>
                            <td class="font-mono">${esc(r.bill_no || (r.invoice_type === "无发票" ? "无发票" : "-"))}</td>
                            <td>${esc(r.supplier_name || r.supplier || "-")}${compHint}</td>
                            <td>${esc(r.invoice_type || "-")}</td>
                            <td>${esc(r.bill_date || r.posting_date || "-")}</td>
                            <td>${esc(r.item_summary || "-")}</td>
                            <td>${esc(ownerDisplay)}</td>
                            <td class="font-mono" title="${esc(entryTitle)}">${esc(entryDate)}</td>
                            <td class="ashan-money-cell">${AshanUI.formatMoney(r.tax_amount)}</td>
                            <td class="ashan-money-cell ashan-fw-700">${AshanUI.formatMoney(r.available_amount)}</td>
                            <td>${alreadyAdded ? '<span class="ashan-text-muted">已在当前单内</span>' : '<span class="ashan-status-badge ashan-status-amber">待整算</span>'}</td>
                        </tr>
                    `;
                }).join(""));
                const selectable = rows.filter((r) => !existingPis.has(r.pi_name));
                const allChecked = selectable.length > 0 && selectable.every((r) => st.selectedPiSet.has(r.pi_name));
                $thead.find("#reim-picker-check-all").prop("checked", allChecked);
                return;
            }

            // Tab: tax (税局发票)
            const isSingleTax = st.mode === "single_tax";
            $thead.html(`
                <tr>
                    <th class="col-w-check ashan-cell-center">${isSingleTax ? "操作" : '<input type="checkbox" id="reim-picker-check-all" title="全选可导入税局发票" />'}</th>
                    <th>发票号码</th>
                    <th>销方名称</th>
                    <th>购买方</th>
                    <th>开票日期</th>
                    <th class="ashan-th-right">不含税金额</th>
                    <th class="ashan-th-right">税额</th>
                    <th class="ashan-th-right">价税合计</th>
                    <th>状态 / 关联</th>
                    <th class="ashan-cell-center">原票</th>
                </tr>
            `);
            const taxFiltered = (st.taxRows || []).filter((inv) => {
                if (st.company && inv.company && inv.company !== st.company) return false;
                if (st.taxStatusFilter === "settleable") {
                    if (!inv.can_settle || existingTaxNos.has(inv.invoice_no)) return false;
                }
                if (!q) return true;
                return String(inv.invoice_no || "").toLowerCase().includes(q)
                    || String(inv.seller_name || "").toLowerCase().includes(q)
                    || String(inv.buyer_name || inv.company || "").toLowerCase().includes(q)
                    || String(inv.matched_purchase_invoice || "").toLowerCase().includes(q);
            });
            $pickerView.find("#reim-pick-tab-tax-cnt").text(taxFiltered.length);
            if (!taxFiltered.length) {
                $tbody.html('<tr><td colspan="10" class="ashan-empty-cell">暂无匹配的税局发票记录</td></tr>');
                return;
            }
            $tbody.html(taxFiltered.map((inv) => {
                const alreadyAdded = existingTaxNos.has(inv.invoice_no);
                const canPick = Boolean(inv.can_settle) && !alreadyAdded;
                const reason = renderTaxReason(inv);
                const checked = canPick && st.selectedTaxSet.has(inv.invoice_no) ? "checked" : "";
                const firstColHtml = isSingleTax
                    ? `<button type="button" class="btn btn-xs btn-primary reim-pick-tax-single-btn" data-inv="${esc(inv.invoice_no)}" ${canPick ? "" : `disabled title="${esc(reason)}"`}>选用</button>`
                    : `<input type="checkbox" class="reim-pick-tax-chk" data-inv="${esc(inv.invoice_no)}" ${canPick ? checked : `disabled title="${esc(reason)}"`} />`;
                const pdfColHtml = inv.invoice_pdf
                    ? `<button type="button" class="reim-btn-inline-pdf reim-pick-preview-pdf" data-pdf="${esc(inv.invoice_pdf)}" data-inv="${esc(inv.invoice_no)}">原票</button>`
                    : '<span class="ashan-text-muted">-</span>';
                const badgeCls = canPick ? "ashan-status-green" : "ashan-status-amber";
                return `
                    <tr class="reim-picker-row ${canPick ? "" : "is-disabled"}" data-kind="tax" data-key="${esc(inv.invoice_no)}">
                        <td class="ashan-cell-center">${firstColHtml}</td>
                        <td class="font-mono">${esc(inv.invoice_no || "-")}</td>
                        <td>${esc(inv.seller_name || "-")}</td>
                        <td>${esc(inv.buyer_name || inv.company || "-")}</td>
                        <td>${esc(inv.issue_date || "-")}</td>
                        <td class="ashan-money-cell">${AshanUI.formatMoney(inv.amount_without_tax)}</td>
                        <td class="ashan-money-cell">${AshanUI.formatMoney(inv.tax_amount)}</td>
                        <td class="ashan-money-cell ashan-fw-700">${AshanUI.formatMoney(inv.payable_total)}</td>
                        <td><span class="ashan-status-badge ${badgeCls}">${esc(reason)}</span></td>
                        <td class="ashan-cell-center">${pdfColHtml}</td>
                    </tr>
                `;
            }).join(""));
            if (!isSingleTax) {
                const selectable = taxFiltered.filter((inv) => Boolean(inv.can_settle) && !existingTaxNos.has(inv.invoice_no));
                const allChecked = selectable.length > 0 && selectable.every((inv) => st.selectedTaxSet.has(inv.invoice_no));
                $thead.find("#reim-picker-check-all").prop("checked", allChecked);
            }
        };

        const loadPickerData = async () => {
            $pickerView.find("#reim-picker-tbody").html('<tr><td colspan="12" class="ashan-empty-cell">正在加载发票数据...</td></tr>');
            try {
                const targetComp = st.company || "";
                const piPromise = targetComp
                    ? frappe.call({ method: REIM_API.unsettled_pis, args: { company: targetComp } })
                    : Promise.all((companyOptions || []).map((c) => frappe.call({ method: REIM_API.unsettled_pis, args: { company: c } }))).then((arr) => ({
                        message: { rows: arr.flatMap((x) => (x && x.message && x.message.rows) || []) },
                    }));
                const taxFilters = { workflow_only: 1 };
                if (targetComp) taxFilters.buyer_filter = targetComp;
                const taxPromise = this.has_tax_invoice_access()
                    ? frappe.call({
                        method: REIM_API.search_tax_invoices,
                        args: { filters: JSON.stringify(taxFilters), start: 0, page_length: 250 },
                    })
                    : Promise.resolve({ message: { invoices: [] } });

                const [piRes, taxRes] = await Promise.all([piPromise, taxPromise]);
                st.piRows = (piRes && piRes.message && piRes.message.rows) || [];
                st.taxRows = (taxRes && taxRes.message && taxRes.message.invoices) || [];
                $pickerView.find("#reim-pick-tab-pi-cnt").text(
                    st.piRows.filter((r) => !st.company || !r.company || r.company === st.company).length
                );
                $pickerView.find("#reim-pick-tab-tax-cnt").text(
                    st.taxRows.filter((inv) => Boolean(inv.can_settle) && !existingTaxNos.has(inv.invoice_no)).length
                );
                renderTable();
                syncFooterCounts();
            } catch (err) {
                $pickerView.find("#reim-picker-tbody").html(`<tr><td colspan="12" class="ashan-empty-cell">加载失败：${esc(err?.message || "")}</td></tr>`);
            }
        };

        $pickerView.off(".reimPicker");
        $pickerView.on("click.reimPicker", "#reim-picker-inline-back", () => me.close_invoice_picker_view());
        $pickerView.on("click.reimPicker", "#reim-picker-refresh-btn", () => loadPickerData());

        $pickerView.on("click.reimPicker", "#reim-picker-source-tabs .reim-segment-btn", function () {
            const tab = $(this).attr("data-tab") === "tax" ? "tax" : "purchase";
            st.activeTab = tab;
            $pickerView.find("#reim-picker-source-tabs .reim-segment-btn").removeClass("active");
            $(this).addClass("active");
            $pickerView.find("#reim-picker-tax-status").toggleClass("reim-v2-hidden", tab !== "tax");
            renderTable();
        });

        $pickerView.on("change.reimPicker", "#reim-picker-company-filter", function () {
            st.company = ($(this).val() || "").trim();
            st.selectedPiSet.clear();
            st.selectedTaxSet.clear();
            loadPickerData();
        });

        $pickerView.on("change.reimPicker", "#reim-picker-tax-status", function () {
            st.taxStatusFilter = $(this).val() || "settleable";
            renderTable();
        });

        $pickerView.on("input.reimPicker", "#reim-picker-search-input", function () {
            st.search = $(this).val() || "";
            renderTable();
        });

        $pickerView.on("change.reimPicker", ".reim-pick-pi-chk", function (e) {
            e.stopPropagation();
            const pi = $(this).attr("data-pi") || "";
            if (!pi) return;
            if ($(this).is(":checked")) st.selectedPiSet.add(pi);
            else st.selectedPiSet.delete(pi);
            syncFooterCounts();
        });

        $pickerView.on("change.reimPicker", ".reim-pick-tax-chk", function (e) {
            e.stopPropagation();
            const inv = $(this).attr("data-inv") || "";
            if (!inv) return;
            if ($(this).is(":checked")) st.selectedTaxSet.add(inv);
            else st.selectedTaxSet.delete(inv);
            syncFooterCounts();
        });

        $pickerView.on("change.reimPicker", "#reim-picker-check-all", function () {
            const chk = $(this).is(":checked");
            if (st.activeTab === "purchase") {
                $pickerView.find(".reim-pick-pi-chk:not(:disabled)").each(function () {
                    const pi = $(this).attr("data-pi") || "";
                    $(this).prop("checked", chk);
                    if (pi) {
                        if (chk) st.selectedPiSet.add(pi);
                        else st.selectedPiSet.delete(pi);
                    }
                });
            } else {
                $pickerView.find(".reim-pick-tax-chk:not(:disabled)").each(function () {
                    const inv = $(this).attr("data-inv") || "";
                    $(this).prop("checked", chk);
                    if (inv) {
                        if (chk) st.selectedTaxSet.add(inv);
                        else st.selectedTaxSet.delete(inv);
                    }
                });
            }
            syncFooterCounts();
        });

        $pickerView.on("click.reimPicker", "tr.reim-picker-row:not(.is-disabled)", function (e) {
            if ($(e.target).closest("input, button, a").length) return;
            if (st.mode === "single_tax") return;
            const $chk = $(this).find('input[type="checkbox"]:not(:disabled)');
            if ($chk.length) {
                $chk.prop("checked", !$chk.is(":checked")).trigger("change");
            }
        });

        $pickerView.on("click.reimPicker", ".reim-pick-tax-single-btn", async function (e) {
            e.stopPropagation();
            const invNo = ($(this).attr("data-inv") || "").trim();
            if (!invNo) return;
            const $card = (st.targetCard && st.targetCard.length) ? st.targetCard : me.add_invoice_card();
            await me.select_and_apply_tax_invoice($card, invNo);
            me.close_invoice_picker_view();
        });

        let activePdfUrl = "";
        $pickerView.on("click.reimPicker", ".reim-pick-preview-pdf", function (e) {
            e.stopPropagation();
            const rawUrl = ($(this).attr("data-pdf") || "").trim();
            const invNo = ($(this).attr("data-inv") || "").trim();
            if (!rawUrl) return;
            activePdfUrl = rawUrl;
            const base = rawUrl.split("#")[0];
            $pickerView.find("#reim-picker-pdf-title").text(`原票 PDF 预览 · ${invNo}`);
            $pickerView.find("#reim-picker-pdf-ext").attr("href", base);
            $pickerView.find("#reim-picker-inline-pdf .ashan-tax-pdf-zoom-btn").removeClass("active").first().addClass("active");
            $pickerView.find("#reim-picker-pdf-frame").attr("src", `${base}#view=FitH&navpanes=0&toolbar=1`);
            $pickerView.find("#reim-picker-inline-pdf").removeClass("reim-v2-hidden");
        });

        $pickerView.on("click.reimPicker", "#reim-picker-inline-pdf .ashan-tax-pdf-zoom-btn", function () {
            if (!activePdfUrl) return;
            const frag = $(this).attr("data-frag") || "view=FitH&navpanes=0&toolbar=1";
            $pickerView.find("#reim-picker-inline-pdf .ashan-tax-pdf-zoom-btn").removeClass("active");
            $(this).addClass("active");
            $pickerView.find("#reim-picker-pdf-frame").attr("src", `${activePdfUrl.split("#")[0]}#${frag}`);
        });

        $pickerView.on("click.reimPicker", "#reim-picker-pdf-close", function () {
            activePdfUrl = "";
            $pickerView.find("#reim-picker-pdf-frame").attr("src", "about:blank");
            $pickerView.find("#reim-picker-inline-pdf").addClass("reim-v2-hidden");
        });

        await loadPickerData();
    }

    async confirm_invoice_picker_selection() {
        const st = this._invoice_picker_state;
        const $wrap = this.creation.$wrapper;
        if (!st || !$wrap || !$wrap.length) return;
        const pickedPis = Array.from(st.selectedPiSet || []);
        const pickedTaxNos = Array.from(st.selectedTaxSet || []);
        if (!pickedPis.length && !pickedTaxNos.length) {
            frappe.show_alert({ message: __("请至少勾选一张采购发票或税局发票"), indicator: "orange" });
            return;
        }

        const $confirmBtn = this.creation.dialog?.footer?.find("#btn-reim-picker-confirm");
        if ($confirmBtn && $confirmBtn.length) $confirmBtn.prop("disabled", true);

        try {
            let cards = [];
            let conflicts = [];
            const piRowComps = new Set();
            (st.piRows || []).forEach((r) => {
                if (st.selectedPiSet.has(r.pi_name) && r.company) piRowComps.add(r.company);
            });
            (st.taxRows || []).forEach((inv) => {
                if (st.selectedTaxSet.has(inv.invoice_no) && inv.company) piRowComps.add(inv.company);
            });
            if (piRowComps.size > 1) {
                frappe.msgprint(__("同一张整算单只能属于同一家公司，请取消勾选其他公司的发票后再导入。"));
                return;
            }
            const targetComp = st.company || Array.from(piRowComps)[0] || "";

            if (pickedPis.length) {
                const resPi = await frappe.call({
                    method: REIM_API.pi_cards,
                    args: {
                        company: targetComp,
                        purchase_invoice_names: JSON.stringify(pickedPis),
                    },
                });
                const piCards = (resPi && resPi.message && resPi.message.cards) || [];
                cards = cards.concat(piCards);
            }
            if (pickedTaxNos.length) {
                const resTax = await frappe.call({
                    method: REIM_API.resolve_tax_cards,
                    args: {
                        company: targetComp,
                        tax_invoice_nos: JSON.stringify(pickedTaxNos),
                    },
                });
                const taxMsg = (resTax && resTax.message) || {};
                cards = cards.concat(taxMsg.cards || []);
                conflicts = conflicts.concat(taxMsg.conflicts || []);
            }

            // Deduplicate cards sharing same source_pi or tax_invoice_no across both tabs
            const seenPi = new Set();
            const seenTax = new Set();
            const { existingPis, existingTaxNos } = this.get_existing_reim_invoice_refs();
            existingPis.forEach((p) => seenPi.add(p));
            existingTaxNos.forEach((t) => seenTax.add(t));

            const uniqueCards = [];
            cards.forEach((c) => {
                const sp = String(c.source_pi || "").trim();
                const tn = String(c.tax_invoice_no || "").trim();
                if (sp && seenPi.has(sp)) return;
                if (tn && seenTax.has(tn)) return;
                if (sp) seenPi.add(sp);
                if (tn) seenTax.add(tn);
                uniqueCards.push(c);
            });

            if (conflicts.length) {
                frappe.show_alert({
                    message: __("部分发票已跳过：{0}", [conflicts.map((x) => x.reason || x.invoice_no).join("；")]),
                    indicator: "orange",
                }, 6);
            }
            if (!uniqueCards.length) {
                if (!conflicts.length) {
                    frappe.show_alert({ message: __("所选发票均已在当前整算单内，未重复导入"), indicator: "blue" });
                }
                return;
            }

            const resolvedCompany = targetComp || (uniqueCards[0] && uniqueCards[0].company) || "";
            if (resolvedCompany && ($wrap.find("#modal-reim-company").val() || "") !== resolvedCompany) {
                const $compSel = $wrap.find("#modal-reim-company");
                if (!$compSel.find(`option[value="${frappe.utils.escape_html(resolvedCompany)}"]`).length) {
                    $compSel.append(`<option value="${frappe.utils.escape_html(resolvedCompany)}">${frappe.utils.escape_html(resolvedCompany)}</option>`);
                }
                $compSel.val(resolvedCompany);
                this.creation.company = resolvedCompany;
            }

            uniqueCards.forEach((cardData) => {
                const $reusableEmpty = $wrap.find(".reim-inv-card").filter(function () {
                    const $c = $(this);
                    if (($c.attr("data-source-pi") || "").trim()) return false;
                    if (($c.attr("data-tax-invoice") || "").trim()) return false;
                    if (($c.find(".modal-inv-no-input").val() || "").trim()) return false;
                    return $c.find(".modal-inv-tbody tr").toArray().every((tr) => !($(tr).find(".modal-row-item-input").val() || "").trim());
                }).first();
                if ($reusableEmpty.length) {
                    this.apply_resolved_card_to_card($reusableEmpty, cardData);
                } else {
                    this.add_invoice_card(cardData);
                }
            });

            this.recalculate_all();
            this.mark_creation_dirty();
            this.close_invoice_picker_view();
            frappe.show_alert({ message: __("已导入 {0} 张发票至整算明细", [uniqueCards.length]), indicator: "green" }, 4);
        } catch (err) {
            this.show_tax_resolve_error(err, __("导入选中发票失败"));
        } finally {
            if ($confirmBtn && $confirmBtn.length) $confirmBtn.prop("disabled", false);
        }
    }

    // 成品油发票行识别：把「*汽油*95号汽油 / 95# / 升 / 500」规范成
    // 「车用油-95#汽油 / 95# / 升 / 500 升」，与后端 services/reimbursement_fuel_grade.py 保持同一套油号口径。
    recognize_fuel_item(it) {
        const rawName = String((it && it.item_name) || "");
        const rawSpec = String((it && it.spec_model) || "");
        const FULLWIDTH_MAP = { "０": "0", "１": "1", "２": "2", "３": "3", "４": "4", "５": "5", "６": "6", "７": "7", "８": "8", "９": "9", "＃": "#", "－": "-" };
        const normalize = (s) =>
            String(s || "")
                .replace(/\*[^*]{1,12}\*/g, " ")
                .replace(/[０-９＃－]/g, (ch) => FULLWIDTH_MAP[ch] || ch)
                .replace(/\s+/g, " ")
                .trim();
        const nameText = normalize(rawName);
        const specText = normalize(rawSpec);
        const merged = `${specText} ${nameText}`.trim();
        if (!/汽油|柴油|成品油|燃料油|车用汽|车用柴/.test(merged)) return null;
        // 机油/齿轮油等润滑油虽带「柴油」「汽油」字样，但不属于成品油
        if (/机油|齿轮油|润滑油|液压油|传动油|防冻液|刹车油/.test(merged)) return null;

        const fuelType = merged.indexOf("汽油") >= 0 ? "汽油" : (merged.indexOf("柴油") >= 0 ? "柴油" : "");
        if (!fuelType) return null;

        const pick = (text) => {
            const m = String(text || "").match(/(-?\d{1,2})\s*(?:#|号)?/);
            return m ? m[1] : "";
        };
        let gradeNo = pick(specText) || pick(nameText);
        const table = fuelType === "汽油"
            ? { "89": "89# 汽油", "92": "92# 汽油", "95": "95# 汽油", "98": "98# 汽油" }
            : { "0": "0# 柴油", "-10": "-10# 柴油", "-20": "-20# 柴油", "-35": "-35# 柴油" };
        if (!table[gradeNo]) {
            gradeNo = fuelType === "柴油" ? "0" : "";
        }
        if (!gradeNo) {
            return { is_fuel: true, item_name: nameText, spec: specText, uom: "升" };
        }
        const gradeLabel = table[gradeNo];
        const negative = gradeNo.startsWith("-") ? `负${gradeNo.slice(1)}` : gradeNo;
        return {
            is_fuel: true,
            item_name: `车用油-${negative}#${fuelType}`,
            spec: `${gradeNo}#`,
            uom: "升",
            grade: gradeLabel,
        };
    }

    apply_tax_invoice_to_card($card, taxDoc) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const invId = $card.data("inv-id");
        const $compSel = $wrap.find("#modal-reim-company");
        const prevComp = ($compSel.val() || "").trim();
        const lockedComp = this.get_locked_company_from_other_cards($card);
        let switchedCompany = "";
        if (!lockedComp && taxDoc.company && prevComp !== taxDoc.company && $compSel.find(`option[value="${frappe.utils.escape_html(taxDoc.company)}"]`).length) {
            $compSel.val(taxDoc.company);
            this.creation.company = taxDoc.company;
            if (prevComp) switchedCompany = taxDoc.company;
        }
        if (typeof taxDoc.can_create_supplier === "boolean") {
            this.creation.can_create_supplier = taxDoc.can_create_supplier;
        }

        const mappedType = String(taxDoc.invoice_type || "").includes("专") ? "专用发票" : "普通发票";
        $card.find(".modal-inv-type-value").val(mappedType);
        $card.find(".modal-inv-type-segmented .reim-segment-btn").removeClass("active");
        $card.find(`.modal-inv-type-segmented .reim-segment-btn[data-value="${mappedType}"]`).addClass("active");

        const matchedSupp = (taxDoc.matched_supplier_name || taxDoc.matched_supplier || "").trim();
        const sellerName = (taxDoc.seller_name || "").trim();
        const otherSupp = (taxDoc.other_supplier || "其他供应商").trim();
        const isMatched = Boolean(matchedSupp);
        $card.find(".modal-inv-supplier-input").val(isMatched ? matchedSupp : otherSupp);
        $card.find(".reim-add-tax-supp-check").prop("checked", false);
        $card.find(".reim-add-tax-supp-wrap").removeClass("is-checked");

        $card.find(".modal-inv-no-input").val(taxDoc.invoice_no || "").removeClass("reim-field-flash-error");
        $card.find(".modal-inv-no-error").hide();
        $card.find(".modal-inv-no-req").removeClass("reim-v2-hidden");
        if (taxDoc.issue_date) {
            $card.find(".modal-inv-date-input").val(String(taxDoc.issue_date).slice(0, 10));
        }

        const $tbody = $card.find(".modal-inv-tbody");
        $tbody.empty();

        if (Array.isArray(taxDoc.consolidated_items) && taxDoc.consolidated_items.length) {
            taxDoc.consolidated_items.forEach((it) => {
                this.add_item_row(invId, it);
            });
        } else {
            const taxItems = Array.isArray(taxDoc.items) && taxDoc.items.length
                ? taxDoc.items
                : [{
                    spec_model: "-",
                    unit: "个",
                    quantity: 1,
                    unit_price: flt(taxDoc.amount_without_tax || 0, 2),
                    amount: flt(taxDoc.amount_without_tax || 0, 2),
                    tax_rate_text: "0%",
                    tax_amount: flt(taxDoc.tax_amount || 0, 2),
                    line_total: flt(taxDoc.payable_total != null ? taxDoc.payable_total : taxDoc.invoice_grand_total, 2),
                }];

            taxItems.forEach((it) => {
                const fuel = this.recognize_fuel_item(it);
                const amount = flt(it.amount, 2);
                const taxAmt = flt(it.tax_amount, 2);
                const lineTotal = flt(it.line_total != null ? it.line_total : (amount + taxAmt), 2);
                const sourceQty = flt(it.quantity);
                const sourceUnit = String(it.unit || "").trim();
                const literUnits = ["升", "公升", "l", "lt", "liter", "litre", "litter"];
                const sourceUnitNormalized = sourceUnit.toLowerCase();
                const fuelUnitMismatch = fuel && sourceUnit && !literUnits.includes(sourceUnitNormalized);
                const normalizedFuel = fuel && !fuelUnitMismatch ? fuel : null;
                const qty = normalizedFuel
                    ? (sourceQty > 0 ? sourceQty : (amount > 0 && flt(it.unit_price) > 0
                        ? flt(amount / flt(it.unit_price), 4) : sourceQty))
                    : (sourceQty > 0 ? sourceQty : 1);
                const rawUnitPrice = flt(it.unit_price, 9);
                const rate = rawUnitPrice > 0 && (qty <= 0 || amount <= 0 || Math.abs((qty * rawUnitPrice) - amount) < 0.02)
                    ? rawUnitPrice
                    : (qty > 0 ? flt(amount / qty, 9) : flt(amount, 9));
                let taxRate = this.parse_tax_rate_num(it.tax_rate_text);
                if (taxRate <= 0 && taxAmt > 0 && amount > 0) {
                    taxRate = flt((taxAmt / amount) * 100, 2);
                }
                this.add_item_row(invId, {
                    item_code: "",
                    item_name: normalizedFuel ? normalizedFuel.item_name : (String(it.item_name || "").trim()),
                    fuel_locked: Boolean(normalizedFuel),
                    spec: normalizedFuel ? normalizedFuel.spec : (String(it.spec_model || "").trim() || "-"),
                    uom: normalizedFuel ? normalizedFuel.uom : (sourceUnit || "个"),
                    qty: qty,
                    rate: rate,
                    tax_rate: taxRate,
                    amount: amount,
                    tax_amount: taxAmt,
                    line_total: lineTotal,
                    remarks: "",
                    remark_is_default: true,
                });
            });
        }

        const taxTotal = flt(taxDoc.payable_total != null ? taxDoc.payable_total : taxDoc.invoice_grand_total, 2);
        const taxAmtTotal = flt(taxDoc.tax_amount != null ? taxDoc.tax_amount : 0, 2);
        this.set_card_tax_lock_state($card, true, {
            invoice_no: taxDoc.invoice_no,
            tax_amount_total: taxAmtTotal,
            payable_total: taxTotal,
            invoice_pdf: taxDoc.invoice_pdf || "",
            seller_name: sellerName,
            seller_tax_id: (taxDoc.seller_tax_id || "").trim(),
            seller_matched: isMatched,
            can_create_supplier: taxDoc.can_create_supplier !== false,
            discount_notice: taxDoc.discount_notice || "",
        });

        this.recalculate_invoice(invId);
        this.check_card_existing_bill_no($card, taxDoc.invoice_no);
        this.mark_creation_dirty();
        const compSwitchHint = switchedCompany ? `已切至「${switchedCompany}」，` : "";
        const suppHint = isMatched ? "" : "销方未在目录，可改选或勾选「添为新供应商」。";
        frappe.show_alert({
            message: __("已关联税局发票【{0}】（{1}）{2}{3}", [
                taxDoc.invoice_no,
                format_currency(taxTotal),
                compSwitchHint ? `· ${compSwitchHint}` : "",
                suppHint ? `· ${suppHint}` : "",
            ]),
            indicator: "green",
        }, 3);
    }

    refresh_card_tax_lock_banner($card) {
        const esc = frappe.utils.escape_html;
        const $banner = $card.find(".reim-tax-lock-banner");
        const invNo = ($card.attr("data-tax-invoice") || "").trim();
        if (!invNo) {
            $banner.empty();
            return;
        }
        const totalAmt = flt($card.attr("data-tax-total") || 0, 2);
        const taxAmtTarget = flt($card.attr("data-tax-amount") || 0, 2);
        const taxPdf = ($card.attr("data-tax-pdf") || "").trim();
        const sellerName = ($card.attr("data-tax-seller-name") || "").trim();
        const sellerMatched = $card.attr("data-tax-seller-matched") === "1";
        const isAddChecked = $card.find(".reim-add-tax-supp-check").is(":checked");
        const curSupp = ($card.find(".modal-inv-supplier-input").val() || "").trim();

        let curCardTax = 0;
        let curCardGrand = 0;
        $card.find(".modal-inv-tbody tr").each(function () {
            const qty = flt($(this).find(".modal-row-qty").val() || 0);
            const rate = flt($(this).find(".modal-row-rate").val() || 0);
            const amt = flt($(this).find(".modal-row-amount-input").val() || (qty * rate));
            const tAmt = flt($(this).find(".modal-row-tax-amount-input").val() || 0);
            const lTot = flt($(this).find(".modal-row-line-total-input").val() || (amt + tAmt));
            curCardTax += tAmt;
            curCardGrand += lTot;
        });
        curCardTax = flt(curCardTax, 2);
        curCardGrand = flt(curCardGrand, 2);

        const diffTotal = flt(totalAmt - curCardGrand, 2);
        const diffTax = flt(taxAmtTarget - curCardTax, 2);
        const isBalanced = Math.abs(diffTotal) < 0.01 && Math.abs(diffTax) < 0.01;
        const amtRuleText = isBalanced
            ? `税 ${format_currency(taxAmtTarget)} · 合计 ${format_currency(totalAmt)} 已核对一致`
            : `目标税 ${format_currency(taxAmtTarget)}（差 ${format_currency(diffTax)}）· 合计 ${format_currency(totalAmt)}（差 ${format_currency(diffTotal)}）`;

        $banner.toggleClass("is-unbalanced", !isBalanced);
        let sellerPart = `销方：${esc(curSupp || sellerName || "-")}`;
        if (!sellerMatched && sellerName) {
            if (isAddChecked) {
                sellerPart = `保存新增供应商「${esc(sellerName)}」`;
            } else if (curSupp && curSupp !== "其他供应商") {
                sellerPart = `原销方：${esc(sellerName)}（改用「${esc(curSupp)}」）`;
            } else {
                sellerPart = `原销方：${esc(sellerName)}（暂填「其他供应商」）`;
            }
        }

        const pdfLinkHtml = taxPdf
            ? `<a class="reim-tax-pdf-link" href="${esc(taxPdf)}" target="_blank" rel="noopener">原票 PDF</a>`
            : "";
        const discountNotice = ($card.attr("data-discount-notice") || "").trim();
        const discountPartHtml = discountNotice
            ? `<span class="reim-tax-lock-sep">|</span><span class="reim-tax-discount-note">${esc(discountNotice)}</span>`
            : "";
        $banner.html(`
            <div class="reim-tax-lock-info">
                <strong>税票</strong>
                <span class="font-mono">${esc(invNo)}</span>
                <span class="reim-tax-lock-sep">|</span>
                <span>${sellerPart}</span>
                <span class="reim-tax-lock-sep">|</span>
                <span>${amtRuleText}</span>
                ${discountPartHtml}
            </div>
            <div class="reim-tax-lock-actions">
                ${pdfLinkHtml}
                <button type="button" class="reim-btn-unlink-tax">解除</button>
            </div>
        `);
    }

    set_card_tax_lock_state($card, locked, taxMeta = null) {
        const $banner = $card.find(".reim-tax-lock-banner");
        const $segBtns = $card.find(".modal-inv-type-segmented .reim-segment-btn");
        const $supp = $card.find(".modal-inv-supplier-input");
        const $addWrap = $card.find(".reim-add-tax-supp-wrap");
        const $addChk = $card.find(".reim-add-tax-supp-check");
        const $no = $card.find(".modal-inv-no-input");
        const $date = $card.find(".modal-inv-date-input");
        const $addRowBtn = $card.find(".reim-btn-add-item-row");
        const $unlockedNumInputs = $card.find(".modal-inv-tbody tr:not([data-is-free-item='1']):not([data-fuel-locked='1'])").find(".modal-row-qty, .modal-row-rate, .modal-row-tax-rate, .modal-row-amount-input, .modal-row-tax-amount-input, .modal-row-line-total-input");
        const $delRowBtns = $card.find(".reim-btn-delete-row");

        if (locked && taxMeta && taxMeta.invoice_no) {
            const totalAmt = flt(taxMeta.payable_total || 0, 2);
            const taxAmtTotal = flt(taxMeta.tax_amount_total || 0, 2);
            const sellerName = (taxMeta.seller_name || "").trim();
            const sellerTaxId = (taxMeta.seller_tax_id || "").trim();
            const sellerMatched = taxMeta.seller_matched !== false;
            const canCreateSupp = taxMeta.can_create_supplier !== false;

            $card.addClass("is-tax-locked");
            $card.attr("data-tax-invoice", taxMeta.invoice_no);
            $card.attr("data-tax-total", totalAmt.toFixed(2));
            $card.attr("data-tax-amount", taxAmtTotal.toFixed(2));
            $card.attr("data-tax-pdf", taxMeta.invoice_pdf || "");
            $card.attr("data-tax-seller-name", sellerName);
            $card.attr("data-tax-seller-tax-id", sellerTaxId);
            $card.attr("data-tax-seller-matched", sellerMatched ? "1" : "0");
            if (taxMeta.discount_notice != null) {
                $card.attr("data-discount-notice", String(taxMeta.discount_notice || ""));
            }

            $segBtns.addClass("is-locked");
            if (sellerMatched) {
                $supp.prop("readonly", true).addClass("is-tax-locked");
                $addChk.prop("checked", false);
                $addWrap.addClass("is-hidden").removeClass("is-checked");
            } else {
                const isAddChecked = $addChk.is(":checked");
                $supp.prop("readonly", isAddChecked).toggleClass("is-tax-locked", isAddChecked);
                if (canCreateSupp && sellerName) {
                    const tipText = `发票销方「${sellerName}」不在供应商目录中，当前暂填「其他供应商」；勾选后将于保存时自动写入供应商目录并同步税号。`;
                    $addWrap.removeClass("is-hidden").toggleClass("is-checked", isAddChecked);
                    $addWrap.find(".ashan-help-badge").attr("data-tooltip", tipText);
                } else {
                    $addChk.prop("checked", false);
                    $addWrap.addClass("is-hidden").removeClass("is-checked");
                }
            }

            $no.prop("readonly", true).addClass("is-tax-locked");
            $date.prop("readonly", true).addClass("is-tax-locked");
            // 仅锁定发票抬头与总税额/价税合计，放开非赠品/非锁油明细行数量/单价/税率/税额与增删行
            $unlockedNumInputs.prop("readonly", false).removeClass("is-tax-locked");
            $addRowBtn.removeClass("is-hidden");
            $delRowBtns.removeClass("reim-v2-hidden");
            this.refresh_card_tax_lock_banner($card);
        } else {
            $card.removeClass("is-tax-locked");
            $card.removeAttr("data-tax-invoice data-tax-total data-tax-amount data-tax-pdf data-tax-seller-name data-tax-seller-tax-id data-tax-seller-matched data-discount-notice");
            $segBtns.removeClass("is-locked");
            $addChk.prop("checked", false);
            $addWrap.addClass("is-hidden").removeClass("is-checked");
            const isNoInv = $card.find(".modal-inv-type-value").val() === "无发票";
            if (!isNoInv) {
                $supp.prop("readonly", false).removeClass("is-tax-locked");
                $no.prop("readonly", false).removeClass("is-tax-locked");
                $card.find(".modal-inv-tbody tr:not([data-is-free-item='1']):not([data-fuel-locked='1']) .modal-row-tax-rate").prop("readonly", false).removeClass("is-tax-locked");
            }
            $date.prop("readonly", false).removeClass("is-tax-locked");
            $unlockedNumInputs.prop("readonly", false).removeClass("is-tax-locked");
            $addRowBtn.removeClass("is-hidden");
            $delRowBtns.removeClass("reim-v2-hidden");
            $banner.empty();
        }
    }

    resolve_row_catalog_item($row) {
        const inputVal = ($row.find(".modal-row-item-input").val() || "").trim();
        const codeVal = ($row.find(".modal-row-item-code").val() || "").trim();
        const nameVal = ($row.find(".modal-row-item-name").val() || "").trim();

        if (!inputVal && !codeVal) {
            return { valid: false, empty: true, inputVal: "" };
        }
        if (codeVal && (!inputVal || inputVal === nameVal || inputVal === codeVal)) {
            return { valid: true, item_code: codeVal, item_name: nameVal || codeVal };
        }
        const byCode = (this.cached_items || []).find(
            (it) => it && String(it.item_code || "").trim() === inputVal
        );
        if (byCode) {
            this.apply_catalog_item_to_row($row, byCode);
            return { valid: true, item_code: byCode.item_code, item_name: byCode.item_name };
        }
        const nameMatches = (this.cached_items || []).filter(
            (it) => it && String(it.item_name || "").trim() === inputVal
        );
        if (nameMatches.length === 1) {
            this.apply_catalog_item_to_row($row, nameMatches[0]);
            return { valid: true, item_code: nameMatches[0].item_code, item_name: nameMatches[0].item_name };
        }
        if (nameMatches.length > 1) {
            return { valid: false, empty: false, ambiguous: true, count: nameMatches.length, inputVal };
        }
        return { valid: false, empty: false, inputVal };
    }

    validate_invoice_card($card, cardIdx) {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $companySelect = $wrap.find("#modal-reim-company");
        if (!($companySelect.val() || "").trim()) {
            flash_field_error($companySelect, "请先选择所属公司");
            return { valid: false };
        }

        const invType = $card.find(".modal-inv-type-value").val() || "专用发票";
        const $suppInput = $card.find(".modal-inv-supplier-input");
        const supplier = $suppInput.val().trim();
        const $noInput = $card.find(".modal-inv-no-input");
        const invoiceNo = $noInput.val().trim();
        const $dateInput = $card.find(".modal-inv-date-input");
        const invoiceDate = ($dateInput.val() || "").trim();

        if (invType !== "无发票") {
            if (!supplier) {
                this.set_card_collapsed($card, false);
                this.sync_toggle_all_cards_btn();
                flash_field_error($suppInput, `发票 #${cardIdx} 请先填写供应商`);
                return { valid: false };
            }
            const invalidKeywords = ["无发票", "无票", "暂无", "没有", "未开", "null", "none"];
            if (!invoiceNo || invalidKeywords.some((kw) => invoiceNo.includes(kw)) || invoiceNo === "0" || invoiceNo === "无") {
                this.set_card_collapsed($card, false);
                this.sync_toggle_all_cards_btn();
                flash_field_error($noInput, `发票 #${cardIdx} 请填写有效的真实发票号码`);
                return { valid: false };
            }

            let dupInModal = false;
            $wrap.find(".reim-inv-card").each(function () {
                const $other = $(this);
                if ($other[0] !== $card[0]) {
                    const otherNo = ($other.find(".modal-inv-no-input").val() || "").trim();
                    if (otherNo && otherNo === invoiceNo) {
                        dupInModal = true;
                        return false;
                    }
                }
            });
            if (dupInModal) {
                flash_field_error($noInput, `发票 #${cardIdx} 的发票号码【${invoiceNo}】与本单其他发票重复`);
                return { valid: false };
            }

            const snap = $card.data("quotaSnapshot");
            if (snap && (snap.is_overclaimed || (!$card.attr("data-source-pi") && flt(snap.available_amount) <= 0.01))) {
                flash_field_error($noInput, `发票 #${cardIdx}（${invoiceNo}）已无可用报销额度，不能继续保存`);
                return { valid: false };
            }
        }

        if (!invoiceDate) {
            this.set_card_collapsed($card, false);
            this.sync_toggle_all_cards_btn();
            flash_field_error($dateInput, `发票 #${cardIdx} 请选择开票日期`);
            return { valid: false };
        }

        let validRowCount = 0;
        let rowErr = false;
        let cardTax = 0;
        let cardTotal = 0;
        const me = this;
        $card.find(".modal-inv-tbody tr").each(function (rowIdx) {
            const $row = $(this);
            const $itemInput = $row.find(".modal-row-item-input");
            const inputVal = ($itemInput.val() || "").trim();
            const $qtyInput = $row.find(".modal-row-qty");
            const qty = flt($qtyInput.val() || 0);
            const $rateInput = $row.find(".modal-row-rate");
            let rate = flt($rateInput.val() || 0, 9);
            const amount = flt($row.find(".modal-row-amount-input").val() || (qty * rate), 2);
            const taxAmount = flt($row.find(".modal-row-tax-amount-input").val() || 0, 2);
            const lineTotal = flt($row.find(".modal-row-line-total-input").val() || (amount + taxAmount), 2);
            const isFreeItem = $row.attr("data-is-free-item") === "1";
            if (isFreeItem) {
                rate = 0;
            } else if (qty > 0 && rate <= 0 && (amount > 0 || lineTotal > 0)) {
                rate = flt((amount > 0 ? amount : lineTotal) / qty, 9);
                if (rate > 0) $rateInput.val(format_rate_value(rate));
            }
            const $remarksInput = $row.find(".modal-row-remarks");
            const remarks = ($remarksInput.val() || "").trim();

            if (!isFreeItem && me.is_row_effectively_empty($row)) {
                return;
            }
            if (!inputVal) {
                me.set_card_collapsed($card, false);
                me.sync_toggle_all_cards_btn();
                flash_field_error($itemInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行请选择物料`);
                rowErr = true;
                return false;
            }
            const resolvedItem = me.resolve_row_catalog_item($row);
            if (!resolvedItem.valid) {
                const msg = resolvedItem.ambiguous
                    ? `发票 #${cardIdx} 第 ${rowIdx + 1} 行存在 ${resolvedItem.count} 个同名不同规格的【${inputVal}】，请从下拉列表按规格点选具体物料`
                    : `发票 #${cardIdx} 第 ${rowIdx + 1} 行物料【${inputVal}】不在物料库中，请从下拉列表选择或点击「新建物料」建档`;
                flash_field_error($itemInput, msg);
                rowErr = true;
                return false;
            }
            const itemName = resolvedItem.item_name;
            if (isFreeItem) {
                if (qty <= 0) {
                    flash_field_error($qtyInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行赠品【${itemName}】数量必须大于 0`);
                    rowErr = true;
                    return false;
                }
            } else if (qty <= 0 || rate <= 0 || lineTotal <= 0) {
                flash_field_error($rateInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行【${itemName}】数量与单价必须大于 0`);
                rowErr = true;
                return false;
            }
            if (!remarks) {
                flash_field_error($remarksInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行【${itemName}】请填写用途/备注`);
                rowErr = true;
                return false;
            }
            validRowCount++;
            cardTax += isFreeItem ? 0 : taxAmount;
            cardTotal += isFreeItem ? 0 : lineTotal;
        });

        if (rowErr) return { valid: false };
        if (validRowCount === 0) {
            const $firstItem = $card.find(".modal-inv-tbody tr:first .modal-row-item-input");
            flash_field_error($firstItem, `请先填写完当前第 ${cardIdx} 张发票的明细行，再保存或添加下一张`);
            return { valid: false };
        }

        const taxNo = $card.attr("data-tax-invoice");
        const sourcePi = ($card.attr("data-source-pi") || "").trim();
        if (taxNo && !sourcePi) {
            const taxAmtTarget = flt($card.attr("data-tax-amount") || 0, 2);
            const taxTotal = flt($card.attr("data-tax-total") || 0, 2);
            if (Math.abs(flt(cardTax, 2) - taxAmtTarget) >= 0.01) {
                this.set_card_collapsed($card, false);
                this.sync_toggle_all_cards_btn();
                frappe.show_alert({
                    message: __("发票 #{0} 税额合计（{1}）与税局发票【{2}】税额（{3}）不一致。", [
                        cardIdx, format_currency(cardTax), taxNo, format_currency(taxAmtTarget),
                    ]),
                    indicator: "red",
                }, 5);
                return { valid: false };
            }
            if (Math.abs(flt(cardTotal, 2) - taxTotal) >= 0.01) {
                this.set_card_collapsed($card, false);
                this.sync_toggle_all_cards_btn();
                frappe.show_alert({
                    message: __("发票 #{0} 价税合计（{1}）与税局发票【{2}】总额（{3}）不一致。", [
                        cardIdx, format_currency(cardTotal), taxNo, format_currency(taxTotal),
                    ]),
                    indicator: "red",
                }, 5);
                return { valid: false };
            }
        }

        return { valid: true };
    }

    async save_draft_in_place(options = {}) {
        return await this.submit_manual_reimbursement(1, {
            stayInModal: true,
            silentSuccess: Boolean(options.silentSuccess),
        });
    }

    async handle_add_next_invoice_card() {
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $cards = $wrap.find(".reim-inv-card");
        if ($cards.length > 0) {
            const $lastCard = $cards.last();
            const lastIdx = $cards.length;
            const hasImportedSource = Boolean(($lastCard.attr("data-tax-invoice") || "").trim() || ($lastCard.attr("data-source-pi") || "").trim());
            const hasUnmappedItem = $lastCard.find(".modal-inv-tbody tr").toArray().some((tr) => {
                const $tr = $(tr);
                const txt = ($tr.find(".modal-row-item-input").val() || "").trim();
                return Boolean(txt) && !this.resolve_row_catalog_item($tr).valid;
            });
            if (hasImportedSource && hasUnmappedItem) {
                this.mark_creation_dirty();
            } else {
                const check = this.validate_invoice_card($lastCard, lastIdx);
                if (!check.valid) return;

                const savedOk = await this.save_draft_in_place({ silentSuccess: true });
                if (!savedOk) return;
            }
        }

        const $newCard = this.add_invoice_card();
        if ($newCard && $newCard.length) {
            $newCard[0].scrollIntoView({ behavior: "auto", block: "nearest" });
            const $focusTarget = this.creation.mode === "no_invoice"
                ? $newCard.find(".modal-row-item-input").first()
                : $newCard.find(".modal-inv-no-input");
            $focusTarget.focus();
        }
    }

    async submit_manual_reimbursement(isDraft = 0, options = {}) {
        const stayInModal = Boolean(options && options.stayInModal);
        const silentSuccess = Boolean(options && options.silentSuccess);
        const $wrap = this.creation.$wrapper || $("#ashan-ws-drawer");
        const $titleInput = $wrap.find("#modal-reim-title");
        let titleVal = $titleInput.val() ? $titleInput.val().trim() : "";

        // 草稿：不强制填写标题，仅传递草稿占位标题给后端而不污染用户输入
        if (!titleVal) {
            if (!isDraft) {
                flash_field_error($titleInput, "请填写整算标题");
                return false;
            }
            titleVal = `草稿整算-${window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today())}`;
        }

        const $companySelect = $wrap.find("#modal-reim-company");
        const company = $companySelect.val();
        if (!company) {
            flash_field_error($companySelect, "请选择所属公司");
            return false;
        }

        const isPayeeMode = this.creation.expense_mode !== "现金" && this.creation.expense_mode !== "电汇申请";
        const $payeeInput = $wrap.find("#modal-reim-payee");
        const payeeCtrl = this.creation.payee_selector;
        const rawPayeeText = payeeCtrl
            ? payeeCtrl.getRawText()
            : String($payeeInput.val() || this.creation.reimbursement_payee || "").trim();
        const payeeVal = isPayeeMode ? rawPayeeText : "";
        if (isPayeeMode && !isDraft) {
            if (!rawPayeeText) {
                flash_field_error($payeeInput, "选择「报销」时必须选择已保存的报销人（点击输入框可在底部快捷新增）");
                return false;
            }
            const savedPayeeNames = (this.cached_payees || [])
                .map((p) => String(p.payee_name || p.name || "").trim())
                .filter(Boolean);
            if (!savedPayeeNames.includes(rawPayeeText)) {
                flash_field_error(
                    $payeeInput,
                    `报销人【${rawPayeeText}】尚未保存到名录，请点击下拉底部「+ 新增报销人「${rawPayeeText}」」新增后再提交`
                );
                return false;
            }
        }

        const dateVal = $wrap.find("#modal-reim-date").val() || (window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()));
        const autoStock = $wrap.find("#modal-reim-auto-stock").is(":checked") ? 1 : 0;
        const autoIssueStock = (this.can_auto_issue_stock() && $wrap.find("#modal-reim-auto-issue").is(":checked")) ? 1 : 0;
        const collapseInBill = (frappe.boot && frappe.boot.ashan_can_manage_bill_folding && $wrap.find("#modal-reim-collapse-in-bill").is(":checked")) ? 1 : 0;
        const foldRemark = "";

        // 强校验：严禁同一报销单混入【有发票】与【无发票】
        const allCardTypes = [];
        $wrap.find(".reim-inv-card").each(function () {
            allCardTypes.push($(this).find(".modal-inv-type-value").val() || "专用发票");
        });
        const hasInvType = allCardTypes.some(t => t === "专用发票" || t === "普通发票");
        const hasNoInvType = allCardTypes.some(t => t === "无发票");
        if (hasInvType && hasNoInvType) {
            frappe.msgprint({
                title: __("单据类型冲突"),
                indicator: "red",
                message: __("整算申请单内严禁同时混入【有发票】与【无发票】明细！请拆分为两张独立单据分别提交。")
            });
            return false;
        }

        const me = this;
        const invoicePayload = [];
        let hasErrors = false;

        $wrap.find(".reim-inv-card").each(function (idx) {
            const cardIdx = idx + 1;
            const $card = $(this);
            const invType = $card.find(".modal-inv-type-value").val() || "专用发票";
            const $suppInput = $card.find(".modal-inv-supplier-input");
            const supplier = $suppInput.val().trim();
            const $noInput = $card.find(".modal-inv-no-input");
            const invoiceNo = $noInput.val().trim();
            const invoiceDate = $card.find(".modal-inv-date-input").val() || dateVal;

            // 校验发票号有效性：有发票模式下严禁输入“无发票”等占位符
            if (invType !== "无发票") {
                const invalidKeywords = ["无发票", "无票", "暂无", "没有", "未开", "null", "none"];
                const isInvalid = invalidKeywords.some(kw => invoiceNo.includes(kw)) || invoiceNo === "0" || invoiceNo === "无";
                if (isInvalid) {
                    flash_field_error($noInput, `发票 #${cardIdx} (${invType}) 发票号码无效：有发票模式下严禁输入“无发票”或占位符！`);
                    hasErrors = true;
                    return false;
                }
            }

            // 正式提交时校验供应商与发票号
            if (!isDraft) {
                if (!supplier && invType !== "无发票") {
                    flash_field_error($suppInput, `发票 #${cardIdx} 请填写供应商名称`);
                    hasErrors = true;
                    return false;
                }
                if ((invType === "专用发票" || invType === "普通发票") && !invoiceNo) {
                    flash_field_error($noInput, `发票 #${cardIdx} (${invType}) 必须填写发票号码`);
                    hasErrors = true;
                    return false;
                }
            }

            const items = [];
            $card.find(".modal-inv-tbody tr").each(function (rowIdx) {
                const $row = $(this);
                const $itemInput = $row.find(".modal-row-item-input");
                const inputVal = $itemInput.val().trim();
                const spec = $row.find(".modal-row-spec").val().trim();
                const uom = $row.find(".modal-row-uom").val().trim() || "个";
                const $qtyInput = $row.find(".modal-row-qty");
                const qty = flt($qtyInput.val() || 0);
                const $rateInput = $row.find(".modal-row-rate");
                let rate = flt($rateInput.val() || 0, 9);
                const isFreeItem = $row.attr("data-is-free-item") === "1";
                const taxRate = isFreeItem ? 0 : flt($row.find(".modal-row-tax-rate").val() || 0);
                const amount = isFreeItem ? 0 : flt($row.find(".modal-row-amount-input").val() || (qty * rate), 2);
                const taxAmount = isFreeItem ? 0 : flt($row.find(".modal-row-tax-amount-input").val() || (amount * taxRate / 100), 2);
                const lineTotal = isFreeItem ? 0 : flt($row.find(".modal-row-line-total-input").val() || (amount + taxAmount), 2);
                if (isFreeItem) {
                    rate = 0;
                } else if (qty > 0 && rate <= 0 && (amount > 0 || lineTotal > 0)) {
                    rate = flt((amount > 0 ? amount : lineTotal) / qty, 9);
                    if (rate > 0) $rateInput.val(format_rate_value(rate));
                }
                const $remarksInput = $row.find(".modal-row-remarks");
                const remarks = $remarksInput.val().trim();

                // 草稿：仅含自动同步标题的空行直接忽略，不做必填校验（赠品行即使 0 金额也需保留）
                if (!isFreeItem && me.is_row_effectively_empty($row)) {
                    return; // 跳过空行
                }

                // 无论是草稿还是正式提交，只要填了物料，都必须来自物料库（禁止随意输入非物料库文本）
                let resolvedItem = null;
                if (inputVal) {
                    resolvedItem = me.resolve_row_catalog_item($row);
                    if (!resolvedItem.valid) {
                        me.set_card_collapsed($card, false);
                        me.sync_toggle_all_cards_btn();
                        const msg = resolvedItem.ambiguous
                            ? `发票 #${cardIdx} 第 ${rowIdx + 1} 行存在 ${resolvedItem.count} 个同名不同规格的【${inputVal}】，请从下拉列表按规格点选具体物料`
                            : `发票 #${cardIdx} 第 ${rowIdx + 1} 行物料【${inputVal}】不在物料库中，请从下拉列表选择或点击「新建物料」建档`;
                        flash_field_error($itemInput, msg);
                        hasErrors = true;
                        return false;
                    }
                }

                // 正式提交时：物料、数量/单价/备注必填
                if (!isDraft) {
                    if (!inputVal) {
                        me.set_card_collapsed($card, false);
                        me.sync_toggle_all_cards_btn();
                        flash_field_error($itemInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行请选择物料`);
                        hasErrors = true;
                        return false;
                    }
                    const itemName = resolvedItem.item_name;
                    if (isFreeItem) {
                        if (qty <= 0) {
                            me.set_card_collapsed($card, false);
                            me.sync_toggle_all_cards_btn();
                            flash_field_error($qtyInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行赠品【${itemName}】数量必须大于 0`);
                            hasErrors = true;
                            return false;
                        }
                    } else if (qty <= 0 || rate <= 0 || amount <= 0) {
                        me.set_card_collapsed($card, false);
                        me.sync_toggle_all_cards_btn();
                        flash_field_error($rateInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行【${itemName}】数量与单价必须大于 0`);
                        hasErrors = true;
                        return false;
                    }
                    if (!remarks) {
                        me.set_card_collapsed($card, false);
                        me.sync_toggle_all_cards_btn();
                        flash_field_error($remarksInput, `发票 #${cardIdx} 第 ${rowIdx + 1} 行【${itemName}】备注为必填项，请填写用途或明细说明`);
                        hasErrors = true;
                        return false;
                    }
                }

                // 草稿：有有效物料库物料才加入 payload
                if (resolvedItem && resolvedItem.valid) {
                    items.push({
                        item_code: resolvedItem.item_code,
                        item_name: resolvedItem.item_name,
                        spec: spec,
                        uom: uom,
                        qty: qty,
                        rate: rate,
                        tax_rate: taxRate,
                        amount: amount,
                        tax_amount: taxAmount,
                        line_total: lineTotal,
                        remarks: remarks,
                        is_free_item: isFreeItem ? 1 : 0,
                        source_pi_item: ($row.attr("data-source-pi-item") || "").trim(),
                        source_tax_invoice: ($row.attr("data-source-tax-invoice") || "").trim(),
                        source_tax_item: ($row.attr("data-source-tax-item") || "").trim(),
                    });
                }
            });

            if (hasErrors) return false;

            // 正式提交时至少需要 1 行明细，且若关联了税局发票，需保证税额与价税合计 1:1 一致
            if (!isDraft && !items.length) {
                me.set_card_collapsed($card, false);
                me.sync_toggle_all_cards_btn();
                frappe.msgprint(__(`发票 #${cardIdx} 至少需要录入一行有效的明细。`));
                hasErrors = true;
                return false;
            }
            const linkedTaxNo = ($card.attr("data-tax-invoice") || "").trim();
            const cardSourcePi = ($card.attr("data-source-pi") || "").trim();
            const hasEnteredAmounts = items.some(
                (it) => Math.abs(flt(it.amount)) > 0.0001 || Math.abs(flt(it.tax_amount)) > 0.0001
            );
            if (linkedTaxNo && !cardSourcePi && (!isDraft || hasEnteredAmounts)) {
                const taxTargetAmt = flt($card.attr("data-tax-amount") || 0, 2);
                const taxTargetTotal = flt($card.attr("data-tax-total") || 0, 2);
                const cardSumTax = flt(items.reduce((s, it) => s + flt(it.tax_amount), 0), 2);
                const cardSumTotal = flt(items.reduce((s, it) => s + flt(it.amount) + flt(it.tax_amount), 0), 2);
                if (Math.abs(cardSumTax - taxTargetAmt) >= 0.01) {
                    me.set_card_collapsed($card, false);
                    me.sync_toggle_all_cards_btn();
                    frappe.msgprint(__("发票 #{0} 税额合计（{1}）与税局发票【{2}】税额（{3}）不一致，请调整一致后再保存。", [
                        cardIdx, format_currency(cardSumTax), linkedTaxNo, format_currency(taxTargetAmt),
                    ]));
                    hasErrors = true;
                    return false;
                }
                if (Math.abs(cardSumTotal - taxTargetTotal) >= 0.01) {
                    me.set_card_collapsed($card, false);
                    me.sync_toggle_all_cards_btn();
                    frappe.msgprint(__("发票 #{0} 价税合计（{1}）与税局发票【{2}】总额（{3}）不一致，请调整一致后再保存。", [
                        cardIdx, format_currency(cardSumTotal), linkedTaxNo, format_currency(taxTargetTotal),
                    ]));
                    hasErrors = true;
                    return false;
                }
            }

            // 草稿：不管有没有明细，都加入 payload（后端会宽容处理）
            invoicePayload.push({
                source_pi: $card.attr("data-source-pi") || "",
                tax_invoice_no: $card.attr("data-tax-invoice") || "",
                add_as_new_supplier: $card.find(".reim-add-tax-supp-check").is(":checked") ? 1 : 0,
                invoice_type: invType,
                supplier: supplier,
                invoice_no: invoiceNo,
                invoice_date: invoiceDate,
                items: items,
            });
        });

        if (hasErrors) return false;

        // 正式提交时至少需要一张发票
        if (!isDraft && !invoicePayload.length) return false;

        if (this._submittingManual) return false;
        this._submittingManual = true;

        const isEdit = this.creation.is_edit;
        const rrName = this.creation.current_rr_name;

        const $submitBtn = this.creation.dialog.$wrapper ? this.creation.dialog.$wrapper.find("#btn-reim-dialog-submit") : $();
        const $draftBtn = this.creation.dialog.$wrapper ? this.creation.dialog.$wrapper.find("#btn-reim-dialog-draft") : $();
        const $addInvBtn = $wrap.find("#modal-reim-add-inv-btn");
        $submitBtn.prop("disabled", true);
        $draftBtn.prop("disabled", true);
        $addInvBtn.prop("disabled", true);
        if (isDraft) {
            this.set_draft_status("saving", "正在保存草稿...");
            if (!stayInModal) $draftBtn.text(__("正在保存..."));
        } else {
            $submitBtn.text(__("正在过账..."));
        }

        try {
            const r = await frappe.call({
                method: REIM_API.create_manual,
                type: "POST",
                args: {
                    company: company,
                    posting_date: dateVal,
                    title: titleVal,
                    expense_mode: this.creation.expense_mode || "报销",
                    reimbursement_payee: isPayeeMode ? payeeVal : "",
                    auto_receive_stock: autoStock,
                    auto_issue_stock: autoIssueStock,
                    collapse_in_bill: collapseInBill,
                    fold_remark: foldRemark,
                    is_draft: isDraft ? 1 : 0,
                    invoices: JSON.stringify(invoicePayload),
                    // 编辑 = 同事务替换：后端先退役旧单再创建新单，任一步失败整体回滚，
                    // 绝不允许前端先删除旧单再新建（失败会永久丢单）。
                    replace_rr_name: rrName || "",
                },
            });

            if (r.message && r.message.success) {
                window.AshanWorkContext?.recordLastOperatedCompany?.(company);
                const savedName = r.message.rr_name;
                const seNames = r.message.created_se_names || [];
                this.creation.current_rr_name = savedName;
                this.creation.is_edit = true;
                this.creation.can_delete = true;
                this.set_draft_status("saved", `已保存草稿 · ${savedName}`);
                $wrap.find("#field-reim-name").val(savedName);
                $wrap.find("#field-reim-docstatus").text(isDraft ? "草稿" : "已提交").removeClass("is-new").addClass("is-draft");
                this.refresh_all({ syncSidebar: true });
                this.preload_tax_invoices(true);
                if (invoicePayload.some((x) => x.add_as_new_supplier)) {
                    this.preload_master_data();
                }

                if (stayInModal && isDraft) {
                    if (!silentSuccess) {
                        frappe.show_alert({
                            message: __(`草稿 ${savedName} 已保存，可继续录入下一张发票。`),
                            indicator: "green",
                        }, 4);
                    }
                    return true;
                }

                const statusText = isDraft ? "已成功保存为草稿！" : (isEdit ? "已更新并过账成功！" : "创建并过账成功！");
                const issueSuffix = seNames.length ? `，并自动全部出库（${seNames.join("、")}）` : "";
                frappe.show_alert({
                    message: __(`整算申请 ${savedName} ${statusText} 共生成 ${r.message.invoice_count} 张发票单据链${issueSuffix}。`),
                    indicator: "green",
                });
                if (savedName) {
                    this.open_doc_in_drawer("Reimbursement Request", savedName);
                } else {
                    this.close_dialog();
                }
                return true;
            }
            return false;
        } catch (err) {
            console.error(err);
            this.set_draft_status("dirty", "草稿保存失败，请检查后重试");
            const firstBillNo = (invoicePayload.find((x) => x.invoice_no) || {}).invoice_no || "";
            const handled = window.AshanUI && typeof AshanUI.tryShowQuotaErrorModal === "function"
                ? AshanUI.tryShowQuotaErrorModal(err, {
                    bill_no: firstBillNo,
                    onOpenDoc: (dt, nm) => this.open_doc_in_drawer(dt, nm),
                })
                : false;
            if (!handled) {
                frappe.msgprint(err.message || __("提交整算申请失败"));
            }
            return false;
        } finally {
            this._submittingManual = false;
            $submitBtn.prop("disabled", false).text(__("保存为正式单据"));
            $draftBtn.prop("disabled", false).text(__("保存为草稿"));
            $addInvBtn.prop("disabled", false);
        }
    }

    async check_card_existing_bill_no($card, billNo) {
        try {
            const r = await frappe.call({
                method: "ashan_cn_procurement.overrides.purchase_invoice_tax.check_bill_no_duplicate",
                args: {
                    bill_no: billNo,
                    exclude_rr_name: this.creation.current_rr_name || "",
                },
            });
            const res = r && r.message ? r.message : {};
            $card.attr("data-checked-bill-no", billNo);
            if (!res.is_duplicate) {
                $card.data("quotaSnapshot", null);
                $card.find(".reim-quota-hint-slot").empty();
                return;
            }
            $card.data("quotaSnapshot", res);
            this.render_card_quota_hint($card, res);
        } catch (e) {
            console.warn("Failed to check bill_no quota:", e);
        }
    }

    render_card_quota_hint($card, snap) {
        const $slot = $card.find(".reim-quota-hint-slot");
        const esc = frappe.utils.escape_html;
        const linkedPi = $card.attr("data-source-pi") || "";
        const canSplit = Boolean(snap.pi_name) && !snap.is_overclaimed && flt(snap.available_amount) > 0.01;
        const isLinkedHere = canSplit && linkedPi === snap.pi_name;
        const cls = canSplit ? "is-split-ready" : "is-blocked";
        const occList = Array.isArray(snap.occupancies) ? snap.occupancies : [];
        const occLinksHtml = occList.length
            ? `｜ 已关联整算单：${occList.map((o) => {
                const rrNm = esc(o.rr_name || "-");
                const extra = [o.owner_fullname || o.owner, o.status_label, format_currency(o.occupied_amount || 0)].filter(Boolean).join(" · ");
                return `<button type="button" class="ashan-quota-doc-chip reim-quota-doc-jump-btn" data-doctype="Reimbursement Request" data-name="${rrNm}" title="点击查看整算单 ${rrNm}（${esc(extra)}）">${rrNm}</button>`;
            }).join(" ")}`
            : "";
        const piLinkHtml = snap.pi_name
            ? `<button type="button" class="ashan-quota-doc-chip reim-quota-doc-jump-btn" data-doctype="Purchase Invoice" data-name="${esc(snap.pi_name)}" title="点击查看采购发票 ${esc(snap.pi_name)}">${esc(snap.pi_name)}</button>`
            : "";
        const statusDesc = isLinkedHere
            ? `已关联原采购发票 ${piLinkHtml} 拆分整算：总额 ${format_currency(snap.grand_total)} ｜ 已占 ${format_currency(snap.occupied_amount)} ｜ 剩余可用 <strong>${format_currency(snap.available_amount)}</strong>${occLinksHtml}`
            : (canSplit
                ? `系统中已存在采购发票 ${piLinkHtml}（${esc(snap.supplier || "-")}）：总额 ${format_currency(snap.grand_total)} ｜ 已占 ${format_currency(snap.occupied_amount)} ｜ 剩余可用 <strong>${format_currency(snap.available_amount)}</strong>${occLinksHtml}`
                : `发票号已录入占用${piLinkHtml ? `（${piLinkHtml}）` : ""}，总额 ${format_currency(snap.grand_total)} ｜ 已占 ${format_currency(snap.occupied_amount)} ｜ <strong>剩余可用 ¥ 0.00，禁止重复录入</strong>${occLinksHtml}`);
        const linkBtn = (canSplit && !isLinkedHere)
            ? `<button type="button" class="btn btn-xs btn-primary reim-card-link-pi-btn">关联原发票拆分</button>`
            : "";
        $slot.html(`
            <div class="ashan-quota-hint-banner ${cls}">
                <span>${statusDesc}</span>
                <span class="ashan-quota-hint-actions">
                    ${linkBtn}
                    <button type="button" class="btn btn-xs btn-default reim-card-view-occ-btn">查看占用明细 (${occList.length}笔)</button>
                </span>
            </div>
        `);
    }
}
