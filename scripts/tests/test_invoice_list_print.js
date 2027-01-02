const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../ashan_cn_procurement/ashan_cn_procurement/ashan_cn_procurement/page/purchase_invoice_center/purchase_invoice_center.js'), 'utf8');

function setup() {
    const calls = [], prints = [], messages = [];
    const frappe = {
        pages: { 'purchase-invoice-center': {} }, utils: { escape_html: String },
        datetime: { now_datetime: () => '2026-12-31' }, session: {user: 'QA'},
        call: options => calls.push(options), msgprint: text => messages.push(text), show_alert: text => messages.push(text),
    };
    const AshanUI = { formatMoney: String, printExcelPayload: (payload, title) => prints.push({ ...payload, title }) };
    const wb = vm.runInNewContext(`${source}\nObject.create(PurchaseInvoiceCenter.prototype)`, {
        frappe, AshanUI, window: { frappe, AshanUI }, __: String, cint: Number, clearTimeout,
    });
    Object.assign(wb, {
        active_company: 'A', period_month: '2026-11', end_month: '2026-12', is_range: true,
        settlement_scope: 'all', filters: {}, purchase_mode: 'all', payment_mode: 'all',
        $wrapper: {find: () => ({prop() {}, text() {}})}, _rowMap: new Map(), selected_pis: new Set(),
        sync_filter_buttons() {}, get_table_runtime: () => ({render() {}}), sync_selection_ui() {},
    });
    const message = {
        period_month: '2026-11', end_month: '2026-12', is_range: true,
        rows: [{company: 'A', pi_name: 'QA1', bill_no: '00001', currency: 'CNY', amount: 1, tax_amount: 0.05, grand_total: 1.05}],
        totals: {count: 1, amount: 1, tax_amount: 0.05, grand_total: 1.05},
    };
    wb.load_data();
    return {wb, calls, prints, messages, message};
}

test('rapid changes reload the latest query before printing and reject late callbacks', () => {
    const {wb, calls, prints, message} = setup();
    wb.filters.search_text = 'QA';
    wb.load_data();
    calls[0].callback({message});
    wb.print_filtered_invoice_list();
    assert.equal(prints.length, 0);
    assert.equal(calls[1].args.search_text, 'QA');
    calls[1].callback({message});
    calls[0].callback({message: {rows: []}});
    wb.print_filtered_invoice_list();
    assert.equal(prints.length, 1);
    assert.match(prints[0].html, /2026-11 至 2026-12[\s\S]*QA1[\s\S]*00001/);
    assert.equal(prints[0].html.match(/清单合计/g).length, 1);
});

test('changed scope, duplicates, foreign currency and a one-cent discrepancy stop output', () => {
    for (const change of [
        wb => { wb.period_month = '2026-10'; },
        wb => { wb.rows[0].company = 'B'; },
        wb => { wb.rows[0].currency = 'USD'; },
        wb => { wb.totals.grand_total = 1.06; },
        wb => { wb.rows.push(wb.rows[0]); wb.totals = {count:2, amount:2, tax_amount:0.1, grand_total:2.1}; },
    ]) {
        const {wb, calls, prints, messages, message} = setup();
        calls[0].callback({message});
        change(wb);
        wb.print_filtered_invoice_list();
        assert.equal(prints.length, 0);
        assert.equal(messages.length, 1);
    }
});

test('PI01 keeps submitted settlement, outstanding balance and visible payment identities separate', () => {
    const {wb, calls, message} = setup();
    const row = {...message.rows[0], outstanding_amount: 0.25, linked_pe_names: ['PE-1'],
        settlement_status_label: '已整算', is_settled: true, has_submitted_rr: true};
    calls[0].callback({message: {...message, rows: [row]}});
    const html = wb.build_row_html(row);
    assert.match(html, /已整算/);
    assert.match(html, /0[.]25/);
    assert.match(html, /data-pe="PE-1"/);
    assert.doesNotMatch(html, /pic-btn-settle-pi/);
    wb.selected_pis.add('QA1');
    wb.load_data();
    assert.equal(wb.selected_pis.size, 0);
    assert.equal(wb.rows.length, 0);
    assert.equal(wb._rowMap.size, 0);
});

test('RR02 shows review instead of a successful settlement and retains the unpaid amount in the list', () => {
    const {wb, calls, message, prints} = setup();
    const row = {...message.rows[0], outstanding_amount: 0.25, has_submitted_rr: true,
        settlement_status_label: '待财务核对', requires_finance_review: true, can_settle: false};
    calls[0].callback({message: {...message, rows: [row]}});
    const html = wb.build_row_html(row);
    assert.match(html, /ashan-status-amber/);
    assert.match(html, /待财务核对<br>未付 0[.]25/);
    assert.doesNotMatch(html, /pic-btn-settle-pi|pic-row-check|ashan-status-green/);
    wb.print_filtered_invoice_list();
    assert.match(prints[0].html, /待财务核对/);
});
