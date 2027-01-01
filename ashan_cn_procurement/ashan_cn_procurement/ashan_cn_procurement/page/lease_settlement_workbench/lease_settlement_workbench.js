// ASHAN-COMPLETE: dynamic calendar-year selector and unified property UX
// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

const leaseEsc = (v) => (
    window.AshanUI && typeof window.AshanUI.escapeHtml === 'function'
        ? window.AshanUI.escapeHtml(v)
        : (window.frappe && frappe.utils && typeof frappe.utils.escape_html === 'function'
            ? frappe.utils.escape_html(String(v == null ? '' : v))
            : String(v == null ? '' : v))
);

const leaseXmlEsc = (v) => String(v == null ? '' : v)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&apos;');

frappe.pages['lease-settlement-workbench'].on_page_load = function(wrapper) {
    var page = frappe.ui.make_app_page({
        parent: wrapper,
        title: '房租与物业费年度结算',
        single_column: true
    });
    wrapper.lease_settlement_workbench = new AnnualLeaseSettlementWorkbench(wrapper, page);
    wrapper.lease_settlement_workbench._skipInitialShow = true;
};

frappe.pages['lease-settlement-workbench'].on_page_show = function(wrapper) {
    const inst = wrapper.lease_settlement_workbench;
    if (!inst) return;
    if (inst._skipInitialShow) {
        inst._skipInitialShow = false;
        return;
    }
    inst.refresh();
};

frappe.pages['lease-settlement-workbench'].on_page_hide = function(wrapper) {
    const inst = wrapper.lease_settlement_workbench;
    if (inst) {
        inst._skipInitialShow = false;
    }
    if (window.AshanUI && typeof window.AshanUI.cleanupScopedListeners === 'function') {
        window.AshanUI.cleanupScopedListeners(wrapper, 'leaseSettlementScope');
    }
};

class AnnualLeaseSettlementWorkbench {
    constructor(wrapper, page) {
        this.wrapper = wrapper;
        this.page = page;
        this.$container = $(wrapper).find('.layout-main-section');

        this.currentYear = Number((frappe.datetime?.get_today?.() || new Date().toISOString().slice(0, 10)).slice(0, 4));
        this.currentDimension = 'annual'; // 'annual' (基准), 'monthly', 'daily'
        this.data = null;
        this._isLoading = false;
        this._isExporting = false;
        this._skipInitialShow = false;

        this.init_dom();
        this.bind_global_events();
        this.load_annual_settlement();
    }

    init_dom() {
        this.$container.empty();
        const html = `
        <div class="prop-settle-wrapper">
            <!-- 顶部控制栏 -->
            <div class="prop-header-bar">
                <div class="prop-title-box">
                    <h1 class="prop-page-title">房租与物业费年度结算与发票管理</h1>
                    <span class="prop-status-badge status-locked" id="settle-status-badge">按年缴费 · 专票对账</span>
                </div>
                <div style="display: flex; align-items: center; gap: 10px; flex-wrap: wrap;">
                    <div class="prop-period-controls">
                        <label style="font-size:12px; font-weight:bold; color:#475569; margin-right:4px;">结算年度:</label>
                        <select class="prop-select-period" id="sel-year" style="font-weight:700; color:#1e293b;">
                            ${[this.currentYear - 1, this.currentYear, this.currentYear + 1]
                            .map(y => `<option value="${y}" ${y === this.currentYear ? "selected" : ""}>${y} 年度 (${y}.09-${y + 1}.09)</option>`)
                            .join("")}
                        </select>
                        <button class="prop-btn-nav ashan-prop-refresh-btn" id="btn-refresh-data" title="刷新数据">刷新</button>
                    </div>
                </div>
            </div>

            <!-- 动作按钮栏 -->
            <div class="prop-actions-bar">
                <button class="prop-btn prop-btn-secondary" id="btn-preview-bills">
                    年度对账单预览/打印
                </button>
                <button class="prop-btn prop-btn-primary" id="btn-export-excel">
                    导出年度台账 Excel
                </button>

                <div style="flex: 1;"></div>

                <a class="prop-btn prop-btn-outline" href="/desk/property-lease" target="_blank">
                    租赁档案维护
                </a>
            </div>

            <!-- 计税与进项模型参数卡片 -->
            <div class="prop-rate-inspector-card">
                <div class="rate-inspector-header">
                    <span class="rate-inspector-title">房租与物业费独立计税</span>
                    <span class="rate-inspector-sub">按年度合同一次性开具数电专票 ｜ 押金独立核算 ｜ 支持全生命周期开票核销</span>
                </div>
                <div class="rate-inspector-grid">
                    <div class="rate-card rate-card-lease">
                        <div class="rate-card-header">
                            <div class="rate-card-title">不动产房租</div>
                            <span class="rate-tag">合同房租</span>
                        </div>
                        <div class="rate-card-body">
                            <div class="rate-metric">
                                <span class="metric-lbl">计税标准:</span>
                                <span class="metric-val">按合同房租税率</span>
                            </div>
                            <div class="rate-metric">
                                <span class="metric-lbl">发票品目:</span>
                                <span class="metric-val">*经营租赁*房租 (304050202)</span>
                            </div>
                        </div>
                    </div>

                    <div class="rate-card rate-card-lease">
                        <div class="rate-card-header">
                            <div class="rate-card-title">企业管理物业服务</div>
                            <span class="rate-tag">合同物业费</span>
                        </div>
                        <div class="rate-card-body">
                            <div class="rate-metric">
                                <span class="metric-lbl">计税标准:</span>
                                <span class="metric-val">按合同物业费税率</span>
                            </div>
                            <div class="rate-metric">
                                <span class="metric-lbl">发票品目:</span>
                                <span class="metric-val">*企业管理服务*管理费 (304080199)</span>
                            </div>
                        </div>
                    </div>
                </div>
            </div>

            <!-- 本年度公司房租物业总成本看板 -->
            <div class="prop-card-section">
                <div class="prop-section-header">
                    <span class="sec-title">公司年度房租与物业总成本看板</span>
                    <span class="sec-tip">按年度核算：总租金、单独物业费、押金、进项税额与发票对账状态</span>
                </div>
                <div class="prop-table-responsive">
                    <table class="prop-excel-table" id="table-comp-summary">
                        <thead>
                            <tr>
                                <th style="width: 190px;">公司名称</th>
                                <th style="width: 90px; text-align: right;">承租总面积</th>
                                <th class="text-right">年度房租</th>
                                <th class="text-right">年度物业费</th>
                                <th style="width: 95px; text-align: right; color:#b45309;">押金/保证金</th>
                                <th style="width: 90px; text-align: right;">本年减免</th>
                                <th style="text-align: right; background: #ecfdf5; color: #065f46; width: 130px;">年度场地总成本(含税)</th>
                                <th style="text-align: right; background: #fff7ed; color: #c2410c; width: 105px;">增值税进项</th>
                                <th style="text-align: right; background: #f8fafc; color: #334155; width: 110px;">不含税成本</th>
                                <th style="text-align: center; width: 110px;">发票对账状态</th>
                                <th style="text-align: center; width: 90px;">操作</th>
                            </tr>
                        </thead>
                        <tbody id="tbody-comp-summary"></tbody>
                    </table>
                </div>
            </div>

            <!-- 场地租赁年度计费与发票关联对账明细 -->
            <div class="prop-card-section">
                <div class="prop-section-header">
                    <div class="sec-title-with-rate">
                        <span class="sec-title">场地租赁年度计费与发票关联对账明细</span>
                        <span class="tax-pill">发票 1:1 精准核销</span>
                    </div>
                    <div style="display: flex; align-items: center; gap: 8px;">
                        <span style="font-size: 12px; color: #64748b; font-weight: 600;">成本折算口径:</span>
                        <div class="prop-dim-switch-group" id="dim-switch-group">
                            <button class="dim-btn active" data-dim="annual">按年展示 (基准)</button>
                            <button class="dim-btn" data-dim="monthly">折合每月</button>
                            <button class="dim-btn" data-dim="daily">折合每日/㎡</button>
                        </div>
                    </div>
                </div>
                <div class="prop-table-responsive">
                    <table class="prop-excel-table" id="table-leases">
                        <thead>
                            <tr>
                                <th style="width: 125px;">所属公司</th>
                                <th style="width: 135px;">场地名称</th>
                                <th style="width: 75px; text-align: right;">面积(㎡)</th>
                                <th style="width: 80px; text-align: right; color: #b45309;">押金(元)</th>
                                <th style="width: 140px; text-align: center;">租赁起止周期</th>
                                <th class="text-right">房租年度标准</th>
                                <th class="text-right">物业费</th>
                                <th style="width: 110px; text-align: right; background: #ecfdf5; color: #065f46;">年度应付总额</th>
                                <th style="min-width: 170px;">已关联发票 (对账)</th>
                                <th style="width: 90px; text-align: right; color: #c2410c;">税额</th>
                                <th style="width: 95px; text-align: right; color: #475569;">不含税成本</th>
                                <th style="width: 90px; text-align: center;">对账状态</th>
                                <th style="width: 85px; text-align: center;">操作</th>
                            </tr>
                        </thead>
                        <tbody id="tbody-leases"></tbody>
                    </table>
                </div>
            </div>
        </div>
        `;
        this.$container.html(html);
    }

