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
        this.$container.html(`
            <div class="lease-desk" id="lease-desk">
                <div class="lease-line">
                    <h2>年度对账</h2>
                    <select id="sel-year" aria-label="结算年度">${[this.currentYear - 1, this.currentYear, this.currentYear + 1]
                        .map(y => `<option value="${y}" ${y === this.currentYear ? "selected" : ""}>${y} 年</option>`).join("")}</select>
                    <button class="btn btn-default" id="btn-refresh-data">刷新</button>
                    <a class="btn btn-default lease-push" href="/desk/property-lease" target="_blank" rel="noopener">租赁档案</a>
                    <button class="btn btn-default" id="btn-export-excel">导出 Excel</button>
                    <button class="btn btn-primary" id="btn-preview-bills">打印对账单</button>
                </div>
                <div class="lease-scroll" role="region" aria-label="公司汇总" tabindex="0">
                    <table class="lease-list ashan-layout-managed" id="table-comp-summary" data-ashan-layout="page" aria-label="公司汇总">
                        <colgroup><col><col span="6"><col></colgroup>
                        <thead><tr><th>承租公司</th><th>年度房租</th><th>年度物业费</th><th>年度减免</th>
                            <th>应付合计</th><th>已开票</th><th>待开票</th><th>操作</th></tr></thead>
                        <tbody id="tbody-comp-summary"></tbody>
                    </table>
                </div>
                <div class="lease-line lease-details">
                    <h2>场地明细</h2>
                    <select id="lease-status" aria-label="发票状态"><option value="">全部状态</option></select>
                    <input type="search" id="lease-query" placeholder="搜索公司、场地或发票号" aria-label="搜索公司、场地或发票号">
                    <span id="lease-count" role="status"></span>
                    <div class="lease-push" id="dim-switch-group" role="group" aria-label="租金与物业费折算">
                        <button class="dim-btn active" aria-pressed="true" data-dim="annual">年</button>
                        <button class="dim-btn" aria-pressed="false" data-dim="monthly">月</button>
                        <button class="dim-btn" aria-pressed="false" data-dim="daily">日 / ㎡</button>
                    </div>
                </div>
                <div class="lease-scroll" role="region" aria-label="场地与发票" tabindex="0">
                    <table class="lease-list ashan-layout-managed" id="table-leases" data-ashan-layout="page" aria-label="场地与发票">
                        <colgroup><col><col><col span="3"><col><col></colgroup>
                        <thead><tr><th>场地 / 公司</th><th>面积</th><th>房租</th><th>物业费</th><th>年度应付</th><th>开票状态</th><th>操作</th></tr></thead>
                        <tbody id="tbody-leases"></tbody>
                    </table>
                </div>
            </div>`);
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
        });

        this.$container.on('input', '#lease-query', () => this.render_leases_table());
        this.$container.on('change', '#lease-status', () => this.render_leases_table());
        this.$container.on('click', '.btn-print-company', e => this.open_single_bill_dialog(e.currentTarget.dataset.company));
        this.$container.on('click', '.btn-link-invoice', e => this.open_invoice_linking_dialog(e.currentTarget.dataset.name));
        this.$container.on('click', '.lease-expand', e => {
            const button = e.currentTarget;
            const open = button.getAttribute('aria-expanded') !== 'true';
            button.setAttribute('aria-expanded', String(open));
            button.closest('tr').nextElementSibling.hidden = !open;
        });
        this.$container.on('click', '#dim-switch-group .dim-btn', function() {
            self.$container.find('#dim-switch-group .dim-btn').removeClass('active').attr('aria-pressed', 'false');
            $(this).addClass('active').attr('aria-pressed', 'true');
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
        this.$container.find('.lease-desk').attr('aria-busy', 'true');
        this.$container.find('#btn-refresh-data, #btn-export-excel, #btn-preview-bills, .btn-link-invoice, .btn-print-company').prop('disabled', true);
        this.$container.find('#lease-count').text('加载中…');
        frappe.call({
            method: 'ashan_cn_procurement.ashan_cn_procurement.page.lease_settlement_workbench.lease_settlement_workbench.get_annual_settlement',
            args: { year },
            callback(r) {
                self._isLoading = false;
                if (year !== self.currentYear) return self.load_annual_settlement();
                if (r.message && Number(r.message.year) === Number(year)) {
                    self.$container.find('.lease-desk').attr('aria-busy', 'false');
                    self.$container.find('#btn-refresh-data, #btn-export-excel, #btn-preview-bills').prop('disabled', false);
                    self.data = r.message;
                    self.render_all();
                } else self.show_load_error();
            },
            error() {
                self._isLoading = false;
                if (year !== self.currentYear) return self.load_annual_settlement();
                self.show_load_error();
            }
        });
    }

    show_load_error() {
        this.data = null;
        this.$container.find('.lease-desk').attr('aria-busy', 'false');
        this.$container.find('#btn-refresh-data').prop('disabled', false);
        this.$container.find('#tbody-comp-summary, #tbody-leases').empty();
        this.$container.find('#lease-count').text('加载失败，请刷新');
    }

    render_all() {
        if (!this.data) return;
        const $status = this.$container.find('#lease-status');
        const statuses = [...new Set(this.data.leases.map(row => row.invoice_status).filter(Boolean))];
        const choice = $status.val();
        $status.html('<option value="">全部状态</option>' + statuses.map(value =>
            `<option value="${leaseEsc(value)}">${leaseEsc(value)}</option>`).join('')).val(statuses.includes(choice) ? choice : '');
        this.render_comp_summary_table();
        this.render_leases_table();
    }

    render_comp_summary_table() {
        const rows = this.data.company_summaries || [];
        const money = AshanUI.formatMoney;
        const keys = ['rent_amount', 'property_fee_amount', 'discount_amount', 'total_amount', 'invoiced_amount', 'unbilled_amount'];
        const labels = ['年度房租', '年度物业费', '年度减免', '应付合计', '已开票', '待开票'];
        const totals = {};
        for (const key of [...keys, 'total_area', 'deposit_amount', 'tax_amount', 'amount_tax_excl']) {
            totals[key] = rows.reduce((sum, row) => sum + flt(row[key]), 0);
        }
        const body = (rows.length > 1 ? [...rows, totals] : rows).map((row, index) => {
            const total = row === totals;
            const company = total ? '合计' : leaseEsc(row.company);
            return `<tr class="${total ? 'lease-total' : ''}">
                <td><button class="lease-expand" aria-expanded="false" aria-controls="lease-summary-${index}">${company}</button></td>
                ${keys.map((key, i) => `<td data-label="${labels[i]}" class="ashan-money-cell">${money(row[key])}</td>`).join('')}
                <td><button class="btn btn-default btn-print-company" data-company="${total ? 'total' : company}">${total ? '合计单' : '对账单'}</button></td></tr>
                <tr hidden id="lease-summary-${index}"><td colspan="8"><div class="lease-line">
                    <span>承租面积 ${format_number(row.total_area)} ㎡</span><span>押金 ${money(row.deposit_amount)}</span>
                    <span>进项税额 ${money(row.tax_amount)}</span><span>不含税成本 ${money(row.amount_tax_excl)}</span>
                </div></td></tr>`;
        }).join('');
        this.$container.find('#tbody-comp-summary').html(rows.length ? body : '<tr><td colspan="8">暂无租赁数据</td></tr>');
    }

    render_leases_table() {
        if (this._isLoading || !this.data) return;
        const query = String(this.$container.find('#lease-query').val() || '').trim().toLowerCase();
        const status = this.$container.find('#lease-status').val();
        const leases = this.data.leases.filter(row => (!status || row.invoice_status === status) &&
            [row.company, row.property_name, row.rent_invoice_no, row.property_fee_invoice_no].some(value =>
                String(value || '').toLowerCase().includes(query)));
        this.$container.find('#lease-count').text(`${leases.length} 处`);
        const dim = this.currentDimension;
        const money = AshanUI.formatMoney;
        const body = leases.map((l, index) => {
            const area = flt(l.area);
            const rAnnAmt = flt(l.rent_annual_amount);
            const rAnnRate = flt(l.rent_annual_rate) || (area > 0 && rAnnAmt > 0 ? (rAnnAmt / area) : 0);
            const rMonAmt = flt(l.rent_monthly_amount) || (rAnnAmt / 12.0);
            const rMonRate = flt(l.rent_monthly_rate) || (rAnnRate / 12.0);
            const rDailyRate = flt(l.rent_daily_rate) || (rAnnAmt / (area * 365.0));

            const pAnnAmt = flt(l.property_fee_annual_amount);
            const pAnnRate = flt(l.property_fee_annual_rate) || (area > 0 && pAnnAmt > 0 ? (pAnnAmt / area) : 0);
            const pMonAmt = flt(l.property_fee_monthly_amount) || (pAnnAmt / 12.0);
            const pMonRate = flt(l.property_fee_monthly_rate) || (pAnnRate / 12.0);
            const pDailyRate = flt(l.property_fee_daily_rate) || (pAnnAmt / (area * 365.0));

            const rent = dim === 'daily' ? (area ? `¥ ${rDailyRate.toFixed(4)}/㎡·天` : '—')
                : dim === 'monthly' ? `${money(rMonAmt)}/月` : `${money(rAnnAmt)}/年`;
            const fee = l.property_fee_mode === '免物业费' && pAnnAmt === 0 ? '免物业费'
                : dim === 'daily' ? (area ? `¥ ${pDailyRate.toFixed(4)}/㎡·天` : '—')
                : dim === 'monthly' ? `${money(pMonAmt)}/月` : `${money(pAnnAmt)}/年`;
            const period = [l.start_date, l.end_date].map(value => leaseEsc(value || '—')).join(' 至 ');
            const tax = flt(l.rent_annual_tax_amount) + flt(l.property_fee_annual_tax_amount);
            const net = flt(l.rent_annual_tax_excl) + flt(l.property_fee_annual_tax_excl) - flt(l.annual_discount_amount);
            return `<tr><td><button class="lease-expand" aria-expanded="false" aria-controls="lease-row-${index}">${leaseEsc(l.property_name)}</button>
                    <div class="lease-sub">${leaseEsc(l.company)}</div></td>
                <td data-label="面积">${format_number(l.area)} ㎡</td><td data-label="房租">${rent}</td><td data-label="物业费">${fee}</td>
                <td data-label="年度应付" class="ashan-money-cell">${money(flt(l.total_annual_amount) - flt(l.annual_discount_amount))}</td>
                <td data-label="开票状态">${leaseEsc(l.invoice_status || '—')}</td>
                <td><button class="btn btn-default btn-link-invoice" data-name="${leaseEsc(l.name)}">对账</button></td></tr>
                <tr hidden id="lease-row-${index}"><td colspan="7"><div class="lease-line">
                    <a href="/desk/property-lease/${encodeURIComponent(l.name)}" target="_blank" rel="noopener">打开档案</a>
                    <span>租期 ${period}</span><span>押金 ${money(l.deposit_amount)}</span><span>减免 ${money(l.annual_discount_amount)}</span>
                    <span>税额 ${money(tax)}</span><span>不含税成本 ${money(net)}</span>
                    ${area && dim !== 'daily' ? `<span>房租 ${money(dim === 'monthly' ? rMonRate : rAnnRate)}/㎡·${dim === 'monthly' ? '月' : '年'}</span>
                    <span>物业费 ${money(dim === 'monthly' ? pMonRate : pAnnRate)}/㎡·${dim === 'monthly' ? '月' : '年'}</span>` : ''}
                    <span>房租发票 ${leaseEsc(l.rent_invoice_no || '—')} ${money(l.rent_invoice_amount)}</span>
                    <span>物业发票 ${leaseEsc(l.property_fee_invoice_no || '—')} ${money(l.property_fee_invoice_amount)}</span>
                </div></td></tr>`;
        }).join('');
        this.$container.find('#tbody-leases').html(body || '<tr><td colspan="7">没有符合条件的场地</td></tr>');
    }

    open_invoice_linking_dialog(leaseName) {
        const self = this;
        const l = (this.data?.leases || []).find(it => it.name === leaseName);
        if (!l || this._isLoading || Number(this.data.year) !== Number(this.currentYear)) return;

        const d = new frappe.ui.Dialog({
            title: `发票对账 · ${leaseEsc(l.property_name)}`,
            static: true,
            secondary_action_label: '取消',
            secondary_action: () => d.hide(),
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
                    label: '年度减免'
                },
                {
                    label: '减免金额（元）',
                    fieldname: 'annual_discount_amount',
                    fieldtype: 'Currency',
                    default: l.annual_discount_amount || 0.0
                }
            ],
            primary_action_label: '保存对账',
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
                            frappe.show_alert({ message: '已保存对账', indicator: 'green' });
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
        d.$wrapper.find('.modal-header .btn-modal-close').show().attr('aria-label', '关闭');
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
