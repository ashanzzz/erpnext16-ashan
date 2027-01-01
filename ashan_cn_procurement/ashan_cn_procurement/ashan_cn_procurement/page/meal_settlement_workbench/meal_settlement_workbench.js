// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

const mealEsc = (v) => (
    window.AshanUI && typeof window.AshanUI.escapeHtml === 'function'
        ? window.AshanUI.escapeHtml(v)
        : (window.frappe && frappe.utils && typeof frappe.utils.escape_html === 'function'
            ? frappe.utils.escape_html(String(v == null ? '' : v))
            : String(v == null ? '' : v))
);

frappe.pages['meal-settlement-workbench'].on_page_load = function(wrapper) {
    wrapper.meal_settlement_wb = new MealSettlementWorkbench(wrapper);
    wrapper.meal_settlement_wb._skipInitialShow = true;
};

frappe.pages['meal-settlement-workbench'].on_page_show = function(wrapper) {
    const wb = wrapper.meal_settlement_wb;
    if (!wb) return;
    if (!wb.periodSelector && typeof wb.mount_period_selector === 'function') {
        wb.mount_period_selector();
    }
    if (typeof wb.bind_hotkeys === 'function') {
        wb.bind_hotkeys();
    }
    if (wb._skipInitialShow) {
        wb._skipInitialShow = false;
        return;
    }
    if (!wb.hasPendingChanges && !wb.is_saving) wb.load_data(wb.current_month);
};

frappe.pages['meal-settlement-workbench'].on_page_hide = function(wrapper) {
    const wb = wrapper.meal_settlement_wb;
    if (wb) {
        wb._skipInitialShow = false;
        if (wb.save_timeout) {
            clearTimeout(wb.save_timeout);
            wb.save_timeout = null;
            if (wb.hasPendingChanges && !wb.is_saving) wb.execute_save(false);
        }
        if (wb.periodSelector && typeof wb.periodSelector.destroy === 'function') {
            wb.periodSelector.destroy();
            wb.periodSelector = null;
        }
    }
    if (window.AshanUI) {
        if (typeof window.AshanUI.unbindGlobalHotkeys === 'function') {
            window.AshanUI.unbindGlobalHotkeys('mealHotkeys');
        }
        if (typeof window.AshanUI.cleanupScopedListeners === 'function') {
            window.AshanUI.cleanupScopedListeners(wrapper, 'mealHotkeys');
        }
    }
};

class MealSettlementWorkbench {
    constructor(wrapper) {
        this.wrapper = wrapper;
        this.page = frappe.ui.make_app_page({
            parent: wrapper,
            title: __('工作餐费月结工作台'),
            single_column: true
        });

        const now = new Date();
        this.current_year = now.getFullYear();
        this.current_month_num = now.getMonth() + 1;
        this.current_month = `${this.current_year}-${String(this.current_month_num).padStart(2, '0')}`;

        this.workbench_data = null;
        this.save_timeout = null;
        this.is_saving = false;
        this.hasPendingChanges = false;
        this.editVersion = 0;
        this._isLoading = false;
        this._initialLoadDone = false;
        this.saveIndicator = null;
        this.periodSelector = null;

        this.init();
    }

    init() {
        this.render_layout();
        this.bind_events();
        this.load_data(this.current_month);
    }