    bind_global_events() {
        const self = this;

        // 年份选择
        this.$container.find('#sel-year').on('change', function() {
            self.currentYear = parseInt($(this).val());
            self.load_annual_settlement();
        });

        this.$container.find('#btn-refresh-data').on('click', () => {
            self.load_annual_settlement();
            frappe.show_alert({ message: '台账数据已刷新', indicator: 'green' });
        });

        // 折算口径切换 (年 / 月 / 日)
        this.$container.on('click', '#dim-switch-group .dim-btn', function() {
            self.$container.find('#dim-switch-group .dim-btn').removeClass('active');
            $(this).addClass('active');
            self.currentDimension = $(this).attr('data-dim');
            self.render_leases_table();
        });

        // 预览全部单证
        this.$container.find('#btn-preview-bills').on('click', () => {
            self.open_bills_preview_dialog();
        });

        // 导出 Excel
        this.$container.find('#btn-export-excel').on('click', () => {
            self.export_annual_excel();
        });
    }

    export_annual_excel() {
        if (this._isExporting) return;
        if (this._isLoading || (this.data?.year && this.currentYear && Number(this.data.year) !== Number(this.currentYear))) {
            frappe.msgprint('年度数据尚未更新，请刷新后再导出。');
            return;
        }
        const data = this.data;
        if (!data) {
            if (frappe && typeof frappe.msgprint === 'function') {
                frappe.msgprint('暂无可导出的年度租赁结算数据，请先刷新加载。');
            }
            return;
        }

        const $btn = this.$container && typeof this.$container.find === 'function'
            ? this.$container.find('#btn-export-excel')
            : null;
        this._isExporting = true;
        if ($btn && typeof $btn.prop === 'function') {
            $btn.prop('disabled', true);
        }

        try {
            const year = data.year || this.currentYear;
            const summaries = Array.isArray(data.company_summaries) ? data.company_summaries : [];
            const leases = Array.isArray(data.leases) ? data.leases : [];

            const num = (v) => {
                const n = Number(v || 0);
                return Number.isFinite(n) ? Number(n.toFixed(2)) : 0;
            };
            const strCell = (v, styleId = 'sText') => `<Cell ss:StyleID="${styleId}"><Data ss:Type="String">${leaseXmlEsc(v == null ? '' : v)}</Data></Cell>`;
            const numCell = (v, styleId = 'sCurrency') => `<Cell ss:StyleID="${styleId}"><Data ss:Type="Number">${num(v)}</Data></Cell>`;
            const rowXml = (cells) => `<Row>${cells.join('')}</Row>`;

            // Sheet 1: 公司年度汇算总表
            const s1Headers = [
                '公司名称', '承租总面积(㎡)', '年度房租', '年度物业费',
                '押金/保证金', '本年减免', '年度场地总成本(含税)', '增值税进项',
                '不含税成本', '发票对账状态'
            ];
            let s1TotArea = 0, s1TotRent = 0, s1TotProp = 0, s1TotDep = 0, s1TotDisc = 0, s1TotCost = 0, s1TotTax = 0, s1TotExcl = 0;
            const s1Rows = [
                rowXml([`<Cell ss:MergeAcross="${s1Headers.length - 1}" ss:StyleID="sTitle"><Data ss:Type="String">${leaseXmlEsc(`${year}年度 公司房租与物业费汇算总表`)}</Data></Cell>`]),
                rowXml(s1Headers.map(h => strCell(h, 'sHeader'))),
            ];
            summaries.forEach((s) => {
                const area = num(s.total_area);
                const rent = num(s.rent_amount ?? s.annual_rent);
                const prop = num(s.property_fee_amount ?? s.annual_property_fee);
                const dep = num(s.deposit_amount ?? s.deposit);
                const disc = num(s.discount_amount ?? s.discount);
                const tot = num(s.total_amount ?? s.total_cost_incl_tax);
                const tax = num(s.tax_amount ?? s.vat_input);
                const excl = num(s.amount_tax_excl ?? s.cost_excl_tax);
                const status = s.reconcile_status || (num(s.unbilled_amount) <= 0 ? '100% 已对账' : `待对账 ¥${num(s.unbilled_amount).toFixed(2)}`);

                s1TotArea += area;
                s1TotRent += rent;
                s1TotProp += prop;
                s1TotDep += dep;
                s1TotDisc += disc;
                s1TotCost += tot;
                s1TotTax += tax;
                s1TotExcl += excl;

                s1Rows.push(rowXml([
                    strCell(s.company || ''),
                    numCell(area, 'sNumber'),
                    numCell(rent),
                    numCell(prop),
                    numCell(dep),
                    numCell(disc),
                    numCell(tot),
                    numCell(tax),
                    numCell(excl),
                    strCell(status, 'sCenter'),
                ]));
            });
            s1Rows.push(rowXml([
                strCell('全公司合计', 'sTotalText'),
                numCell(s1TotArea, 'sTotalNumber'),
                numCell(s1TotRent, 'sTotalCurrency'),
                numCell(s1TotProp, 'sTotalCurrency'),
                numCell(s1TotDep, 'sTotalCurrency'),
                numCell(s1TotDisc, 'sTotalCurrency'),
                numCell(s1TotCost, 'sTotalCurrency'),
                numCell(s1TotTax, 'sTotalCurrency'),
                numCell(s1TotExcl, 'sTotalCurrency'),
                strCell('全盘汇总', 'sTotalCenter'),
            ]));

            // Sheet 2: 场地租赁年度明细
            const s2Headers = [
                '所属公司', '场地名称', '面积(㎡)', '押金(元)', '租赁起止周期',
                '年度房租', '年度物业费', '年度应付总额(含税)',
                '房租发票号', '物业发票号', '税额', '不含税成本', '对账状态'
            ];
            let s2TotArea = 0, s2TotDep = 0, s2TotRent = 0, s2TotProp = 0, s2TotCost = 0, s2TotTax = 0, s2TotExcl = 0;
            const s2Rows = [
                rowXml([`<Cell ss:MergeAcross="${s2Headers.length - 1}" ss:StyleID="sTitle"><Data ss:Type="String">${leaseXmlEsc(`${year}年度 场地租赁年度计费与发票对账明细`)}</Data></Cell>`]),
                rowXml(s2Headers.map(h => strCell(h, 'sHeader'))),
            ];
            leases.forEach((l) => {
                const area = num(l.area);
                const dep = num(l.deposit_amount ?? l.deposit);
                const period = (l.start_date && l.end_date) ? `${l.start_date} 至 ${l.end_date}` : '按年长租';
                const rent = num(l.rent_annual_amount ?? l.annual_rent);
                const prop = num(l.property_fee_annual_amount ?? l.annual_property_fee);
                const tot = num(l.total_annual_amount ?? l.annual_total) - num(l.annual_discount_amount);
                const tax = num(l.tax_amount ?? (num(l.rent_annual_tax_amount) + num(l.property_fee_annual_tax_amount)));
                const excl = num(l.cost_excl_tax ?? (num(l.rent_annual_tax_excl) + num(l.property_fee_annual_tax_excl) - num(l.annual_discount_amount)));
                const status = l.invoice_status || l.status || '';

                s2TotArea += area;
                s2TotDep += dep;
                s2TotRent += rent;
                s2TotProp += prop;
                s2TotCost += tot;
                s2TotTax += tax;
                s2TotExcl += excl;

                s2Rows.push(rowXml([
                    strCell(l.company || ''),
                    strCell(l.property_name || ''),
                    numCell(area, 'sNumber'),
                    numCell(dep),
                    strCell(period, 'sCenter'),
                    numCell(rent),
                    numCell(prop),
                    numCell(tot),
                    strCell(l.rent_invoice_no || ''),
                    strCell(l.property_fee_invoice_no || ''),
                    numCell(tax),
                    numCell(excl),
                    strCell(status, 'sCenter'),
                ]));
            });
            s2Rows.push(rowXml([
                strCell('明细合计', 'sTotalText'),
                strCell('', 'sTotalText'),
                numCell(s2TotArea, 'sTotalNumber'),
                numCell(s2TotDep, 'sTotalCurrency'),
                strCell('', 'sTotalCenter'),
                numCell(s2TotRent, 'sTotalCurrency'),
                numCell(s2TotProp, 'sTotalCurrency'),
                numCell(s2TotCost, 'sTotalCurrency'),
                strCell('', 'sTotalText'),
                strCell('', 'sTotalText'),
                numCell(s2TotTax, 'sTotalCurrency'),
                numCell(s2TotExcl, 'sTotalCurrency'),
                strCell('', 'sTotalCenter'),
            ]));

            const borderAttr = 'ss:LineStyle' + '="Continuous"';
            const mkBorders = (topW, color) => {
                const cAttr = color ? ` ss:Color="${color}"` : '';
                const sides = topW ? ['Top', 'Bottom', 'Left', 'Right'] : ['Bottom', 'Left', 'Right'];
                return `<Borders>${sides.map(p => `<Border ss:Position="${p}" ${borderAttr} ss:Weight="1"${cAttr}/>`).join('')}</Borders>`;
            };
            const xml = [
                '<?xml version="1.0" encoding="UTF-8"?>',
                '<?mso-application progid="Excel.Sheet"?>',
                '<Workbook xmlns="urn:schemas-microsoft-com:office:spreadsheet"',
                ' xmlns:o="urn:schemas-microsoft-com:office:office"',
                ' xmlns:x="urn:schemas-microsoft-com:office:excel"',
                ' xmlns:ss="urn:schemas-microsoft-com:office:spreadsheet">',
                '<Styles>',
                ' <Style ss:ID="Default" ss:Name="Normal"><Alignment ss:Vertical="Center"/><Font ss:FontName="Microsoft YaHei" ss:Size="10"/></Style>',
                ' <Style ss:ID="sTitle"><Alignment ss:Horizontal="Center" ss:Vertical="Center"/><Font ss:FontName="Microsoft YaHei" ss:Size="13" ss:Bold="1"/></Style>',
                ` <Style ss:ID="sHeader"><Alignment ss:Horizontal="Center" ss:Vertical="Center" ss:WrapText="1"/>${mkBorders(true, '')}<Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1"/><Interior ss:Color="#F1F5F9" ss:Pattern="Solid"/></Style>`,
                ` <Style ss:ID="sText"><Alignment ss:Horizontal="Left" ss:Vertical="Center"/>${mkBorders(false, '#CBD5E1')}</Style>`,
                ` <Style ss:ID="sCenter"><Alignment ss:Horizontal="Center" ss:Vertical="Center"/>${mkBorders(false, '#CBD5E1')}</Style>`,
                ` <Style ss:ID="sNumber"><Alignment ss:Horizontal="Right" ss:Vertical="Center"/>${mkBorders(false, '#CBD5E1')}<NumberFormat ss:Format="#,##0.00"/></Style>`,
                ` <Style ss:ID="sCurrency"><Alignment ss:Horizontal="Right" ss:Vertical="Center"/>${mkBorders(false, '#CBD5E1')}<NumberFormat ss:Format="&quot;¥ &quot;#,##0.00"/></Style>`,
                ` <Style ss:ID="sTotalText"><Alignment ss:Horizontal="Left" ss:Vertical="Center"/>${mkBorders(true, '')}<Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1"/><Interior ss:Color="#ECFDF5" ss:Pattern="Solid"/></Style>`,
                ` <Style ss:ID="sTotalCenter"><Alignment ss:Horizontal="Center" ss:Vertical="Center"/>${mkBorders(true, '')}<Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1"/><Interior ss:Color="#ECFDF5" ss:Pattern="Solid"/></Style>`,
                ` <Style ss:ID="sTotalNumber"><Alignment ss:Horizontal="Right" ss:Vertical="Center"/>${mkBorders(true, '')}<Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1"/><Interior ss:Color="#ECFDF5" ss:Pattern="Solid"/><NumberFormat ss:Format="#,##0.00"/></Style>`,
                ` <Style ss:ID="sTotalCurrency"><Alignment ss:Horizontal="Right" ss:Vertical="Center"/>${mkBorders(true, '')}<Font ss:FontName="Microsoft YaHei" ss:Size="10" ss:Bold="1"/><Interior ss:Color="#ECFDF5" ss:Pattern="Solid"/><NumberFormat ss:Format="&quot;¥ &quot;#,##0.00"/></Style>`,
                '</Styles>',
                `<Worksheet ss:Name="${leaseXmlEsc('公司年度汇算总表')}"><Table>${s1Rows.join('')}</Table></Worksheet>`,
                `<Worksheet ss:Name="${leaseXmlEsc('场地租赁年度明细')}"><Table>${s2Rows.join('')}</Table></Worksheet>`,
                '</Workbook>'
            ].join('\n');

            const BlobCtor = (typeof Blob !== 'undefined' ? Blob : window.Blob);
            const urlApi = (typeof URL !== 'undefined' && URL.createObjectURL) ? URL : window.URL;
            const blob = new BlobCtor([xml], { type: 'application/vnd.ms-excel;charset=utf-8;' });
            const url = urlApi.createObjectURL(blob);
            const a = document.createElement('a');
            a.href = url;
            a.download = `${year}年度_房租与物业费年度结算台账.xls`;
            document.body.appendChild(a);
            a.click();
            document.body.removeChild(a);
            const revoke = () => {
                if (urlApi && typeof urlApi.revokeObjectURL === 'function') {
                    urlApi.revokeObjectURL(url);
                }
            };
            if (typeof setTimeout === 'function') {
                setTimeout(revoke, 1000);
            } else {
                revoke();
            }
        } finally {
            this._isExporting = false;
            if ($btn && typeof $btn.prop === 'function') {
                $btn.prop('disabled', false);
            }
        }
    }

