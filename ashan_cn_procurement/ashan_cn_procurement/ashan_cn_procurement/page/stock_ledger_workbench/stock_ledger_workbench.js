// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.pages['stock-ledger-workbench'].on_page_load = function (wrapper) {
    frappe.ui.make_app_page({
        parent: wrapper,
        title: __('库存收发流水台账'),
        single_column: true,
    });

    // 页面实例初始化
    wrapper.stock_ledger_wb = new StockLedgerWorkbench(wrapper);
};

frappe.pages['stock-ledger-workbench'].on_page_show = function (wrapper) {
    if (wrapper.stock_ledger_wb) {
        wrapper.stock_ledger_wb.on_show();
    }
};

frappe.pages['stock-ledger-workbench'].on_page_hide = function (wrapper) {
    if (wrapper.stock_ledger_wb) {
        wrapper.stock_ledger_wb.destroy();
    }
};

class StockLedgerWorkbench {
    constructor(wrapper) {
        this.wrapper = wrapper;
        this.page = wrapper.page;
        this.$body = $(wrapper).find('.layout-main-section');

        // 初始状态：默认纯数量核算（仓储视角）
        this.display_mode = 'qty'; // 'qty' | 'amount'
        this.period_preset = 'this_month';
        this.custom_range_open = false;

        this.filters = {
            company: '',
            from_date: '',
            to_date: '',
            warehouse: '全部仓库',
            item_group: '全部物料类型',
            search_text: '',
            show_zero_stock: 0,
        };

        // 弹窗内部专属核算上下文与状态
        this.modal_context = {
            item_code: null,
            item_name: null,
            from_date: '',
            to_date: '',
            warehouse: '全部仓库',
            movements: [],
            item_info: {},
        };

        this.meta = {
            companies: [],
            warehouses: [],
            item_groups: [],
            can_view_amount: false,
            mask_stock_amount: true,
        };

        this.summary_data = { items: [], groups: [], kpis: {}, count: 0 };
        this.collapsed_groups = new Set();
        this.available_warehouses = [];
        this._searchTimeout = null;

        this.init();
    }

    destroy() {
        if (this._searchTimeout) {
            clearTimeout(this._searchTimeout);
            this._searchTimeout = null;
        }
        $(document).off('.stock_ledger');
        $(window).off('.stock_ledger');
        if (this.$body) {
            this.$body.find('.sl-table-scroll-container').off('.stock_ledger');
            this.$body.off('.stock_ledger');
        }
        this.close_detail_modal();
    }

    init() {
        this.init_default_dates();
        this.build_shell();
        this.load_meta_filters().then(() => {
            this.fetch_data();
        });
    }

    on_show() {
        this.bind_events();
        this.bind_scroll_hints();
        this.adjust_table_height();
        this.sync_freeze_offsets();
    }

    // ============================================================
    // 期间模型：单一口径 from/to 为唯一事实来源，预设与步进只负责改它
    // ============================================================
    init_default_dates() {
        const r = this.resolve_period('this_month');
        this.filters.from_date = r.from;
        this.filters.to_date = r.to;
    }

    month_label(date_str) {
        if (!date_str) return '-';
        const y = date_str.slice(0, 4);
        const m = parseInt(date_str.slice(5, 7), 10);
        return `${y}年${m}月`;
    }

    month_first_day(date_str) {
        return `${String(date_str).slice(0, 7)}-01`;
    }

    month_last_day(date_str) {
        // 月末 = 下月首日 - 1 天。禁止使用 frappe.datetime.month_end()：
        // v16 的 month_end() 是零参函数，会忽略传入日期并返回"今天所在月"的月末。
        const next_first = frappe.datetime.add_months(this.month_first_day(date_str), 1);
        return frappe.datetime.add_days(next_first, -1);
    }

    resolve_period(preset, anchor_date) {
        const today = frappe.datetime.get_today();
        // 'month' 的锚点必须是"当前已选期间"，否则步进后标签会退回本月
        const anchor = anchor_date || (preset === 'month' ? (this.filters.from_date || today) : today);

        if (preset === 'month') {
            const from = this.month_first_day(anchor);
            const last = this.month_last_day(anchor);
            const is_current = last >= today;
            return {
                from,
                to: is_current ? today : last,
                label: this.month_label(from) + (is_current ? ' · 至今' : ''),
            };
        }
        if (preset === 'this_month') {
            return this.resolve_period('month', today);
        }
        if (preset === 'last_month') {
            const prev = frappe.datetime.add_months(frappe.datetime.month_start(), -1);
            return this.resolve_period('month', prev);
        }
        if (preset === 'this_quarter') {
            const from = frappe.datetime.quarter_start();
            const q = Math.floor(parseInt(from.slice(5, 7), 10) / 3) + 1;
            return { from, to: today, label: `${from.slice(0, 4)}年第${q}季度` };
        }
        if (preset === 'this_year') {
            const from = frappe.datetime.year_start();
            return { from, to: today, label: `${from.slice(0, 4)}年` };
        }
        if (preset === 'last_30_days') {
            return { from: frappe.datetime.add_days(today, -30), to: today, label: '近 30 天' };
        }
        return {
            from: this.filters.from_date || today,
            to: this.filters.to_date || today,
            label: `${this.filters.from_date || '-'} ~ ${this.filters.to_date || '-'}`,
        };
    }