    render_layout() {
        this.$wrapper = $(`
            <div class="meal-workbench-container">
                <!-- ❶ 顶部统一单行控制栏 -->
                <div class="meal-top-bar">
                    <div class="meal-bar-left">
                        <div class="meal-page-title">
                            <strong>吉众 & 祺富 员工工作餐月结</strong>
                        </div>

                        <!-- 稳态零位移自动保存指示器 (AshanUI Kit 挂载点) -->
                        <div id="mount-save-indicator"></div>

                        <!-- 统一年月账期选择器 (AshanUI Kit 挂载点) -->
                        <div id="mount-period-selector"></div>

                        <!-- 基准单价控制区 (带显式保存应用按钮) -->
                        <div class="meal-price-control-box">
                            <span class="meal-price-label">基准单价:</span>
                            <div class="meal-price-input-wrap">
                                <input type="number" step="0.5" id="inp-base-price" class="inp-base-price" value="15.0" />
                                <span class="meal-price-unit">元/份</span>
                            </div>
                            <button class="btn-apply-base-price" id="btn-apply-base-price" title="保存基准单价并同步重新核算全月日明细">
                                保存并应用
                            </button>
                        </div>
                    </div>

                    <div class="meal-bar-right">
                        <button class="btn-meal-outline" id="btn-upload-excel">
                            导入订餐 Excel
                        </button>
                        <button class="btn-meal-outline" id="btn-export-excel">
                            导出 1:1 Excel
                        </button>
                        <button class="btn-meal-outline" id="btn-print-summary">
                            单证预览/打印
                        </button>
                        <button class="btn-meal-danger" id="btn-clear-month" title="清空当月所有用餐明细数据">
                            清空本月
                        </button>
                        <button class="btn-meal-primary" id="btn-save-draft" title="手动保存当前草稿 (快捷键: Ctrl+S)">
                            保存草稿
                        </button>
                        <button class="btn-meal-primary" id="btn-finalize-settlement" style="background: #059669; border-color: #047857;">
                            完成本月核定
                        </button>
                    </div>
                </div>

                <!-- ❷ KPI 统计卡片看板 -->
                <div class="meal-kpi-grid">
                    <div class="meal-kpi-card qifu">
                        <div class="meal-kpi-label">
                            <span>祺富机械用餐</span>
                            <span id="kpi-qifu-price-tag">¥15.00/份</span>
                        </div>
                        <div class="meal-kpi-count" id="kpi-qifu-count">0 份</div>
                        <div class="meal-kpi-amount">餐费合计: <strong id="kpi-qifu-amount" style="color: #1d4ed8;">¥ 0.00</strong></div>
                    </div>
                    <div class="meal-kpi-card jizhong">
                        <div class="meal-kpi-label">
                            <span>吉众机电用餐</span>
                            <span id="kpi-jizhong-price-tag">¥15.00/份</span>
                        </div>
                        <div class="meal-kpi-count" id="kpi-jizhong-count">0 份</div>
                        <div class="meal-kpi-amount">餐费合计: <strong id="kpi-jizhong-amount" style="color: #047857;">¥ 0.00</strong></div>
                    </div>
                    <div class="meal-kpi-card total">
                        <div class="meal-kpi-label">
                            <span>两公司总用餐</span>
                            <span>全月合计</span>
                        </div>
                        <div class="meal-kpi-count" id="kpi-total-count">0 份</div>
                        <div class="meal-kpi-amount">支出总额: <strong id="kpi-total-amount" style="color: #ea580c;">¥ 0.00</strong></div>
                    </div>
                    <div class="meal-kpi-card avg">
                        <div class="meal-kpi-label">
                            <span>日均餐费支出</span>
                            <span>均摊标准</span>
                        </div>
                        <div class="meal-kpi-count" id="kpi-avg-amount">¥ 0.00</div>
                        <div class="meal-kpi-amount">经办权限: <span style="color: #10b981; font-weight: 600;">吉众/祺富互通</span></div>
                    </div>
                </div>

                <!-- ❸ 每日明细录入表格 -->
                <div class="meal-table-card">
                    <div class="meal-table-wrap">
                        <table class="meal-table" id="table-meal-records">
                            <thead>
                                <tr>
                                    <th style="width: 110px;">日期</th>
                                    <th style="width: 70px;">星期</th>
                                    <th style="width: 95px;">节假日/类型</th>
                                    <th style="width: 105px; background: #eff6ff; color: #1e40af;">祺富数量</th>
                                    <th style="width: 105px; background: #ecfdf5; color: #065f46;">吉众数量</th>
                                    <th style="width: 90px;">餐费单价</th>
                                    <th style="width: 110px; text-align: right;">祺富金额</th>
                                    <th style="width: 110px; text-align: right;">吉众金额</th>
                                    <th style="width: 105px;">用餐数量合计</th>
                                    <th style="width: 120px; text-align: right; font-weight: 700;">金额合计</th>
                                    <th style="min-width: 150px; text-align: left;">备注</th>
                                </tr>
                            </thead>
                            <tbody id="tbody-meal-records">
                                <tr><td colspan="11" style="text-align: center; padding: 40px; color: #94a3b8;">正在加载餐费数据...</td></tr>
                            </tbody>
                            <tfoot id="tfoot-meal-records">
                                <tr>
                                    <td colspan="3" style="text-align: center; font-weight: 700;">全月合计</td>
                                    <td id="foot-qifu-count" style="color: #1d4ed8; font-weight: 700;">0</td>
                                    <td id="foot-jizhong-count" style="color: #047857; font-weight: 700;">0</td>
                                    <td>—</td>
                                    <td id="foot-qifu-amount" style="text-align: right; font-weight: 700; color: #1d4ed8;">¥ 0.00</td>
                                    <td id="foot-jizhong-amount" style="text-align: right; font-weight: 700; color: #047857;">¥ 0.00</td>
                                    <td id="foot-total-count" style="font-weight: 700;">0</td>
                                    <td id="foot-total-amount" style="text-align: right; font-weight: 700; color: #ea580c;">¥ 0.00</td>
                                    <td></td>
                                </tr>
                            </tfoot>
                        </table>
                    </div>
                </div>
            </div>
        `);
        this.page.main.append(this.$wrapper);

        // 挂载 AshanUI 组件
        if (window.AshanUI) {
            this.saveIndicator = window.AshanUI.createSaveIndicator(
                this.$wrapper.find('#mount-save-indicator'),
                { initialText: '草稿录入中' }
            );

            this.mount_period_selector();
            this.bind_hotkeys();
        }
    }

