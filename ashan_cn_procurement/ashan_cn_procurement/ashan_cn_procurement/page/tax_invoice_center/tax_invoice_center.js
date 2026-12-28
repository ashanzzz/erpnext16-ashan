// Copyright (c) 2026, Ashan CN Procurement and contributors
// Tax Invoice Center - Unified Ashan Workbench

frappe.pages['tax-invoice-center'].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __('税局发票资料库'),
        single_column: true,
    });
    $(page.wrapper).find('.page-head').hide();
    wrapper.tax_invoice_center = new TaxInvoiceCenter(page);
    wrapper.tax_invoice_center._skipInitialShow = true;
};

frappe.pages['tax-invoice-center'].on_page_show = function (wrapper) {
    const center = wrapper && wrapper.tax_invoice_center;
    if (!center) return;
    if (center._skipInitialShow) {
        center._skipInitialShow = false;
        return;
    }
    if (typeof center.show === 'function') {
        center.show();
    }
};

frappe.pages['tax-invoice-center'].on_page_hide = function (wrapper) {
    const center = wrapper && wrapper.tax_invoice_center;
    if (center) {
        center._skipInitialShow = false;
        if (center._searchTimer) {
            clearTimeout(center._searchTimer);
            center._searchTimer = null;
        }
    }
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === 'function') {
        window.AshanUI.cleanupScopedListeners(wrapper, 'taxInvoiceCenter');
    }
};

const TAX_INV_API = {
    list: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoices',
    detail: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoice_detail',
    rematch: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.rematch_tax_invoice',
    abandon: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.abandon_tax_invoice',
    restore: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.restore_tax_invoice',
    unlink_offset: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.unlink_tax_invoice_offset',
    reconcile_red: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.trigger_red_invoice_reconciliation',
    delete_invalid_buyer: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.delete_invalid_buyer_tax_invoice',
    upload: '/api/method/ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.upload_tax_invoice_file',
    batches: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_recent_batches',
    get_settings: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_settings',
    save_settings: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.save_settings',
    run_cleanup: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.run_cleanup_now',
    companies: 'ashan_cn_procurement.services.procurement_picker_service.get_user_procurement_companies',
};

function taxFmtMoney(val) {
    if (window.AshanUI && typeof AshanUI.formatMoney === 'function') {
        return AshanUI.formatMoney(val);
    }
    return `¥ ${flt(val || 0).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`;
}

class TaxInvoiceCenter {
    constructor(page) {
        this.page = page;
        this.active_company = window.AshanWorkContext?.getCompany?.() || 'All';
        this.allowed_companies = [];
        this.filter_mode = 'workflow_all';
        this.filters = {
            business_status: '',
            parse_status: '',
            company: '',
            buyer_filter: '',
            from_date: '',
            to_date: '',
            search_text: '',
            pending_mode: '',
            review_category: '',
            workflow_only: '1',
        };
        this.pagination = {
            start: 0,
            page_length: 100,
            total_filtered_count: 0,
            has_more: false,
        };
        this.totals = {
            count: 0,
            amount_without_tax: 0,
            tax_amount: 0,
            payable_total: 0,
        };
        this.current_kpis = {};
        this.buyer_options = [];
        this.buyer_error_total = 0;
        this.permissions = {};
        this.rows = [];
        this._rowMap = new Map();
        this.selected_invoices = new Set();
        this._tableRuntime = null;

        this.init_dom();
        this.bind_events();
        this.sync_company_from_context({ reload: false });
        this.load_allowed_companies();
        this.load_data();
    }

    show() {
        this.sync_scrollbars();
        const globalComp = window.AshanWorkContext?.getCompany?.() || 'All';
        if (this.active_company !== globalComp) {
            this.sync_company_from_context({ reload: true });
        } else {
            this.load_data();
        }
    }

    load_allowed_companies() {
        frappe.call({
            method: TAX_INV_API.companies,
            callback: (r) => {
                const payload = r && r.message ? r.message : [];
                this.allowed_companies = Array.isArray(payload) ? payload : (payload.companies || []);
                if (this.allowed_companies.length === 1 && this.active_company !== this.allowed_companies[0]) {
                    this.active_company = this.allowed_companies[0];
                    this.pagination.start = 0;
                    this.load_data();
                }
            },
        });
    }

    sync_company_from_context(opts) {
        opts = opts || {};
        const globalComp = window.AshanWorkContext?.getCompany?.() || 'All';
        this.active_company = globalComp;
        if (opts.reload !== false) {
            this.pagination.start = 0;
            this.load_data();
        }
    }

    build_request_filters() {
        const companyFilter = (this.active_company && this.active_company !== 'All') ? this.active_company : '';
        const buyerFilter = String(this.filters.buyer_filter || '').trim();
        const f = {
            company: companyFilter,
            from_date: this.filters.from_date || '',
            to_date: this.filters.to_date || '',
            buyer_filter: buyerFilter,
            search_text: this.filters.search_text || '',
            business_status: '',
            parse_status: '',
            pending_mode: '',
            review_category: '',
            workflow_only: '',
        };
        if (buyerFilter) {
            f.company = '';
        }
        if (this.filter_mode === 'workflow_all') {
            f.workflow_only = buyerFilter === '__buyer_error__' ? '' : '1';
        } else if (this.filter_mode === 'pending') {
            f.business_status = '待录入';
            f.workflow_only = '1';
        } else if (this.filter_mode === 'entered') {
            f.business_status = '已录入';
            f.workflow_only = '1';
        } else if (this.filter_mode === 'offset') {
            f.business_status = '已对冲';
            f.workflow_only = '1';
        } else if (this.filter_mode === 'abandoned') {
            f.business_status = '已废弃';
            f.workflow_only = '1';
        } else if (this.filter_mode === 'buyer_error') {
            f.review_category = 'buyer_error';
            if (companyFilter) {
                f.company = '';
            }
        } else if (this.filter_mode === 'data_review') {
            f.parse_status = '需复核';
            f.review_category = 'data_issue';
        }
        return f;
    }

