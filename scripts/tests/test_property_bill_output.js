const {test} = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const vm = require('node:vm');

function setup(domain) {
    const name = `${domain}_settlement_workbench`;
    const source = path.resolve(__dirname, '../../ashan_cn_procurement/ashan_cn_procurement/ashan_cn_procurement/page', name, `${name}.js`);
    const dialogs = [], calls = [], messages = [], prints = [];
    const frappe = {
        pages: { [name.replaceAll('_', '-')]: {} },
        utils: { escape_html: String },
        call: options => calls.push(options), msgprint: message => messages.push(message),
        ui: { Dialog: class {
            constructor(options) {
                this.options = options;
                this.body = options.fields[0].options.split('data-bill-output>')[1];
                this.$wrapper = { one() {}, find: selector => selector === '[data-bill-output]'
                    ? { length: 1, html: () => this.body, is: () => this.visible } : { on() {} } };
                dialogs.push(this);
            }
            show() { this.visible = true; }
            hide() { this.visible = false; }
        } },
    };
    const AshanUI = {formatMoney: String, printExcelPayload: (payload, title) => prints.push({ ...payload, title })};
    const cls = domain === 'lease' ? 'AnnualLeaseSettlementWorkbench' : 'PropertySettlementWorkbench';
    const wb = vm.runInNewContext(`${fs.readFileSync(source, 'utf8')}\nObject.create(${cls}.prototype)`, {
        frappe, AshanUI, window: { frappe, AshanUI }, flt: value => Number(value || 0),
    });
    wb.currentYear = 2026;
    wb.currentMonth = 12;
    wb.data = {year: 2026, settlement_name: 'D', settlement_month: '2026-12-01',
        company_summaries: ['A', 'B'].map(company => ({company, total_amount: 107, discount_amount: 2, tax_amount: 9, amount_tax_excl: 98})),
        leases: ['A', 'B'].map(company => ({company, property_name: `Office-${company}`, total_annual_amount: 109,
            rent_annual_amount: 109, rent_tax_rate: 9, rent_annual_tax_amount: 9, rent_annual_tax_excl: 100,
            property_fee_mode: '免物业费', property_fee_annual_amount: 0, annual_discount_amount: 2})),
    };
    return {wb, dialogs, calls, messages, prints};
}

test('only the visible lease dialog is printed, with saved tax and net payment', () => {
    const {wb, dialogs, prints} = setup('lease');
    wb.open_single_bill_dialog('A');
    dialogs[0].hide();
    wb.open_single_bill_dialog('B');
    dialogs.forEach(d => d.options.primary_action());
    assert.equal(prints.length, 1);
    assert.match(prints[0].title, /^B /);
    assert.match(prints[0].html, /Office-B/);
    assert.doesNotMatch(prints[0].html, /Office-A|5%|6%/);
    assert.match(prints[0].html, /9%/);
    assert.match(prints[0].html, /年度应付 107/);
    wb.open_single_bill_dialog('total');
    assert.match(dialogs[2].body, /年度应付 214/);
});

test('incomplete contract, absent company and outdated year cannot print', () => {
    const {wb, dialogs, messages} = setup('lease');
    wb.data.leases[0].rent_annual_tax_amount = null;
    wb.open_single_bill_dialog('A');
    wb.open_single_bill_dialog('unknown');
    wb.currentYear++;
    wb.open_single_bill_dialog('B');
    assert.equal(dialogs.length, 0);
    assert.equal(messages.length, 3);
});

test('utility responses must match the last request, document, period and company', () => {
    const {wb, calls, messages} = setup('property');
    const seen = [];
    wb.render_bill_preview_modal = bill => seen.push(bill.company);
    const message = { company: 'B', settlement_name: 'D', settlement_month: '2026-12-01' };
    wb.open_single_bill_dialog('A');
    wb.open_single_bill_dialog('B');
    calls[1].callback({message});
    calls[0].callback({message: {...message, company: 'A'}});
    for (const change of [{company:'A'}, {settlement_name:'X'}, {settlement_month:'2026-11-01'}, {is_total:true}]) {
        wb.open_single_bill_dialog('B');
        calls.at(-1).callback({message: {...message, ...change}});
    }
    assert.deepEqual(seen, ['B']);
    assert.equal(messages.length, 4);
});

test('water adjustment is counted once even when the other company name contains 电', () => {
    const {wb, dialogs, prints} = setup('property');
    const bill = {company:'B', settlement_month:'2026-12-01', electricity_tax_rate:13, water_tax_rate:0,
        summary:{electricity_usage:1,water_usage:2,electricity_amount:0,water_amount:18.88},electricity_price:44, meters:[{meter_no:'M',utility_type:'电',calculated_usage:1,unit_price:0,amount_tax_incl:0}],
        adjustments:[{utility_type:'水费', title:'公司间水费调入 (来自 电气公司)', usage:2, amount:18.88}]};
    wb.render_bill_preview_modal(bill);
    dialogs[0].options.primary_action();
    assert.equal(prints[0].html.match(/来自 电气公司/g).length, 1);
    assert.match(prints[0].html, /18\.88/);
    assert.doesNotMatch(prints[0].html, /37\.76|44\.0000/);
    wb.render_bill_preview_modal({...bill, summary:{...bill.summary, water_amount:18.89}});
    wb.render_bill_preview_modal({...bill, water_tax_rate:null});
    wb.render_bill_preview_modal({...bill, adjustments:[{title:'水费'}]});
    assert.equal(dialogs.length, 1);
});