    format_money(val) {
        if (window.AshanUI && typeof window.AshanUI.formatMoney === 'function') {
            return window.AshanUI.formatMoney(val);
        }
        const num = parseFloat(val) || 0.0;
        return '¥ ' + num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    format_num(val) {
        const num = parseFloat(val) || 0.0;
        return num.toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
    }

    // 统一零值表达：一律输出浅灰 "-"，不再混用 0.00 与 "-"
    cell_qty(val, direction) {
        const n = parseFloat(val) || 0.0;
        if (Math.abs(n) < 0.005) return '<span class="sl-zero">-</span>';
        if (direction === 'in') return `<span class="sl-val-in">+${this.format_num(Math.abs(n))}</span>`;
        if (direction === 'out') return `<span class="sl-val-out">-${this.format_num(Math.abs(n))}</span>`;
        if (direction === 'balance') return `<span class="sl-val-closing">${this.format_num(n)}</span>`;
        return this.format_num(n);
    }

    cell_money(val, direction) {
        const n = parseFloat(val) || 0.0;
        if (Math.abs(n) < 0.005) return '<span class="sl-zero">-</span>';
        const text = `¥${this.format_num(Math.abs(n))}`;
        if (direction === 'in') return `<span class="sl-money-val sl-val-in">${text}</span>`;
        if (direction === 'out') return `<span class="sl-money-val sl-val-out">${text}</span>`;
        if (direction === 'balance') return `<span class="sl-money-val sl-val-closing">${text}</span>`;
        return `<span class="sl-money-val">${text}</span>`;
    }

    // ============================================================
    // 页面骨架：KPI 行 -> 期间行 -> 维度筛选行 -> 功能行 -> 表格
    // ============================================================
    build_shell() {
        this.$body.empty();

        const html = `
            <div class="stock-ledger-page-container">
                <!-- KPI 指标行 -->
                <div class="ashan-kpi-grid sl-kpi-grid">
                    <div class="ashan-kpi-card">
                        <div class="ashan-kpi-label">在册物料</div>
                        <div class="ashan-kpi-val sl-kpi-v-sku">-</div>
                        <div class="ashan-kpi-sub sl-kpi-v-sku-sub">当前筛选口径</div>
                    </div>
                    <div class="ashan-kpi-card">
                        <div class="ashan-kpi-label">本期入库</div>
                        <div class="ashan-kpi-val sl-kpi-v-in">-</div>
                        <div class="ashan-kpi-sub sl-kpi-v-in-sub">有入库发生的物料</div>
                    </div>
                    <div class="ashan-kpi-card">
                        <div class="ashan-kpi-label">本期出库</div>
                        <div class="ashan-kpi-val sl-kpi-v-out">-</div>
                        <div class="ashan-kpi-sub sl-kpi-v-out-sub">有出库发生的物料</div>
                    </div>
                    <div class="ashan-kpi-card">
                        <div class="ashan-kpi-label">期末零库存</div>
                        <div class="ashan-kpi-val sl-kpi-v-zero">-</div>
                        <div class="ashan-kpi-sub sl-kpi-v-zero-sub">结存为 0 的物料</div>
                    </div>
                </div>

                <!-- 期间行：步进器 + 快捷胶囊 + 自定义区间 -->
                <div class="picker-filter-bar sl-period-bar">
                    <div class="sl-bar-left">
                        <div class="sl-period-stepper">
                            <button type="button" class="sl-step-btn sl-step-prev" title="上一期间">‹</button>
                            <span class="sl-period-label">-</span>
                            <button type="button" class="sl-step-btn sl-step-next" title="下一期间">›</button>
                        </div>
                        <div class="ashan-segmented-control sl-preset-seg">
                            <button type="button" class="ashan-segment-btn" data-preset="this_month">本月</button>
                            <button type="button" class="ashan-segment-btn" data-preset="last_month">上月</button>
                            <button type="button" class="ashan-segment-btn" data-preset="this_quarter">本季</button>
                            <button type="button" class="ashan-segment-btn" data-preset="this_year">今年</button>
                            <button type="button" class="ashan-segment-btn" data-preset="last_30_days">近30天</button>
                        </div>
                    </div>
                    <div class="sl-bar-right">
                        <div class="sl-custom-range">
                            <input type="date" class="sl-filter-input sl-input-from-date">
                            <span class="sl-date-separator">至</span>
                            <input type="date" class="sl-filter-input sl-input-to-date">
                        </div>
                        <button type="button" class="sl-btn sl-btn-outline sl-toggle-custom-btn">自定义</button>
                        <button type="button" class="sl-btn sl-btn-primary sl-query-btn">查询</button>
                    </div>
                </div>

                <!-- 维度筛选行 -->
                <div class="picker-filter-bar sl-filter-bar">
                    <div class="sl-bar-left">
                        <div class="sl-field">
                            <span class="sl-field-label">公司</span>
                            <select class="sl-filter-select sl-select-company"></select>
                        </div>
                        <div class="sl-field">
                            <span class="sl-field-label">仓库</span>
                            <select class="sl-filter-select sl-select-warehouse">
                                <option value="全部仓库">全部仓库</option>
                            </select>
                        </div>
                        <div class="sl-field">
                            <span class="sl-field-label">物料类型</span>
                            <select class="sl-filter-select sl-select-group">
                                <option value="全部物料类型">全部物料类型</option>
                            </select>
                        </div>
                        <div class="sl-field sl-field-search">
                            <span class="sl-field-label">关键字</span>
                            <input type="text" class="sl-filter-input sl-input-search" placeholder="物料编码 / 名称 / 规格">
                        </div>
                        <label class="sl-checkbox-label">
                            <input type="checkbox" class="sl-checkbox sl-check-zero-stock">
                            <span>含零库存</span>
                        </label>
                    </div>
                    <div class="sl-bar-right">
                        <button type="button" class="sl-btn sl-btn-outline sl-refresh-btn" title="按当前筛选重新汇总">刷新</button>
                    </div>
                </div>

                <!-- 功能行 -->
                <div class="picker-action-bar sl-action-bar">
                    <div class="sl-bar-left">
                        <div class="ashan-segmented-control sl-mode-seg">
                            <button type="button" class="ashan-segment-btn active" data-mode="qty" title="仅核算实物收发数量">实物数量</button>
                            <button type="button" class="ashan-segment-btn ashan-hidden" data-mode="amount" title="核算加权均价与金额">含金额</button>
                        </div>
                        <span class="sl-data-summary">正在加载…</span>
                    </div>
                    <div class="sl-bar-right">
                        <button type="button" class="sl-tb-btn sl-expand-all-btn">全部展开</button>
                        <button type="button" class="sl-tb-btn sl-collapse-all-btn">全部折叠</button>
                        <button type="button" class="sl-btn sl-btn-primary sl-export-btn" title="导出当前口径表格">导出</button>
                    </div>
                </div>

                <!-- 数据表格卡片 -->
                <div class="sl-table-wrapper">
                    <div class="sl-table-scroll-container">
                        <div class="sl-table-mount-point">
                            <div class="sl-loading-state">
                                <div class="sl-spinner"></div>
                                <div>正在加载库存核算数据…</div>
                            </div>
                        </div>
                    </div>
                </div>

                <!-- 四柱口径说明行 -->
                <div class="sl-ledger-identity"></div>

                <!-- 物料出入库全景穿透模态弹窗 -->
                <div class="sl-modal-backdrop"></div>
                <div class="sl-modal-wrapper">
                    <div class="sl-modal-dialog">
                        <div class="sl-modal-header">
                            <div class="sl-modal-title-group">
                                <div class="sl-modal-header-top">
                                    <span class="sl-modal-tag-badge">物料全景流水穿透</span>
                                    <h3 class="sl-modal-title">物料出入库全景流水</h3>
                                </div>
                                <p class="sl-modal-sub">正在加载物料规格与仓库档案...</p>
                            </div>
                            <button type="button" class="sl-modal-close-btn" title="关闭弹窗 (Esc)">✕</button>
                        </div>

                        <!-- 弹窗内置期间与条件快捷切换栏 -->
                        <div class="sl-modal-filter-strip">
                            <div class="sl-modal-filter-left">
                                <span class="sl-modal-filter-lbl">核算期间:</span>
                                <div class="sl-date-presets sl-modal-presets">
                                    <button type="button" class="sl-preset-pill active" data-mpreset="this_month">本月至今</button>
                                    <button type="button" class="sl-preset-pill" data-mpreset="last_3_months">近3月</button>
                                    <button type="button" class="sl-preset-pill" data-mpreset="last_6_months">近半年</button>
                                    <button type="button" class="sl-preset-pill" data-mpreset="this_year">今年</button>
                                </div>
                                <div class="sl-modal-date-inputs">
                                    <input type="date" class="sl-filter-input sl-modal-from-date">
                                    <span class="sl-date-separator">至</span>
                                    <input type="date" class="sl-filter-input sl-modal-to-date">
                                </div>
                            </div>
                            <div class="sl-modal-filter-right">
                                <select class="sl-filter-select sl-modal-warehouse-select">
                                    <option value="全部仓库">全部仓库</option>
                                </select>
                                <button type="button" class="sl-btn sl-btn-primary sl-modal-refresh-btn">
                                    <span>查询</span>
                                </button>
                                <button type="button" class="sl-btn sl-btn-issue-action sl-modal-quick-issue-btn" title="为此物料快速创建出库单 (材料出库/领用)">
                                    <span>快捷出库</span>
                                </button>
                                <button type="button" class="sl-btn sl-btn-outline sl-modal-export-btn" title="导出此物料明细流水 CSV">
                                    <span>导出流水</span>
                                </button>
                            </div>
                        </div>

                        <!-- 4 维微型实物库存结转看板 -->
                        <div class="sl-modal-summary-strip">
                            <div class="sl-modal-kpi sl-kpi-opening">
                                <div class="sl-modal-kpi-label">期初结存 (上期结转)</div>
                                <div class="sl-modal-kpi-val sl-md-opening">0.00 件</div>
                                <div class="sl-modal-kpi-sub sl-md-opening-sub">期初实物库存</div>
                            </div>
                            <div class="sl-modal-kpi sl-kpi-in">
                                <div class="sl-modal-kpi-label">本期累计入库</div>
                                <div class="sl-modal-kpi-val sl-md-in">+0.00 件</div>
                                <div class="sl-modal-kpi-sub sl-md-in-sub">本期实物入库</div>
                            </div>
                            <div class="sl-modal-kpi sl-kpi-out">
                                <div class="sl-modal-kpi-label">本期累计出库</div>
                                <div class="sl-modal-kpi-val sl-md-out">-0.00 件</div>
                                <div class="sl-modal-kpi-sub sl-md-out-sub">本期实物出库</div>
                            </div>
                            <div class="sl-modal-kpi sl-kpi-closing">
                                <div class="sl-modal-kpi-label">期末结存</div>
                                <div class="sl-modal-kpi-val sl-md-closing">0.00 件</div>
                                <div class="sl-modal-kpi-sub sl-md-closing-sub">当前实物现存</div>
                            </div>
                        </div>

                        <div class="sl-modal-body">
                            <div class="sl-modal-table-mount"></div>
                        </div>

                        <div class="sl-modal-footer">
                            <div class="sl-modal-footer-info">
                                <span class="sl-modal-record-count">暂无明细</span>
                            </div>
                            <div class="sl-modal-footer-actions">
                                <button type="button" class="sl-btn sl-btn-issue-action sl-modal-footer-issue-btn" title="为此物料快速发起出库并直接过账提交">
                                    <span>快捷出库</span>
                                </button>
                                <button type="button" class="sl-btn sl-btn-outline sl-modal-close-action-btn">
                                    <span>关闭</span>
                                </button>
                            </div>
                        </div>
                    </div>
                </div>
            </div>
        `;

        this.$body.html(html);
        const slCaps = (frappe.boot && frappe.boot.ashan_page_capabilities && frappe.boot.ashan_page_capabilities['stock-ledger-workbench']) || null;
        if (slCaps) {
            if (!slCaps.export) this.$body.find('.sl-export-btn, .sl-modal-export-btn').hide();
            if (!slCaps.create && !slCaps.write) this.$body.find('.sl-modal-quick-issue-btn, .sl-modal-footer-issue-btn').hide();
        }
        this.render_period_label();
        this.bind_events();
    }

    bind_global_listeners() {
        const me = this;
        $(document).off('keydown.stock_ledger').on('keydown.stock_ledger', function (e) {
            if (e.key === 'Escape') me.close_detail_modal();
        });

        // 视口变化：重算表格高度与冻结列偏移
        $(window).off('resize.stock_ledger').on('resize.stock_ledger', () => {
            me.adjust_table_height();
            me.sync_freeze_offsets();
        });
    }

    bind_events() {
        const me = this;
        if (this.$body) {
            this.$body.off('.stock_ledger');
        }

        // 1. 显示口径切换 (实物数量 vs 含金额)
        this.$body.on('click.stock_ledger', '.sl-mode-seg .ashan-segment-btn', function () {
            const mode = $(this).attr('data-mode');
            if (mode === 'amount' && !(me.meta && me.meta.can_view_amount === true)) {
                me.sync_amount_mode_ui();
                return;
            }
            if (mode === me.display_mode) return;
            me.$body.find('.sl-mode-seg .ashan-segment-btn').removeClass('active');
            $(this).addClass('active');
            me.display_mode = mode;
            me.render_summary_table(me.summary_data);
            me.render_kpi(me.summary_data);
        });

        // 2. 期间快捷胶囊
        this.$body.on('click.stock_ledger', '.sl-preset-seg .ashan-segment-btn', function () {
            const preset = $(this).attr('data-preset');
            me.apply_preset(preset);
        });

        // 3. 期间步进器（上一月 / 下一月）
        this.$body.on('click.stock_ledger', '.sl-step-prev', () => me.step_month(-1));
        this.$body.on('click.stock_ledger', '.sl-step-next', () => me.step_month(1));

        // 4. 自定义区间展开/收起
        this.$body.on('click.stock_ledger', '.sl-toggle-custom-btn', function () {
            me.custom_range_open = !me.custom_range_open;
            me.$body.find('.sl-period-bar').toggleClass('is-custom', me.custom_range_open);
            $(this).toggleClass('active', me.custom_range_open);
            if (me.custom_range_open) {
                me.$body.find('.sl-input-from-date').val(me.filters.from_date);
                me.$body.find('.sl-input-to-date').val(me.filters.to_date);
            }
        });

        // 5. 自定义日期变更
        this.$body.on('change.stock_ledger', '.sl-input-from-date, .sl-input-to-date', function () {
            const from = me.$body.find('.sl-input-from-date').val();
            const to = me.$body.find('.sl-input-to-date').val();
            if (!from || !to) return;
            if (from > to) {
                frappe.show_alert({ message: '起始日期不能晚于结束日期', indicator: 'orange' }, 4);
                return;
            }
            me.apply_period(from, to, 'custom');
        });

        // 6. 公司切换联动仓库
        this.$body.on('change.stock_ledger', '.sl-select-company', function () {
            me.filters.company = $(this).val();
            me.reload_warehouses_for_company();
        });

        // 7. 仓库 / 物料类型
        this.$body.on('change.stock_ledger', '.sl-select-warehouse', function () {
            me.filters.warehouse = $(this).val();
        });
        this.$body.on('change.stock_ledger', '.sl-select-group', function () {
            me.filters.item_group = $(this).val();
        });

        // 8. 关键字防抖与 Enter
        this.$body.on('input.stock_ledger', '.sl-input-search', function () {
            clearTimeout(me._searchTimeout);
            const val = $(this).val();
            me._searchTimeout = setTimeout(() => {
                me.filters.search_text = val;
                me.fetch_data();
            }, 320);
        });
        this.$body.on('keydown.stock_ledger', '.sl-input-search', function (e) {
            if (e.key === 'Enter') {
                clearTimeout(me._searchTimeout);
                me.filters.search_text = $(this).val();
                me.fetch_data();
            }
        });

        // 9. 零库存开关
        this.$body.on('change.stock_ledger', '.sl-check-zero-stock', function () {
            me.filters.show_zero_stock = $(this).is(':checked') ? 1 : 0;
            me.fetch_data();
        });

        // 10. 展开 / 折叠 / 查询 / 刷新 / 导出
        this.$body.on('click.stock_ledger', '.sl-expand-all-btn', () => me.expand_all_groups());
        this.$body.on('click.stock_ledger', '.sl-collapse-all-btn', () => me.collapse_all_groups());
        this.$body.on('click.stock_ledger', '.sl-query-btn, .sl-refresh-btn', () => me.fetch_data());
        this.$body.on('click.stock_ledger', '.sl-export-btn', () => me.export_table_data());

        // ============================================================
        // 弹窗内部交互
        // ============================================================
        this.$body.on('click.stock_ledger', '.sl-modal-presets .sl-preset-pill', function () {
            me.$body.find('.sl-modal-presets .sl-preset-pill').removeClass('active');
            $(this).addClass('active');
            me.apply_modal_date_preset($(this).attr('data-mpreset'));
        });

        this.$body.on('change.stock_ledger', '.sl-modal-from-date, .sl-modal-to-date', function () {
            me.$body.find('.sl-modal-presets .sl-preset-pill').removeClass('active');
            me.modal_context.from_date = me.$body.find('.sl-modal-from-date').val();
            me.modal_context.to_date = me.$body.find('.sl-modal-to-date').val();
        });

        this.$body.on('change.stock_ledger', '.sl-modal-warehouse-select', function () {
            me.modal_context.warehouse = $(this).val();
        });

        this.$body.on('click.stock_ledger', '.sl-modal-refresh-btn', () => me.fetch_modal_history());
        this.$body.on('click.stock_ledger', '.sl-modal-export-btn', () => me.export_modal_ledger_csv());

        this.$body.on('click.stock_ledger', '.sl-modal-quick-issue-btn, .sl-modal-footer-issue-btn', () => {
            const raw = me.modal_context.raw_data || {};
            const cl = raw.closing || {};
            const info = me.modal_context.item_info || {};
            me.open_quick_issue_dialog(
                me.modal_context.item_code,
                me.modal_context.item_name,
                me.modal_context.warehouse,
                cl.qty || 0,
                info.stock_uom || ''
            );
        });

        this.$body.on('click.stock_ledger', '.sl-modal-close-btn, .sl-modal-close-action-btn', () => me.close_detail_modal());

        // 凭证单号快速预览
        this.$body.on('click.stock_ledger', '.sl-trigger-voucher-preview', function (e) {
            e.preventDefault();
            e.stopPropagation();
            me.open_voucher_quick_dialog($(this).attr('data-vtype'), $(this).attr('data-vno'));
        });

        // 行点击穿透全景流水
        this.$body.on('click.stock_ledger', '.sl-item-row', function (e) {
            if ($(e.target).closest('.sl-trigger-quick-issue, .sl-btn-issue-action, .sl-row-action-btn').length) {
                return;
            }
            const code = $(this).attr('data-code');
            const name = $(this).attr('data-name');
            if (code) me.open_detail_modal(code, name);
        });

        // 显式点击物料编码 / 名称链接
        this.$body.on('click.stock_ledger', '.sl-trigger-modal', function (e) {
            e.preventDefault();
            e.stopPropagation();
            const code = $(this).attr('data-code') || $(this).closest('[data-code]').attr('data-code');
            const name = $(this).attr('data-name') || $(this).closest('[data-name]').attr('data-name');
            if (code) me.open_detail_modal(code, name);
        });

        // 行内快捷出库
        this.$body.on('click.stock_ledger', '.sl-trigger-quick-issue', function (e) {
            e.preventDefault();
            e.stopPropagation();
            me.open_quick_issue_dialog(
                $(this).attr('data-code'),
                $(this).attr('data-name'),
                $(this).attr('data-wh'),
                parseFloat($(this).attr('data-stock')) || 0,
                $(this).attr('data-uom') || ''
            );
        });

        this.bind_global_listeners();
    }

    // ============================================================
    // 期间应用
    // ============================================================
    apply_preset(preset) {
        const r = this.resolve_period(preset);
        this.custom_range_open = false;
        this.apply_period(r.from, r.to, preset);
    }

    step_month(delta) {
        const base = this.filters.from_date || frappe.datetime.month_start();
        const target = frappe.datetime.add_months(this.month_first_day(base), delta);
        const r = this.resolve_period('month', target);
        this.apply_period(r.from, r.to, 'month');
    }

    apply_period(from, to, preset) {
        this.filters.from_date = from;
        this.filters.to_date = to;
        this.period_preset = preset || 'custom';
        this.$body.find('.sl-input-from-date').val(from);
        this.$body.find('.sl-input-to-date').val(to);
        this.render_period_label();
        this.fetch_data();
    }

    render_period_label() {
        const r = this.resolve_period(this.period_preset);
        this.$body.find('.sl-period-label').text(r.label);
        this.$body.find('.sl-input-from-date').val(this.filters.from_date);
        this.$body.find('.sl-input-to-date').val(this.filters.to_date);

        // 下一期间到达本月即锁定，避免出现"未来月份无数据"的无效查询
        const this_month_first = frappe.datetime.month_start();
        const at_current = (this.filters.from_date || '') >= this_month_first;
        this.$body.find('.sl-step-next').prop('disabled', at_current);

        // 预设高亮完全由 from/to 反推，杜绝胶囊与日期输入不同步
        const presets = ['this_month', 'last_month', 'this_quarter', 'this_year', 'last_30_days'];
        let matched = '';
        presets.forEach((p) => {
            const rp = this.resolve_period(p);
            if (rp.from === this.filters.from_date && rp.to === this.filters.to_date) matched = p;
        });
        this.$body.find('.sl-preset-seg .ashan-segment-btn').each(function () {
            $(this).removeClass('active').toggleClass('active', $(this).attr('data-preset') === matched);
        });

        const show_custom = this.custom_range_open || (!matched && this.period_preset === 'custom');
        this.$body.find('.sl-period-bar').toggleClass('is-custom', show_custom);
        this.$body.find('.sl-toggle-custom-btn').toggleClass('active', show_custom);
    }

    apply_modal_date_preset(mpreset) {
        const today = frappe.datetime.get_today();
        let fromDate = today;
        let toDate = today;

        if (mpreset === 'this_month') {
            fromDate = frappe.datetime.month_start();
            toDate = today;
        } else if (mpreset === 'last_3_months') {
            fromDate = frappe.datetime.add_months(today, -3);
            toDate = today;
        } else if (mpreset === 'last_6_months') {
            fromDate = frappe.datetime.add_months(today, -6);
            toDate = today;
        } else if (mpreset === 'this_year') {
            fromDate = frappe.datetime.year_start();
            toDate = today;
        }

        this.modal_context.from_date = fromDate;
        this.modal_context.to_date = toDate;
        this.$body.find('.sl-modal-from-date').val(fromDate);
        this.$body.find('.sl-modal-to-date').val(toDate);
        this.fetch_modal_history();
    }

    // ============================================================
    // 视口高度与冻结列偏移（动态宽度：列宽百分比自适应，偏移按实测宽度计算）
    // ============================================================
    adjust_table_height() {
        const el = this.$body.find('.sl-table-scroll-container')[0];
        if (!el) return;
        const rect = el.getBoundingClientRect();
        const available = Math.floor(window.innerHeight - rect.top - 24);
        el.style.height = `${Math.max(320, available)}px`;
    }

    sync_freeze_offsets() {
        const table = this.$body.find('.sl-table-mount-point table')[0];
        if (!table || !table.tHead || !table.tHead.rows.length) return;
        const headCells = Array.from(table.tHead.rows[0].cells);
        if (!headCells.length) return;

        const widths = headCells.map((th) => th.getBoundingClientRect().width);
        const leftOffsets = new Array(headCells.length).fill(null);
        const rightOffsets = new Array(headCells.length).fill(null);

        let acc = 0;
        headCells.forEach((th, i) => {
            if (th.classList.contains('sl-fz-l')) {
                leftOffsets[i] = acc;
                acc += widths[i];
            }
        });
        acc = 0;
        for (let i = headCells.length - 1; i >= 0; i -= 1) {
            if (headCells[i].classList.contains('sl-fz-r')) {
                rightOffsets[i] = acc;
                acc += widths[i];
            }
        }

        let lastLeftIdx = -1;
        let firstRightIdx = -1;
        headCells.forEach((th, i) => {
            if (th.classList.contains('sl-fz-l')) lastLeftIdx = i;
            if (firstRightIdx === -1 && th.classList.contains('sl-fz-r')) firstRightIdx = i;
        });

        const apply = (rows) => {
            Array.from(rows || []).forEach((row) => {
                let col = 0;
                Array.from(row.cells || []).forEach((cell) => {
                    const span = cell.colSpan || 1;
                    const first = col;
                    const last = col + span - 1;
                    let frozen = false;
                    let edgeLeft = false;
                    let edgeRight = false;
                    if (leftOffsets[first] !== null && leftOffsets[first] !== undefined) {
                        cell.style.left = `${Math.round(leftOffsets[first])}px`;
                        cell.style.right = '';
                        frozen = true;
                        edgeLeft = last >= lastLeftIdx;
                    } else if (rightOffsets[last] !== null && rightOffsets[last] !== undefined) {
                        cell.style.right = `${Math.round(rightOffsets[last])}px`;
                        cell.style.left = '';
                        frozen = true;
                        edgeRight = first === firstRightIdx;
                    } else {
                        cell.style.left = '';
                        cell.style.right = '';
                    }
                    cell.classList.toggle('sl-fz-l-edge', edgeLeft);
                    cell.classList.toggle('sl-fz-r-edge', edgeRight);
                    if (frozen) {
                        cell.setAttribute('data-ashan-sticky-col', '1');
                    } else {
                        cell.removeAttribute('data-ashan-sticky-col');
                    }
                    col = last + 1;
                });
            });
        };

        apply(table.tHead.rows);
        Array.from(table.tBodies || []).forEach((tb) => apply(tb.rows));
        if (table.tFoot) apply(table.tFoot.rows);

        const sc = table.closest('.sl-table-scroll-container');
        if (sc) {
            const overflowing = sc.scrollWidth > sc.clientWidth + 1;
            sc.classList.toggle('is-overflow-x', overflowing);
            sc.classList.toggle('is-scrolled', sc.scrollLeft > 1);
        }
    }

    bind_scroll_hints() {
        const sc = this.$body.find('.sl-table-scroll-container')[0];
        if (!sc) return;
        $(sc).off('scroll.stock_ledger').on('scroll.stock_ledger', function () {
            sc.classList.toggle('is-scrolled', sc.scrollLeft > 1);
        });
        this.sync_freeze_offsets();
    }

    // ============================================================
    // 元数据与数据加载
    // ============================================================
    sync_amount_mode_ui() {
        const canView = Boolean(this.meta && this.meta.can_view_amount === true);
        const $amtBtn = this.$body.find('.sl-mode-seg .ashan-segment-btn[data-mode="amount"]');
        const $qtyBtn = this.$body.find('.sl-mode-seg .ashan-segment-btn[data-mode="qty"]');
        $amtBtn.toggleClass('ashan-hidden', !canView);
        if (!canView) {
            this.display_mode = 'qty';
            $amtBtn.removeClass('active');
            $qtyBtn.addClass('active');
        }
    }

    load_meta_filters() {
        const me = this;
        return frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_meta_filters',
            args: { company: me.filters.company },
            callback: function (r) {
                if (!r.message) return;
                const m = r.message;
                me.meta = Object.assign({ can_view_amount: false, mask_stock_amount: true }, m);
                me.filters.company = m.selected_company;
                me.sync_amount_mode_ui();

                const $compSelect = me.$body.find('.sl-select-company');
                $compSelect.empty();
                (m.companies || []).forEach((c) => {
                    $compSelect.append($('<option>').val(c).text(c));
                });
                $compSelect.val(m.selected_company);

                me.render_warehouse_options(m.warehouses || []);

                const $grpSelect = me.$body.find('.sl-select-group');
                $grpSelect.empty();
                $grpSelect.append($('<option>').val('全部物料类型').text('全部物料类型'));
                (m.item_groups || []).forEach((ig) => {
                    if (ig !== 'All Item Groups') {
                        $grpSelect.append($('<option>').val(ig).text(ig));
                    }
                });
            },
            error: function () {
                frappe.show_alert({ message: __('加载库存筛选项失败，请稍后重试'), indicator: 'red' }, 4);
            }
        });
    }

    reload_warehouses_for_company() {
        const me = this;
        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_meta_filters',
            args: { company: me.filters.company },
            callback: function (r) {
                if (!r.message) return;
                me.render_warehouse_options(r.message.warehouses || []);
                me.fetch_data();
            },
            error: function () {
                frappe.show_alert({ message: __('切换公司加载仓库失败，请稍后重试'), indicator: 'red' }, 4);
            }
        });
    }

    render_warehouse_options(warehouses) {
        this.available_warehouses = (warehouses || []).map((w) => (typeof w === 'string' ? w : w.name));

        const $whSelect = this.$body.find('.sl-select-warehouse');
        $whSelect.empty();
        $whSelect.append($('<option>').val('全部仓库').text('全部仓库'));
        warehouses.forEach((w) => {
            $whSelect.append($('<option>').val(w.name).text(w.warehouse_name || w.name));
        });
        this.filters.warehouse = '全部仓库';
        $whSelect.val('全部仓库');

        const $modalWhSelect = this.$body.find('.sl-modal-warehouse-select');
        $modalWhSelect.empty();
        $modalWhSelect.append($('<option>').val('全部仓库').text('全部仓库'));
        warehouses.forEach((w) => {
            $modalWhSelect.append($('<option>').val(w.name).text(w.warehouse_name || w.name));
        });
    }

    fetch_data() {
        const me = this;
        const $mount = this.$body.find('.sl-table-mount-point');
        $mount.html(`
            <div class="sl-loading-state">
                <div class="sl-spinner"></div>
                <div>正在汇总收发存结转数据…</div>
            </div>
        `);

        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_stock_summary',
            args: {
                company: me.filters.company,
                from_date: me.filters.from_date,
                to_date: me.filters.to_date,
                warehouse: me.filters.warehouse,
                item_group: me.filters.item_group,
                search_text: me.filters.search_text,
                show_zero_stock: me.filters.show_zero_stock,
            },
            callback: function (r) {
                if (r.exc) {
                    $mount.html('<div class="sl-empty-state">数据获取失败，请检查参数或网络连接。</div>');
                    return;
                }
                const data = r.message || { items: [], groups: [], kpis: {}, count: 0 };
                if (typeof data.can_view_amount === 'boolean') {
                    me.meta = Object.assign({}, me.meta, {
                        can_view_amount: data.can_view_amount,
                        mask_stock_amount: Boolean(data.mask_stock_amount),
                    });
                    me.sync_amount_mode_ui();
                }
                me.summary_data = data;
                me.render_kpi(data);
                me.render_summary_table(data);
            },
            error: function () {
                $mount.html('<div class="sl-empty-state">数据获取失败，请检查参数或网络连接后重试。</div>');
            }
        });
    }

    // KPI 查询必须限定在主页 KPI 网格内，避免与弹窗同名类互相污染
    $kpi(suffix) {
        return this.$body.find(`.sl-kpi-grid .sl-kpi-${suffix}`);
    }

    render_summary_table(data) {
        if (!(this.meta && this.meta.can_view_amount === true) || this.display_mode === 'qty') {
            this.display_mode = 'qty';
            this.render_summary_table_qty(data);
        } else {
            this.render_summary_table_amount(data);
        }
    }

    // ============================================================
    // KPI 指标行：数量视角看"物料数"，金额视角看"金额四柱"
    // ============================================================
    render_kpi(data) {
        const k = data.kpis || {};
        const items = data.items || [];
        const groups = data.groups || [];
        const num = (v) => parseFloat(v) || 0;

        const inCount = items.filter((it) => num(it.in_qty) > 0).length;
        const outCount = items.filter((it) => num(it.out_qty) > 0).length;
        const zeroCount = items.filter((it) => Math.abs(num(it.closing_qty)) < 0.005).length;
        const uomCount = new Set(items.map((it) => it.stock_uom).filter(Boolean)).size;
        const canViewAmount = Boolean(this.meta && this.meta.can_view_amount === true);

        if (!canViewAmount || this.display_mode === 'qty') {
            this.display_mode = 'qty';
            this.$kpi('v-sku').text(`${items.length} 种`);
            this.$kpi('v-sku-sub').text(`${groups.length} 个物料分类 · ${uomCount} 类计量单位`);
            this.$kpi('v-in').text(`${inCount} 种`);
            this.$kpi('v-in-sub').text(inCount ? '本期有入库发生的物料' : '本期无入库发生');
            this.$kpi('v-out').text(`${outCount} 种`);
            this.$kpi('v-out-sub').text(outCount ? '本期有出库发生的物料' : '本期无出库发生');
            this.$kpi('v-zero').text(`${zeroCount} 种`);
            this.$kpi('v-zero-sub').text(zeroCount ? '期末结存为 0 的物料' : '无零库存物料');
            this.$body.find('.ashan-kpi-card:nth-child(1) .ashan-kpi-label').text('在册物料');
            this.$body.find('.ashan-kpi-card:nth-child(2) .ashan-kpi-label').text('本期入库');
            this.$body.find('.ashan-kpi-card:nth-child(3) .ashan-kpi-label').text('本期出库');
            this.$body.find('.ashan-kpi-card:nth-child(4) .ashan-kpi-label').text('期末零库存');
        } else {
            const closing = num(k.total_closing_val);
            const opening = num(k.total_opening_val);
            const delta = closing - opening;
            const delta_text = `${delta > 0 ? '+' : ''}${this.format_money(delta)}`;
            this.$kpi('v-sku').text(this.format_money(opening));
            this.$kpi('v-sku-sub').text(`期初结存金额 · ${items.length} 种物料`);
            this.$kpi('v-in').text(this.format_money(num(k.total_in_val)));
            this.$kpi('v-in-sub').text(`${inCount} 种物料本期入库`);
            this.$kpi('v-out').text(this.format_money(num(k.total_out_val)));
            this.$kpi('v-out-sub').text(`${outCount} 种物料本期出库`);
            this.$kpi('v-zero').text(this.format_money(closing));
            this.$kpi('v-zero-sub').text(`期末结存金额 · 较期初 ${delta_text}`);

            this.$body.find('.ashan-kpi-card:nth-child(1) .ashan-kpi-label').text('期初结存金额');
            this.$body.find('.ashan-kpi-card:nth-child(2) .ashan-kpi-label').text('本期入库金额');
            this.$body.find('.ashan-kpi-card:nth-child(3) .ashan-kpi-label').text('本期出库金额');
            this.$body.find('.ashan-kpi-card:nth-child(4) .ashan-kpi-label').text('期末结存金额');
        }

        const preset = this.resolve_period(this.period_preset);
        this.$body.find('.sl-data-summary').text(
            `${preset.label} · 共 ${items.length} 种物料 · ${groups.length} 个分类`
        );
    }

    // ============================================================
    // 空状态：必须说明公司与账期上下文
    // ============================================================
    render_empty($mount, data) {
        const preset = this.resolve_period(this.period_preset);
        const parts = [];
        parts.push(this.filters.company || '当前公司');
        parts.push(preset.label);
        if (this.filters.warehouse && this.filters.warehouse !== '全部仓库') parts.push(this.filters.warehouse);
        if (this.filters.item_group && this.filters.item_group !== '全部物料类型') parts.push(this.filters.item_group);
        if (this.filters.search_text) parts.push(`关键字「${this.filters.search_text}」`);
        const has_zero = Number(this.filters.show_zero_stock) === 1;
        $mount.html(`
            <div class="sl-empty-state">
                <div class="sl-empty-title">${frappe.utils.escape_html(parts.join(' · '))} 无收发存记录</div>
                <div class="sl-empty-hint">可尝试调整期间、仓库、物料类型或关键字${has_zero ? '' : '，或勾选「含零库存」查看全部在册物料'}。</div>
            </div>
        `);
    }

    // ============================================================
    // 实物数量模式表格（10 列 · 名称与规格合并 · 期末与操作右侧冻结）
    // ============================================================
    render_summary_table_qty(data) {
        const me = this;
        const $mount = this.$body.find('.sl-table-mount-point');
        const groups = data.groups || [];
        const items = data.items || [];

        if (!items.length) {
            this.render_empty($mount, data);
            this.$body.find('.sl-ledger-identity').empty();
            return;
        }

        let tot_open = 0, tot_in = 0, tot_out = 0, tot_close = 0;
        let tableBodyHtml = '';
        let globalIdx = 1;

        groups.forEach((grp) => {
            const sub = grp.subtotals;
            tot_open += sub.opening_qty;
            tot_in += sub.in_qty;
            tot_out += sub.out_qty;
            tot_close += sub.closing_qty;

            const isCollapsed = me.collapsed_groups.has(grp.group_name);
            tableBodyHtml += `
                <tr class="sl-group-row ${isCollapsed ? 'collapsed' : ''}" data-group-name="${frappe.utils.escape_html(grp.group_name)}" title="点击展开或折叠该物料分类">
                    <td class="sl-group-cell sl-fz-l" colspan="2">
                        <span class="sl-group-toggle">▼</span>
                        <span class="sl-group-name">${frappe.utils.escape_html(grp.group_name)}</span>
                        <span class="sl-group-count">${sub.item_count} 种</span>
                    </td>
                    <td class="sl-group-filler" colspan="3"></td>
                    <td class="sl-td-num sl-col-opening">${me.cell_qty(sub.opening_qty)}</td>
                    <td class="sl-td-num sl-col-in">${me.cell_qty(sub.in_qty, 'in')}</td>
                    <td class="sl-td-num sl-col-out">${me.cell_qty(sub.out_qty, 'out')}</td>
                    <td class="sl-td-num sl-col-closing sl-fz-r">${me.cell_qty(sub.closing_qty, 'balance')}</td>
                    <td class="sl-td-center sl-fz-r sl-zero">-</td>
                </tr>
            `;

            grp.items.forEach((item) => {
                const spec = item.spec ? `<span class="sl-name-spec" title="规格型号：${frappe.utils.escape_html(item.spec)}"> · ${frappe.utils.escape_html(item.spec)}</span>` : '';
                tableBodyHtml += `
                    <tr class="sl-item-row ${isCollapsed ? 'is-collapsed' : ''}" data-parent-group="${frappe.utils.escape_html(grp.group_name)}" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" title="点击查看该物料出入库流水明细">
                        <td class="sl-td-num sl-fz-l">${globalIdx++}</td>
                        <td class="sl-fz-l" title="${frappe.utils.escape_html(item.item_code)}">
                            <a href="javascript:void(0)" class="sl-code-link sl-trigger-modal" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}">${frappe.utils.escape_html(item.item_code)}</a>
                        </td>
                        <td class="sl-col-name">
                            <a href="javascript:void(0)" class="sl-name-link sl-trigger-modal" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" title="${frappe.utils.escape_html(item.item_name)}">${frappe.utils.escape_html(item.item_name)}</a>
                            ${spec}
                        </td>
                        <td class="sl-td-center">${frappe.utils.escape_html(item.stock_uom || '-')}</td>
                        <td class="sl-col-wh" title="${frappe.utils.escape_html(item.warehouse)}">${frappe.utils.escape_html(item.warehouse || '-')}</td>
                        <td class="sl-td-num sl-col-opening">${me.cell_qty(item.opening_qty)}</td>
                        <td class="sl-td-num sl-col-in">${me.cell_qty(item.in_qty, 'in')}</td>
                        <td class="sl-td-num sl-col-out">${me.cell_qty(item.out_qty, 'out')}</td>
                        <td class="sl-td-num sl-col-closing sl-fz-r">${me.cell_qty(item.closing_qty, 'balance')}</td>
                        <td class="sl-td-center sl-fz-r">
                            <button type="button" class="sl-row-action-btn sl-trigger-quick-issue" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" data-wh="${frappe.utils.escape_html(item.warehouse)}" data-stock="${item.closing_qty}" data-uom="${frappe.utils.escape_html(item.stock_uom)}" title="为此物料快速发起出库单">出库</button>
                        </td>
                    </tr>
                `;
            });
        });

        const tableHtml = `
            <table class="sl-table sl-table-qty-mode ashan-layout-managed" data-ashan-layout="page">
                <colgroup>
                    <col class="sl-cg-q-idx">
                    <col class="sl-cg-q-code">
                    <col class="sl-cg-q-name">
                    <col class="sl-cg-q-uom">
                    <col class="sl-cg-q-wh">
                    <col class="sl-cg-q-open">
                    <col class="sl-cg-q-in">
                    <col class="sl-cg-q-out">
                    <col class="sl-cg-q-close">
                    <col class="sl-cg-q-action">
                </colgroup>
                <thead class="sl-thead">
                    <tr>
                        <th class="sl-th sl-td-num sl-fz-l">#</th>
                        <th class="sl-th sl-fz-l">物料代码</th>
                        <th class="sl-th sl-col-name">物料名称 / 规格</th>
                        <th class="sl-th sl-td-center">单位</th>
                        <th class="sl-th sl-col-wh">所属仓库</th>
                        <th class="sl-th sl-td-num sl-col-opening">期初结存</th>
                        <th class="sl-th sl-td-num sl-col-in">本期入库</th>
                        <th class="sl-th sl-td-num sl-col-out">本期出库</th>
                        <th class="sl-th sl-td-num sl-col-closing sl-fz-r">期末结存</th>
                        <th class="sl-th sl-td-center sl-fz-r">操作</th>
                    </tr>
                </thead>
                <tbody>${tableBodyHtml}</tbody>
                <tfoot class="sl-tfoot">
                    <tr>
                        <td class="sl-tf-td sl-td-num sl-fz-l">Σ</td>
                        <td class="sl-tf-td sl-fz-l"></td>
                        <td class="sl-tf-td" title="全库汇总 · ${groups.length} 个物料分类 · ${items.length} 种物料">${groups.length} 分类 · ${items.length} 种物料</td>
                        <td class="sl-tf-td"></td>
                        <td class="sl-tf-td"></td>
                        <td class="sl-tf-td sl-td-num sl-col-opening">${me.cell_qty(tot_open)}</td>
                        <td class="sl-tf-td sl-td-num sl-col-in">${me.cell_qty(tot_in, 'in')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-out">${me.cell_qty(tot_out, 'out')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-closing sl-fz-r">${me.cell_qty(tot_close, 'balance')}</td>
                        <td class="sl-tf-td sl-td-center sl-fz-r sl-zero">-</td>
                    </tr>
                </tfoot>
            </table>
        `;

        $mount.html(tableHtml);
        this.after_table_render(tot_open, tot_in, tot_out, tot_close, 'qty', data);
    }

    // ============================================================
    // 含金额模式表格（14 列 · 单价并入金额单元格副行 · 期末与操作右侧冻结）
    // ============================================================
    render_summary_table_amount(data) {
        if (!(this.meta && this.meta.can_view_amount === true)) {
            this.display_mode = 'qty';
            this.render_summary_table_qty(data);
            return;
        }
        const me = this;
        const $mount = this.$body.find('.sl-table-mount-point');
        const groups = data.groups || [];
        const items = data.items || [];

        if (!items.length) {
            this.render_empty($mount, data);
            this.$body.find('.sl-ledger-identity').empty();
            return;
        }

        let tot_open_q = 0, tot_open_v = 0, tot_in_q = 0, tot_in_v = 0;
        let tot_out_q = 0, tot_out_v = 0, tot_close_q = 0, tot_close_v = 0;
        let tableBodyHtml = '';
        let globalIdx = 1;

        // 金额单元格：主行金额，副行加权均价（单价并入金额单元格，13 列精简为 12 列）
        const money_stack = (val, rate, direction) => {
            const v = parseFloat(val) || 0;
            const r = parseFloat(rate) || 0;
            if (Math.abs(v) < 0.005) return `<span class="sl-zero">-</span>`;
            const cls = direction === 'in' ? 'sl-val-in' : (direction === 'out' ? 'sl-val-out' : (direction === 'balance' ? 'sl-val-closing' : ''));
            const valHtml = `<span class="sl-money-val ${cls}">¥${me.format_num(v)}</span>`;
            // 副行始终占位，保证含金额模式所有行等高，不出现行高抖动
            const rateHtml = `<span class="sl-money-rate">${r ? '@¥' + me.format_num(r) : '&nbsp;'}</span>`;
            return valHtml + rateHtml;
        };

        groups.forEach((grp) => {
            const sub = grp.subtotals;
            tot_open_q += sub.opening_qty; tot_open_v += sub.opening_val;
            tot_in_q += sub.in_qty; tot_in_v += sub.in_val;
            tot_out_q += sub.out_qty; tot_out_v += sub.out_val;
            tot_close_q += sub.closing_qty; tot_close_v += sub.closing_val;

            const isCollapsed = me.collapsed_groups.has(grp.group_name);
            tableBodyHtml += `
                <tr class="sl-group-row ${isCollapsed ? 'collapsed' : ''}" data-group-name="${frappe.utils.escape_html(grp.group_name)}" title="点击展开或折叠该物料分类">
                    <td class="sl-group-cell sl-fz-l" colspan="3">
                        <span class="sl-group-toggle">▼</span>
                        <span class="sl-group-name">${frappe.utils.escape_html(grp.group_name)}</span>
                        <span class="sl-group-count">${sub.item_count} 种</span>
                    </td>
                    <td class="sl-td-num sl-col-opening">${me.cell_qty(sub.opening_qty)}</td>
                    <td class="sl-td-num sl-col-opening sl-td-money">${me.cell_money(sub.opening_val)}</td>
                    <td class="sl-td-num sl-col-in">${me.cell_qty(sub.in_qty, 'in')}</td>
                    <td class="sl-td-num sl-col-in sl-td-money">${me.cell_money(sub.in_val, 'in')}</td>
                    <td class="sl-td-num sl-col-out">${me.cell_qty(sub.out_qty, 'out')}</td>
                    <td class="sl-td-num sl-col-out sl-td-money">${me.cell_money(sub.out_val, 'out')}</td>
                    <td class="sl-td-num sl-col-closing sl-td-money sl-fz-r">${me.cell_money(sub.closing_val, 'balance')}</td>
                    <td class="sl-td-center sl-fz-r sl-zero">-</td>
                </tr>
            `;

            grp.items.forEach((item) => {
                const specBits = [];
                // 规格与物料名称完全相同时不重复展示（存在 description == item_name 的物料）
                if (item.spec && String(item.spec).trim() !== String(item.item_name).trim()) {
                    specBits.push(frappe.utils.escape_html(item.spec));
                }
                if (item.stock_uom) specBits.push(frappe.utils.escape_html(item.stock_uom));
                const spec = specBits.length ? `<span class="sl-name-spec"> · ${specBits.join(' · ')}</span>` : '';
                tableBodyHtml += `
                    <tr class="sl-item-row ${isCollapsed ? 'is-collapsed' : ''}" data-parent-group="${frappe.utils.escape_html(grp.group_name)}" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" title="点击查看该物料出入库流水明细">
                        <td class="sl-td-num sl-fz-l">${globalIdx++}</td>
                        <td class="sl-fz-l" title="${frappe.utils.escape_html(item.item_code)}">
                            <a href="javascript:void(0)" class="sl-code-link sl-trigger-modal" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}">${frappe.utils.escape_html(item.item_code)}</a>
                        </td>
                        <td class="sl-col-name">
                            <a href="javascript:void(0)" class="sl-name-link sl-trigger-modal" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" title="${frappe.utils.escape_html(item.item_name)}">${frappe.utils.escape_html(item.item_name)}</a>
                            ${spec}
                        </td>
                        <td class="sl-td-num sl-col-opening">${me.cell_qty(item.opening_qty)}</td>
                        <td class="sl-td-num sl-col-opening sl-td-money">${money_stack(item.opening_val, item.opening_rate)}</td>
                        <td class="sl-td-num sl-col-in">${me.cell_qty(item.in_qty, 'in')}</td>
                        <td class="sl-td-num sl-col-in sl-td-money">${money_stack(item.in_val, item.in_rate, 'in')}</td>
                        <td class="sl-td-num sl-col-out">${me.cell_qty(item.out_qty, 'out')}</td>
                        <td class="sl-td-num sl-col-out sl-td-money">${money_stack(item.out_val, item.out_rate, 'out')}</td>
                        <td class="sl-td-num sl-col-closing sl-td-money sl-fz-r">${money_stack(item.closing_val, item.closing_rate, 'balance')}</td>
                        <td class="sl-td-center sl-fz-r">
                            <button type="button" class="sl-row-action-btn sl-trigger-quick-issue" data-code="${frappe.utils.escape_html(item.item_code)}" data-name="${frappe.utils.escape_html(item.item_name)}" data-wh="${frappe.utils.escape_html(item.warehouse)}" data-stock="${item.closing_qty}" data-uom="${frappe.utils.escape_html(item.stock_uom)}" title="为此物料快速发起出库单">出库</button>
                        </td>
                    </tr>
                `;
            });
        });

        const tableHtml = `
            <table class="sl-table sl-table-amount-mode ashan-layout-managed" data-ashan-layout="page">
                <colgroup>
                    <col class="sl-cg-a-idx">
                    <col class="sl-cg-a-code">
                    <col class="sl-cg-a-name">
                    <col class="sl-cg-a-open-q">
                    <col class="sl-cg-a-open-v">
                    <col class="sl-cg-a-in-q">
                    <col class="sl-cg-a-in-v">
                    <col class="sl-cg-a-out-q">
                    <col class="sl-cg-a-out-v">
                    <col class="sl-cg-a-close-v">
                    <col class="sl-cg-a-action">
                </colgroup>
                <thead class="sl-thead">
                    <tr>
                        <th class="sl-th sl-td-num sl-fz-l">#</th>
                        <th class="sl-th sl-fz-l">物料代码</th>
                        <th class="sl-th sl-col-name">物料名称 / 规格</th>
                        <th class="sl-th sl-td-num sl-col-opening">期初数量</th>
                        <th class="sl-th sl-td-num sl-col-opening">期初金额</th>
                        <th class="sl-th sl-td-num sl-col-in">入库数量</th>
                        <th class="sl-th sl-td-num sl-col-in">入库金额</th>
                        <th class="sl-th sl-td-num sl-col-out">出库数量</th>
                        <th class="sl-th sl-td-num sl-col-out">出库金额</th>
                        <th class="sl-th sl-td-num sl-col-closing sl-fz-r">期末金额</th>
                        <th class="sl-th sl-td-center sl-fz-r">操作</th>
                    </tr>
                </thead>
                <tbody>${tableBodyHtml}</tbody>
                <tfoot class="sl-tfoot">
                    <tr>
                        <td class="sl-tf-td sl-td-num sl-fz-l">Σ</td>
                        <td class="sl-tf-td sl-fz-l"></td>
                        <td class="sl-tf-td" title="全库汇总 · ${groups.length} 个物料分类 · ${items.length} 种物料">${groups.length} 分类 · ${items.length} 种物料</td>
                        <td class="sl-tf-td sl-td-num sl-col-opening">${me.cell_qty(tot_open_q)}</td>
                        <td class="sl-tf-td sl-td-num sl-col-opening sl-td-money">${me.cell_money(tot_open_v)}</td>
                        <td class="sl-tf-td sl-td-num sl-col-in">${me.cell_qty(tot_in_q, 'in')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-in sl-td-money">${me.cell_money(tot_in_v, 'in')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-out">${me.cell_qty(tot_out_q, 'out')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-out sl-td-money">${me.cell_money(tot_out_v, 'out')}</td>
                        <td class="sl-tf-td sl-td-num sl-col-closing sl-td-money sl-fz-r">${me.cell_money(tot_close_v, 'balance')}</td>
                        <td class="sl-tf-td sl-td-center sl-fz-r sl-zero">-</td>
                    </tr>
                </tfoot>
            </table>
        `;

        $mount.html(tableHtml);
        this.after_table_render(tot_open_q, tot_in_q, tot_out_q, tot_close_q, 'amount', data, {
            open_v: tot_open_v, in_v: tot_in_v, out_v: tot_out_v, close_v: tot_close_v,
        });
    }

    after_table_render(open_total, in_total, out_total, close_total, mode, data, money) {
        this.render_identity_line(open_total, in_total, out_total, close_total, mode, data, money);
        this.bind_table_interactions(this.$body.find('.sl-table-mount-point'));
        this.bind_scroll_hints();
        this.adjust_table_height();
        this.sync_freeze_offsets();
    }

    render_identity_line(open_total, in_total, out_total, close_total, mode, data, money) {
        const $line = this.$body.find('.sl-ledger-identity');
        const items = data.items || [];
        const diff = (open_total + in_total - out_total) - close_total;
        const ok = Math.abs(diff) < 0.01;
        const uoms = new Set(items.map((it) => it.stock_uom).filter(Boolean));

        if (mode === 'amount') {
            $line.html(`
                <span class="sl-identity-eq">
                    期初 <b>${this.format_money(money.open_v)}</b>
                    ＋ 入库 <b>${this.format_money(money.in_v)}</b>
                    － 出库 <b>${this.format_money(money.out_v)}</b>
                    ＝ 期末 <b>${this.format_money(money.close_v)}</b>
                </span>
                <span class="sl-identity-tag ${ok ? 'is-ok' : 'is-warn'}">${ok ? '表内平账' : `表内差异 ${this.format_money(diff)}`}</span>
            `);
            return;
        }

        const uomNote = uoms.size > 1 ? `　·　跨 ${uoms.size} 类计量单位，合计仅供核对` : '';
        $line.html(`
            <span class="sl-identity-eq">
                期初 <b>${this.format_num(open_total)}</b>
                ＋ 入库 <b>${this.format_num(in_total)}</b>
                － 出库 <b>${this.format_num(out_total)}</b>
                ＝ 期末 <b>${this.format_num(close_total)}</b>
            </span>
            <span class="sl-identity-tag ${ok ? 'is-ok' : 'is-warn'}">${ok ? '表内平账' : `表内差异 ${this.format_num(diff)}`}</span>
            <span class="sl-identity-note">${uomNote}</span>
        `);
    }

    bind_table_interactions($mount) {
        const me = this;
        $mount.find('.sl-group-row').off('click.stock_ledger').on('click.stock_ledger', function (e) {
            if ($(e.target).closest('.sl-row-action-btn').length) return;
            me.toggle_group_collapse($(this).attr('data-group-name'));
        });
    }

    toggle_group_collapse(groupName) {
        const $groupRow = this.$body.find(`.sl-group-row[data-group-name="${groupName}"]`);
        const $childRows = this.$body.find(`.sl-item-row[data-parent-group="${groupName}"]`);

        if (this.collapsed_groups.has(groupName)) {
            this.collapsed_groups.delete(groupName);
            $groupRow.removeClass('collapsed');
            $childRows.removeClass('is-collapsed');
        } else {
            this.collapsed_groups.add(groupName);
            $groupRow.addClass('collapsed');
            $childRows.addClass('is-collapsed');
        }
        this.sync_freeze_offsets();
    }

    expand_all_groups() {
        this.collapsed_groups.clear();
        this.$body.find('.sl-group-row').removeClass('collapsed');
        this.$body.find('.sl-item-row').removeClass('is-collapsed');
        this.sync_freeze_offsets();
    }

    collapse_all_groups() {
        this.$body.find('.sl-group-row').each((_, el) => {
            this.collapsed_groups.add($(el).attr('data-group-name'));
        });
        this.$body.find('.sl-group-row').addClass('collapsed');
        this.$body.find('.sl-item-row').addClass('is-collapsed');
        this.sync_freeze_offsets();
    }

    // ============================================================
    // CSV 导出（导出按钮依赖此方法，历史版本缺失导致 TypeError）
    // ============================================================
    download_csv(rows, filename) {
        if (!rows || !rows.length) return;
        const csv = rows.map((row) => (row || []).map((v) => {
            const s = v === null || v === undefined ? '' : String(v);
            return /[",\n\r]/.test(s) ? `"${s.replace(/"/g, '""')}"` : s;
        }).join(',')).join('\r\n');

        const blob = new Blob(['\ufeff' + csv], { type: 'text/csv;charset=utf-8;' });
        const url = URL.createObjectURL(blob);
        const a = document.createElement('a');
        a.href = url;
        a.download = /\.csv$/i.test(filename) ? filename : `${filename}.csv`;
        document.body.appendChild(a);
        a.click();
        window.setTimeout(() => {
            document.body.removeChild(a);
            URL.revokeObjectURL(url);
        }, 0);
    }
    open_detail_modal(item_code, item_name) {
        const me = this;
        const $wrapper = this.$body.find('.sl-modal-wrapper');
        const $backdrop = this.$body.find('.sl-modal-backdrop');

        this.modal_context.item_code = item_code;
        this.modal_context.item_name = item_name || item_code;

        // 默认初始化期间：本月至今
        const today = frappe.datetime.get_today();
        const firstDay = frappe.datetime.month_start();
        this.modal_context.from_date = this.filters.from_date || firstDay;
        this.modal_context.to_date = this.filters.to_date || today;
        this.modal_context.warehouse = this.filters.warehouse || '全部仓库';

        this.$body.find('.sl-modal-from-date').val(this.modal_context.from_date);
        this.$body.find('.sl-modal-to-date').val(this.modal_context.to_date);
        this.$body.find('.sl-modal-warehouse-select').val(this.modal_context.warehouse);

        // 重置快捷期间胶囊
        this.$body.find('.sl-modal-presets .sl-preset-pill').removeClass('active');
        this.$body.find('.sl-modal-presets .sl-preset-pill[data-mpreset="this_month"]').addClass('active');

        // 构建一次性静态表格骨架 (纯数量模式 · 表头常驻 · 零闪烁)
        const $mount = this.$body.find('.sl-modal-table-mount');
        $mount.html(`
            <table class="sl-table sl-modal-table">
                <colgroup>
                    <col class="sl-cg-md-idx">
                    <col class="sl-cg-md-no">
                    <col class="sl-cg-md-time">
                    <col class="sl-cg-md-type">
                    <col class="sl-cg-md-wh">
                    <col class="sl-cg-md-in">
                    <col class="sl-cg-md-out">
                    <col class="sl-cg-md-close">
                </colgroup>
                <thead class="sl-thead">
                    <tr>
                        <th class="sl-th text-center">#</th>
                        <th class="sl-th">单据编号</th>
                        <th class="sl-th">单据日期时间</th>
                        <th class="sl-th">业务类型</th>
                        <th class="sl-th">发生仓库</th>
                        <th class="sl-th sl-col-group-in text-right">入库数量</th>
                        <th class="sl-th sl-col-group-out text-right">出库数量</th>
                        <th class="sl-th sl-col-group-closing text-right">结存数量</th>
                    </tr>
                </thead>
                <tbody class="sl-modal-tbody">
                    <tr><td colspan="8" class="sl-td text-center">正在载入物料流水...</td></tr>
                </tbody>
                <tfoot class="sl-tfoot sl-modal-tfoot"></tfoot>
            </table>
        `);

        $backdrop.addClass('active');
        $wrapper.addClass('active');

        // 使用 requestAnimationFrame 解耦动画帧与数据请求，确保 60fps 丝滑展开
        window.requestAnimationFrame(() => {
            me.fetch_modal_history();
        });
    }

    // ============================================================
    // 弹窗内局部无感微更新引擎 (In-Place Micro-Update, 极度节省资源)
    // ============================================================
    fetch_modal_history() {
        const me = this;
        const $modalBody = this.$body.find('.sl-modal-body');
        const $tbody = this.$body.find('.sl-modal-tbody');
        const $tfoot = this.$body.find('.sl-modal-tfoot');

        // 仅添加半透明微状态与顶部进度条，绝不销毁表格与表头
        $modalBody.addClass('is-fetching');

        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_item_quick_history',
            args: {
                company: me.filters.company,
                item_code: me.modal_context.item_code,
                from_date: me.modal_context.from_date,
                to_date: me.modal_context.to_date,
                warehouse: me.modal_context.warehouse,
            },
            callback: function (r) {
                $modalBody.removeClass('is-fetching');

                if (!r.message) {
                    $tbody.html('<tr><td colspan="8" class="sl-td text-center">未查询到该物料在选定期间的明细记录。</td></tr>');
                    $tfoot.empty();
                    return;
                }

                const d = r.message;
                me.modal_ledger_data = d;
                me.modal_context.raw_data = d;
                me.modal_context.item_info = d.item_info;
                me.modal_context.movements = d.movements || [];

                const uom = d.item_info.stock_uom || '件';
                const escUom = frappe.utils.escape_html(uom);

                // 1. 微更新顶部标题与期间
                me.$body.find('.sl-modal-title').text(`${d.item_info.item_name} (${d.item_info.item_code})`);
                me.$body.find('.sl-modal-sub').text(`分类: ${d.item_info.item_group} · 规格型号: ${d.item_info.spec || '-'} · 计量单位: ${uom} · 期间: ${me.modal_context.from_date} 至 ${me.modal_context.to_date}`);

                // 2. 微更新 4 维纯实物结转看板 (去除任何金额修饰)
                me.$body.find('.sl-md-opening').text(`${me.format_num(d.opening.qty)} ${uom}`);
                me.$body.find('.sl-md-in').text(`${d.current_in.qty > 0 ? '+' : ''}${me.format_num(d.current_in.qty)} ${uom}`);
                me.$body.find('.sl-md-out').text(`${d.current_out.qty > 0 ? '-' : ''}${me.format_num(d.current_out.qty)} ${uom}`);
                me.$body.find('.sl-md-closing').text(`${me.format_num(d.closing.qty)} ${uom}`);

                const movements = d.movements || [];
                me.$body.find('.sl-modal-record-count').text(`共 ${movements.length} 笔明细`);

                // 3. 渲染首行【上期结转 (期初)】
                const op = d.opening || { qty: 0 };
                const cin = d.current_in || { qty: 0 };
                const cout = d.current_out || { qty: 0 };
                const cl = d.closing || { qty: 0 };

                let rowsHtml = `
                    <tr class="sl-row sl-row-opening">
                        <td class="sl-td text-center sl-val-opening">期初</td>
                        <td class="sl-td text-muted">-</td>
                        <td class="sl-td">${frappe.utils.escape_html(me.modal_context.from_date)}</td>
                        <td class="sl-td">
                            <span class="sl-tag-badge sl-tag-opening">上期结转 (期初)</span>
                        </td>
                        <td class="sl-td">${frappe.utils.escape_html(me.modal_context.warehouse || '全部仓库')}</td>
                        <td class="sl-td sl-td-num text-muted sl-col-group-in">-</td>
                        <td class="sl-td sl-td-num text-muted sl-col-group-out">-</td>
                        <td class="sl-td sl-td-num sl-col-group-closing sl-val-opening"><strong>${me.format_num(op.qty)} ${escUom}</strong></td>
                    </tr>
                `;

                // 4. 渲染期间流水明细 (入库 / 出库 独立分列 + 结存带单位)
                movements.forEach((m, idx) => {
                    const isPlus = m.is_in;
                    // 只调金额的盘点调账 actual_qty = 0：出入库两列都必须是占位符，不能出现「-0.00」
                    const isFlat = Math.abs(Number(m.actual_qty) || 0) < 0.005;
                    const inQtyHtml = isFlat ? '<span class="text-muted">-</span>'
                        : (isPlus ? `<span class="sl-val-in"><strong>+${me.format_num(Math.abs(m.actual_qty))}</strong></span>` : '<span class="text-muted">-</span>');
                    const outQtyHtml = isFlat ? '<span class="text-muted">-</span>'
                        : (!isPlus ? `<span class="sl-val-out"><strong>-${me.format_num(Math.abs(m.actual_qty))}</strong></span>` : '<span class="text-muted">-</span>');

                    rowsHtml += `
                        <tr class="sl-row">
                            <td class="sl-td text-center">${idx + 1}</td>
                            <td class="sl-td">
                                <a href="javascript:void(0)" class="sl-code-link sl-trigger-voucher-preview" data-vtype="${frappe.utils.escape_html(m.voucher_type)}" data-vno="${frappe.utils.escape_html(m.voucher_no)}" title="点击快速预览该单据明细">
                                    ${frappe.utils.escape_html(m.voucher_no)}
                                </a>
                            </td>
                            <td class="sl-td">${frappe.utils.escape_html(m.posting_date)} ${frappe.utils.escape_html(m.posting_time)}</td>
                            <td class="sl-td">
                                <span class="sl-tag-badge ${isPlus ? 'sl-tag-receipt' : 'sl-tag-issue'}">${frappe.utils.escape_html(m.voucher_type_label)}</span>
                            </td>
                            <td class="sl-td">${frappe.utils.escape_html(m.warehouse)}</td>
                            <td class="sl-td sl-td-num sl-col-group-in">${inQtyHtml}</td>
                            <td class="sl-td sl-td-num sl-col-group-out">${outQtyHtml}</td>
                            <td class="sl-td sl-td-num sl-col-group-closing"><strong>${me.format_num(m.balance_qty)} ${escUom}</strong></td>
                        </tr>
                    `;
                });

                if (!movements.length) {
                    rowsHtml += '<tr><td colspan="8" class="sl-td text-center">在所选核算期间内无新增出入库变动。</td></tr>';
                }

                // 5. 渲染底行【本期发生合计与期末结余】
                let tfootHtml = `
                    <tr class="sl-modal-tfoot-row">
                        <td class="sl-tf-td text-center">结余</td>
                        <td class="sl-tf-td" colspan="4">
                            <strong>本期发生合计与期末结余</strong>
                            <div class="sl-tfoot-badges">
                                <span class="sl-tag-badge sl-tag-receipt">累计入库 ${cin.qty > 0 ? '+' : ''}${me.format_num(cin.qty)}</span>
                                <span class="sl-tag-badge sl-tag-issue">累计出库 ${cout.qty > 0 ? '-' : ''}${me.format_num(cout.qty)}</span>
                                <span class="sl-tag-badge sl-tag-closing-badge">期末结存</span>
                            </div>
                        </td>
                        <td class="sl-tf-td sl-td-num sl-col-group-in sl-val-in">
                            <strong>${cin.qty > 0 ? '+' + me.format_num(cin.qty) : '0.00'}</strong>
                        </td>
                        <td class="sl-tf-td sl-td-num sl-col-group-out sl-val-out">
                            <strong>${cout.qty > 0 ? '-' + me.format_num(cout.qty) : '0.00'}</strong>
                        </td>
                        <td class="sl-tf-td sl-td-num sl-col-group-closing sl-val-closing">
                            <strong>${me.format_num(cl.qty)} ${escUom}</strong>
                        </td>
                    </tr>
                `;

                // 系统现存量(Bin)与本台账流水期末不一致时如实提示，绝不静默掩盖账证不符
                const binDiff = Number(d.bin_diff || 0);
                if (Math.abs(binDiff) > 0.005) {
                    tfootHtml += `
                        <tr class="sl-modal-tfoot-note">
                            <td class="sl-tf-td" colspan="8">
                                系统现存量 ${me.format_num(d.bin_qty)} ${escUom}，本台账流水期末 ${me.format_num(cl.qty)} ${escUom}，
                                差额 ${me.format_num(binDiff)} ${uom}。差额通常来自未记录数量变动的单据（只调金额的盘点调账、取消后未重算），
                                请复查该物料的盘点调账与入库单据并补录/重算库存估值。
                            </td>
                        </tr>
                    `;
                }

                // 仅局部替换 tbody 与 tfoot，零重排抖动
                $tbody.html(rowsHtml);
                $tfoot.html(tfootHtml);
            },
            error: function () {
                $modalBody.removeClass('is-fetching');
            }
        });
    }

    close_detail_modal() {
        this.$body.find('.sl-modal-wrapper').removeClass('active');
        this.$body.find('.sl-modal-backdrop').removeClass('active');
    }

    export_modal_ledger_csv() {
        const slCaps = (frappe.boot && frappe.boot.ashan_page_capabilities && frappe.boot.ashan_page_capabilities['stock-ledger-workbench']) || null;
        if (slCaps && !slCaps.export) {
            frappe.msgprint('权限不足：当前账号未开通库存台账导出权限。');
            return;
        }
        const raw = this.modal_context.raw_data || this.modal_ledger_data || {};
        const movements = (this.modal_context.movements && this.modal_context.movements.length)
            ? this.modal_context.movements
            : (raw.movements || []);
        if (!movements.length) {
            frappe.msgprint('当前物料在选定期间暂无流水可导出');
            return;
        }

        const info = (this.modal_context.item_info && Object.keys(this.modal_context.item_info).length)
            ? this.modal_context.item_info
            : (raw.item_info || {});
        const uom = info.stock_uom || '件';
        const normQty = (v) => {
            const n = flt(v);
            return Math.abs(n) < 1e-9 ? 0 : n;
        };
        const headers = ['序号', '记账日期', '记账时间', '业务类型', '凭证单号', '发生仓库', '入库数量', '出库数量', `结存数量 (${uom})`];
        const rows = [headers];

        // 第一行：上期结转 (期初)
        const op = raw.opening || {};
        const cin = raw.current_in || {};
        const cout = raw.current_out || {};
        const cl = raw.closing || {};

        rows.push([
            '期初',
            this.modal_context.from_date,
            '00:00:00',
            '上期结转 (期初)',
            '-',
            this.modal_context.warehouse || '全部仓库',
            '-',
            '-',
            `${normQty(op.qty)} ${uom}`
        ]);

        movements.forEach((m, idx) => {
            const isPlus = m.is_in;
            const bal = normQty(m.balance_qty !== undefined ? m.balance_qty : m.qty_after_transaction);
            rows.push([
                idx + 1,
                m.posting_date,
                m.posting_time,
                m.voucher_type_label,
                m.voucher_no,
                m.warehouse,
                isPlus ? `+${Math.abs(flt(m.actual_qty))}` : '-',
                !isPlus ? `-${Math.abs(flt(m.actual_qty))}` : '-',
                `${bal} ${uom}`
            ]);
        });

        // 尾行：本期合计与期末结余
        rows.push([
            '合计',
            this.modal_context.to_date,
            '23:59:59',
            '本期发生额合计',
            '-',
            this.modal_context.warehouse || '全部仓库',
            `+${Math.abs(flt(cin.qty))}`,
            `-${Math.abs(flt(cout.qty))}`,
            '-'
        ]);

        rows.push([
            '结余',
            this.modal_context.to_date,
            '23:59:59',
            '期末结余 (结转下期)',
            '期末结存',
            this.modal_context.warehouse || '全部仓库',
            '-',
            '-',
            `${normQty(cl.qty)} ${uom}`
        ]);

        const filename = `${this.filters.company}_${info.item_code}_${info.item_name}_实物流水_${this.modal_context.from_date}_至_${this.modal_context.to_date}.csv`;
        this.download_csv(rows, filename);
    }

    export_table_data() {
        const slCaps = (frappe.boot && frappe.boot.ashan_page_capabilities && frappe.boot.ashan_page_capabilities['stock-ledger-workbench']) || null;
        if (slCaps && !slCaps.export) {
            frappe.msgprint('权限不足：当前账号未开通库存台账导出权限。');
            return;
        }
        const items = this.summary_data.items || [];
        if (!items.length) {
            frappe.msgprint('暂无可导出的收发存汇总数据');
            return;
        }

        const canViewAmount = Boolean(this.meta && this.meta.can_view_amount === true);
        const isQty = !canViewAmount || this.display_mode === 'qty';
        let headers = [];
        let rows = [];

        if (isQty) {
            headers = ['序号', '物料分类', '物料编码', '物料名称', '规格型号', '计量单位', '所属仓库', '期初结存数量', '本期入库数量', '本期出库数量', '期末结存数量'];
            rows.push(headers);
            items.forEach((it, idx) => {
                rows.push([
                    idx + 1,
                    it.item_group || '',
                    it.item_code,
                    it.item_name,
                    it.spec || '',
                    it.stock_uom || '',
                    it.warehouse || '',
                    it.opening_qty,
                    it.in_qty,
                    it.out_qty,
                    it.closing_qty
                ]);
            });
        } else {
            headers = [
                '序号', '物料分类', '物料编码', '物料名称', '规格型号', '计量单位', '所属仓库',
                '期初数量', '期初单价', '期初金额',
                '本期入库数量', '入库均价', '本期入库金额',
                '本期出库数量', '出库均价', '本期出库金额',
                '期末结存数量', '结存单价', '期末结存金额'
            ];
            rows.push(headers);
            items.forEach((it, idx) => {
                rows.push([
                    idx + 1,
                    it.item_group || '',
                    it.item_code,
                    it.item_name,
                    it.spec || '',
                    it.stock_uom || '',
                    it.warehouse || '',
                    it.opening_qty,
                    it.opening_rate,
                    it.opening_val,
                    it.in_qty,
                    it.in_rate,
                    it.in_val,
                    it.out_qty,
                    it.out_rate,
                    it.out_val,
                    it.closing_qty,
                    it.closing_rate,
                    it.closing_val
                ]);
            });
        }

        const filename = `${this.filters.company}_收发存汇总_${isQty ? '实物数量' : '含金额'}_${this.filters.from_date}_至_${this.filters.to_date}.csv`;
        this.download_csv(rows, filename);
    }

    // ============================================================
    // 极速出库引擎 (Direct Submit Quick Stock Issue Engine)
    // ============================================================
    open_quick_issue_dialog(item_code, item_name, default_warehouse, current_stock, uom) {
        const me = this;
        let availableWarehouses = (this.available_warehouses || []).filter(w => w !== '全部仓库' && w !== 'All Warehouses');
        if (!availableWarehouses.length) {
            this.$body.find('.sl-select-warehouse option').each(function () {
                const val = $(this).val();
                if (val && val !== '全部仓库' && val !== 'All Warehouses' && !availableWarehouses.includes(val)) {
                    availableWarehouses.push(val);
                }
            });
        }
        let defaultWh = default_warehouse;
        if (!defaultWh || defaultWh === '全部仓库' || defaultWh === 'All Warehouses') {
            defaultWh = availableWarehouses[0] || '';
        }

        const d = new frappe.ui.Dialog({
            title: `快速出库 · ${frappe.utils.escape_html(item_name || item_code)}`,
            size: 'small',
            static: true,
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'item_meta_html',
                    options: `
                        <div class="sl-voucher-meta-card">
                            <div class="sl-voucher-meta-row">
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">物料名称:</span>
                                    <span class="sl-voucher-meta-val"><strong>${frappe.utils.escape_html(item_name || item_code)}</strong></span>
                                </div>
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">物料编码:</span>
                                    <span class="sl-tag-badge sl-tag-receipt">${frappe.utils.escape_html(item_code)}</span>
                                </div>
                            </div>
                            <div class="sl-voucher-meta-row">
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">当前结存参考:</span>
                                    <span class="sl-voucher-meta-val text-success"><strong>${me.format_num(current_stock)}</strong> ${frappe.utils.escape_html(uom || '')}</span>
                                </div>
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">所属公司:</span>
                                    <span class="sl-voucher-meta-val">${frappe.utils.escape_html(me.filters.company)}</span>
                                </div>
                            </div>
                        </div>
                    `
                },
                {
                    fieldtype: 'Select',
                    fieldname: 'warehouse',
                    label: '出库仓库 (发货仓)',
                    options: availableWarehouses.join('\n'),
                    default: defaultWh,
                    reqd: 1
                },
                {
                    fieldtype: 'Float',
                    fieldname: 'qty',
                    label: `出库数量 (${uom || '单位'})`,
                    default: 1.0,
                    reqd: 1
                },
                {
                    fieldtype: 'Select',
                    fieldname: 'purpose',
                    label: '出库业务性质',
                    options: 'Material Issue\nMaterial Transfer\nManufacture',
                    default: 'Material Issue',
                    reqd: 1
                },
                {
                    fieldtype: 'Date',
                    fieldname: 'posting_date',
                    label: '出库记账日期',
                    default: window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.get_today()),
                    reqd: 1
                },
                {
                    fieldtype: 'Small Text',
                    fieldname: 'remarks',
                    label: '领用人 / 领用用途说明 (如: 车间生产领用、维修领料等)'
                },
                {
                    fieldtype: 'Check',
                    fieldname: 'submit_direct',
                    label: '直接过账提交 (勾选后直接生效并更新库存，不勾选则保存为草稿)',
                    default: 1
                }
            ],
            primary_action_label: '确认出库 (直接提交生效)',
            primary_action: function (values) {
                if (d._isSubmitting) return;
                const qtyVal = parseFloat(values.qty);
                if (isNaN(qtyVal) || qtyVal <= 0) {
                    frappe.msgprint('出库数量必须大于 0');
                    return;
                }

                const isDirectSubmit = values.submit_direct ? 1 : 0;

                d._isSubmitting = true;
                d.get_primary_btn().prop('disabled', true);
                frappe.call({
                    method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.create_quick_stock_issue',
                    args: {
                        company: me.filters.company,
                        item_code: item_code,
                        warehouse: values.warehouse,
                        qty: qtyVal,
                        purpose: values.purpose || 'Material Issue',
                        posting_date: values.posting_date,
                        remarks: values.remarks,
                        submit_doc: isDirectSubmit
                    },
                    callback: function (res) {
                        d._isSubmitting = false;
                        d.get_primary_btn().prop('disabled', false);
                        if (res && res.message) {
                            d.hide();
                            const docname = res.message.name;
                            const isSubmitted = res.message.is_submitted;
                            frappe.show_alert({
                                message: isSubmitted 
                                    ? `出库单 ${docname} 已成功过账提交生效，出库 ${qtyVal} ${uom || ''}！`
                                    : `出库单草稿 ${docname} 已创建！`,
                                indicator: isSubmitted ? 'green' : 'blue'
                            }, 7);

                            // 实时微更新：主台账与全景弹窗无感同步刷新
                            me.fetch_data();
                            if (me.$body.find('.sl-modal-wrapper').hasClass('active')) {
                                me.fetch_modal_history();
                            }
                        }
                    },
                    error: function () {
                        d._isSubmitting = false;
                        d.get_primary_btn().prop('disabled', false);
                    }
                });
            },
            secondary_action_label: '✕ 取消',
            secondary_action: function () {
                d.hide();
            }
        });

        d.show();
        d.set_value('submit_direct', 1);

        // 双重安全退出保障：右上角注入常驻醒目的 ✕ 关闭按钮
        const $header = d.$wrapper.find('.modal-header');
        $header.css('position', 'relative');
        if (!$header.find('.sl-dialog-close-btn').length) {
            const $closeBtn = $('<button type="button" class="sl-dialog-close-btn" title="关闭 (Esc)">✕</button>');
            $closeBtn.on('click', () => d.hide());
            $header.append($closeBtn);
        }
    }

    // ============================================================
    // 单据快速穿透弹窗预览引擎 (Voucher Quick Preview Modal)
    // ============================================================
    open_voucher_quick_dialog(voucher_type, voucher_no) {
        const me = this;
        const isOutbound = (voucher_type === 'Stock Entry' || voucher_type === 'Delivery Note');
        const defaultTitle = isOutbound ? `出库单明细 · ${frappe.utils.escape_html(voucher_no)}` : `入库单明细 · ${frappe.utils.escape_html(voucher_no)}`;

        const d = new frappe.ui.Dialog({
            title: defaultTitle,
            size: 'large',
            static: true,
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'preview_html',
                }
            ],
            primary_action_label: '完整单据详情',
            primary_action: function () {
                window.open(`/app/${frappe.router.slug(voucher_type)}/${encodeURIComponent(voucher_no)}`, '_blank');
            },
            secondary_action_label: '关闭',
            secondary_action: function () {
                d.hide();
            }
        });

        d.fields_dict.preview_html.$wrapper.html(`
            <div class="sl-loading-state">
                <div class="sl-spinner"></div>
                <div>正在加载 ${frappe.utils.escape_html(voucher_no)} 明细内容...</div>
            </div>
        `);

        d.show();

        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_voucher_quick_detail',
            args: {
                voucher_type: voucher_type,
                voucher_no: voucher_no,
            },
            callback: function (r) {
                if (!r.message) {
                    d.fields_dict.preview_html.$wrapper.html('<div class="sl-empty-state">未能读取该单据明细。</div>');
                    return;
                }
                const v = r.message;
                d.set_title(v.voucher_title || `${v.voucher_type} · ${v.voucher_no}`);

                const isEntryIn = (v.voucher_category === 'inbound');
                const isEntryOut = (v.voucher_category === 'outbound');
                const isEntryTransfer = (v.voucher_category === 'transfer');

                // 区分单据类型徽标
                const badgeClass = isEntryIn ? 'sl-tag-receipt' : (isEntryOut ? 'sl-tag-issue' : 'sl-tag-opening');
                const statusBadge = `<span class="sl-tag-badge ${v.docstatus === 1 ? 'sl-tag-receipt' : 'sl-tag-issue'}">${frappe.utils.escape_html(v.status_label)}</span>`;

                // 供应商 / 客户 / 经办人
                let partyMeta = '';
                if (isEntryIn && v.supplier) {
                    partyMeta = `
                        <div class="sl-voucher-meta-item">
                            <span class="sl-voucher-meta-lbl">供货厂商:</span>
                            <span class="sl-voucher-meta-val">${frappe.utils.escape_html(v.supplier)}</span>
                        </div>
                    `;
                } else if (isEntryOut && v.customer) {
                    partyMeta = `
                        <div class="sl-voucher-meta-item">
                            <span class="sl-voucher-meta-lbl">领料客户:</span>
                            <span class="sl-voucher-meta-val">${frappe.utils.escape_html(v.customer)}</span>
                        </div>
                    `;
                }

                // 表头定制
                let colHeaders = '';
                if (isEntryIn) {
                    colHeaders = `
                        <th class="sl-th text-center">#</th>
                        <th class="sl-th">物料编码</th>
                        <th class="sl-th">物料名称</th>
                        <th class="sl-th">供货源头 / 供应商</th>
                        <th class="sl-th sl-col-group-in">收货目标仓库</th>
                        <th class="sl-th sl-col-group-in text-right">入库数量</th>
                    `;
                } else if (isEntryOut) {
                    colHeaders = `
                        <th class="sl-th text-center">#</th>
                        <th class="sl-th">物料编码</th>
                        <th class="sl-th">物料名称</th>
                        <th class="sl-th sl-col-group-out">出库发货仓库</th>
                        <th class="sl-th">领用用途 / 客户</th>
                        <th class="sl-th sl-col-group-out text-right">出库数量</th>
                    `;
                } else {
                    colHeaders = `
                        <th class="sl-th text-center">#</th>
                        <th class="sl-th">物料编码</th>
                        <th class="sl-th">物料名称</th>
                        <th class="sl-th">源调出仓库</th>
                        <th class="sl-th">目标调入仓库</th>
                        <th class="sl-th text-right">调拨数量</th>
                    `;
                }

                // 行项目生成
                let itemsHtml = '';
                (v.items || []).forEach(it => {
                    const qtyFmt = isEntryIn 
                        ? `<span class="sl-val-in"><strong>+${me.format_num(it.qty)}</strong> ${frappe.utils.escape_html(it.uom)}</span>`
                        : (isEntryOut 
                            ? `<span class="sl-val-out"><strong>-${me.format_num(it.qty)}</strong> ${frappe.utils.escape_html(it.uom)}</span>`
                            : `<strong>${me.format_num(it.qty)}</strong> ${frappe.utils.escape_html(it.uom)}`);

                    itemsHtml += `
                        <tr class="sl-row">
                            <td class="sl-td text-center">${it.idx}</td>
                            <td class="sl-td"><strong>${frappe.utils.escape_html(it.item_code)}</strong></td>
                            <td class="sl-td">${frappe.utils.escape_html(it.item_name)}</td>
                            <td class="sl-td">${frappe.utils.escape_html(it.source_warehouse)}</td>
                            <td class="sl-td">${frappe.utils.escape_html(it.target_warehouse)}</td>
                            <td class="sl-td sl-td-num">${qtyFmt}</td>
                        </tr>
                    `;
                });

                const totalQtyDisplay = isEntryIn
                    ? `<span class="sl-val-in">+${me.format_num(v.total_qty)}</span>`
                    : (isEntryOut ? `<span class="sl-val-out">-${me.format_num(v.total_qty)}</span>` : `${me.format_num(v.total_qty)}`);

                const previewContent = `
                    <div class="sl-voucher-preview-container">
                        <div class="sl-voucher-meta-card">
                            <div class="sl-voucher-meta-row">
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">业务性质:</span>
                                    <span class="sl-tag-badge ${badgeClass}">${frappe.utils.escape_html(v.purpose_label)}</span>
                                </div>
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">记账时间:</span>
                                    <span class="sl-voucher-meta-val">${frappe.utils.escape_html(v.posting_date)} ${frappe.utils.escape_html(v.posting_time)}</span>
                                </div>
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">单据状态:</span>
                                    ${statusBadge}
                                </div>
                            </div>
                            <div class="sl-voucher-meta-row">
                                <div class="sl-voucher-meta-item">
                                    <span class="sl-voucher-meta-lbl">所属公司:</span>
                                    <span class="sl-voucher-meta-val">${frappe.utils.escape_html(v.company)}</span>
                                </div>
                                ${partyMeta}
                                <div class="sl-voucher-meta-item sl-voucher-meta-full">
                                    <span class="sl-voucher-meta-lbl">用途/领用说明:</span>
                                    <span class="sl-voucher-meta-val text-muted">${frappe.utils.escape_html(v.remarks || '-')}</span>
                                </div>
                            </div>
                        </div>

                        <div class="sl-voucher-table-wrapper">
                            <table class="sl-table">
                                <colgroup>
                                    <col class="sl-cg-vp-idx">
                                    <col class="sl-cg-vp-code">
                                    <col class="sl-cg-vp-name">
                                    <col class="sl-cg-vp-swh">
                                    <col class="sl-cg-vp-twh">
                                    <col class="sl-cg-vp-qty">
                                </colgroup>
                                <thead class="sl-thead">
                                    <tr>
                                        ${colHeaders}
                                    </tr>
                                </thead>
                                <tbody>
                                    ${itemsHtml || '<tr><td colspan="6" class="sl-td text-center">无物料行项目</td></tr>'}
                                </tbody>
                                <tfoot class="sl-tfoot">
                                    <tr>
                                        <td class="sl-tf-td text-center">合计</td>
                                        <td class="sl-tf-td" colspan="4">共 ${(v.items || []).length} 项物料</td>
                                        <td class="sl-tf-td sl-td-num"><strong>${totalQtyDisplay}</strong></td>
                                    </tr>
                                </tfoot>
                            </table>
                        </div>
                    </div>
                `;
                d.fields_dict.preview_html.$wrapper.html(previewContent);
            },
            error: function () {
                d.fields_dict.preview_html.$wrapper.html('<div class="sl-empty-state">加载单据明细失败，请稍后重试。</div>');
            }
        });
    }
}
