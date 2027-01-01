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
            <div class="meal-workbench-container" id="meal-desk">
                <div class="meal-tools">
                    <div id="mount-period-selector"></div>
                    <div id="mount-save-indicator" role="status"></div>
                    <button class="btn btn-default" id="meal-reload" hidden>重试</button>
                    <button class="btn btn-default" id="btn-upload-excel">导入 Excel</button>
                    <button class="btn btn-default" id="btn-print-summary">打印</button>
                    <details id="meal-actions">
                        <summary>更多</summary>
                        <div class="meal-menu">
                            <button class="btn btn-default" id="btn-save-draft" title="Ctrl+S">保存草稿</button>
                            <button class="btn btn-default" id="btn-export-excel">导出 Excel</button>
                            <button class="btn btn-default text-danger" id="btn-clear-month">清空本月</button>
                        </div>
                    </details>
                    <button class="btn btn-primary" id="btn-finalize-settlement">核定本月</button>
                </div>
                <div class="meal-totals">
                    <div>全月餐费<strong id="kpi-total-amount"></strong><span id="kpi-total-count"></span></div>
                    <div>祺富<strong id="kpi-qifu-amount"></strong><span id="kpi-qifu-count"></span></div>
                    <div>吉众<strong id="kpi-jizhong-amount"></strong><span id="kpi-jizhong-count"></span></div>
                    <div>日均餐费<strong id="kpi-avg-amount"></strong></div>
                    <details id="meal-price">
                        <summary>基准单价 <span id="meal-unit-price"></span></summary>
                        <div class="meal-menu">
                            <label for="inp-base-price">全月单价（元/份）</label>
                            <input type="number" step="0.01" min="0.01" id="inp-base-price" class="form-control">
                            <button class="btn btn-default" id="btn-apply-base-price">应用到全月</button>
                        </div>
                    </details>
                </div>
                <div class="meal-table-wrap" role="region" aria-label="每日工作餐" tabindex="0">
                    <table class="meal-table ashan-layout-managed" data-ashan-layout="page" id="table-meal-records" aria-label="每日工作餐">
                        <colgroup><col><col span="3"><col span="2"><col><col><col></colgroup>
                        <thead><tr>
                            <th>日期</th><th>祺富（份）</th><th>吉众（份）</th><th>单价（元）</th>
                            <th>祺富金额</th><th>吉众金额</th><th>合计份数</th><th>餐费合计</th><th>备注</th>
                        </tr></thead>
                        <tbody id="tbody-meal-records"><tr><td colspan="9">加载中…</td></tr></tbody>
                        <tfoot id="tfoot-meal-records"><tr>
                            <td>全月合计</td><td id="foot-qifu-count"></td><td id="foot-jizhong-count"></td><td>—</td>
                            <td id="foot-qifu-amount"></td><td id="foot-jizhong-amount"></td>
                            <td id="foot-total-count"></td><td id="foot-total-amount"></td><td></td>
                        </tr></tfoot>
                    </table>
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

        this.$wrapper.find('#meal-reload').on('click', () => self.load_data(self.current_month));
        const $menus = this.$wrapper.find('#meal-actions, #meal-price');
        $menus.on('keydown', e => {
            if (e.key !== 'Escape') return;
            e.currentTarget.open = false;
            e.currentTarget.querySelector('summary').focus();
        });
        this.$wrapper.on('click', e => {
            for (const menu of $menus) {
                if (!menu.contains(e.target) || e.target.closest('button')) menu.open = false;
            }
        });
        this.$wrapper.find('#meal-price').on('toggle', e => {
            if (e.currentTarget.open && self.workbench_data) {
                self.$wrapper.find('#inp-base-price').val(self.workbench_data.default_meal_price);
            }
        });
        this.$wrapper.find('#btn-apply-base-price').on('click', () => {
            self.apply_base_price_to_all();
        });

        // 基准单价输入框回车直接保存并应用
        this.$wrapper.find('#inp-base-price').on('keydown', (e) => {
            if (e.key === 'Enter') {
                e.preventDefault();
                self.$wrapper.find('#btn-apply-base-price').trigger('click');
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
        this.$wrapper.find('.meal-table-wrap, .meal-totals').prop('hidden', true);
        this.saveIndicator?.setDraft?.('加载中…');
        this.$wrapper.find('#meal-reload').prop('hidden', true);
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
                    self.workbench_data = null;
                    self.saveIndicator?.setError('账期不符');
                    self.$wrapper.find('#meal-reload').prop('hidden', false);
                }
            },
            error: () => {
                self._isLoading = false;
                if (month !== self.current_month) return self.load_data(self.current_month);
                self.workbench_data = null;
                self.saveIndicator?.setError('加载失败');
                self.$wrapper.find('#meal-reload').prop('hidden', false);
            }
        });
    }

    render_data() {
        const data = this.workbench_data;
        if (!data) return;

        const defaultPrice = flt(data.default_meal_price || 15.0);
        this.$wrapper.find('.meal-table-wrap, .meal-totals').prop('hidden', false);
        this.$wrapper.find('#inp-base-price').val(defaultPrice.toFixed(2));
        this.$wrapper.find('#meal-unit-price').text(AshanUI.formatMoney(defaultPrice, true, '/份'));

        const isFinalized = data.status === '已核定';

        if (this.saveIndicator) {
            if (isFinalized) {
                this.saveIndicator.setLocked('已核定');
            } else {
                this.saveIndicator.setDraft('草稿');
            }
        }

        this.$wrapper.find('#btn-finalize-settlement').text(isFinalized ? '取消核定' : '核定本月');
        this.$wrapper.find('#inp-base-price, #btn-apply-base-price, #btn-clear-month, #btn-upload-excel, #btn-save-draft')
            .prop('disabled', isFinalized);
        this.$wrapper.find('#meal-price').prop('open', false);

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

        this.$wrapper.find('#kpi-avg-amount').text(fmt(kpis.average_daily_amount || 0));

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
            $tbody.html('<tr><td colspan="9">本月暂无订餐数据</td></tr>');
            return;
        }

        records.forEach((r, idx) => {
            const date = mealEsc(r.dining_date);
            const holiday = r.is_holiday ? mealEsc(r.holiday_name || '节假日') : '';
            const disabled = isFinalized ? 'disabled' : '';
            const $tr = $(`
                <tr data-idx="${idx}">
                    <td><time datetime="${date}">${date.slice(5)} ${mealEsc(r.day_of_week)}</time>${holiday ? `<small>${holiday}</small>` : ''}</td>
                    <td data-label="祺富（份）"><input type="number" min="0" class="meal-input-count inp-qifu" aria-label="${date} 祺富份数" data-field="qifu_count" value="${mealEsc(r.qifu_count)}" ${disabled}></td>
                    <td data-label="吉众（份）"><input type="number" min="0" class="meal-input-count inp-jizhong" aria-label="${date} 吉众份数" data-field="jizhong_count" value="${mealEsc(r.jizhong_count)}" ${disabled}></td>
                    <td data-label="单价（元）"><input type="number" step="0.01" class="meal-input-count inp-price" aria-label="${date} 单价" data-field="meal_price" value="${mealEsc(r.meal_price)}" ${disabled}></td>
                    <td data-label="祺富金额" class="cell-qifu-amt">${fmt(r.qifu_amount)}</td>
                    <td data-label="吉众金额" class="cell-jizhong-amt">${fmt(r.jizhong_amount)}</td>
                    <td data-label="合计份数" class="cell-total-cnt">${mealEsc(r.total_count)}</td>
                    <td data-label="餐费合计" class="cell-total-amt">${fmt(r.total_amount)}</td>
                    <td data-label="备注"><input type="text" class="meal-input-remark inp-remark" aria-label="${date} 备注" data-field="remark" value="${mealEsc(r.remark || '')}" ${disabled}></td>
                </tr>
            `);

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

            // Enter moves down the current column. Shift+Enter moves up.
            $tr.find('.meal-input-count').on('focus', function() { this.select(); });
            $tr.find('.meal-input-count, .meal-input-remark').on('keydown', function(e) {
                if (e.key === 'Enter' && !e.originalEvent?.isComposing) {
                    e.preventDefault();
                    const field = $(this).attr('data-field');
                    const nextTr = e.shiftKey ? $tr.prev('tr') : $tr.next('tr');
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
            this.saveIndicator.setSaving('保存中…');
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
                default_meal_price: self.workbench_data.default_meal_price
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
                        self.saveIndicator.setDraft('草稿 · 已保存');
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
        const month = self.current_month;
        let selectedFile = null;

        let isUploading = false;

        const dlg = new frappe.ui.Dialog({
            title: `${mealEsc(month)} 导入工作餐`,
            fields: [{
                fieldtype: 'HTML', fieldname: 'drop_html',
                options: `<label for="meal-file-input">订餐记录（.xlsx）</label>
                    <input type="file" id="meal-file-input" class="form-control" accept=".xlsx">
                    <p class="text-muted mt-3">导入后将替换本月明细。</p>`,
            }],
            secondary_action_label: __('取消'),
            secondary_action: () => { if (!isUploading) dlg.hide(); },
            primary_action_label: __('导入'),
            primary_action: () => {
                if (isUploading || month !== self.current_month || !self.month_ready()) return;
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
                        if (wbData && wbData.settlement_month === self.current_month) {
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
            selectedFile = this.files?.[0] || null;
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
