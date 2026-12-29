// Copyright (c) 2026, Ashan CN Procurement and contributors
// 吉众账单 · 动态现金/银行多账户明细与五金核算工作台 (Ashan Office High-Density & Four-Pillar Conservation)

frappe.pages['jizhong-billing-workbench'].on_page_load = function(wrapper) {
    frappe.ui.make_app_page({
        parent: wrapper,
        title: '吉众账单',
        single_column: true
    });

    const $container = $(wrapper).find('.layout-main-section');
    $container.empty();

    let current_month = frappe.datetime.now_date().slice(0, 7);
    let end_month = current_month;
    let is_range_mode = false;
    let active_tab = ''; // account name | '__hardware__'
    let current_data = null;
    const company = '天津吉众科技有限公司';
    const HARDWARE_TAB_KEY = '__hardware__';
    const esc = frappe.utils.escape_html;

    const skeleton = `
        <div class="ashan-billing-container">
            <!-- 顶部主控栏 -->
            <div class="ashan-billing-header">
                <div class="ashan-billing-title-area">
                    <span class="ashan-billing-main-title">吉众账单</span>
                    <span id="jz-lock-status-pill" class="ashan-billing-status-pill">🟡 待对账</span>
                </div>
                <div class="ashan-billing-header-actions">
                    <div id="jz-period-selector-mount" class="ashan-period-mount"></div>
                    <input type="hidden" id="jz-month-picker" value="${esc(current_month)}">
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-refresh">刷新数据</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-quick-add">+ 记一笔支出</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-transfer-income">资金互转/收入</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-recurring">常态固定支出配置</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-hw-suppliers">五金归集公司设置</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-toggle-lock">核定封账 🔒</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-export-month">导出单月账单 (.xlsx)</button>
                    <button type="button" class="btn btn-default btn-sm" id="btn-jz-export-all">导出全量账单 (.xlsx)</button>
                </div>
            </div>

            <!-- 动态账户资金台账 KPI 看板 -->
            <div class="ashan-billing-kpi-row" id="jz-kpi-row"></div>

            <!-- 动态账户账单与五金选项卡 -->
            <div class="ashan-billing-tabs" id="jz-tabs-row"></div>

            <!-- 表格卡片容器 -->
            <div class="ashan-billing-table-card" id="jz-main-table-view">
                <div class="text-center text-muted p-4">正在载入吉众账单数据...</div>
            </div>
        </div>
    `;

    $container.html(skeleton);

    const jzCaps = (frappe.boot && frappe.boot.ashan_page_capabilities && frappe.boot.ashan_page_capabilities['jizhong-billing-workbench']) || null;
    if (jzCaps) {
        if (!jzCaps.create && !jzCaps.write) $container.find('#btn-jz-quick-add, #btn-jz-transfer-income').hide();
        if (!jzCaps.lock) $container.find('#btn-jz-toggle-lock, #btn-jz-recurring, #btn-jz-hw-suppliers').hide();
        if (!jzCaps.export) $container.find('#btn-jz-export-month, #btn-jz-export-all').hide();
    }

    let jz_period_selector = null;
    let recently_expanded_rr = '';
    let load_seq = 0;
    function get_period_label() {
        return is_range_mode ? `${current_month}~${end_month}` : current_month;
    }

    function setup_jz_period_selector() {
        if (!window.AshanUI || typeof window.AshanUI.renderPeriodSelector !== 'function') return;
        const $mount = $('#jz-period-selector-mount');
        if (!$mount.length) return;
        jz_period_selector = window.AshanUI.renderPeriodSelector($mount, {
            period: get_period_label(),
            startPeriod: current_month,
            endPeriod: is_range_mode ? end_month : current_month,
            allowRange: true,
            align: 'right',
            onChange: function(y, m, periodStr, rangeInfo) {
                current_month = (rangeInfo && rangeInfo.startMonth) || periodStr;
                end_month = (rangeInfo && rangeInfo.endMonth) || current_month;
                is_range_mode = Boolean(rangeInfo && rangeInfo.isRange);
                recently_expanded_rr = '';
                $('#jz-month-picker').val(get_period_label());
                load_data({ silent: true });
            }
        });
    }
    setup_jz_period_selector();

    function load_data(opts) {
        opts = opts || {};
        const reqSeq = ++load_seq;
        const showLoadingPlaceholder = !current_data && !opts.silent;
        if (showLoadingPlaceholder) {
            $('#jz-main-table-view').html('<div class="text-center text-muted p-4">正在穿透会计总账汇算吉众现场数据...</div>');
        }
        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.get_jizhong_billing_data',
            args: {
                period_month: current_month,
                end_month: is_range_mode ? end_month : current_month
            },
            callback: function(r) {
                if (reqSeq !== load_seq) return;
                if (r.message) {
                    const $prevScroll = $('#jz-main-table-view .ashan-billing-table-scroll');
                    const tblScrollTop = $prevScroll.length ? $prevScroll.scrollTop() : 0;
                    const tblScrollLeft = $prevScroll.length ? $prevScroll.scrollLeft() : 0;
                    const winScrollY = window.scrollY || window.pageYOffset || 0;

                    current_data = r.message;
                    render_ui();

                    if (opts.preserveScroll || opts.silent) {
                        const $nextScroll = $('#jz-main-table-view .ashan-billing-table-scroll');
                        if ($nextScroll.length) {
                            $nextScroll.scrollTop(tblScrollTop);
                            $nextScroll.scrollLeft(tblScrollLeft);
                        }
                        window.scrollTo(window.scrollX || 0, winScrollY);
                    }
                    if (recently_expanded_rr) {
                        const firstExpanded = $('#jz-main-table-view .ashan-billing-row-just-expanded').get(0);
                        if (firstExpanded && typeof firstExpanded.scrollIntoView === 'function') {
                            firstExpanded.scrollIntoView({ block: 'nearest' });
                        }
                    }
                } else if (showLoadingPlaceholder) {
                    $('#jz-main-table-view').html('<div class="text-center text-danger p-4">加载失败或无数据返回</div>');
                }
            },
            error: function() {
                if (reqSeq !== load_seq) return;
                if (showLoadingPlaceholder) {
                    $('#jz-main-table-view').html('<div class="text-center text-danger p-4">加载失败，请点击刷新重试</div>');
                } else {
                    frappe.show_alert({ message: __('加载吉众账单数据失败，请重试'), indicator: 'red' });
                }
            }
        });
    }

    function render_ui() {
        if (!current_data) return;
        const isRange = Boolean(current_data.is_range);
        const accounts = Array.isArray(current_data.accounts) ? current_data.accounts : [];

        // 1. 锁状态指示与跨月区间控制
        const isLocked = !isRange && !!current_data.is_locked;
        if (isRange) {
            $('#jz-lock-status-pill')
                .removeClass('is-locked')
                .addClass('is-pending')
                .text(`区间汇总 ${current_data.start_month || current_month} ~ ${current_data.end_month || end_month}`);
            $('#btn-jz-toggle-lock').addClass('ashan-hidden');
            $('#btn-jz-quick-add, #btn-jz-transfer-income').prop('disabled', false);
            $('#btn-jz-export-month').text('导出区间账单 (.xlsx)');
        } else if (isLocked) {
            $('#jz-lock-status-pill').removeClass('is-pending').addClass('is-locked').text('🔒 已核定封账');
            $('#btn-jz-toggle-lock').removeClass('ashan-hidden').text('反审核解锁 🟡');
            $('#btn-jz-quick-add, #btn-jz-transfer-income').prop('disabled', true);
            $('#btn-jz-export-month').text('导出单月账单 (.xlsx)');
        } else {
            $('#jz-lock-status-pill').removeClass('is-locked').addClass('is-pending').text('🟡 待对账');
            $('#btn-jz-toggle-lock').removeClass('ashan-hidden').text('核定封账 🔒');
            $('#btn-jz-quick-add, #btn-jz-transfer-income').prop('disabled', false);
            $('#btn-jz-export-month').text('导出单月账单 (.xlsx)');
        }

        // 2. 确定当前激活页签（严格按字母序首个账户为默认）
        if (!accounts.length) {
            active_tab = HARDWARE_TAB_KEY;
            $('#jz-kpi-row').html('<div class="ashan-billing-kpi-card"><div class="ashan-billing-kpi-label">暂无资金账户</div><div class="ashan-billing-kpi-val">¥ 0.00</div><div class="ashan-billing-kpi-desc">请在科目表中启用现金或银行科目</div></div>');
            $('#jz-tabs-row').html(`<button type="button" class="ashan-billing-tab-btn is-active" data-tab="${HARDWARE_TAB_KEY}">五金</button>`);
            render_hardware_table();
            return;
        }
        const validTab = active_tab === HARDWARE_TAB_KEY || accounts.some(a => a.account === active_tab);
        if (!validTab) {
            active_tab = accounts[0].account;
        }

        // 3. 动态渲染全量账户 KPI 卡片与选项卡 + 吉众专属「五金」页签
        const kpiHtml = accounts.map(acc => {
            const isActive = acc.account === active_tab;
            const closing = Number(acc.closing_balance || 0);
            const closingCls = closing < 0 ? 'text-danger' : '';
            return `
                <div class="ashan-billing-kpi-card is-clickable ${isActive ? 'is-active' : ''}" data-tab="${esc(acc.account)}">
                    <div class="ashan-billing-kpi-label">${esc(acc.account_name)}</div>
                    <div class="ashan-billing-kpi-val">${AshanUI.formatMoney(acc.total_expense || 0)}</div>
                    <div class="ashan-billing-kpi-desc">支出 ${acc.expense_count || 0} 笔 | 结余 <span class="${closingCls}">${AshanUI.formatMoney(closing)}</span></div>
                </div>
            `;
        }).join('');
        $('#jz-kpi-row').html(kpiHtml);

        const accountTabsHtml = accounts.map(acc => {
            const isActive = acc.account === active_tab;
            return `<button type="button" class="ashan-billing-tab-btn ${isActive ? 'is-active' : ''}" data-tab="${esc(acc.account)}">${esc(acc.account_name)}</button>`;
        }).join('');
        const hwBtnHtml = `<button type="button" class="ashan-billing-tab-btn ${active_tab === HARDWARE_TAB_KEY ? 'is-active' : ''}" data-tab="${HARDWARE_TAB_KEY}">五金</button>`;
        $('#jz-tabs-row').html(accountTabsHtml + hwBtnHtml);

        $('#jz-kpi-row .ashan-billing-kpi-card, #jz-tabs-row .ashan-billing-tab-btn').on('click', function() {
            const nextTab = $(this).attr('data-tab');
            if (nextTab && nextTab !== active_tab) {
                active_tab = nextTab;
                recently_expanded_rr = '';
                render_ui();
            }
        });

        render_active_table();
    }

    function toggle_bill_folding(rrName, nextVal, onDone, currentFoldRemark, onCancel) {
        if (!rrName) return;
        AshanUI.toggleBillFoldingWithRemark({
            rrName: rrName,
            nextVal: nextVal,
            currentFoldRemark: currentFoldRemark,
            onSuccess: function(res) {
                recently_expanded_rr = Number(res && res.collapse_in_bill) ? '' : rrName;
                frappe.show_alert({
                    message: res.collapse_in_bill ? '已开启账单折叠：账单行仅展示整算单标题' : '已展开为逐条业务明细，并已保留在当前起始位置高亮标识',
                    indicator: 'green'
                }, 4);
                if (typeof onDone === 'function') onDone();
                load_data({ silent: true, preserveScroll: true });
            },
            onCancel: onCancel
        });
    }

    function render_active_table() {
        if (!current_data) return;
        if (active_tab === HARDWARE_TAB_KEY) {
            render_hardware_table();
            return;
        }
        const accounts = Array.isArray(current_data.accounts) ? current_data.accounts : [];
        const cfg = accounts.find(a => a.account === active_tab) || accounts[0];
        if (!cfg) return;

        const canToggle = Boolean(current_data.can_toggle_bill_folding);
        const periodLabel = current_data.period_month || get_period_label();
        const openingDate = `${current_data.start_month || current_month}-01`;
        AshanUI.renderBillingLedgerTable($('#jz-main-table-view'), {
            rows: cfg.rows || [],
            periodMonth: periodLabel,
            openingDate: openingDate,
            openingBalance: Number(cfg.opening_balance || 0),
            openingRemark: '会计总账科目期初结转',
            totalIncome: Number(cfg.total_income || 0),
            totalExpense: Number(cfg.total_expense || 0),
            closingBalance: Number(cfg.closing_balance || 0),
            canToggleBillFolding: canToggle,
            recentlyExpandedRrName: recently_expanded_rr,
            excludedUnlinkedExpenses: current_data.excluded_unlinked_expenses || [],
            onToggleBillFolding: toggle_bill_folding,
            emptyText: `当前账期 ${esc(periodLabel)} 在【${esc(cfg.account_name)}】下暂无单据记录`,
            onRowClick: function(row) {
                if (row.is_hardware_summary || row.voucher_type === 'Hardware Summary' || row.item_name === '五金一批') {
                    active_tab = HARDWARE_TAB_KEY;
                    render_ui();
                    return;
                }
                AshanUI.showBillingDetailModal(row, {
                    accountLabel: cfg.account_name,
                    canToggleBillFolding: canToggle,
                    onToggleBillFolding: toggle_bill_folding
                });
            }
        });
    }

    function render_hardware_table() {
        const rows = current_data.hardware_rows || [];
        const totHw = Number(current_data.summary?.hardware_total || 0);
        const canToggle = Boolean(current_data.can_toggle_bill_folding);
        const periodLabel = current_data.period_month || get_period_label();
        AshanUI.renderBillingLedgerTable($('#jz-main-table-view'), {
            rows: rows,
            periodMonth: periodLabel,
            showOpeningRow: false,
            showBalance: false,
            totalIncome: 0,
            totalExpense: totHw,
            canToggleBillFolding: canToggle,
            onToggleBillFolding: toggle_bill_folding,
            footerLabel: `五金汇总总额（共 ${rows.length} 项）：`,
            emptyText: `当前账期 ${esc(periodLabel)} 暂无五金明细`,
            onRowClick: function(row) {
                AshanUI.showBillingDetailModal(row, {
                    accountLabel: '五金',
                    canToggleBillFolding: canToggle,
                    onToggleBillFolding: toggle_bill_folding
                });
            }
        });
    }

    // 就地记账
    function show_quick_add_modal() {
        const accounts = (current_data && Array.isArray(current_data.accounts)) ? current_data.accounts : [];
        const expAccounts = (current_data && Array.isArray(current_data.expense_accounts)) ? current_data.expense_accounts : [];
        const accountOptions = accounts.map(a => ({
            label: `${a.account_name}（${a.account_type === 'Bank' ? '银行' : '现金'}）`,
            value: a.account
        }));
        const expOptions = expAccounts.map(e => ({
            label: e.account_name,
            value: e.account
        }));
        const defaultCashAcc = (active_tab && active_tab !== HARDWARE_TAB_KEY)
            ? active_tab
            : ((accountOptions[0] && accountOptions[0].value) || '');
        const defaultExpAcc = (expAccounts.find(e => e.account_name.includes('Miscellaneous') || e.account_name.includes('杂项') || e.account_name.includes('Administrative')) || expAccounts[0] || {}).account || '';

        const d = new frappe.ui.Dialog({
            title: '吉众就地快捷记账 (生成已过账报销单与日记账凭证)',
            static: true,
            secondary_action_label: '取消',
            secondary_action: function() {
                d.hide();
            },
            fields: [
                { label: '记账日期', fieldname: 'posting_date', fieldtype: 'Date', default: window.AshanUI?.getWorkDate ? window.AshanUI.getWorkDate() : (window.AshanWorkContext?.getWorkDate?.() || frappe.datetime.now_date()), reqd: 1 },
                { label: '归属账户', fieldname: 'paid_from_account', fieldtype: 'Select', options: accountOptions, default: defaultCashAcc, reqd: 1 },
                { label: '费用科目', fieldname: 'expense_account', fieldtype: 'Select', options: expOptions, default: defaultExpAcc, reqd: 1 },
                { label: '支出项目', fieldname: 'item_name', fieldtype: 'Data', reqd: 1 },
                { label: '规格', fieldname: 'specification', fieldtype: 'Data' },
                { label: '支出金额 (元)', fieldname: 'amount', fieldtype: 'Currency', reqd: 1 },
                { label: '发票号码', fieldname: 'invoice_no', fieldtype: 'Data', default: '无票' },
                { label: '业务说明与备注', fieldname: 'remarks', fieldtype: 'Small Text' }
            ],
            primary_action_label: '提交并过账生效',
            primary_action: function(values) {
                const $btn = d.get_primary_btn && d.get_primary_btn();
                $btn && $btn.prop('disabled', true);
                frappe.call({
                    method: 'ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.create_quick_jizhong_expense',
                    args: {
                        posting_date: values.posting_date,
                        paid_from_account: values.paid_from_account,
                        expense_account: values.expense_account,
                        item_name: values.item_name,
                        specification: values.specification,
                        amount: values.amount,
                        invoice_no: values.invoice_no,
                        remarks: values.remarks
                    },
                    callback: function(r) {
                        $btn && $btn.prop('disabled', false);
                        if (r.message && r.message.status === 'ok') {
                            frappe.show_alert({ message: r.message.message, indicator: 'green' });
                            if (r.message.paid_from_account) {
                                active_tab = r.message.paid_from_account;
                            }
                            d.hide();
                            load_data();
                        }
                    },
                    error: function(err) {
                        $btn && $btn.prop('disabled', false);
                        frappe.msgprint((err && err.message) || __('记账提交失败，请重试'));
                    }
                });
            }
        });
        d.show();
    }

    // 常态固定支出配置与全自动录单
    function show_recurring_config_modal() {
        const d = new frappe.ui.Dialog({
            title: '吉众常态固定支出配置与全自动录单',
            size: 'large',
            fields: [
                { fieldtype: 'HTML', fieldname: 'config_html' }
            ],
            primary_action_label: '一键全自动录入当月固定支出',
            primary_action: function() {
                frappe.confirm(`确定全自动录入并过账【${esc(current_month)}】的所有启用固定支出单据吗？`, function() {
                    const $btn = d.get_primary_btn && d.get_primary_btn();
                    $btn && $btn.prop('disabled', true);
                    frappe.call({
                        method: 'ashan_cn_procurement.services.billing_recurring_service.auto_generate_monthly_recurring_expenses',
                        args: {
                            period_month: current_month,
                            company: company
                        },
                        callback: function(r) {
                            $btn && $btn.prop('disabled', false);
                            if (r.message) {
                                frappe.msgprint({
                                    title: '自动录单完成',
                                    indicator: 'green',
                                    message: r.message.results.map(x => esc(x.message)).join('<br>')
                                });
                                d.hide();
                                load_data();
                            }
                        },
                        error: function(err) {
                            $btn && $btn.prop('disabled', false);
                            frappe.msgprint((err && err.message) || __('自动录单失败，请重试'));
                        }
                    });
                });
            }
        });

        frappe.call({
            method: 'ashan_cn_procurement.services.billing_recurring_service.get_recurring_configs',
            args: { company: company },
            callback: function(r) {
                const list = (r.message || []).filter(c => c.category !== '五金归集供应商');
                let tbl = `
                    <div class="ashan-billing-config-tip">
                        以下为吉众常态固定支出底册（含每月会计工资等），系统在账期内可一键全自动生成报销单并过账会计总账。
                    </div>
                    <table class="table table-bordered table-sm ashan-billing-config-table">
                        <thead>
                            <tr>
                                <th>支出项目</th>
                                <th>发生日期</th>
                                <th>默认金额</th>
                                <th>归属账户</th>
                                <th>自动录单</th>
                                <th>说明</th>
                            </tr>
                        </thead>
                        <tbody>
                `;
                list.forEach(c => {
                    tbl += `
                        <tr>
                            <td><strong>${esc(c.expense_name || '-')}</strong></td>
                            <td>每月 ${Number(c.day_of_month || 15)} 日</td>
                            <td>${AshanUI.formatMoney(c.default_amount || 0)}</td>
                            <td>${esc(c.account_category || '-')}</td>
                            <td>${c.auto_generate ? '<span class="badge badge-success">是</span>' : '<span class="badge badge-light">否</span>'}</td>
                            <td>${esc(c.remarks || '-')}</td>
                        </tr>
                    `;
                });
                tbl += '</tbody></table>';
                d.fields_dict.config_html.$wrapper.html(tbl);
                d.show();
            },
            error: function() {
                d.fields_dict.config_html.$wrapper.html('<div class="text-center text-danger p-4">加载常态固定支出配置失败，请重试</div>');
                d.show();
            }
        });
    }

    // 五金归集供应商/公司设置弹窗
    function show_hardware_supplier_modal() {
        const d = new frappe.ui.Dialog({
            title: '吉众五金归集公司设置',
            size: 'large',
            static: true,
            secondary_action_label: '关闭',
            secondary_action: function() {
                d.hide();
            },
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'tip_html',
                    options: '<div class="ashan-billing-config-tip">当已提交且已付款的现金支出附带有效发票，且供应商名称命中下方已启用规则时，将自动归集至「五金」页签，并在原现金账户按月合并为「五金一批」汇总行。</div>'
                },
                { label: '选择 ERPNext 供应商档案 (可选)', fieldname: 'supplier', fieldtype: 'Link', options: 'Supplier' },
                { label: '公司名称 / 匹配关键词 (如: 金普金)', fieldname: 'keyword', fieldtype: 'Data', description: '留空时默认使用上方所选供应商名称' },
                { fieldtype: 'HTML', fieldname: 'list_html' }
            ],
            primary_action_label: '添加并启用规则',
            primary_action: function(values) {
                const supVal = (values.supplier || '').trim();
                const kwVal = (values.keyword || '').trim() || supVal;
                if (!kwVal) {
                    frappe.msgprint('请选择供应商或输入公司名称关键词');
                    return;
                }
                const $btn = d.get_primary_btn && d.get_primary_btn();
                $btn && $btn.prop('disabled', true);
                frappe.call({
                    method: 'ashan_cn_procurement.services.billing_recurring_service.save_recurring_config',
                    args: {
                        data: {
                            company: company,
                            expense_name: `五金归集-${kwVal}`,
                            account_category: '现金-孟祥山',
                            category: '五金归集供应商',
                            default_amount: 0,
                            day_of_month: 1,
                            payee: '',
                            supplier: supVal,
                            auto_generate: 0,
                            is_active: 1,
                            remarks: kwVal
                        }
                    },
                    callback: function(r) {
                        $btn && $btn.prop('disabled', false);
                        if (r.message && r.message.status === 'ok') {
                            frappe.show_alert({ message: `已添加五金归集公司：${esc(kwVal)}`, indicator: 'green' });
                            d.set_value('supplier', '');
                            d.set_value('keyword', '');
                            refresh_supplier_list();
                            load_data();
                        }
                    },
                    error: function(err) {
                        $btn && $btn.prop('disabled', false);
                        frappe.msgprint((err && err.message) || __('添加五金归集公司失败，请重试'));
                    }
                });
            }
        });

        function refresh_supplier_list() {
            frappe.call({
                method: 'ashan_cn_procurement.services.billing_recurring_service.get_recurring_configs',
                args: { company: company },
                callback: function(r) {
                    const rules = (r.message || []).filter(c => c.category === '五金归集供应商');
                    let tbl = `
                        <table class="table table-bordered table-sm ashan-billing-config-table">
                            <thead>
                                <tr>
                                    <th>匹配关键词</th>
                                    <th>关联供应商档案</th>
                                    <th class="ashan-billing-col-center">状态</th>
                                    <th class="ashan-billing-col-center">操作</th>
                                </tr>
                            </thead>
                            <tbody>
                    `;
                    if (rules.length === 0) {
                        tbl += '<tr><td colspan="4" class="text-center text-muted p-3">暂未配置五金归集公司</td></tr>';
                    } else {
                        rules.forEach((cfg, idx) => {
                            const kw = cfg.remarks || (cfg.expense_name || '').replace(/^五金归集-/, '');
                            const isActive = Boolean(Number(cfg.is_active));
                            tbl += `
                                <tr>
                                    <td><strong>${esc(kw)}</strong></td>
                                    <td>${esc(cfg.supplier || '-')}</td>
                                    <td class="ashan-billing-col-center">${isActive ? '已启用' : '已停用'}</td>
                                    <td class="ashan-billing-col-center">
                                        <button type="button" class="btn btn-default btn-xs jz-hw-toggle-btn" data-idx="${idx}">
                                            ${isActive ? '停用' : '启用'}
                                        </button>
                                    </td>
                                </tr>
                            `;
                        });
                    }
                    tbl += '</tbody></table>';
                    const $wrap = d.fields_dict.list_html.$wrapper;
                    $wrap.html(tbl);
                    $wrap.find('.jz-hw-toggle-btn').on('click', function() {
                        const $toggleBtn = $(this);
                        if ($toggleBtn.prop('disabled')) return;
                        const cfg = rules[Number($toggleBtn.data('idx'))];
                        if (!cfg) return;
                        const nextActive = Number(cfg.is_active) ? 0 : 1;
                        $toggleBtn.prop('disabled', true);
                        frappe.call({
                            method: 'ashan_cn_procurement.services.billing_recurring_service.save_recurring_config',
                            args: {
                                data: Object.assign({}, cfg, { is_active: nextActive })
                            },
                            callback: function(res) {
                                $toggleBtn.prop('disabled', false);
                                if (res.message && res.message.status === 'ok') {
                                    refresh_supplier_list();
                                    load_data();
                                }
                            },
                            error: function(err) {
                                $toggleBtn.prop('disabled', false);
                                frappe.msgprint((err && err.message) || __('更新五金归集状态失败，请重试'));
                            }
                        });
                    });
                },
                error: function() {
                    d.fields_dict.list_html.$wrapper.html('<div class="text-center text-danger p-3">加载五金归集公司列表失败，请重试</div>');
                }
            });
        }

        d.show();
        refresh_supplier_list();
    }

    // 事件绑定
    $('#jz-month-picker').on('change', function() {
        const val = String($(this).val() || '');
        if (val.includes('~')) {
            const segs = val.split('~');
            current_month = segs[0];
            end_month = segs[1] || segs[0];
            is_range_mode = current_month !== end_month;
        } else {
            current_month = val;
            end_month = val;
            is_range_mode = false;
        }
        if (jz_period_selector) jz_period_selector.setRange(current_month, end_month);
        load_data({ silent: true });
    });

    $('#btn-jz-refresh').on('click', function() {
        load_data({ silent: true, preserveScroll: true });
    });

    $('#btn-jz-quick-add').on('click', function() {
        show_quick_add_modal();
    });

    $('#btn-jz-transfer-income').on('click', function() {
        if (!window.AshanUI || typeof window.AshanUI.showBillingTransferIncomeModal !== 'function') return;
        AshanUI.showBillingTransferIncomeModal({
            companyLabel: '吉众账单',
            accounts: (current_data && current_data.accounts) || [],
            incomeContraAccounts: (current_data && current_data.income_contra_accounts) || [],
            activeAccount: active_tab === HARDWARE_TAB_KEY ? '' : active_tab,
            endpoint: 'ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.create_quick_jizhong_expense',
            onSuccess: function(res) {
                if (res && (res.paid_to_account || res.paid_from_account)) {
                    active_tab = res.paid_from_account || res.paid_to_account;
                }
                load_data({ silent: true });
            }
        });
    });

    $('#btn-jz-recurring').on('click', function() {
        show_recurring_config_modal();
    });

    $('#btn-jz-hw-suppliers').on('click', function() {
        show_hardware_supplier_modal();
    });

    $('#btn-jz-toggle-lock').on('click', function() {
        if (is_range_mode) {
            frappe.msgprint('跨月区间汇总模式不支持直接封账，请先切换回单月账期。');
            return;
        }
        const nextLock = current_data && current_data.is_locked ? 0 : 1;
        const $lockBtn = $(this);
        frappe.confirm(`确定要执行【${nextLock ? '核定封账 🔒' : '反审核解锁 🟡'}】操作吗？`, function() {
            $lockBtn.prop('disabled', true);
            frappe.call({
                method: 'ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.toggle_jizhong_billing_lock',
                args: {
                    period_month: current_month,
                    lock: nextLock
                },
                callback: function(r) {
                    $lockBtn.prop('disabled', false);
                    if (r.message && r.message.status === 'ok') {
                        frappe.show_alert({ message: r.message.message, indicator: 'green' });
                        load_data({ silent: true, preserveScroll: true });
                    }
                },
                error: function(err) {
                    $lockBtn.prop('disabled', false);
                    frappe.msgprint((err && err.message) || __('切换封账状态失败，请重试'));
                }
            });
        });
    });

    $('#btn-jz-export-month').on('click', function() {
        const endParam = is_range_mode ? `&end_month=${encodeURIComponent(end_month)}` : '';
        const url = `/api/method/ashan_cn_procurement.services.billing_export_service.export_jizhong_billing_excel?period_month=${encodeURIComponent(current_month)}${endParam}&mode=single_month`;
        window.open(url);
    });

    $('#btn-jz-export-all').on('click', function() {
        const endParam = is_range_mode ? `&end_month=${encodeURIComponent(end_month)}` : '';
        const url = `/api/method/ashan_cn_procurement.services.billing_export_service.export_jizhong_billing_excel?period_month=${encodeURIComponent(current_month)}${endParam}&mode=all`;
        window.open(url);
    });

    wrapper.refresh_billing = function() {
        if (!jz_period_selector) {
            setup_jz_period_selector();
        }
        load_data({ silent: true, preserveScroll: true });
    };
    wrapper.destroy_billing = function() {
        if (jz_period_selector && typeof jz_period_selector.destroy === 'function') {
            jz_period_selector.destroy();
            jz_period_selector = null;
        }
    };
    wrapper._skipInitialShow = true;
    load_data();
};

frappe.pages['jizhong-billing-workbench'].on_page_show = function(wrapper) {
    if (!wrapper) return;
    if (wrapper._skipInitialShow) {
        wrapper._skipInitialShow = false;
        return;
    }
    if (typeof wrapper.refresh_billing === 'function') {
        wrapper.refresh_billing();
    }
};

frappe.pages['jizhong-billing-workbench'].on_page_hide = function(wrapper) {
    if (!wrapper) return;
    wrapper._skipInitialShow = false;
    if (typeof wrapper.destroy_billing === 'function') {
        wrapper.destroy_billing();
    }
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === 'function') {
        window.AshanUI.cleanupScopedListeners(wrapper, 'jizhongBilling');
    }
};