    init_dom() {
        this.page.main.empty();
        this.$wrapper = $(`
            <div class="picker-page-container tax-inv-wrapper">
                <div class="picker-top-bar ashan-clean-title-bar">
                    <div class="picker-title-group">
                        <h2>
                            <span>税局发票资料库</span>
                            <span class="ashan-help-badge" tabindex="0" data-tooltip-force="1" data-tooltip-label="税局发票资料库说明" data-tooltip="归档数电与纸质发票原件，自动匹配采购发票与红冲对冲；点击行或详情可在右侧抽屉核对明细。">?</span>
                        </h2>
                    </div>
                    <div class="ashan-title-reminder-wrap" id="tax-title-reminder-wrap"></div>
                    <div class="picker-btn-group">
                        <button type="button" class="picker-btn-secondary" id="btn-import-history">导入记录</button>
                        <button type="button" class="picker-btn-secondary" id="btn-fuel-mapping-settings">油号与匹配设置</button>
                        <button type="button" class="picker-btn-secondary" id="btn-settings">留存设置</button>
                        <button type="button" class="picker-btn-primary" id="btn-upload" data-tooltip-force="1" data-tooltip-label="直接上传导入" data-tooltip="支持 PDF、XML、OFD 或数电导出的 ZIP 压缩包（可多选，也可直接拖拽文件到工作台）。">上传发票</button>
                        <input type="file" id="tax-direct-upload-input" class="tax-hidden" accept=".pdf,.zip,.xml,.ofd" multiple />
                    </div>
                </div>

                <div class="picker-filter-bar" id="tax-filter-bar">
                    <div class="picker-filter-group">
                        <label>状态:</label>
                        <div class="picker-status-btn-group" id="tax-status-btn-group">
                            <button type="button" class="picker-status-btn active" data-mode="workflow_all">
                                <span>全部</span>
                                <span class="ashan-btn-count-badge" id="tax-count-all">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-mode="pending">
                                <span>待录入</span>
                                <span class="ashan-btn-count-badge is-amber" id="tax-count-pending">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-mode="entered">
                                <span>已录入</span>
                                <span class="ashan-btn-count-badge" id="tax-count-entered">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-mode="offset">
                                <span>已对冲</span>
                                <span class="ashan-btn-count-badge" id="tax-count-offset">0</span>
                            </button>
                            <button type="button" class="picker-status-btn" data-mode="abandoned">
                                <span>已废弃</span>
                                <span class="ashan-btn-count-badge" id="tax-count-abandoned">0</span>
                            </button>
                        </div>
                    </div>
                    <div class="picker-filter-group">
                        <label>购买方:</label>
                        <select class="picker-filter-input tax-buyer-select" id="filter-buyer" aria-label="购买方筛选">
                            <option value="">全部购买方</option>
                        </select>
                    </div>
                    <div class="picker-filter-group">
                        <label>开票日期:</label>
                        <input type="date" class="picker-filter-input tax-date-input" id="filter-from-date" />
                        <span class="tax-date-sep">至</span>
                        <input type="date" class="picker-filter-input tax-date-input" id="filter-to-date" />
                    </div>
                    <div class="picker-filter-group tax-filter-search-group">
                        <input type="text" class="picker-filter-input tax-search-input" id="filter-search" placeholder="发票号码 / 销售方 / 购买方 / 摘要..." />
                    </div>
                    <div class="picker-filter-group tax-filter-actions">
                        <button type="button" class="picker-btn-secondary" id="btn-reset">重置</button>
                        <button type="button" class="picker-btn-secondary" id="btn-refresh">刷新</button>
                    </div>
                </div>

                <div class="picker-action-bar">
                    <div class="picker-summary-text">
                        <button type="button" class="picker-btn-primary tax-hidden" id="btn-generate-reimbursement">生成整算单 (<span id="tax-selected-count">0</span>)</button>
                        <span>本页: <strong class="picker-summary-highlight" id="tax-loaded-count">0</strong> / <strong id="tax-total-count">0</strong> 张</span>
                        <span>不含税: <strong class="picker-summary-highlight" id="tax-sum-amt">¥ 0.00</strong></span>
                        <span>税额: <strong class="picker-summary-highlight" id="tax-sum-tax">¥ 0.00</strong></span>
                        <span>应付合计: <strong class="picker-summary-highlight" id="tax-sum-payable">¥ 0.00</strong></span>
                        <span class="ashan-help-badge" tabindex="0" data-tooltip-force="1" data-tooltip-label="金额汇总说明" data-tooltip="合计金额为当前筛选条件下全部符合条件发票的汇总（跨页总计）。">?</span>
                    </div>
                    <div class="picker-btn-group">
                        <select class="picker-filter-input tax-page-size-select" id="tax-page-size" aria-label="每页显示条数">
                            <option value="50">50 条/页</option>
                            <option value="100" selected>100 条/页</option>
                            <option value="200">200 条/页</option>
                        </select>
                        <button type="button" class="picker-btn-secondary" id="tax-prev-page">上一页</button>
                        <span class="tax-page-indicator" id="tax-page-indicator">1 / 1</span>
                        <button type="button" class="picker-btn-secondary" id="tax-next-page">下一页</button>
                    </div>
                </div>

                <div class="tax-inline-upload-strip tax-hidden" id="tax-inline-upload-strip">
                    <div class="tax-inline-upload-meta">
                        <span class="tax-inline-upload-step" id="upload-step-text">正在准备导入...</span>
                        <div class="tax-inline-upload-right">
                            <span class="tax-inline-upload-pct" id="upload-pct-text">0%</span>
                            <button type="button" class="tax-inline-upload-close tax-hidden" id="tax-upload-strip-close" title="关闭导入结果">✕</button>
                        </div>
                    </div>
                    <progress class="tax-progress-el" id="upload-bar" max="100" value="0"></progress>
                    <div class="tax-inline-upload-results tax-hidden" id="tax-upload-results"></div>
                </div>

                <div class="ashan-table-card picker-table-wrapper si-table-card">
                    <div class="ashan-table-wrapper picker-main-table-scroll si-table-wrapper" id="tax-main-scroll">
                        <table class="picker-data-table ashan-data-table tax-center-table" id="table-tax-invoices">
                            <thead id="tax-table-head"></thead>
                            <tbody id="tbody-tax-invoices">
                                <tr>
                                    <td colspan="15" class="picker-empty-box ashan-empty-cell">正在加载税局发票...</td>
                                </tr>
                            </tbody>
                            <tfoot id="tax-table-foot"></tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `);
        this.page.main.append(this.$wrapper);

        if (window.AshanUI && typeof AshanUI.bindHoverTooltip === 'function') {
            AshanUI.bindHoverTooltip(this.$wrapper, {
                selector: '.ashan-help-badge[data-tooltip], .ashan-title-reminder-pill[data-tooltip], #btn-upload[data-tooltip]',
                onlyWhenTruncated: false,
            });
        }
        this.$wrapper.on('click', '.ashan-help-badge', function (e) {
            e.preventDefault();
            e.stopPropagation();
        });
    }

    get_table_runtime() {
        if (this._tableRuntime) return this._tableRuntime;
        const me = this;
        this._tableRuntime = AshanUI.createTableProfileRuntime({
            name: 'tax_invoice_center',
            bottomMargin: 24,
            minHeight: 360,
            getSelectors: () => ({
                scrollEl: document.getElementById('tax-main-scroll'),
                thead: '#tax-table-head',
                tbody: '#tbody-tax-invoices',
                tfoot: '#tax-table-foot',
            }),
            getRowKey: (inv) => String(inv.invoice_no || inv.name || ''),
            getHeaderSpec: () => ({
                key: 'tax_invoice_center_v4',
                html: me.build_header_html(),
            }),
            buildRowHtml: (inv, idx) => me.build_row_html(inv, idx),
            getEmptySpec: () => ({
                key: 'tax_empty',
                html: '<tr><td colspan="15" class="picker-empty-box ashan-empty-cell">暂无符合条件的税局发票</td></tr>',
            }),
            getFooterSpec: (rows) => me.build_footer_spec(rows),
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

        this.$wrapper.find('#tax-status-btn-group').on('click', '.picker-status-btn', function () {
            const mode = $(this).attr('data-mode') || 'workflow_all';
            self.filter_mode = mode;
            self.pagination.start = 0;
            self.sync_filter_mode_ui();
            self.load_data();
        });

        this.$wrapper.find('#tax-title-reminder-wrap').on('click', '.ashan-title-reminder-pill[data-filter-mode]', function () {
            const targetMode = $(this).attr('data-filter-mode');
            self.filter_mode = self.filter_mode === targetMode ? 'workflow_all' : targetMode;
            self.pagination.start = 0;
            self.sync_filter_mode_ui();
            self.load_data();
        });

        this.$wrapper.find('#filter-buyer').on('change', function () {
            self.filters.buyer_filter = $(this).val() || '';
            self.pagination.start = 0;
            self.load_data();
        });

        this.$wrapper.find('#filter-from-date, #filter-to-date').on('change', function () {
            self.filters.from_date = self.$wrapper.find('#filter-from-date').val() || '';
            self.filters.to_date = self.$wrapper.find('#filter-to-date').val() || '';
            self.pagination.start = 0;
            self.load_data();
        });

        this.$wrapper.find('#filter-search').on('input', function () {
            clearTimeout(self._searchTimer);
            const val = $(this).val() || '';
            self._searchTimer = setTimeout(() => {
                self.filters.search_text = val.trim();
                self.pagination.start = 0;
                self.load_data();
            }, 300);
        });

        this.$wrapper.find('#btn-reset').on('click', () => {
            self.filter_mode = 'workflow_all';
            self.filters.from_date = '';
            self.filters.to_date = '';
            self.filters.buyer_filter = '';
            self.filters.search_text = '';
            self.selected_invoices.clear();
            self.$wrapper.find('#filter-from-date').val('');
            self.$wrapper.find('#filter-to-date').val('');
            self.$wrapper.find('#filter-buyer').val('');
            self.$wrapper.find('#filter-search').val('');
            self.pagination.start = 0;
            self.sync_filter_mode_ui();
            self.sync_selection_bar();
            self.load_data();
        });

        this.$wrapper.find('#btn-generate-reimbursement').on('click', () => {
            const picked = Array.from(self.selected_invoices);
            if (!picked.length) {
                frappe.show_alert({ message: __('请先勾选至少一张可整算发票'), indicator: 'orange' });
                return;
            }
            self.launch_settlement_from_tax_invoices(picked);
        });

        this.$wrapper.find('#btn-refresh').on('click', () => self.load_data());
        this.$wrapper.find('#btn-upload').on('click', () => {
            const $inp = self.$wrapper.find('#tax-direct-upload-input');
            $inp.val('');
            $inp.trigger('click');
        });
        this.$wrapper.find('#tax-direct-upload-input').on('change', function () {
            if (this.files && this.files.length) {
                const picked = Array.from(this.files);
                $(this).val('');
                self.execute_batch_upload(picked);
            }
        });
        this.$wrapper.on('dragover dragenter', function (e) {
            if (e.originalEvent?.dataTransfer?.types?.includes('Files')) {
                e.preventDefault();
                e.stopPropagation();
                self.$wrapper.addClass('tax-drop-active');
            }
        });
        this.$wrapper.on('dragleave dragend', function (e) {
            if (e.target === self.$wrapper[0]) {
                self.$wrapper.removeClass('tax-drop-active');
            }
        });
        this.$wrapper.on('drop', function (e) {
            const dt = e.originalEvent && e.originalEvent.dataTransfer;
            self.$wrapper.removeClass('tax-drop-active');
            if (dt && dt.files && dt.files.length) {
                e.preventDefault();
                e.stopPropagation();
                self.execute_batch_upload(Array.from(dt.files));
            }
        });
        this.$wrapper.find('#btn-fuel-mapping-settings').on('click', () => frappe.set_route('Form', 'Tax Invoice Settings'));
        this.$wrapper.find('#btn-settings').on('click', () => self.open_settings_dialog());
        this.$wrapper.find('#btn-import-history').on('click', () => self.open_batch_history_dialog());
        this.$wrapper.find('#tax-upload-strip-close').on('click', () => {
            if (self._uploading) return;
            self.$wrapper.find('#tax-inline-upload-strip')
                .addClass('tax-hidden')
                .removeClass('is-done-ok is-done-warn is-done-err');
            self.$wrapper.find('#tax-upload-results').addClass('tax-hidden').empty();
            self.$wrapper.find('#upload-bar').removeClass('tax-hidden').attr('value', 0);
            self.$wrapper.find('#upload-pct-text').text('0%');
            self.sync_scrollbars();
        });

        this.$wrapper.find('#tax-page-size').on('change', function () {
            self.pagination.page_length = cint($(this).val()) || 100;
            self.pagination.start = 0;
            self.load_data();
        });
        this.$wrapper.find('#tax-prev-page').on('click', () => {
            if (self.pagination.start <= 0) return;
            self.pagination.start = Math.max(0, self.pagination.start - self.pagination.page_length);
            self.load_data();
        });
        this.$wrapper.find('#tax-next-page').on('click', () => {
            if (!self.pagination.has_more) return;
            self.pagination.start += self.pagination.page_length;
            self.load_data();
        });

        const $tbody = this.$wrapper.find('#tbody-tax-invoices');
        $tbody.on('click', '.tax-invoice-number-copy', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            if (!invNo) return;
            frappe.utils.copy_to_clipboard(invNo);
            frappe.show_alert({ message: __('已复制发票号码: {0}', [invNo]), indicator: 'green' });
        });

        $tbody.on('click', '.tax-pi-drawer-link', function (e) {
            e.stopPropagation();
            const piName = $(this).attr('data-pi') || '';
            if (piName) {
                self.open_doc_in_drawer('Purchase Invoice', piName);
            }
        });

        this.$wrapper.find('#tax-table-head').on('change', '#tax-check-all', function () {
            const checked = Boolean($(this).prop('checked'));
            self.rows.forEach((inv) => {
                if (!inv.can_settle) return;
                const invNo = String(inv.invoice_no || inv.name || '');
                if (!invNo) return;
                if (checked) self.selected_invoices.add(invNo);
                else self.selected_invoices.delete(invNo);
            });
            self.$wrapper.find('#tbody-tax-invoices .tax-row-check').each(function () {
                const invNo = $(this).attr('data-inv') || '';
                $(this).prop('checked', checked && self.selected_invoices.has(invNo));
            });
            self.sync_selection_bar();
        });

        $tbody.on('change', '.tax-row-check', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            if (!invNo) return;
            if ($(this).prop('checked')) self.selected_invoices.add(invNo);
            else self.selected_invoices.delete(invNo);
            self.sync_selection_bar();
        });

        $tbody.on('click', '.tax-btn-settle-single', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            if (invNo) self.launch_settlement_from_tax_invoices([invNo]);
        });

