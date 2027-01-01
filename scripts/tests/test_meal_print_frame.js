const test = require('node:test');
const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');
const path = require('node:path');
const source = fs.readFileSync(path.resolve(__dirname,
    '../../ashan_cn_procurement/ashan_cn_procurement/ashan_cn_procurement/page/meal_settlement_workbench/meal_settlement_workbench.js'), 'utf8');

function setup() {
    const calls = [], prints = [], messages = [];
    const frappe = {
        pages: { 'meal-settlement-workbench': {} }, utils: { escape_html: String },
        datetime: { now_datetime: () => '2026-02-28 10:00:00' },
        call: options => calls.push(options), msgprint: text => messages.push(text),
    };
    const AshanUI = { formatMoney: String, printExcelPayload: (payload, title) => prints.push({ ...payload, title }) };
    const wb = vm.runInNewContext(`${source}\nObject.create(MealSettlementWorkbench.prototype)`, {
        frappe, AshanUI, window: { frappe, AshanUI }, __: String, flt: Number, cint: Number, clearTimeout,
    });
    wb.current_month = '2026-02';
    wb.$wrapper = { find: () => ({ val: () => 15, prop() {}, text() {} }) };
    wb.workbench_data = {
        settlement_month: '2026-02', status: '草稿', default_meal_price: 15,
        daily_records: Array.from({ length: 28 }, (_, i) => ({
            dining_date: `2026-02-${String(i + 1).padStart(2, '0')}`, day_of_week: '一', is_holiday: 0,
            qifu_count: 1, jizhong_count: 2, meal_price: 15, qifu_amount: 15, jizhong_amount: 30,
            total_count: 3, total_amount: 45, remark: '',
        })),
    };
    wb.recalculate_totals_only();
    return { wb, calls, prints, messages };
}

test('meal print includes a complete month, status, summary and sign-off', () => {
    const {wb, prints} = setup();
    wb.print_summary();
    assert.equal(prints.length, 1);
    assert.match(prints[0].title, /2026-02/);
    assert.match(prints[0].html, /草稿[\s\S]*2026-02-28[\s\S]*全月合计[\s\S]*1260[\s\S]*审批人/);
});

test('incomplete, stale, unsaved and inconsistent data cannot print', () => {
    for (const edit of [
        wb => wb.workbench_data.daily_records.shift(),
        wb => { wb.workbench_data.daily_records[0].dining_date = '2026-01-01'; },
        wb => { wb.workbench_data.daily_records[0].total_amount = 45.01; },
        wb => { wb.workbench_data.kpis.grand_total_amount = 1260.01; },
        wb => { wb.hasPendingChanges = true; },
        wb => { wb.is_saving = true; },
        wb => { wb.current_month = '2026-03'; },
    ]) {
        const {wb, prints, messages} = setup();
        edit(wb);
        wb.print_summary();
        assert.equal(prints.length, 0);
        assert.equal(messages.length, 1);
    }
});

test('a late save cannot overwrite new input or detach subsequent edits', () => {
    const {wb, calls} = setup();
    const first = wb.workbench_data.daily_records[0];
    wb.editVersion = 1;
    wb.execute_save(false);
    const previous = structuredClone(wb.workbench_data);
    wb.editVersion++;
    first.remark = 'new';
    calls[0].callback({message: previous});
    assert.equal(JSON.parse(calls[1].args.records)[0].remark, 'new');
    calls[1].callback({message: structuredClone(wb.workbench_data)});
    assert.equal(wb.hasPendingChanges, false);
    assert.equal(wb.workbench_data.daily_records[0], first);
    wb.current_month = '2026-03';
    wb.execute_save(false);
    assert.equal(calls.length, 2);
});