    mount_period_selector() {
        if (this.periodSelector && typeof this.periodSelector.destroy === 'function') {
            this.periodSelector.destroy();
            this.periodSelector = null;
        }
        if (window.AshanUI && typeof window.AshanUI.renderPeriodSelector === 'function') {
            const $mount = this.$wrapper.find('#mount-period-selector');
            if ($mount.length) {
                if (typeof $mount.empty === 'function') {
                    $mount.empty();
                }
                const self = this;
                this.periodSelector = window.AshanUI.renderPeriodSelector(
                    $mount,
                    {
                        currentYear: self.current_year,
                        currentMonth: self.current_month_num,
                        onChange: function(year, month) {
                            if (self.hasPendingChanges || self.is_saving) {
                                self.periodSelector.setPeriod(self.current_year, self.current_month_num, false);
                                frappe.msgprint(__('请先保存当前月份的餐费明细，再切换月份。'));
                                return;
                            }
                            self.current_year = year;
                            self.current_month_num = month;
                            self.current_month = `${year}-${String(month).padStart(2, '0')}`;
                            self.load_data(self.current_month);
                        }
                    }
                );
            }
        }
    }

    bind_hotkeys() {
        const self = this;
        if (window.AshanUI && typeof window.AshanUI.bindGlobalHotkeys === 'function') {
            window.AshanUI.bindGlobalHotkeys(
                {
                    onSave: () => {
                        self.save_data_explicit();
                    }
                },
                {
                    wrapper: this.page && this.page.wrapper ? this.page.wrapper[0] : this.wrapper,
                    namespace: 'mealHotkeys'
                }
            );
        }
    }