        $tbody.on('click', '.tax-btn-quick-rematch', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            if (invNo) self.rematch_invoice(invNo);
        });

        $tbody.on('click', '.tax-btn-quick-archive', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            const inv = self._rowMap.get(invNo);
            if (inv) self.open_delete_invalid_buyer_invoice_dialog(inv);
        });

        $tbody.on('click', '.tax-pdf-drawer-link', function (e) {
            e.stopPropagation();
            const invNo = $(this).attr('data-inv') || '';
            if (invNo) self.open_tax_invoice_drawer(invNo, [], { expandPdf: true });
        });

        $tbody.on('click', 'tr.tax-data-row', function (e) {
            if ($(e.target).closest('a, button, input').length) return;
            const invNo = $(this).attr('data-inv') || '';
            if (invNo) self.open_tax_invoice_drawer(invNo);
        });

        const runtime = this.get_table_runtime();
        runtime.bindResize();
        runtime.bindCompanySync({
            namespace: 'tax_invoice_center',
            onContextChange: (selectedCompany) => {
                const nextComp = selectedCompany || 'All';
                if (self.active_company !== nextComp) {
                    self.active_company = nextComp;
                    self.pagination.start = 0;
                    self.load_data();
                }
            },
        });
    }

    sync_filter_mode_ui() {
        const $group = this.$wrapper.find('#tax-status-btn-group');
        $group.find('.picker-status-btn').removeClass('active');
        $group.find(`.picker-status-btn[data-mode="${this.filter_mode}"]`).addClass('active');

        const $pills = this.$wrapper.find('#tax-title-reminder-wrap .ashan-title-reminder-pill[data-filter-mode]');
        $pills.removeClass('is-active');
        if (this.filter_mode === 'buyer_error' || this.filter_mode === 'data_review') {
            $pills.filter(`[data-filter-mode="${this.filter_mode}"]`).addClass('is-active');
        }
    }

    load_data() {
        const self = this;
        const reqSeq = (this._loadSeq || 0) + 1;
        this._loadSeq = reqSeq;
        frappe.call({
            method: TAX_INV_API.list,
            args: {
                filters: self.build_request_filters(),
                start: self.pagination.start,
                page_length: self.pagination.page_length,
            },
            callback: (r) => {
                if (reqSeq !== self._loadSeq) return;
                const payload = r && r.message ? r.message : null;
                if (!payload) return;
                self.current_kpis = payload.kpis || {};
                self.permissions = payload.permissions || {};
                self.buyer_options = Array.isArray(payload.buyer_options) ? payload.buyer_options : [];
                self.buyer_error_total = cint(payload.buyer_error_total || 0);
                self.totals = payload.totals || { count: 0, amount_without_tax: 0, tax_amount: 0, payable_total: 0 };
                const pageInfo = payload.pagination || {};
                self.pagination.total_filtered_count = cint(pageInfo.total_filtered_count ?? self.totals.count ?? 0);
                self.pagination.has_more = Boolean(pageInfo.has_more);

                self.rows = Array.isArray(payload.invoices) ? payload.invoices : [];
                self._rowMap.clear();
                self.rows.forEach((inv) => {
                    self._rowMap.set(String(inv.invoice_no || inv.name || ''), inv);
                });

                self.render_buyer_filter_options();
                self.render_status_and_reminders();
                self.render_summary_and_pagination();
                self.get_table_runtime().render(self.rows);
                self.sync_selection_bar();
            },
            error: () => {
                if (reqSeq !== self._loadSeq) return;
                frappe.show_alert({ message: __('加载税局发票列表失败，请重试'), indicator: 'red' });
            },
        });
    }

    render_buyer_filter_options() {
        const $sel = this.$wrapper.find('#filter-buyer');
        if (!$sel.length) return;
        const esc = frappe.utils.escape_html;
        const currVal = String(this.filters.buyer_filter || '');
        const opts = ['<option value="">全部购买方</option>'];
        (this.buyer_options || []).forEach((b) => {
            const val = String(b.value || '').trim();
            if (!val) return;
            opts.push(`<option value="${esc(val)}">${esc(b.label || val)} (${cint(b.count || 0)})</option>`);
        });
        if (this.buyer_error_total > 0) {
            opts.push(`<option value="__buyer_error__">购买方异常 (${this.buyer_error_total})</option>`);
        }
        $sel.html(opts.join(''));
        $sel.val(currVal);
    }

    sync_selection_bar() {
        const count = this.selected_invoices.size;
        this.$wrapper.find('#tax-selected-count').text(count);
        this.$wrapper.find('#btn-generate-reimbursement').toggleClass('tax-hidden', count === 0);
        const settleableOnPage = (this.rows || []).filter((inv) => Boolean(inv.can_settle));
        const allPageSelected = settleableOnPage.length > 0 && settleableOnPage.every((inv) => {
            const invNo = String(inv.invoice_no || inv.name || '');
            return this.selected_invoices.has(invNo);
        });
        this.$wrapper.find('#tax-table-head #tax-check-all').prop('checked', allPageSelected);
    }

    async launch_settlement_from_tax_invoices(invoiceNos) {
        const nos = Array.from(new Set((invoiceNos || []).map((x) => String(x || '').trim()).filter(Boolean)));
        if (!nos.length || this._launchingSettlement) return;
        this._launchingSettlement = true;
        const $genBtn = this.$wrapper.find('#btn-generate-reimbursement');
        $genBtn.prop('disabled', true);
        try {
            const r = await frappe.call({
                method: 'ashan_cn_procurement.services.reimbursement_picker_service.resolve_tax_invoices_for_settlement',
                args: {
                    company: (this.active_company && this.active_company !== 'All') ? this.active_company : '',
                    tax_invoice_nos: JSON.stringify(nos),
                },
            });
            const msg = r && r.message ? r.message : {};
            const cards = Array.isArray(msg.cards) ? msg.cards : [];
            const conflicts = Array.isArray(msg.conflicts) ? msg.conflicts : [];
            if (!cards.length) {
                const reasonHtml = conflicts.map((c) => `<li>${frappe.utils.escape_html(c.reason || c.invoice_no)}</li>`).join('');
                frappe.msgprint({
                    title: __('无法生成整算单'),
                    indicator: 'orange',
                    message: reasonHtml ? `<ul class="tax-conflict-list">${reasonHtml}</ul>` : __('所选税局发票当前不可生成整算单。'),
                });
                return;
            }
            if (conflicts.length) {
                const skipText = conflicts.map((c) => c.reason || c.invoice_no).join('；');
                frappe.show_alert({ message: __('已跳过 {0} 张不可用发票：{1}', [conflicts.length, skipText]), indicator: 'orange' }, 5);
            }
            const convertedNotices = cards.filter((c) => c.auto_converted_from_tax && c.notice).map((c) => c.notice);
            if (convertedNotices.length) {
                frappe.show_alert({ message: convertedNotices[0], indicator: 'blue' }, 5);
            }
            try {
                window.sessionStorage.setItem('ashan_pending_reimbursement_prefill', JSON.stringify({
                    action: 'create_from_resolved_cards',
                    company: msg.company || '',
                    cards,
                    ts: Date.now(),
                }));
            } catch (e) { /* ignore storage errors */ }
            frappe.route_options = null;
            frappe.set_route('reimbursement-picker');
        } catch (err) {
            const msgText = this.extract_server_error_message(err) || __('生成整算单预处理失败');
            if (/整算设置|油号|物料映射|Tax Invoice Settings/.test(msgText)) {
                frappe.msgprint({
                    title: __('缺少成品油物料映射'),
                    indicator: 'orange',
                    message: msgText,
                    primary_action_label: __('前往油号物料设置'),
                    primary_action: () => {
                        if (frappe.msg_dialog) frappe.msg_dialog.hide();
                        frappe.set_route('Form', 'Tax Invoice Settings');
                    },
                });
            } else if (!this.has_server_messages(err)) {
                frappe.msgprint(msgText);
            }
        } finally {
            this._launchingSettlement = false;
            $genBtn.prop('disabled', false);
        }
    }

    has_server_messages(err) {
        return Boolean((err && err._server_messages) || (err && err.responseJSON && err.responseJSON._server_messages));
    }

    extract_server_error_message(err) {
        const raw = (err && err._server_messages) || (err && err.responseJSON && err.responseJSON._server_messages);
        let serverText = '';
        if (raw) {
            try {
                const arr = typeof raw === 'string' ? JSON.parse(raw) : raw;
                const values = Array.isArray(arr) ? arr : [arr];
                serverText = values
                    .map((item) => {
                        try {
                            const obj = typeof item === 'string' ? JSON.parse(item) : item;
                            return (obj && obj.message) ? obj.message : String(item);
                        } catch (e) {
                            return String(item);
                        }
                    })
                    .filter(Boolean)
                    .join('\n');
            } catch (e) {
                serverText = String(raw);
            }
        }
        const genericText = err && err.message ? String(err.message) : '';
        if (!serverText) return genericText;
        if (!genericText || genericText === 'Bad Request' || genericText === 'Request failed') return serverText;
        return `${genericText}\n${serverText}`;
    }

    render_status_and_reminders() {
        const k = this.current_kpis || {};
        this.$wrapper.find('#tax-count-all').text(k.workflow_total_count || 0);
        this.$wrapper.find('#tax-count-pending').text(k.pending_count || 0);
        this.$wrapper.find('#tax-count-entered').text(k.entered_count || 0);
        this.$wrapper.find('#tax-count-offset').text(k.offset_count || 0);
        this.$wrapper.find('#tax-count-abandoned').text(k.abandoned_count || 0);

        const buyerErr = cint(k.buyer_error_count || 0);
        const dataRev = cint(k.data_review_count || 0);
        const parts = [];

        if (buyerErr > 0) {
            const activeCls = this.filter_mode === 'buyer_error' ? ' is-active' : '';
            parts.push(`
                <button type="button" class="ashan-title-reminder-pill is-amber${activeCls}" data-filter-mode="buyer_error" data-tooltip-force="1" data-tooltip="购买方不是当前账套主体；点击查看后可核对并归档。">
                    购买方异常 ${buyerErr} 张
                </button>
            `);
        }
        if (dataRev > 0) {
            const activeCls = this.filter_mode === 'data_review' ? ' is-active' : '';
            parts.push(`
                <button type="button" class="ashan-title-reminder-pill is-amber${activeCls}" data-filter-mode="data_review" data-tooltip-force="1" data-tooltip="原件解析或行项目金额存在告警，点击筛选后可在抽屉逐行核对。">
                    待复核 ${dataRev} 张
                </button>
            `);
        }
        if (!parts.length) {
            parts.push('<span class="ashan-title-reminder-pill is-done">票据校验正常</span>');
        }
        this.$wrapper.find('#tax-title-reminder-wrap').html(parts.join(''));
        this.sync_filter_mode_ui();
    }

    render_summary_and_pagination() {
        const total = this.pagination.total_filtered_count || this.rows.length;
        this.$wrapper.find('#tax-loaded-count').text(this.rows.length);
        this.$wrapper.find('#tax-total-count').text(total);
        this.$wrapper.find('#tax-sum-amt').text(taxFmtMoney(this.totals.amount_without_tax));
        this.$wrapper.find('#tax-sum-tax').text(taxFmtMoney(this.totals.tax_amount));
        this.$wrapper.find('#tax-sum-payable').text(taxFmtMoney(this.totals.payable_total));

        const size = this.pagination.page_length || 100;
        const totalPages = Math.max(1, Math.ceil(total / size));
        const currPage = Math.min(totalPages, Math.floor(this.pagination.start / size) + 1);
        this.$wrapper.find('#tax-page-indicator').text(`${currPage} / ${totalPages}`);
        this.$wrapper.find('#tax-prev-page').prop('disabled', this.pagination.start <= 0);
        this.$wrapper.find('#tax-next-page').prop('disabled', !this.pagination.has_more);
    }

    build_header_html() {
        return `
            <tr>
                <th class="picker-col-sticky-2 col-w-check col-tax-check"><input type="checkbox" id="tax-check-all" aria-label="全选当前页可整算发票" title="全选当前页可整算发票" /></th>
                <th class="picker-col-sticky-1 col-w-seq">#</th>
                <th class="picker-col-company-sticky col-w-invoice-no col-tax-invno">发票号码</th>
                <th class="col-w-status col-tax-status">状态</th>
                <th class="col-w-date col-tax-date">开票日期</th>
                <th class="col-w-supplier col-tax-seller">销售方</th>
                <th class="col-w-company-short col-tax-buyer">购买方</th>
                <th class="col-w-tax-inv-type col-tax-type">发票类型</th>
                <th class="col-w-details col-tax-summary">明细</th>
                <th class="col-w-money col-tax-amt ashan-th-right">不含税金额</th>
                <th class="col-w-tax-amount col-tax-tax ashan-th-right">税额</th>
                <th class="col-w-amount col-tax-total ashan-th-right">应付合计</th>
                <th class="col-w-linked-doc col-tax-pi">采购发票</th>
                <th class="col-w-pdf-link col-tax-pdf">PDF</th>
                <th class="col-w-action col-tax-action">操作</th>
            </tr>
        `;
    }

    resolve_status_meta(inv) {
        if ((inv.parse_warning || '').includes('【购买方错误】')) {
            return { cls: 'ashan-status-red', text: '购买方异常' };
        }
        if (inv.business_status === '已对冲') {
            return { cls: 'ashan-status-purple', text: '已对冲' };
        }
        if (inv.match_status === '金额不符') {
            return { cls: 'ashan-status-amber', text: '金额不符' };
        }
        if (inv.match_status === '废弃冲突') {
            return { cls: 'ashan-status-red', text: '废弃冲突' };
        }
        if (inv.is_red_invoice) {
            return { cls: 'ashan-status-red', text: '红字发票' };
        }
        if (inv.business_status === '已录入') {
            return { cls: 'ashan-status-green', text: '已录入' };
        }
        if (inv.business_status === '已废弃') {
            return { cls: 'ashan-status-slate', text: '已废弃' };
        }
        if (inv.parse_status === '需复核') {
            return { cls: 'ashan-status-amber', text: '待复核' };
        }
        return { cls: 'ashan-status-amber', text: '待录入' };
    }

    format_short_invoice_type(rawType) {
        const s = String(rawType || '').trim();
        if (!s) return '电子发票';
        if (s.includes('数电') && s.includes('专')) return '数电专票';
        if (s.includes('数电') && s.includes('普')) return '数电普票';
        if (s.includes('增值税专用')) return '增值税专票';
        if (s.includes('增值税普通')) return '增值税普票';
        if (s.includes('电子专用') || (s.includes('电子') && s.includes('专'))) return '电子专票';
        if (s.includes('电子普通') || (s.includes('电子') && s.includes('普'))) return '电子普票';
        return s;
    }

    build_row_html(inv, idx) {
        const esc = frappe.utils.escape_html;
        const seq = this.pagination.start + idx + 1;
        const invNo = String(inv.invoice_no || inv.name || '');
        const sellerName = String(inv.seller_name || '-');
        const displaySummary = String(inv.display_summary || '-');
        const statusMeta = this.resolve_status_meta(inv);

        let buyerHtml = `<span class="tax-muted-text">-</span>`;
        if (inv.company && window.AshanUI && typeof AshanUI.formatCompanyShort === 'function') {
            buyerHtml = AshanUI.formatCompanyShort(inv.company).html;
        } else if (inv.buyer_name) {
            buyerHtml = `<span class="tax-buyer-fallback" data-tooltip="${esc(inv.buyer_name)}">${esc(inv.buyer_name)}</span>`;
        }

        let piHtml = '<span class="tax-muted-text">未匹配</span>';
        if (inv.business_status === '已对冲' && inv.offset_invoice) {
            piHtml = `<span class="tax-offset-tag" data-tooltip-force="1" data-tooltip="${esc(inv.offset_note || '')}">对冲 ${esc(inv.offset_invoice)}</span>`;
        } else if (inv.matched_purchase_invoice) {
            const dotCls = inv.purchase_invoice_docstatus === '已提交' ? 'is-submitted' : 'is-draft';
            const mismatch = inv.match_status === '金额不符' ? ' is-mismatch' : '';
            const label = inv.match_status === '金额不符'
                ? `${inv.matched_purchase_invoice} (不符)`
                : inv.matched_purchase_invoice;
            piHtml = `
                <button type="button" class="tax-pi-drawer-link${mismatch}" data-pi="${esc(inv.matched_purchase_invoice)}" title="${esc(label)}" aria-label="${esc('查看采购发票 ' + label)}" data-tooltip-force="1" data-tooltip="在抽屉查看采购发票明细">
                    <span class="tax-pi-dot ${dotCls}"></span><span class="tax-pi-label">${esc(label)}</span>
                </button>
            `;
        }

        let pdfHtml = '<span class="tax-muted-text">无</span>';
        if (inv.pdf_removed) {
            pdfHtml = '<span class="tax-muted-text">已清理</span>';
        } else if (inv.invoice_pdf) {
            pdfHtml = `<button type="button" class="btn btn-xs btn-default tax-pdf-drawer-link" data-inv="${esc(invNo)}">查看</button>`;
        }

        const quickBtns = [];
        if (inv.can_settle) {
            const settleTitle = inv.settle_mode === 'import_existing_pi'
                ? '关联已有待整算采购发票生成整算单'
                : '从税局发票直接生成整算单';
            quickBtns.push(`<button type="button" class="btn btn-xs btn-default tax-btn-settle-single" data-inv="${esc(invNo)}" title="${esc(settleTitle)}" aria-label="${esc(settleTitle + '：' + invNo)}" data-tooltip-force="1" data-tooltip="${esc(settleTitle)}">生整算</button>`);
        } else if (this.can_delete_invalid_buyer_invoice(inv)) {
            quickBtns.push(`<button type="button" class="btn btn-xs btn-default tax-btn-danger-outline tax-btn-quick-archive" data-inv="${esc(invNo)}" aria-label="归档税局发票 ${esc(invNo)}">归档</button>`);
        } else if (inv.business_status === '待录入' && !inv.matched_purchase_invoice) {
            quickBtns.push(`<button type="button" class="btn btn-xs btn-default tax-btn-quick-rematch" data-inv="${esc(invNo)}" aria-label="重新匹配税局发票 ${esc(invNo)}">重配</button>`);
        }

        const canSettle = Boolean(inv.can_settle);
        const isChecked = canSettle && this.selected_invoices.has(invNo);
        const checkHtml = canSettle
            ? `<input type="checkbox" class="tax-row-check" data-inv="${esc(invNo)}" aria-label="选择税局发票 ${esc(invNo)} 以生成整算单" ${isChecked ? 'checked' : ''} />`
            : '';

        return `
            <tr class="tax-data-row" data-inv="${esc(invNo)}">
                <td class="picker-col-sticky-2 col-w-check col-tax-check ashan-cell-center">${checkHtml}</td>
                <td class="picker-col-sticky-1 col-w-seq ashan-cell-center">${seq}</td>
                <td class="picker-col-company-sticky col-w-invoice-no col-tax-invno">
                    <button type="button" class="tax-invoice-number-copy" data-inv="${esc(invNo)}" data-tooltip-force="1" data-tooltip="点击复制发票号码">${esc(invNo)}</button>
                </td>
                <td class="col-w-status col-tax-status ashan-cell-center"><span class="ashan-status-badge ${statusMeta.cls}">${esc(statusMeta.text)}</span></td>
                <td class="col-w-date col-tax-date ashan-cell-center">${esc(inv.issue_date || '-')}</td>
                <td class="col-w-supplier col-tax-seller"><div class="ashan-compact-cell-primary" title="${esc(sellerName)}" aria-label="${esc(sellerName)}">${esc(sellerName)}</div></td>
                <td class="col-w-company-short col-tax-buyer ashan-cell-center">${buyerHtml}</td>
                <td class="col-w-tax-inv-type col-tax-type"><div class="ashan-compact-cell-primary">${esc(this.format_short_invoice_type(inv.invoice_type))}</div></td>
                <td class="col-w-details col-tax-summary"><div class="ashan-compact-cell-primary" title="${esc(displaySummary)}" aria-label="${esc(displaySummary)}">${esc(displaySummary)}</div></td>
                <td class="col-w-money col-tax-amt ashan-money-cell">${taxFmtMoney(inv.amount_without_tax)}</td>
                <td class="col-w-tax-amount col-tax-tax ashan-money-cell">${taxFmtMoney(inv.tax_amount)}</td>
                <td class="col-w-amount col-tax-total ashan-money-cell ashan-fw-700">${taxFmtMoney(inv.payable_total)}</td>
                <td class="col-w-linked-doc col-tax-pi">${piHtml}</td>
                <td class="col-w-pdf-link col-tax-pdf ashan-cell-center">${pdfHtml}</td>
                <td class="col-w-action col-tax-action ashan-cell-center"><div class="tax-row-action-wrap">${quickBtns.join('')}</div></td>
            </tr>
        `;
    }

    build_footer_spec(rows) {
        if (!rows || !rows.length) {
            return { key: 'empty', html: '' };
        }
        const totalCount = this.pagination.total_filtered_count || rows.length;
        const t = this.totals || {};
        const key = `${totalCount}|${t.amount_without_tax}|${t.tax_amount}|${t.payable_total}`;
        return {
            key,
            html: `
                <tr>
                    <td class="picker-col-sticky-2 col-w-check col-tax-check ashan-cell-center"></td>
                    <td class="picker-col-sticky-1 col-w-seq ashan-cell-center">—</td>
                    <td class="picker-col-company-sticky col-w-invoice-no col-tax-invno ashan-fw-700">合计 · 共 ${totalCount} 张</td>
                    <td colspan="6"></td>
                    <td class="col-tax-amt ashan-money-cell">${taxFmtMoney(t.amount_without_tax)}</td>
                    <td class="col-tax-tax ashan-money-cell">${taxFmtMoney(t.tax_amount)}</td>
                    <td class="col-tax-total ashan-money-cell ashan-fw-700">${taxFmtMoney(t.payable_total)}</td>
                    <td colspan="3"></td>
                </tr>
            `,
        };
    }

    open_doc_in_drawer(doctype, name, navStack = []) {
        if (!doctype || !name) return;
        if (doctype === 'Tax Invoice') {
            return this.open_tax_invoice_drawer(name, navStack);
        }
        return AshanUI.openDocumentWorkspaceDrawer({
            doctype,
            name,
            navStack,
            onAfterMutate: () => this.load_data(),
            onNavigate: (nextDt, nextName, nextStack) => this.open_doc_in_drawer(nextDt, nextName, nextStack),
        });
    }

    open_tax_invoice_drawer(invoiceNo, navStack = [], opts = {}) {
        const self = this;
        const ws = AshanUI.workspaceDrawer;
        const esc = frappe.utils.escape_html;
        const drawerOpts = {
            title: `税局发票: ${invoiceNo}`,
            badgesHtml: '',
            subtitle: '正在读取税局原件与明细...',
            headerActionsHtml: '',
            loading: true,
            loadingHint: `正在加载发票 ${invoiceNo} 明细与匹配信息...`,
            static: false,
            hideFooter: true,
            size: 'xl',
            bumpSeq: true,
        };
        const res = ws.isOpen() ? ws.update(drawerOpts) : ws.open(drawerOpts);
        const reqSeq = res.seq;

        frappe.call({
            method: TAX_INV_API.detail,
            args: { invoice_no: invoiceNo },
            callback: (r) => {
                if (!ws.isCurrentSeq(reqSeq) || !r || !r.message) return;
                const d = r.message;
                const statusMeta = self.resolve_status_meta(d);
                const headerActions = [];

                if (d.matched_purchase_invoice) {
                    headerActions.push(`<button type="button" class="btn btn-xs btn-primary tax-drawer-open-pi" data-pi="${esc(d.matched_purchase_invoice)}">查看采购发票</button>`);
                }
                const rowHint = self._rowMap.get(d.invoice_no);
                const drawerCanSettle = rowHint
                    ? Boolean(rowHint.can_settle)
                    : (d.business_status === '待录入' && !d.is_red_invoice && Boolean(d.company));
                if (drawerCanSettle) {
                    headerActions.push(`<button type="button" class="btn btn-xs btn-primary tax-drawer-generate-rr" data-inv="${esc(d.invoice_no)}">生成整算单</button>`);
                }
                headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-rematch">重新匹配</button>');
                if (d.invoice_pdf) {
                    headerActions.push(`<a href="${esc(d.invoice_pdf)}" target="_blank" rel="noopener" class="btn btn-xs btn-default">新窗口打开PDF</a>`);
                }
                if (d.business_status === '已对冲') {
                    headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-unlink-offset">解除对冲</button>');
                } else if (d.is_red_invoice || flt(d.payable_total) < 0) {
                    headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-red-reconcile">红冲对冲</button>');
                }
                if (d.business_status === '已废弃') {
                    headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-restore">恢复待录入</button>');
                } else if (d.business_status !== '已对冲') {
                    headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-abandon">标记废弃</button>');
                }
                if (self.can_delete_invalid_buyer_invoice(d)) {
                    headerActions.push('<button type="button" class="btn btn-xs btn-default tax-btn-danger-outline tax-drawer-archive-invalid">归档异常票</button>');
                }
                headerActions.push('<button type="button" class="btn btn-xs btn-default tax-drawer-copy">复制摘要</button>');

                let navBannerHtml = '';
                if (Array.isArray(navStack) && navStack.length) {
                    const crumbsHtml = navStack.map((item, idx) => `
                        ${idx > 0 ? '<span class="ashan-nav-breadcrumb-sep">❯</span>' : ''}
                        <span class="ashan-nav-breadcrumb-item ${idx === 0 ? 'is-root' : ''} tax-nav-crumb-jump" data-idx="${idx}">
                            ${idx === 0 ? '起点: ' : ''}${esc(item.label || item.doctype)} ${esc(item.name)}
                        </span>
                    `).join('') + `
                        <span class="ashan-nav-breadcrumb-sep">❯</span>
                        <span class="ashan-nav-breadcrumb-current">当前: 税局发票 ${esc(d.invoice_no)}</span>
                    `;
                    const prev = navStack[navStack.length - 1];
                    navBannerHtml = `
                        <div class="ashan-doc-nav-banner">
                            <div class="ashan-nav-breadcrumb">
                                <span class="ashan-nav-breadcrumb-prefix">足迹:</span>
                                ${crumbsHtml}
                            </div>
                            <button type="button" class="ashan-nav-back-btn tax-drawer-back" data-prev-dt="${esc(prev.doctype)}" data-prev-name="${esc(prev.name)}">
                                ↩ 返回上一单 (${esc(prev.label || prev.doctype)} ${esc(prev.name)})
                            </button>
                        </div>
                    `;
                }

                const bodyHtml = `
                    <div class="picker-doc-modal-container">
                        ${navBannerHtml}
                        ${AshanUI.buildTaxInvoiceDetailBodyHtml(d, {
                            formatMoney: taxFmtMoney,
                            expandPdf: Boolean(opts.expandPdf),
                        })}
                    </div>
                `;

                const updated = ws.update({
                    title: `税局发票: ${d.invoice_no}`,
                    badgesHtml: `<span class="ashan-status-badge ${statusMeta.cls}">${esc(statusMeta.text)}</span>`,
                    subtitle: `${d.seller_name || '-'} · ${d.issue_date || '-'} · ${taxFmtMoney(d.payable_total)}`,
                    headerActionsHtml: headerActions.join(''),
                    bodyHtml,
                    hideFooter: true,
                    size: 'xl',
                });

                const $drawer = updated.$drawer;
                if (window.AshanUI && typeof AshanUI.bindHoverTooltip === 'function') {
                    AshanUI.bindHoverTooltip($drawer);
                }
                AshanUI.bindFlowTraceEvents($drawer);
                AshanUI.bindTaxInvoicePdfToggle($drawer);

                if (opts.expandPdf) {
                    const $pdfBox = $drawer.find('#tax-drawer-pdf-box');
                    if ($pdfBox.length && $pdfBox[0].scrollIntoView) {
                        $pdfBox[0].scrollIntoView({ behavior: 'auto', block: 'start' });
                    }
                }

                $drawer.on('click.wsContent', '.tax-drawer-back', function () {
                    const prevDt = $(this).attr('data-prev-dt');
                    const prevNm = $(this).attr('data-prev-name');
                    self.open_doc_in_drawer(prevDt, prevNm, navStack.slice(0, -1));
                });

                $drawer.on('click.wsContent', '.tax-nav-crumb-jump', function () {
                    const targetIdx = parseInt($(this).attr('data-idx'), 10);
                    if (isNaN(targetIdx) || targetIdx < 0 || targetIdx >= navStack.length) return;
                    const target = navStack[targetIdx];
                    self.open_doc_in_drawer(target.doctype, target.name, navStack.slice(0, targetIdx));
                });

                $drawer.on('click.wsContent', '.picker-doc-modal-link', function () {
                    const dt = $(this).attr('data-doctype');
                    const nm = $(this).attr('data-name');
                    if (!dt || !nm) return;
                    const existingIdx = navStack.findIndex((it) => it.doctype === dt && it.name === nm);
                    const nextStack = existingIdx !== -1
                        ? navStack.slice(0, existingIdx)
                        : navStack.concat([{ doctype: 'Tax Invoice', name: d.invoice_no, label: '税局发票' }]);
                    self.open_doc_in_drawer(dt, nm, nextStack);
                });

                $drawer.on('click.wsContent', '.tax-drawer-generate-rr', function () {
                    const targetNo = $(this).attr('data-inv') || d.invoice_no;
                    ws.close();
                    self.launch_settlement_from_tax_invoices([targetNo]);
                });

                $drawer.on('click.wsContent', '.tax-drawer-open-pi', function () {
                    const piName = $(this).attr('data-pi');
                    const nextStack = navStack.concat([{ doctype: 'Tax Invoice', name: d.invoice_no, label: '税局发票' }]);
                    self.open_doc_in_drawer('Purchase Invoice', piName, nextStack);
                });

                $drawer.on('click.wsContent', '.tax-drawer-copy', () => {
                    const summary = `发票号码: ${d.invoice_no}\n开票日期: ${d.issue_date || '-'}\n销售方: ${d.seller_name || '-'}\n应付合计: ${taxFmtMoney(d.payable_total)}`;
                    frappe.utils.copy_to_clipboard(summary);
                    frappe.show_alert({ message: __('已复制发票核心信息'), indicator: 'green' });
                });

                $drawer.on('click.wsContent', '.tax-drawer-rematch', () => {
                    self.rematch_invoice(d.invoice_no, () => self.open_tax_invoice_drawer(d.invoice_no, navStack));
                });

                $drawer.on('click.wsContent', '.tax-drawer-unlink-offset', function () {
                    const $btn = $(this);
                    if ($btn.prop('disabled')) return;
                    frappe.confirm(__('确定解除红冲对冲关联？解除后双方将恢复为待录入。'), () => {
                        $btn.prop('disabled', true);
                        frappe.call({
                            method: TAX_INV_API.unlink_offset,
                            args: { invoice_no: d.invoice_no },
                            callback: () => {
                                $btn.prop('disabled', false);
                                frappe.show_alert({ message: __('已解除对冲关联'), indicator: 'blue' });
                                self.load_data();
                                self.open_tax_invoice_drawer(d.invoice_no, navStack);
                            },
                            error: (err) => {
                                $btn.prop('disabled', false);
                                frappe.msgprint((err && err.message) || __('解除对冲关联失败，请重试'));
                            },
                        });
                    });
                });

                $drawer.on('click.wsContent', '.tax-drawer-red-reconcile', function () {
                    const $btn = $(this);
                    if ($btn.prop('disabled')) return;
                    $btn.prop('disabled', true);
                    frappe.call({
                        method: TAX_INV_API.reconcile_red,
                        callback: () => {
                            $btn.prop('disabled', false);
                            frappe.show_alert({ message: __('红冲对冲检测完成'), indicator: 'green' });
                            self.load_data();
                            self.open_tax_invoice_drawer(d.invoice_no, navStack);
                        },
                        error: (err) => {
                            $btn.prop('disabled', false);
                            frappe.msgprint((err && err.message) || __('红冲对冲检测失败，请重试'));
                        },
                    });
                });

                $drawer.on('click.wsContent', '.tax-drawer-restore', function () {
                    const $btn = $(this);
                    if ($btn.prop('disabled')) return;
                    frappe.confirm(__('确定将此发票恢复为待录入并重新匹配采购发票？'), () => {
                        $btn.prop('disabled', true);
                        frappe.call({
                            method: TAX_INV_API.restore,
                            args: { invoice_no: d.invoice_no },
                            callback: () => {
                                $btn.prop('disabled', false);
                                frappe.show_alert({ message: __('已恢复为待录入'), indicator: 'green' });
                                self.load_data();
                                self.open_tax_invoice_drawer(d.invoice_no, navStack);
                            },
                            error: (err) => {
                                $btn.prop('disabled', false);
                                frappe.msgprint((err && err.message) || __('恢复发票失败，请重试'));
                            },
                        });
                    });
                });

                $drawer.on('click.wsContent', '.tax-drawer-abandon', () => {
                    self.open_abandon_dialog(d.invoice_no, () => self.open_tax_invoice_drawer(d.invoice_no, navStack));
                });

                $drawer.on('click.wsContent', '.tax-drawer-archive-invalid', () => {
                    self.open_delete_invalid_buyer_invoice_dialog(d, () => ws.close());
                });
            },
            error: (err) => {
                if (!ws.isCurrentSeq(reqSeq)) return;
                ws.update({
                    loading: false,
                    bodyHtml: `<div class="text-danger p-4">${esc((err && err.message) || __('加载税局发票详情失败，请重试'))}</div>`,
                });
            },
        });
    }

    rematch_invoice(invoiceNo, onDone) {
        const self = this;
        if (this._rematching) return;
        this._rematching = true;
        frappe.call({
            method: TAX_INV_API.rematch,
            args: { invoice_no: invoiceNo },
            callback: () => {
                self._rematching = false;
                frappe.show_alert({ message: __('匹配状态已刷新'), indicator: 'blue' });
                self.load_data();
                if (typeof onDone === 'function') onDone();
            },
            error: (err) => {
                self._rematching = false;
                frappe.msgprint((err && err.message) || __('重新匹配失败，请重试'));
            },
        });
    }

    can_delete_invalid_buyer_invoice(inv) {
        return Boolean(
            this.permissions.can_delete_invalid_buyer
            && (inv.parse_warning || '').includes('【购买方错误】')
        );
    }

    open_delete_invalid_buyer_invoice_dialog(inv, onDone) {
        const self = this;
        frappe.prompt([
            {
                label: __('确认发票号码'),
                fieldname: 'confirmed_invoice_no',
                fieldtype: 'Data',
                reqd: 1,
                description: __('请输入 ') + inv.invoice_no,
            },
            {
                label: __('归档原因'),
                fieldname: 'deletion_reason',
                fieldtype: 'Small Text',
                reqd: 1,
                default: __('购买方不属于当前主体，归档错误导入记录'),
            },
        ], (values) => {
            if ((values.confirmed_invoice_no || '').trim() !== inv.invoice_no) {
                frappe.msgprint({ title: __('未归档'), indicator: 'red', message: __('确认发票号码不一致。') });
                return;
            }
            frappe.confirm(
                __('将归档此购买方异常发票并保留原件审计日志。确认继续？'),
                () => {
                    frappe.call({
                        method: TAX_INV_API.delete_invalid_buyer,
                        args: {
                            invoice_no: inv.invoice_no,
                            confirmed_invoice_no: values.confirmed_invoice_no,
                            deletion_reason: values.deletion_reason,
                        },
                        callback: (r) => {
                            if (r.message && r.message.ok) {
                                frappe.show_alert({ message: __('购买方异常发票已归档'), indicator: 'green' });
                                self.load_data();
                                if (typeof onDone === 'function') onDone();
                            }
                        },
                        error: (err) => {
                            frappe.msgprint((err && err.message) || __('归档异常发票失败，请重试'));
                        },
                    });
                }
            );
        }, __('归档购买方异常发票'), __('确认归档'));
    }

    open_abandon_dialog(invoiceNo, onDone) {
        const self = this;
        frappe.prompt([
            {
                label: __('废弃原因'),
                fieldname: 'reason',
                fieldtype: 'Select',
                options: '开错发票\n不属于本公司\n重复发票\n已红冲/无需录入\n其他',
                reqd: 1,
                default: '开错发票',
            },
            {
                label: __('补充说明'),
                fieldname: 'note',
                fieldtype: 'Small Text',
            },
        ], (values) => {
            frappe.call({
                method: TAX_INV_API.abandon,
                args: { invoice_no: invoiceNo, reason: values.reason, note: values.note },
                callback: (r) => {
                    if (r.message && r.message.ok) {
                        frappe.show_alert({ message: __('发票已标记废弃'), indicator: 'orange' });
                        self.load_data();
                        if (typeof onDone === 'function') onDone();
                    }
                },
                error: (err) => {
                    frappe.msgprint((err && err.message) || __('标记废弃失败，请重试'));
                },
            });
        }, __('标记发票已废弃'), __('确认废弃'));
    }

    async execute_batch_upload(files) {
        const fileList = Array.from(files || []).filter((f) => /\.(pdf|zip|xml|ofd)$/i.test(f.name || ''));
        if (!fileList.length) {
            frappe.show_alert({ message: __('请选择 PDF、ZIP、XML 或 OFD 格式发票文件'), indicator: 'orange' });
            return;
        }
        if (this._uploading) return;
        this._uploading = true;

        const self = this;
        const $btnUpload = this.$wrapper.find('#btn-upload');
        const $strip = this.$wrapper.find('#tax-inline-upload-strip');
        const $bar = this.$wrapper.find('#upload-bar');
        const $step = this.$wrapper.find('#upload-step-text');
        const $pct = this.$wrapper.find('#upload-pct-text');
        const $closeBtn = this.$wrapper.find('#tax-upload-strip-close');
        const $results = this.$wrapper.find('#tax-upload-results');

        $btnUpload.prop('disabled', true).text('导入中...');
        $strip
            .removeClass('tax-hidden is-done-ok is-done-warn is-done-err');
        $closeBtn.addClass('tax-hidden');
        $results.addClass('tax-hidden').empty();
        $bar.removeClass('tax-hidden').attr('value', 0);
        $pct.text('0%');
        $step.text(`正在准备导入 ${fileList.length} 个文件...`);
        this.sync_scrollbars();

        let successCount = 0;
        let duplicateCount = 0;
        let reviewCount = 0;
        let failCount = 0;
        const resultSummaries = [];

        try {
            for (let i = 0; i < fileList.length; i += 1) {
                const file = fileList[i];
                const currentPct = Math.round(((i + 1) / fileList.length) * 100);
                $step.text(`正在导入 (${i + 1}/${fileList.length}): ${file.name}`);
                $bar.attr('value', currentPct);
                $pct.text(`${currentPct}%`);

                const formData = new FormData();
                formData.append('file', file, file.name);

                try {
                    const res = await new Promise((resolve, reject) => {
                        $.ajax({
                            url: TAX_INV_API.upload,
                            type: 'POST',
                            data: formData,
                            processData: false,
                            contentType: false,
                            headers: { 'X-Frappe-CSRF-Token': frappe.csrf_token },
                            success: resolve,
                            error: (xhr) => {
                                let msg = '网络或服务端错误';
                                try {
                                    const j = JSON.parse(xhr.responseText);
                                    if (j.exception) msg = j.exception;
                                } catch (e) { /* ignore */ }
                                reject(new Error(msg));
                            },
                        });
                    });

                    const msgData = res.message || {};
                    if (msgData.ok) {
                        const c = msgData.created_count || 0;
                        const d = msgData.duplicate_count || 0;
                        const r = msgData.review_count || 0;
                        successCount += c;
                        duplicateCount += d;
                        reviewCount += r;
                        resultSummaries.push({ file: file.name, ok: true, msg: `新增 ${c} 张，略过 ${d} 张，待复核 ${r} 张` });
                    } else {
                        failCount += 1;
                        resultSummaries.push({
                            file: file.name,
                            ok: false,
                            msg: msgData.current_message || msgData.error || '未识别到有效发票',
                            error_log: msgData.error_log,
                        });
                    }
                } catch (err) {
                    failCount += 1;
                    resultSummaries.push({ file: file.name, ok: false, msg: err.message || '上传失败' });
                }
            }
        } finally {
            this._uploading = false;
            $btnUpload.prop('disabled', false).text('上传发票');
            self.load_data();
        }

        const stateCls = (failCount > 0 && successCount === 0 && duplicateCount === 0)
            ? 'is-done-err'
            : ((failCount > 0 || reviewCount > 0) ? 'is-done-warn' : 'is-done-ok');
        const summaryText = failCount === 0
            ? `导入完成：共处理 ${fileList.length} 个文件 · 新增 ${successCount} 张 · 略过 ${duplicateCount} 张 · 待复核 ${reviewCount} 张`
            : `导入完成（含异常）：共处理 ${fileList.length} 个文件 · 新增 ${successCount} 张 · 略过 ${duplicateCount} 张 · 待复核 ${reviewCount} 张 · 失败 ${failCount} 个`;

        const esc = frappe.utils.escape_html;
        const detailsHtml = resultSummaries.map((s) => (
            s.ok
                ? `<div class="tax-result-card-ok"><span class="tax-result-file">${esc(s.file)}</span><span class="tax-result-msg">${esc(s.msg)}</span></div>`
                : `<div class="tax-result-card-err"><span class="tax-result-file">${esc(s.file)}</span><span class="tax-result-msg">${esc(s.msg)}</span>${s.error_log ? `<pre class="tax-result-err-log">${esc(s.error_log)}</pre>` : ''}</div>`
        )).join('');

        $strip.removeClass('tax-hidden').addClass(stateCls);
        $step.text(summaryText);
        $bar.attr('value', 100);
        $pct.text(`${fileList.length}/${fileList.length}`);
        $closeBtn.removeClass('tax-hidden');
        $results.html(detailsHtml).removeClass('tax-hidden');
        this.sync_scrollbars();
    }

    open_settings_dialog() {
        const self = this;
        const esc = frappe.utils.escape_html;
        frappe.call({
            method: TAX_INV_API.get_settings,
            callback: (r) => {
                const s = r.message || {};
                const companyCount = Array.isArray(s.company_mappings) ? s.company_mappings.length : 0;
                const fuelRows = Array.isArray(s.fuel_mappings) ? s.fuel_mappings : [];
                const activeFuelLabels = fuelRows
                    .filter((row) => cint(row.enabled))
                    .map((row) => `${esc(row.fuel_grade || '')}#${esc(row.fuel_type || '')} -> ${esc(row.item_code || '')}${row.item_name ? ` (${esc(row.item_name)})` : ''}`);
                const fuelSummaryHtml = activeFuelLabels.length
                    ? activeFuelLabels.join('；')
                    : '尚未配置任何汽油/柴油油号映射';

                const dlg = new frappe.ui.Dialog({
                    title: __('税局发票设置'),
                    static: true,
                    fields: [
                        {
                            label: __('启用原始 PDF 留存审计提示（不删除原件）'),
                            fieldname: 'auto_cleanup_enabled',
                            fieldtype: 'Check',
                            default: cint(s.auto_cleanup_enabled),
                        },
                        {
                            label: __('原始 PDF 法定留存天数（仅记录策略）'),
                            fieldname: 'pdf_retention_days',
                            fieldtype: 'Int',
                            default: cint(s.pdf_retention_days || 730),
                        },
                        {
                            label: __('留存基准日期'),
                            fieldname: 'cleanup_reference',
                            fieldtype: 'Select',
                            options: '发票日期\n创建日期',
                            default: s.cleanup_reference || '发票日期',
                        },
                        {
                            label: __('允许在缺少 XML 时使用 PDF 降级解析'),
                            fieldname: 'pdf_parser_enabled',
                            fieldtype: 'Check',
                            default: s.pdf_parser_enabled === undefined ? 1 : cint(s.pdf_parser_enabled),
                        },
                        {
                            label: __('单批次最大文件数限制'),
                            fieldname: 'max_files_per_batch',
                            fieldtype: 'Int',
                            default: cint(s.max_files_per_batch || 200),
                        },
                        {
                            fieldtype: 'HTML',
                            fieldname: 'mapping_summary_html',
                            options: `
                                <div class="tax-settings-summary-box">
                                    <div class="tax-settings-summary-row">
                                        <span>购买方公司识别规则：<strong>${companyCount} 条</strong></span>
                                        <span>成品油油号物料映射：<strong>${fuelRows.length} 条</strong></span>
                                    </div>
                                    <div class="tax-settings-summary-detail">${fuelSummaryHtml}</div>
                                    <div class="tax-settings-summary-actions">
                                        <button type="button" class="btn btn-sm btn-primary" id="btn-open-full-tax-settings">前往完整设置表单（配置公司规则与汽油/柴油油号物料）</button>
                                    </div>
                                </div>
                            `,
                        },
                        {
                            fieldtype: 'HTML',
                            fieldname: 'cleanup_html',
                            options: `
                                <div class="tax-cleanup-panel">
                                    <button type="button" class="btn btn-sm btn-default" id="btn-run-cleanup-now">执行留存审计检查</button>
                                    <div class="tax-cleanup-note">原始 PDF 凭证受永久留存保护。</div>
                                </div>
                            `,
                        },
                    ],
                    primary_action_label: __('保存留存设置'),
                    secondary_action_label: __('取消'),
                    primary_action: (values) => {
                        const $btn = dlg.get_primary_btn && dlg.get_primary_btn();
                        $btn && $btn.prop('disabled', true);
                        frappe.call({
                            method: TAX_INV_API.save_settings,
                            args: { settings_data: values },
                            callback: () => {
                                $btn && $btn.prop('disabled', false);
                                frappe.show_alert({ message: __('设置已保存'), indicator: 'green' });
                                dlg.hide();
                            },
                            error: (err) => {
                                $btn && $btn.prop('disabled', false);
                                frappe.msgprint((err && err.message) || __('保存设置失败，请重试'));
                            },
                        });
                    },
                });

                dlg.$wrapper.find('#btn-open-full-tax-settings').on('click', () => {
                    dlg.hide();
                    frappe.set_route('Form', 'Tax Invoice Settings');
                });

                dlg.$wrapper.find('#btn-run-cleanup-now').on('click', function () {
                    const $cleanupBtn = $(this);
                    if ($cleanupBtn.prop('disabled')) return;
                    frappe.confirm(__('确认执行原始 PDF 留存审计检查？'), () => {
                        $cleanupBtn.prop('disabled', true);
                        frappe.call({
                            method: TAX_INV_API.run_cleanup,
                            callback: (res) => {
                                $cleanupBtn.prop('disabled', false);
                                frappe.msgprint({
                                    title: __('审计检查结果'),
                                    indicator: 'blue',
                                    message: (res.message && res.message.message) || __('检查完成'),
                                });
                                self.load_data();
                            },
                            error: (err) => {
                                $cleanupBtn.prop('disabled', false);
                                frappe.msgprint((err && err.message) || __('留存审计检查失败，请重试'));
                            },
                        });
                    });
                });

                dlg.show();
            },
            error: (err) => {
                frappe.msgprint((err && err.message) || __('读取设置失败，请重试'));
            },
        });
    }

    get_batch_failure_reason(batch) {
        const errorLog = batch.error_log || '';
        if (!batch.failed_count) return '-';
        if (/\[Tax Invoice,[^\]]+\]:\s*issue_date/.test(errorLog)) {
            return `缺少开票日期（${batch.failed_count} 张）`;
        }
        const firstError = errorLog.split('\n').find((line) => line.includes('解析失败') || line.includes('处理异常'));
        return firstError ? firstError.replace(/^发票\s+/, '') : '请查看批次错误日志';
    }

    open_batch_history_dialog() {
        const esc = frappe.utils.escape_html;
        frappe.call({
            method: TAX_INV_API.batches,
            callback: (r) => {
                const batches = r.message || [];
                const dlg = new frappe.ui.Dialog({
                    title: __('最近导入批次记录'),
                    size: 'large',
                    static: true,
                    secondary_action_label: __('关闭'),
                    secondary_action: () => dlg.hide(),
                });
                const rowsHtml = batches.length ? batches.map((b) => {
                    const statusCls = b.batch_status === '已完成'
                        ? 'ashan-status-green'
                        : (b.batch_status === '失败' ? 'ashan-status-red' : 'ashan-status-amber');
                    return `
                        <tr>
                            <td><strong>${esc(b.name)}</strong></td>
                            <td>${esc(b.source_filename || '-')}</td>
                            <td>${esc(b.uploaded_by || '-')}</td>
                            <td class="ashan-cell-center"><span class="ashan-status-badge ${statusCls}">${esc(b.batch_status)}</span></td>
                            <td class="ashan-money-cell tax-count-created">${cint(b.created_count)}</td>
                            <td class="ashan-money-cell tax-count-duplicate">${cint(b.duplicate_count)}</td>
                            <td class="ashan-money-cell tax-count-review">${cint(b.review_count)}</td>
                            <td class="ashan-money-cell tax-count-failed">${cint(b.failed_count)}</td>
                            <td><span class="tax-import-failure-reason">${esc(this.get_batch_failure_reason(b))}</span></td>
                            <td class="tax-batch-msg">${esc(b.current_message || '-')}</td>
                        </tr>
                    `;
                }).join('') : '<tr><td colspan="10" class="ashan-empty-cell">暂无批次记录</td></tr>';

                dlg.$wrapper.find('.modal-body').html(`
                    <div class="ashan-table-wrapper tax-batch-history-table-wrap">
                        <table class="ashan-data-table">
                            <thead>
                                <tr>
                                    <th>批次编号</th>
                                    <th>文件名</th>
                                    <th>上传人</th>
                                    <th class="ashan-cell-center">状态</th>
                                    <th class="ashan-th-right">新增</th>
                                    <th class="ashan-th-right">略过</th>
                                    <th class="ashan-th-right">复核</th>
                                    <th class="ashan-th-right">失败</th>
                                    <th>失败原因</th>
                                    <th>处理信息</th>
                                </tr>
                            </thead>
                            <tbody>${rowsHtml}</tbody>
                        </table>
                    </div>
                `);
                dlg.show();
                if (window.AshanUI && typeof AshanUI.bindHoverTooltip === 'function') {
                    AshanUI.bindHoverTooltip(dlg.$wrapper);
                }
            },
            error: (err) => {
                frappe.msgprint((err && err.message) || __('读取导入批次记录失败，请重试'));
            },
        });
    }
}