    refresh() {
        this.load_annual_settlement();
    }

    load_annual_settlement() {
        const self = this;
        if (this._isLoading) return;
        this._isLoading = true;
        const year = self.currentYear;
        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.lease_settlement_workbench.lease_settlement_workbench.get_annual_settlement',
            args: { year },
            callback(r) {
                self._isLoading = false;
                if (year !== self.currentYear) return self.load_annual_settlement();
                if (r.message) {
                    self.data = r.message;
                    self.render_all();
                }
            },
            error() {
                self._isLoading = false;
                if (year !== self.currentYear) return self.load_annual_settlement();
                frappe.show_alert({ message: '加载年度租赁结算数据失败，请刷新重试', indicator: 'red' }, 4);
            }
        });
    }

    render_all() {
        if (!this.data) return;
        this.render_comp_summary_table();
        this.render_leases_table();
    }

    render_comp_summary_table() {
        const self = this;
        const summaries = this.data?.company_summaries || [];
        const $tbody = this.$container.find('#tbody-comp-summary');
        $tbody.empty();

        if (!summaries.length) {
            $tbody.html('<tr><td colspan="11" class="text-center text-muted" style="padding:16px;">暂无公司租赁数据</td></tr>');
            return;
        }

        let totArea = 0, totRent = 0, totProp = 0, totDep = 0, totDisc = 0, totGrand = 0, totTax = 0, totExcl = 0;

        summaries.forEach(s => {
            const compArea = flt(s.total_area);
            const rentAmt = flt(s.rent_amount);
            const propAmt = flt(s.property_fee_amount);
            const depAmt = flt(s.deposit_amount);
            const discAmt = flt(s.discount_amount);
            const compTot = flt(s.total_amount);
            const compTax = flt(s.tax_amount);
            const compExcl = flt(s.amount_tax_excl);

            totArea += compArea;
            totRent += rentAmt;
            totProp += propAmt;
            totDep += depAmt;
            totDisc += discAmt;
            totGrand += compTot;
            totTax += compTax;
            totExcl += compExcl;

            const isAllInvoiced = s.unbilled_amount <= 0;
            const statusTag = isAllInvoiced
                ? `<span class="prop-tag ashan-prop-tag-success">100% 已对账</span>`
                : `<span class="prop-tag" style="background:#fef2f2; color:#dc2626; border:1px solid #fca5a5;">待对账 ¥${format_currency(s.unbilled_amount)}</span>`;

            const row = `
                <tr>
                    <td><b>${frappe.utils.escape_html(s.company)}</b></td>
                    <td style="text-align: right;">${format_number(compArea)} ㎡</td>
                    <td style="text-align: right;">¥ ${format_currency(rentAmt)}</td>
                    <td style="text-align: right; color: ${propAmt > 0 ? '#b45309' : '#94a3b8'};">
                        ${propAmt > 0 ? '¥ ' + format_currency(propAmt) : '—'}
                    </td>
                    <td style="text-align: right; color: ${depAmt > 0 ? '#b45309' : '#94a3b8'}; font-weight:${depAmt > 0 ? '700' : 'normal'};">
                        ${depAmt > 0 ? '¥ ' + format_currency(depAmt) : '—'}
                    </td>
                    <td style="text-align: right; color: ${discAmt > 0 ? '#16a34a' : '#94a3b8'};">
                        ${discAmt > 0 ? '-¥ ' + format_currency(discAmt) : '—'}
                    </td>
                    <td style="text-align: right; font-weight: 700; background: #ecfdf5; color: #065f46; font-size: 13.5px;">
                        ¥ ${format_currency(compTot)}
                    </td>
                    <td style="text-align: right; font-weight: 600; background: #fff7ed; color: #c2410c;">
                        ¥ ${format_currency(compTax)}
                    </td>
                    <td style="text-align: right; background: #f8fafc; color: #334155;">
                        ¥ ${format_currency(compExcl)}
                    </td>
                    <td style="text-align: center;">${statusTag}</td>
                    <td style="text-align: center;">
                        <button class="prop-btn-link btn-print-company" data-company="${frappe.utils.escape_html(s.company)}">
                            对账单
                        </button>
                    </td>
                </tr>
            `;
            const $r = $(row);
            $r.find('.btn-print-company').on('click', function(e) {
                e.stopPropagation();
                const comp = $(this).attr('data-company');
                self.open_single_bill_dialog(comp);
            });
            $tbody.append($r);
        });

        // 合计行
        const $rTot = $(`
            <tr class="prop-row-total">
                <td><b>全公司合计</b></td>
                <td style="text-align: right;">${format_number(totArea)} ㎡</td>
                <td style="text-align: right;">¥ ${format_currency(totRent)}</td>
                <td style="text-align: right;">¥ ${format_currency(totProp)}</td>
                <td style="text-align: right; color: #b45309; font-weight: 700;">¥ ${format_currency(totDep)}</td>
                <td style="text-align: right;">${totDisc > 0 ? '-¥ ' + format_currency(totDisc) : '—'}</td>
                <td style="text-align: right; font-weight: 800; font-size: 14.5px; color: #065f46; background: #ecfdf5;">¥ ${format_currency(totGrand)}</td>
                <td style="text-align: right; font-weight: 700; color: #c2410c; background: #fff7ed;">¥ ${format_currency(totTax)}</td>
                <td style="text-align: right; font-weight: 600; color: #334155; background: #f8fafc;">¥ ${format_currency(totExcl)}</td>
                <td style="text-align: center;"><span class="prop-tag" style="background:#ecfdf5; color:#059669;">全盘汇总</span></td>
                <td style="text-align: center;">
                    <button class="prop-btn-link" id="btn-print-total">
                        合计对账
                    </button>
                </td>
            </tr>
        `);
        $rTot.find('#btn-print-total').on('click', () => {
            self.open_single_bill_dialog('total');
        });
        $tbody.append($rTot);
    }

    render_leases_table() {
        const self = this;
        const leases = this.data?.leases || [];
        const $tbody = this.$container.find('#tbody-leases');
        $tbody.empty();

        if (!leases.length) {
            $tbody.html('<tr><td colspan="13" class="text-center text-muted" style="padding:16px;">暂无租赁物业档案配置</td></tr>');
            return;
        }

        const dim = this.currentDimension || 'annual';

        leases.forEach(l => {
            const area = flt(l.area) || 1.0;
            const deposit = flt(l.deposit_amount);

            // 1. 房租展示
            const rAnnAmt = flt(l.rent_annual_amount);
            const rAnnRate = flt(l.rent_annual_rate) || (rAnnAmt > 0 ? (rAnnAmt / area) : 0);
            const rMonAmt = flt(l.rent_monthly_amount) || (rAnnAmt / 12.0);
            const rMonRate = flt(l.rent_monthly_rate) || (rAnnRate / 12.0);
            const rDailyRate = flt(l.rent_daily_rate) || (rAnnAmt / (area * 365.0));

            let rentDisplay = '';
            if (dim === 'annual') {
                rentDisplay = `<b>¥ ${format_currency(rAnnAmt)}/年</b> <span style="font-size:11px; color:#64748b;">(${rAnnRate.toFixed(2)}元/㎡·年)</span>`;
            } else if (dim === 'monthly') {
                rentDisplay = `<b>¥ ${format_currency(rMonAmt)}/月</b> <span style="font-size:11px; color:#64748b;">(${rMonRate.toFixed(2)}元/㎡·月)</span>`;
            } else {
                rentDisplay = `<b>¥ ${rDailyRate.toFixed(4)}/㎡·天</b>`;
            }

            // 2. 物业费展示
            const isPropSep = (l.property_fee_mode === '单独计物业费');
            const pAnnAmt = flt(l.property_fee_annual_amount);
            const pAnnRate = flt(l.property_fee_annual_rate) || (pAnnAmt > 0 ? (pAnnAmt / area) : 0);
            const pMonAmt = flt(l.property_fee_monthly_amount) || (pAnnAmt / 12.0);
            const pMonRate = flt(l.property_fee_monthly_rate) || (pAnnRate / 12.0);
            const pDailyRate = flt(l.property_fee_daily_rate) || (pAnnAmt / (area * 365.0));

            let propDisplay = '';
            if (isPropSep && (pAnnAmt > 0 || pAnnRate > 0 || pDailyRate > 0)) {
                if (dim === 'annual') {
                    propDisplay = `<span style="color:#d97706; font-weight:700;">¥ ${pAnnRate.toFixed(2)}/㎡·年</span> <span style="font-size:11px; color:#64748b;">(年: ¥${format_currency(pAnnAmt)})</span>`;
                } else if (dim === 'monthly') {
                    propDisplay = `<span style="color:#d97706; font-weight:700;">¥ ${pMonRate.toFixed(2)}/㎡·月</span> <span style="font-size:11px; color:#64748b;">(月: ¥${format_currency(pMonAmt)})</span>`;
                } else {
                    propDisplay = `<span style="color:#d97706; font-weight:700;">¥ ${pDailyRate.toFixed(4)}/㎡·天</span>`;
                }
            } else {
                propDisplay = `<span class="prop-tag tag-prop-free" style="background:#f0fdf4; color:#16a34a; border:1px solid #bbf7d0;">免物业费 (0元)</span>`;
            }

            // 3. 已关联发票展示
            let invDisplay = '';
            const rInvNo = l.rent_invoice_no;
            const pInvNo = l.property_fee_invoice_no;
            if (rInvNo || pInvNo) {
                invDisplay = `
                    <div style="font-size:11px; line-height:1.4;">
                        ${rInvNo ? `<div>房租: <b>${frappe.utils.escape_html(rInvNo)}</b> (¥${format_currency(l.rent_invoice_amount)})</div>` : ''}
                        ${pInvNo ? `<div>物业: <b>${frappe.utils.escape_html(pInvNo)}</b> (¥${format_currency(l.property_fee_invoice_amount)})</div>` : ''}
                    </div>
                `;
            } else {
                invDisplay = `<span style="color:#94a3b8; font-size:11.5px;">尚未录入发票</span>`;
            }

            // 4. 对账状态
            const isAllInvoiced = (l.invoice_status === '全额已开票');
            const statusBadge = isAllInvoiced
                ? `<span class="prop-tag ashan-prop-tag-success">已对账</span>`
                : (l.invoice_status === '部分开票'
                    ? `<span class="prop-tag" style="background:#fff7ed; color:#c2410c; border:1px solid #fdba74;">🟡 部分开票</span>`
                    : `<span class="prop-tag" style="background:#fef2f2; color:#dc2626; border:1px solid #fca5a5;">🔴 未开票</span>`);

            const dateRange = (l.start_date && l.end_date)
                ? `${leaseEsc(l.start_date)} 至 ${leaseEsc(l.end_date)}`
                : '按年长租';

            const totTax = flt(l.rent_annual_tax_amount) + flt(l.property_fee_annual_tax_amount);
            const totExcl = flt(l.rent_annual_tax_excl) + flt(l.property_fee_annual_tax_excl) - flt(l.annual_discount_amount);

            const row = `
                <tr>
                    <td><b>${frappe.utils.escape_html(l.company)}</b></td>
                    <td><a href="/desk/property-lease/${encodeURIComponent(l.name)}" target="_blank" style="font-weight:600; color:#2563eb;">${frappe.utils.escape_html(l.property_name)}</a></td>
                    <td style="text-align: right;">${format_number(l.area)} ㎡</td>
                    <td style="text-align: right; color: ${deposit > 0 ? '#b45309' : '#94a3b8'}; font-weight: ${deposit > 0 ? '700' : 'normal'};">
                        ${deposit > 0 ? '¥ ' + format_currency(deposit) : '—'}
                    </td>
                    <td style="text-align: center; font-size:11.5px; color:#475569;">${dateRange}</td>
                    <td>${rentDisplay}</td>
                    <td>${propDisplay}</td>
                    <td class="ashan-money-cell font-weight-bold">${AshanUI.formatMoney(flt(l.total_annual_amount) - flt(l.annual_discount_amount))}</td>
                    <td>${invDisplay}</td>
                    <td style="text-align: right; color:#c2410c;">¥ ${format_currency(totTax)}</td>
                    <td style="text-align: right; color:#475569;">¥ ${format_currency(totExcl)}</td>
                    <td style="text-align: center;">${statusBadge}</td>
                    <td style="text-align: center;">
                        <button class="prop-btn-link btn-link-invoice" data-name="${frappe.utils.escape_html(l.name)}">
                            对账
                        </button>
                    </td>
                </tr>
            `;
            const $r = $(row);
            $r.find('.btn-link-invoice').on('click', function() {
                const name = $(this).attr('data-name');
                self.open_invoice_linking_dialog(name);
            });
            $tbody.append($r);
        });
    }

    open_invoice_linking_dialog(leaseName) {
        const self = this;
        const l = (this.data?.leases || []).find(it => it.name === leaseName);
        if (!l) return;

        const d = new frappe.ui.Dialog({
            title: `房租与物业费发票关联对账 · ${leaseEsc(l.property_name)}`,
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'info_html',
                    options: `
                        <div class="ashan-dialog-note">
                            <div class="ashan-flex-between ashan-mb-2">
                                <span>承租公司: <b>${leaseEsc(l.company)}</b></span>
                                <span>租赁面积: <b>${leaseEsc(l.area)} ㎡</b></span>
                            </div>
                            <div class="ashan-flex-between">
                                <span>年度房租: <b>¥ ${format_currency(l.rent_annual_amount)}</b></span>
                                <span>年度物业费: <b>${flt(l.property_fee_annual_amount) > 0 ? '¥ ' + format_currency(l.property_fee_annual_amount) : '免物业费'}</b></span>
                            </div>
                        </div>
                    `
                },
                {
                    fieldtype: 'Section Break',
                    label: '房租发票信息'
                },
                {
                    label: '房租数电专票号码',
                    fieldname: 'rent_invoice_no',
                    fieldtype: 'Data',
                    default: l.rent_invoice_no || ''
                },
                {
                    label: '房租开票日期',
                    fieldname: 'rent_invoice_date',
                    fieldtype: 'Date',
                    default: l.rent_invoice_date || ''
                },
                {
                    fieldtype: 'Column Break'
                },
                {
                    label: '房租开票金额 (价税合计)',
                    fieldname: 'rent_invoice_amount',
                    fieldtype: 'Currency',
                    default: l.rent_invoice_amount || l.rent_annual_amount || 0.0
                },
                {
                    label: '房租发票税额',
                    fieldname: 'rent_invoice_tax',
                    fieldtype: 'Currency',
                    default: l.rent_invoice_tax || l.rent_annual_tax_amount || 0.0
                },
                {
                    fieldtype: 'Section Break',
                    label: '物业费发票信息'
                },
                {
                    label: '物业费数电专票号码',
                    fieldname: 'property_fee_invoice_no',
                    fieldtype: 'Data',
                    default: l.property_fee_invoice_no || ''
                },
                {
                    label: '物业费开票日期',
                    fieldname: 'property_fee_invoice_date',
                    fieldtype: 'Date',
                    default: l.property_fee_invoice_date || ''
                },
                {
                    fieldtype: 'Column Break'
                },
                {
                    label: '物业费开票金额 (价税合计)',
                    fieldname: 'property_fee_invoice_amount',
                    fieldtype: 'Currency',
                    default: l.property_fee_invoice_amount || l.property_fee_annual_amount || 0.0
                },
                {
                    label: '物业费发票税额',
                    fieldname: 'property_fee_invoice_tax',
                    fieldtype: 'Currency',
                    default: l.property_fee_invoice_tax || l.property_fee_annual_tax_amount || 0.0
                },
                {
                    fieldtype: 'Section Break',
                    label: '本年租金优惠与减免 (平时填 0)'
                },
                {
                    label: '本年租金减免/优惠金额 (元)',
                    fieldname: 'annual_discount_amount',
                    fieldtype: 'Currency',
                    default: l.annual_discount_amount || 0.0
                }
            ],
            primary_action_label: '确认并保存对账',
            primary_action(vals) {
                const $pBtn = d.get_primary_btn ? d.get_primary_btn() : d.$wrapper.find('.btn-primary');
                if ($pBtn.prop('disabled')) return;
                $pBtn.prop('disabled', true);
                frappe.call({
                    method: 'ashan_cn_procurement.ashan_cn_procurement.page.lease_settlement_workbench.lease_settlement_workbench.update_invoice_link',
                    args: {
                        lease_name: leaseName,
                        rent_invoice_no: vals.rent_invoice_no,
                        rent_invoice_date: vals.rent_invoice_date,
                        rent_invoice_amount: vals.rent_invoice_amount,
                        rent_invoice_tax: vals.rent_invoice_tax,
                        property_fee_invoice_no: vals.property_fee_invoice_no,
                        property_fee_invoice_date: vals.property_fee_invoice_date,
                        property_fee_invoice_amount: vals.property_fee_invoice_amount,
                        property_fee_invoice_tax: vals.property_fee_invoice_tax,
                        annual_discount_amount: vals.annual_discount_amount
                    },
                    freeze: true,
                    freeze_message: '正在保存发票对账记录...',
                    callback(r) {
                        $pBtn.prop('disabled', false);
                        if (r.message && r.message.status === 'success') {
                            d.hide();
                            frappe.show_alert({ message: '发票对账记录已成功保存！', indicator: 'green' });
                            self.load_annual_settlement();
                        } else {
                            frappe.msgprint({ title: '保存失败', message: leaseEsc(r.message?.message || '未知错误'), indicator: 'red' });
                        }
                    },
                    error() {
                        $pBtn.prop('disabled', false);
                        frappe.show_alert({ message: '保存发票对账记录失败，请检查网络后重试', indicator: 'red' }, 4);
                    }
                });
            }
        });
        d.show();
    }

    open_bills_preview_dialog() {
        const summaries = this.data?.company_summaries || [];
        if (summaries.length > 0) {
            this.open_single_bill_dialog(summaries[0].company);
        } else {
            this.open_single_bill_dialog('total');
        }
    }

    open_single_bill_dialog(targetComp) {
        const self = this;
        const isTotal = (targetComp === 'total' || targetComp === '全公司合计');
        const leases = (this.data?.leases || []).filter(l => isTotal || l.company === targetComp);
        const summaries = this.data?.company_summaries || [];
        const yearStr = `${this.currentYear} 年度`;

        const selected = summaries.filter(row => isTotal || row.company === targetComp);
        if (this._isLoading || Number(this.data?.year) !== Number(this.currentYear) || !leases.length || !selected.length) {
            frappe.msgprint('当前年度没有可核对的合同明细，请刷新后再试。');
            return;
        }
        const amounts = ['total_amount', 'discount_amount', 'tax_amount', 'amount_tax_excl'];
        const valid = value => value != null && String(value).trim() !== '' && Number.isFinite(Number(value));
        const companies = new Set(selected.map(row => row.company));
        const leasedCompanies = new Set(leases.map(row => row.company));
        if (companies.size !== selected.length || companies.size !== leasedCompanies.size ||
            selected.some(row => amounts.some(field => !valid(row[field]))) ||
            leases.some(row => !companies.has(row.company) ||
                !valid(row.total_annual_amount) || !valid(row.rent_annual_amount) || !valid(row.property_fee_annual_amount))) {
            frappe.msgprint('合同明细或年度汇总不完整，请核对后再打印。');
            return;
        }
        const totals = {};
        for (const field of amounts) {
            totals[field] = selected.reduce((sum, row) => sum + Math.round(Number(row[field]) * 100), 0) / 100;
        }
        const tabs = [...summaries.map(row => [row.company, row.company]), ['total', '全公司合计对账']];
        const tabHtml = `<div class="d-flex flex-wrap mb-2" role="group" aria-label="单证范围">
            ${tabs.map(([key, label]) => {
                const active = key === (isTotal ? 'total' : targetComp);
                return `<button type="button" class="btn btn-default tab-switch-comp mr-2 mb-2 ${active ? 'active' : ''}"
                    aria-pressed="${active}" data-comp="${leaseEsc(key)}">${leaseEsc(label)}</button>`;
            }).join('')}
        </div>`;

        // Show the contract's saved amounts. Discounts remain separate from the two tax bases.
        const breakdown = [];
        for (const row of leases) {
            for (const [prefix, label] of [['rent', '房租'], ['property_fee', '物业费']]) {
                if (prefix === 'property_fee' && row.property_fee_mode === '免物业费' && Number(row.property_fee_annual_amount) === 0) continue;
                const rate = row[`${prefix}_tax_rate`];
                const excl = row[`${prefix}_annual_tax_excl`];
                const tax = row[`${prefix}_annual_tax_amount`];
                if (![rate, excl, tax].every(valid)) {
                    frappe.msgprint('合同缺少税率或分项金额，请核对后再打印。');
                    return;
                }
                breakdown.push(`<tr><td>${leaseEsc(row.property_name)}</td><td>${label}</td>
                    <td class="ashan-money-cell">${AshanUI.formatMoney(excl)}</td><td>${leaseEsc(rate)}%</td>
                    <td class="ashan-money-cell">${AshanUI.formatMoney(tax)}</td>
                    <td class="ashan-money-cell">${AshanUI.formatMoney(row[`${prefix}_annual_amount`])}</td></tr>`);
            }
        }

        const compName = isTotal ? '全公司合计' : targetComp;
        const propertyManagementCompany = this.data?.property_management_company || '未配置物业结算主体';

        const dlg = new frappe.ui.Dialog({
            title: `${leaseEsc(compName)} - 房租与物业费年度对账单 (${leaseEsc(yearStr)})`,
            size: 'extra-large',
            fields: [
                {
                    fieldtype: 'HTML',
                    fieldname: 'bill_html',
                    options: `
                        ${tabHtml}
                        <div class="bill-dialog-wrapper overflow-auto" data-bill-output>
                            <div class="bill-header">
                                <h2 class="bill-title">${leaseEsc(propertyManagementCompany)}</h2>
                                <h3 class="bill-subtitle">${leaseEsc(compName)} 房租与物业费年度对账单</h3>
                                <div class="bill-meta-row"><span>ANNUAL-LEASE-BILL</span><span>承租单位 ${leaseEsc(compName)}</span><span>${leaseEsc(yearStr)}</span></div>
                            </div>
                            <div class="bill-sec-title">年度合同明细</div>
                            <table class="bill-table-1to1">
                                <thead><tr><th>场地名称</th><th>面积</th><th>押金</th><th>房租</th><th>物业费</th>
                                    <th>年度含税总额</th><th>房租发票号</th><th>物业发票号</th></tr></thead>
                                <tbody>${leases.map(row => `
                                    <tr><td>${leaseEsc(row.property_name)}</td><td>${format_number(row.area)} ㎡</td>
                                        <td class="ashan-money-cell">${AshanUI.formatMoney(row.deposit_amount)}</td>
                                        <td class="ashan-money-cell">${AshanUI.formatMoney(row.rent_annual_amount)}</td>
                                        <td class="ashan-money-cell">${AshanUI.formatMoney(row.property_fee_annual_amount)}</td>
                                        <td class="ashan-money-cell">${AshanUI.formatMoney(row.total_annual_amount)}</td>
                                        <td>${leaseEsc(row.rent_invoice_no || '—')}</td><td>${leaseEsc(row.property_fee_invoice_no || '—')}</td>
                                    </tr>`).join('')}</tbody>
                            </table>
                            <div class="bill-sec-title">合同价税明细（减免前）</div>
                            <table class="bill-table-1to1">
                                <thead><tr><th>场地名称</th><th>费用项目</th><th>不含税金额</th><th>税率</th><th>增值税额</th><th>价税合计</th></tr></thead>
                                <tbody>${breakdown.join('')}</tbody>
                            </table>
                            <div class="bill-summary d-flex flex-wrap justify-content-between mt-3">
                                <span>年度减免 ${AshanUI.formatMoney(totals.discount_amount)}</span>
                                <span>减免后不含税金额 ${AshanUI.formatMoney(totals.amount_tax_excl)}</span>
                                <span>税额 ${AshanUI.formatMoney(totals.tax_amount)}</span>
                                <strong>年度应付 ${AshanUI.formatMoney(totals.total_amount)}</strong>
                            </div>
                        </div>
                    `
                }
            ],
            secondary_action_label: '关闭',
            secondary_action: () => dlg.hide(),
            primary_action_label: '打印当前单证',
            primary_action() {
                const $bill = dlg.$wrapper.find('[data-bill-output]');
                if ($bill.length !== 1 || !$bill.is(':visible')) return;
                AshanUI.printExcelPayload({
                    html: $bill.html(),
                    css: `
                        @page { size: A4 landscape; margin: 10mm; }
                        body { font-family: "等线", "Microsoft YaHei", sans-serif; padding: 24px; color: #000; }
                        .bill-header { text-align: center; margin-bottom: 16px; }
                        .bill-title { margin: 0 0 4px 0; font-size: 20px; font-weight: bold; }
                        .bill-subtitle { font-size: 13px; margin-bottom: 6px; }
                        .bill-meta-row { display: flex; justify-content: space-between; border-top: 1px solid #000; border-bottom: 1px solid #000; padding: 4px 0; font-size: 11.5px; }
                        .bill-sec-title { text-align: center; font-size: 12px; font-weight: bold; padding: 4px; border: 1px solid #000; margin-top: 10px; }
                        .bill-table-1to1 { width: 100%; border-collapse: collapse; font-size: 11.5px; margin-bottom: 6px; }
                        .bill-table-1to1 th { border: 1px solid #000; padding: 4px 6px; text-align: center; font-weight: bold; }
                        .bill-table-1to1 td { border: 1px solid #000; padding: 4px 6px; text-align: center; height: 26px; }
                        tr, .bill-summary { break-inside: avoid; }
                        .bill-sec-title { break-after: avoid; }
                        .bill-table-1to1 td { overflow-wrap: anywhere; }
                        .bill-table-1to1 .ashan-money-cell { text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }
                        .bill-summary { display: flex; flex-wrap: wrap; justify-content: space-between; gap: 1em; }
                    `,
                }, `${compName} - ${yearStr} 房租物业费年度对账单`);
            }
        });

        dlg.$wrapper.one('hidden.bs.modal', () => dlg.$wrapper.remove());
        dlg.$wrapper.find('.tab-switch-comp').on('click', function() {
            if (this.getAttribute('aria-pressed') === 'true') return;
            const comp = $(this).attr('data-comp');
            dlg.hide();
            self.open_single_bill_dialog(comp);
        });

        dlg.show();
    }
}

function format_currency(v) {
    if (v === undefined || v === null || isNaN(v)) return '0.00';
    if (window.AshanUI && typeof window.AshanUI.formatMoney === 'function') {
        return window.AshanUI.formatMoney(v, false);
    }
    return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 2, maximumFractionDigits: 2 });
}

function format_number(v, decimals) {
    if (v === undefined || v === null || isNaN(v)) return '0';
    if (decimals !== undefined) {
        return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: decimals, maximumFractionDigits: decimals });
    }
    return Number(v).toLocaleString('zh-CN', { minimumFractionDigits: 0, maximumFractionDigits: 2 });
}