    bind_events() {
        const self = this;

        // 基准单价【💾 保存并应用】按钮
        this.$wrapper.find('#btn-apply-base-price').on('click', () => {
            self.apply_base_price_to_all();
        });

        // 基准单价输入框回车直接保存并应用
        this.$wrapper.find('#inp-base-price').on('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                self.apply_base_price_to_all();
            }
        });

        // 清空本月明细按钮
        this.$wrapper.find('#btn-clear-month').on('click', () => {
            self.clear_month_data();
        });

        // 按钮事件
        this.$wrapper.find('#btn-save-draft').on('click', () => {
            self.save_data_explicit();
        });

        this.$wrapper.find('#btn-finalize-settlement').on('click', () => {
            if (self.workbench_data && self.workbench_data.status === '已核定') {
                self.revert_settlement();
            } else {
                self.finalize_settlement();
            }
        });

        this.$wrapper.find('#btn-upload-excel').on('click', () => {
            self.open_upload_dialog();
        });

        this.$wrapper.find('#btn-export-excel').on('click', () => {
            self.export_excel();
        });

        this.$wrapper.find('#btn-print-summary').on('click', () => {
            self.print_summary();
        });
    }

    apply_base_price_to_all() {
        if (this._isLoading || this.is_saving || this.workbench_data?.settlement_month !== this.current_month) return;
        const newPrice = flt(this.$wrapper.find('#inp-base-price').val());
        if (newPrice <= 0) {
            frappe.msgprint(__('基准单价必须大于 0 元/份！'));
            return;
        }

        if (this.workbench_data && this.workbench_data.status === '已核定') {
            frappe.msgprint(__('当前月份已核定锁定，无法修改基准单价！如需调整请先点击【取消核定】。'));
            return;
        }

        if (this.workbench_data && this.workbench_data.daily_records) {
            this.workbench_data.daily_records.forEach(r => {
                r.meal_price = newPrice;
                r.qifu_amount = flt(flt(r.qifu_count) * newPrice, 2);
                r.jizhong_amount = flt(flt(r.jizhong_count) * newPrice, 2);
                r.total_amount = flt(r.qifu_amount + r.jizhong_amount, 2);
            });
            this.recalculate_totals_only();
            this.workbench_data.default_meal_price = newPrice;
            this.recalculate_and_render_all();
            this.editVersion = (this.editVersion || 0) + 1;
            this.hasPendingChanges = true;
            clearTimeout(this.save_timeout);
            this.execute_save(true);
        }
    }

    clear_month_data() {
        if (!this.month_ready()) return;
        const self = this;
        if (this.workbench_data && this.workbench_data.status === '已核定') {
            frappe.msgprint(__('当前月份已核定锁定，无法清空数据！'));
            return;
        }

        frappe.confirm(
            `确定要清空 <b>${mealEsc(self.current_month)}</b> 的所有用餐明细数据吗？<br><br><span class="text-danger">清空后用餐数量将全部重置为 0 份，金额清零。您可重新导入 Excel 或手动录入。</span>`,
            () => {
                const $btn = self.$wrapper.find('#btn-clear-month');
                const runClear = () => new Promise((resolve) => {
                    frappe.call({
                        method: 'ashan_cn_procurement.services.meal_settlement.clear_meal_workbench_data',
                        args: { settlement_month: self.current_month },
                        callback: (r) => {
                            if (r.message) {
                                self.workbench_data = r.message;
                                self.render_data();
                                frappe.show_alert({ message: __('本月明细已清空'), indicator: 'blue' });
                            }
                            resolve();
                        },
                        error: () => {
                            frappe.show_alert({ message: __('清空本月明细失败，请稍后重试'), indicator: 'red' });
                            resolve();
                        }
                    });
                });
                if (window.AshanUI && typeof window.AshanUI.runActionWithLock === 'function') {
                    window.AshanUI.runActionWithLock($btn, runClear);
                } else {
                    $btn.prop('disabled', true);
                    runClear().finally(() => $btn.prop('disabled', false));
                }
            }
        );
    }

    load_data(month) {
        const self = this;
        if (this._isLoading || this.hasPendingChanges || this.is_saving) return;
        this._isLoading = true;
        this.$wrapper.find('.meal-input-count, .meal-input-remark').prop('disabled', true);
        frappe.call({
            method: 'ashan_cn_procurement.services.meal_settlement.get_meal_workbench_data',
            args: { settlement_month: month },
            callback: (r) => {
                self._isLoading = false;
                if (month !== self.current_month) return self.load_data(self.current_month);
                self._initialLoadDone = true;
                if (r.message?.settlement_month === month) {
                    self.workbench_data = r.message;
                    self.render_data();
                } else {
                    frappe.msgprint(__('返回的餐费账期不一致，请刷新后重试。'));
                }
            },
            error: () => {
                self._isLoading = false;
                if (month !== self.current_month) return self.load_data(self.current_month);
                frappe.show_alert({ message: __('加载餐费月结数据失败，请刷新重试'), indicator: 'red' });
            }
        });
    }

    render_data() {
        const data = this.workbench_data;
        if (!data) return;

        const defaultPrice = flt(data.default_meal_price || 15.0);
        this.$wrapper.find('#inp-base-price').val(defaultPrice.toFixed(2));
        this.$wrapper.find('#kpi-qifu-price-tag, #kpi-jizhong-price-tag').text(`¥${defaultPrice.toFixed(2)}/份`);

        const isFinalized = data.status === '已核定';

        if (this.saveIndicator) {
            if (isFinalized) {
                this.saveIndicator.setLocked('已核定锁定');
            } else {
                this.saveIndicator.setSaved();
            }
        }

        if (isFinalized) {
            this.$wrapper.find('#btn-finalize-settlement')
                .text('取消核定 (重新录入)')
                .css({ 'background': '#64748b', 'border-color': '#475569' });
            this.$wrapper.find('#inp-base-price, #btn-apply-base-price, #btn-clear-month, #btn-upload-excel, #btn-save-draft')
                .prop('disabled', true).css('opacity', '0.6');
        } else {
            this.$wrapper.find('#btn-finalize-settlement')
                .text('完成本月核定')
                .css({ 'background': '#059669', 'border-color': '#047857' });
            this.$wrapper.find('#inp-base-price, #btn-apply-base-price, #btn-clear-month, #btn-upload-excel, #btn-save-draft')
                .prop('disabled', false).css('opacity', '1');
        }

        this.render_kpis(data.kpis);
        this.render_table(data.daily_records, isFinalized);
    }

    render_kpis(kpis) {
        kpis = kpis || {};
        const fmt = window.AshanUI ? window.AshanUI.formatMoney : (v) => `¥ ${format_currency(v)}`;

        this.$wrapper.find('#kpi-qifu-count').text(`${kpis.qifu_total_count || 0} 份`);
        this.$wrapper.find('#kpi-qifu-amount').text(fmt(kpis.qifu_total_amount || 0));

        this.$wrapper.find('#kpi-jizhong-count').text(`${kpis.jizhong_total_count || 0} 份`);
        this.$wrapper.find('#kpi-jizhong-amount').text(fmt(kpis.jizhong_total_amount || 0));

        this.$wrapper.find('#kpi-total-count').text(`${kpis.grand_total_count || 0} 份`);
        this.$wrapper.find('#kpi-total-amount').text(fmt(kpis.grand_total_amount || 0));

        this.$wrapper.find('#kpi-avg-amount').text(`${fmt(kpis.average_daily_amount || 0)} / 天`);

        // 表尾汇总
        this.$wrapper.find('#foot-qifu-count').text(kpis.qifu_total_count || 0);
        this.$wrapper.find('#foot-qifu-amount').text(fmt(kpis.qifu_total_amount || 0));
        this.$wrapper.find('#foot-jizhong-count').text(kpis.jizhong_total_count || 0);
        this.$wrapper.find('#foot-jizhong-amount').text(fmt(kpis.jizhong_total_amount || 0));
        this.$wrapper.find('#foot-total-count').text(kpis.grand_total_count || 0);
        this.$wrapper.find('#foot-total-amount').text(fmt(kpis.grand_total_amount || 0));
    }

    render_table(records, isFinalized = false) {
        const self = this;
        const fmt = window.AshanUI ? window.AshanUI.formatMoney : (v) => `¥ ${format_currency(v)}`;
        const $tbody = this.$wrapper.find('#tbody-meal-records');
        $tbody.empty();

        if (!records || !records.length) {
            $tbody.html('<tr><td colspan="11" style="text-align: center; padding: 40px; color: #94a3b8;">本月暂无订餐数据</td></tr>');
            return;
        }

        records.forEach((r, idx) => {
            const isWeekend = r.day_of_week === '周六' || r.day_of_week === '周日';
            const rowClass = r.is_holiday ? 'row-holiday' : (isWeekend ? 'row-weekend' : '');
            let typeBadge = '<span style="color:#64748b; font-size:11px;">工作日</span>';
            if (r.is_holiday) {
                typeBadge = `<span style="background:#fef3c7; color:#b45309; padding:2px 6px; border-radius:4px; font-size:11px; font-weight:600;">${r.holiday_name || '节假日'}</span>`;
            } else if (isWeekend) {
                typeBadge = '<span style="background:#f1f5f9; color:#64748b; padding:2px 6px; border-radius:4px; font-size:11px;">周末</span>';
            }

            const disabledAttr = isFinalized ? 'disabled' : '';

            const $tr = $(`
                <tr class="${rowClass}" data-idx="${idx}">
                    <td><strong>${mealEsc(r.dining_date)}</strong></td>
                    <td style="color: ${isWeekend ? '#ef4444' : '#475569'}; font-weight: ${isWeekend ? '600' : 'normal'};">${r.day_of_week}</td>
                    <td>${typeBadge}</td>
                    <td>
                        <input type="number" min="0" class="meal-input-count inp-qifu" data-field="qifu_count" value="${r.qifu_count}" ${disabledAttr} />
                    </td>
                    <td>
                        <input type="number" min="0" class="meal-input-count inp-jizhong" data-field="jizhong_count" value="${r.jizhong_count}" ${disabledAttr} />
                    </td>
                    <td>
                        <input type="number" step="0.5" class="meal-input-count inp-price" data-field="meal_price" value="${r.meal_price}" style="width: 55px; font-size: 12px;" ${disabledAttr} />
                    </td>
                    <td style="text-align: right; color: #1d4ed8; font-weight: 600;" class="cell-qifu-amt">${fmt(r.qifu_amount)}</td>
                    <td style="text-align: right; color: #047857; font-weight: 600;" class="cell-jizhong-amt">${fmt(r.jizhong_amount)}</td>
                    <td style="font-weight: 700;" class="cell-total-cnt">${r.total_count}</td>
                    <td style="text-align: right; font-weight: 700; color: #ea580c;" class="cell-total-amt">${fmt(r.total_amount)}</td>
                    <td>
                        <input type="text" class="meal-input-remark inp-remark" data-field="remark" value="${mealEsc(r.remark || '')}" placeholder="点击添加备注..." ${disabledAttr} />
                    </td>
                </tr>
            `);
            $tr.find('td').eq(1).text(r.day_of_week || '');
            if (r.is_holiday) {
                $tr.find('td').eq(2).find('span').text(r.holiday_name || '节假日');
            }

            // 输入监听与防抖自动保存
            $tr.find('.meal-input-count, .meal-input-remark').on('input change', function() {
                const field = $(this).attr('data-field');
                const val = $(this).val();
                if (field === 'qifu_count' || field === 'jizhong_count') {
                    r[field] = cint(val || 0);
                } else if (field === 'meal_price') {
                    r[field] = flt(val || 15.0);
                } else {
                    r[field] = val;
                }
                self.recalculate_row(r, $tr);
                self.trigger_auto_save();
            });

            // 回车跳到下一行同列输入框
            $tr.find('.meal-input-count').on('keydown', function(e) {
                if (e.key === 'Enter') {
                    e.preventDefault();
                    const field = $(this).attr('data-field');
                    const nextTr = $tr.next('tr');
                    if (nextTr.length) {
                        nextTr.find(`input[data-field="${field}"]`).focus().select();
                    }
                }
            });

            $tbody.append($tr);
        });
    }

    recalculate_row(r, $tr) {
        const fmt = window.AshanUI ? window.AshanUI.formatMoney : (v) => `¥ ${format_currency(v)}`;
        const price = flt(r.meal_price || 15.0);
        r.qifu_amount = flt(flt(r.qifu_count || 0) * price, 2);
        r.jizhong_amount = flt(flt(r.jizhong_count || 0) * price, 2);
        r.total_count = cint(r.qifu_count || 0) + cint(r.jizhong_count || 0);
        r.total_amount = flt(r.qifu_amount + r.jizhong_amount, 2);

        $tr.find('.cell-qifu-amt').text(fmt(r.qifu_amount));
        $tr.find('.cell-jizhong-amt').text(fmt(r.jizhong_amount));
        $tr.find('.cell-total-cnt').text(r.total_count);
        $tr.find('.cell-total-amt').text(fmt(r.total_amount));

        this.recalculate_totals_only();
    }

    recalculate_and_render_all() {
        this.render_data();
    }

    recalculate_totals_only() {
        const records = this.workbench_data.daily_records || [];
        let q_cnt = 0, q_amt = 0.0, j_cnt = 0, j_amt = 0.0;
        records.forEach(r => {
            q_cnt += cint(r.qifu_count || 0);
            q_amt += flt(r.qifu_amount || 0);
            j_cnt += cint(r.jizhong_count || 0);
            j_amt += flt(r.jizhong_amount || 0);
        });
        const kpis = {
            qifu_total_count: q_cnt,
            qifu_total_amount: flt(q_amt, 2),
            jizhong_total_count: j_cnt,
            jizhong_total_amount: flt(j_amt, 2),
            grand_total_count: q_cnt + j_cnt,
            grand_total_amount: flt(q_amt + j_amt, 2),
            average_daily_amount: flt((q_amt + j_amt) / Math.max(1, records.length), 2)
        };
        this.workbench_data.kpis = kpis;
        this.render_kpis(kpis);
    }

    trigger_auto_save() {
        const self = this;
        this.hasPendingChanges = true;
        this.editVersion = (this.editVersion || 0) + 1;
        clearTimeout(this.save_timeout);
        if (this.saveIndicator) {
            this.saveIndicator.setSaving('正在自动保存...');
        }

        this.save_timeout = setTimeout(() => {
            self.execute_save(false);
        }, 800);
    }

    save_data_explicit() {
        clearTimeout(this.save_timeout);
        this.execute_save(true);
    }

    execute_save(show_alert = true) {
        const self = this;
        if (!this.workbench_data || this.workbench_data.status === '已核定' || this.is_saving || this._isLoading) return;
        const month = this.current_month;
        if (this.workbench_data.settlement_month !== month) {
            frappe.msgprint(__('明细与当前账期不一致，已停止保存。请刷新后核对。'));
            return;
        }
        const version = this.editVersion;
        this.hasPendingChanges = true;
        this.is_saving = true;
        const $saveBtn = this.$wrapper.find('#btn-save-draft');
        $saveBtn.prop('disabled', true);
        if (this.saveIndicator) {
            this.saveIndicator.setSaving(show_alert ? '正在保存草稿...' : '正在自动保存...');
        }

        frappe.call({
            method: 'ashan_cn_procurement.services.meal_settlement.save_meal_workbench_data',
            args: {
                settlement_month: self.current_month,
                records: JSON.stringify(self.workbench_data.daily_records || []),
                default_meal_price: flt(self.$wrapper.find('#inp-base-price').val()) || 15.0
            },
            callback: (r) => {
                self.is_saving = false;
                $saveBtn.prop('disabled', false);
                if (month !== self.current_month || r.message?.settlement_month !== month) {
                    self.saveIndicator?.setError('未确认保存账期');
                    return;
                }
                if (version !== self.editVersion) {
                    clearTimeout(self.save_timeout);
                    self.execute_save(false);
                    return;
                }
                if (r.message) {
                    self.hasPendingChanges = false;
                    // Keep the objects referenced by each input handler until a full redraw is necessary.
                    const current = self.workbench_data.daily_records;
                    const saved = r.message.daily_records;
                    if (Array.isArray(saved) && current.length === saved.length && current.every((row, i) =>
                        ['dining_date', 'qifu_count', 'jizhong_count', 'meal_price', 'remark', 'qifu_amount', 'jizhong_amount', 'total_count', 'total_amount'].every(key => row[key] === saved[i][key]))) {
                        current.forEach((row, index) => Object.assign(row, saved[index]));
                        self.workbench_data = { ...r.message, daily_records: current };
                        self.render_kpis(r.message.kpis);
                    } else {
                        self.workbench_data = r.message;
                        self.render_data();
                    }
                    if (self.saveIndicator) {
                        self.saveIndicator.setSaved();
                    }
                    if (show_alert) {
                        frappe.show_alert({ message: __('草稿保存成功 (Ctrl+S)'), indicator: 'green' });
                    }
                }
            },
            error: () => {
                self.is_saving = false;
                $saveBtn.prop('disabled', false);
                if (self.saveIndicator) {
                    self.saveIndicator.setError('保存失败');
                }
                frappe.show_alert({ message: __('保存餐费草稿失败，请检查网络后重试'), indicator: 'red' });
            }
        });
    }

    finalize_settlement() {
        if (!this.month_ready()) return;
        const self = this;
        frappe.confirm(__('确定完成本月餐费核定锁定？<br><br><span class="text-warning">核定后本月用餐数据将进入只读保护状态。</span>'), () => {
            const $btn = self.$wrapper.find('#btn-finalize-settlement');
            $btn.prop('disabled', true);
            frappe.call({
                method: 'ashan_cn_procurement.services.meal_settlement.finalize_meal_settlement',
                args: { settlement_month: self.current_month },
                callback: (r) => {
                    $btn.prop('disabled', false);
                    if (r.message) {
                        self.workbench_data = r.message;
                        self.render_data();
                        frappe.show_alert({ message: __('本月餐费已核定锁定'), indicator: 'green' });
                    }
                },
                error: () => {
                    $btn.prop('disabled', false);
                    frappe.show_alert({ message: __('核定锁定失败，请重试'), indicator: 'red' });
                }
            });
        });
    }

    revert_settlement() {
        if (!this.month_ready()) return;
        const self = this;
        frappe.confirm(__('确定要取消当月餐费核定，恢复重新编辑吗？'), () => {
            const $btn = self.$wrapper.find('#btn-finalize-settlement');
            $btn.prop('disabled', true);
            frappe.call({
                method: 'ashan_cn_procurement.services.meal_settlement.revert_finalize_meal_settlement',
                args: { settlement_month: self.current_month },
                callback: (r) => {
                    $btn.prop('disabled', false);
                    if (r.message) {
                        self.workbench_data = r.message;
                        self.render_data();
                        frappe.show_alert({ message: __('已取消核定，恢复编辑状态'), indicator: 'blue' });
                    }
                },
                error: () => {
                    $btn.prop('disabled', false);
                    frappe.show_alert({ message: __('取消核定失败，请重试'), indicator: 'red' });
                }
            });
        });
    }

    open_upload_dialog() {
        if (!this.month_ready()) return;
        const self = this;
        let selectedFile = null;

        let isUploading = false;

        const dlg = new frappe.ui.Dialog({
            title: __('导入员工订餐 Excel 记录'),
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'drop_html',
                    options: `
                        <div class="tax-dropzone-container" style="position: relative;">
                            <input type="file" id="meal-file-input" accept=".xlsx,.xls" style="position: absolute; top:0; left:0; width:100%; height:100%; opacity:0; cursor:pointer;" />
                            <div style="font-size: 14px; font-weight: 600; color: #1e293b;" id="meal-dropzone-text">点击或拖拽《订餐记录.xlsx》到此处</div>
                            <div class="ashan-fs-12 ashan-text-muted ashan-mt-2">系统将自动精准识别 <b>${mealEsc(self.current_month)}</b> 对应 Sheet 并智能提取祺富/吉众用餐数据</div>
                        </div>
                    `
                }
            ],
            primary_action_label: __('开始智能解析并导入'),
            primary_action: () => {
                if (isUploading) return;
                if (!selectedFile) {
                    frappe.msgprint(__('请先选择要上传的 Excel 文件！'));
                    return;
                }

                isUploading = true;
                const $primaryBtn = dlg.get_primary_btn ? dlg.get_primary_btn() : dlg.$wrapper.find('.btn-primary');
                $primaryBtn.prop('disabled', true);

                const formData = new FormData();
                formData.append('file', selectedFile);
                formData.append('settlement_month', self.current_month);

                frappe.show_progress(__('正在解析订餐 Excel...'), 50, 100, __('正在读取对应月份工作表'));

                fetch('/api/method/ashan_cn_procurement.services.meal_settlement.upload_and_parse_meal_excel', {
                    method: 'POST',
                    headers: {
                        'X-Frappe-CSRF-Token': frappe.csrf_token
                    },
                    body: formData
                })
                .then(res => res.json())
                .then(r => {
                    frappe.hide_progress();
                    isUploading = false;
                    $primaryBtn.prop('disabled', false);
                    if (r.exc || r._server_messages) {
                        let err = r.exc || '';
                        try {
                            const msgs = JSON.parse(r._server_messages);
                            err = msgs.map(m => mealEsc(JSON.parse(m).message)).join('<br>');
                        } catch (e) {
                            err = mealEsc(err);
                        }
                        frappe.msgprint({
                            title: __('Excel 解析未匹配'),
                            indicator: 'red',
                            message: err || __('未能从 Excel 中成功识别到当前月份数据，请检查工作表命名！')
                        });
                        return;
                    }

                    if (r.message && (r.message.ok || r.message.status === 'ok')) {
                        dlg.hide();
                        const wbData = r.message.workbench_data || r.message.data;
                        if (wbData) {
                            self.workbench_data = wbData;
                            self.render_data();
                        }
                        const kpis = (wbData && wbData.kpis) || {};
                        const parsedDays = r.message.parsed_count ?? r.message.imported_days ?? ((wbData && wbData.daily_records) ? wbData.daily_records.length : 0);
                        const qifuCnt = r.message.qifu_count ?? kpis.qifu_total_count ?? 0;
                        const jizhongCnt = r.message.jizhong_count ?? kpis.jizhong_total_count ?? 0;
                        const totalAmt = r.message.total_amount ?? kpis.grand_total_amount ?? 0;
                        frappe.msgprint({
                            title: __('Excel 解析导入成功'),
                            indicator: 'green',
                            message: `
                                <b>工作表：</b> ${mealEsc(r.message.sheet_name || '')}<br>
                                <b>解析天数：</b> ${parsedDays} 天<br>
                                <b>祺富总份数：</b> ${qifuCnt} 份<br>
                                <b>吉众总份数：</b> ${jizhongCnt} 份<br>
                                <b>餐费合计：</b> ¥ ${format_currency(totalAmt)}
                            `
                        });
                    } else {
                        frappe.msgprint({
                            title: __('Excel 导入未完成'),
                            indicator: 'orange',
                            message: __('服务器未返回有效的导入结果，请检查文件格式后重试。')
                        });
                    }
                })
                .catch(err => {
                    frappe.hide_progress();
                    isUploading = false;
                    $primaryBtn.prop('disabled', false);
                    frappe.msgprint(__('上传解析失败: ') + mealEsc(err && err.message ? err.message : err));
                });
            }
        });

        dlg.show();

        dlg.$wrapper.find('#meal-file-input').on('change', function(e) {
            if (this.files && this.files[0]) {
                selectedFile = this.files[0];
                dlg.$wrapper.find('#meal-dropzone-text').html(`已选择: <b>${mealEsc(selectedFile.name)}</b> (${(selectedFile.size / 1024).toFixed(1)} KB)`);
            }
        });
    }

    export_excel() {
        if (!this.month_ready()) return;
        const $btn = this.$wrapper.find('#btn-export-excel');
        const url = `/api/method/ashan_cn_procurement.services.meal_settlement.export_meal_settlement_excel?settlement_month=${encodeURIComponent(this.current_month)}`;
        if (window.AshanUI && typeof window.AshanUI.runActionWithLock === 'function') {
            window.AshanUI.runActionWithLock($btn, () => {
                window.open(url);
                return new Promise((resolve) => setTimeout(resolve, 400));
            });
        } else {
            window.open(url);
        }
    }

    month_ready() {
        if (this._isLoading || this.is_saving || this.hasPendingChanges ||
            this.workbench_data?.settlement_month !== this.current_month) {
            frappe.msgprint(__('请等待当前月份加载或保存完成，核对账期后再操作。'));
            return false;
        }
        return true;
    }

    print_summary() {
        if (!this.month_ready()) return;
        const { daily_records: rows, kpis, settlement_month: month, default_meal_price: price, status } = this.workbench_data;
        const fields = ['qifu_count', 'jizhong_count', 'total_count', 'qifu_amount', 'jizhong_amount', 'total_amount'];
        const totals = ['qifu_total_count', 'jizhong_total_count', 'grand_total_count', 'qifu_total_amount', 'jizhong_total_amount', 'grand_total_amount'];
        const valid = value => value != null && String(value).trim() !== '' && Number.isFinite(Number(value));
        const [year, number] = month.split('-').map(Number);
        const days = new Date(Date.UTC(year, number, 0)).getUTCDate();
        const invalid = !Array.isArray(rows) || rows.length !== days || !valid(price) ||
            rows.some((row, index) => row.dining_date !== `${month}-${String(index + 1).padStart(2, '0')}` ||
                !valid(row.meal_price) || fields.some(key => !valid(row[key])) ||
                Number(row.qifu_count) + Number(row.jizhong_count) !== Number(row.total_count) ||
                Math.abs(Number(row.qifu_amount) + Number(row.jizhong_amount) - Number(row.total_amount)) >= 0.005) ||
            fields.some((field, index) => {
                const factor = index < 3 ? 1 : 100;
                const expected = kpis?.[totals[index]];
                return !valid(expected) || rows.reduce((sum, row) => sum + Math.round(Number(row[field]) * factor), 0) !== Math.round(Number(expected) * factor);
            });
        if (invalid) {
            frappe.msgprint(__('餐费明细、日期或合计与账期不符，请重新加载并核对。'));
            return;
        }
        const money = AshanUI.formatMoney;
        AshanUI.printExcelPayload({
            css: `
                @page { size: A4 portrait; margin: 10mm; }
                h2 { text-align: center; margin: 0 0 0.5em; }
                .meal-meta, .meal-sign { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 1em; }
                .meal-sign { margin-top: 2em; break-inside: avoid; }
                table { width: 100%; border-collapse: collapse; font-size: 8pt; margin-top: 1em; }
                th, td { border: 1px solid; padding: 0.38em; text-align: center; }
                tr { break-inside: avoid; }
                td:nth-child(n+4):nth-child(-n+10), .meal-total td { white-space: nowrap; text-align: right; font-variant-numeric: tabular-nums; }
                td:first-child { white-space: nowrap; }
                td:last-child { overflow-wrap: anywhere; }
                .meal-total { font-weight: bold; }
            `,
            html: `
                <header><h2>员工工作餐月度结算单</h2>
                    <div class="meal-meta"><strong>${mealEsc(month)} · ${mealEsc(status)}</strong>
                    <span>基准单价 ${money(price)}/份</span><span>打印时间 ${mealEsc(frappe.datetime.now_datetime())}</span></div>
                </header>
                <table><thead><tr><th>日期</th><th>星期</th><th>属性</th><th>祺富（份）</th><th>吉众（份）</th>
                    <th>单价</th><th>祺富金额</th><th>吉众金额</th><th>合计份数</th><th>合计金额</th><th>备注</th></tr></thead>
                    <tbody>${rows.map(row => `<tr>
                        <td>${mealEsc(row.dining_date)}</td><td>${mealEsc(row.day_of_week)}</td>
                        <td>${row.is_holiday ? mealEsc(row.holiday_name || '休') : '班'}</td>
                        <td>${mealEsc(row.qifu_count)}</td><td>${mealEsc(row.jizhong_count)}</td><td>${money(row.meal_price)}</td>
                        <td>${money(row.qifu_amount)}</td><td>${money(row.jizhong_amount)}</td>
                        <td>${mealEsc(row.total_count)}</td><td>${money(row.total_amount)}</td><td>${mealEsc(row.remark || '')}</td>
                    </tr>`).join('')}
                    <tr class="meal-total"><th colspan="3">全月合计</th>
                        <td>${mealEsc(kpis.qifu_total_count)}</td><td>${mealEsc(kpis.jizhong_total_count)}</td><td>—</td>
                        <td>${money(kpis.qifu_total_amount)}</td><td>${money(kpis.jizhong_total_amount)}</td>
                        <td>${mealEsc(kpis.grand_total_count)}</td><td>${money(kpis.grand_total_amount)}</td><td></td>
                    </tr></tbody>
                </table>
                <div class="meal-sign"><span>制表经办人 ______________</span><span>审核人 ______________</span><span>审批人 ______________</span></div>`,
        }, `${month} 员工工作餐月度结算单`);
    }
}
