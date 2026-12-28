// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

frappe.ui.form.on('Tax Invoice Settings', {
	setup(frm) {
		frm.set_query('item_code', 'fuel_mappings', () => ({
			filters: {
				disabled: 0,
				is_stock_item: 0,
				stock_uom: '升',
			},
		}));
	},
	refresh(frm) {
		frm.add_custom_button(__('返回税局发票资料库'), () => {
			frappe.set_route('tax-invoice-center');
		});
		frm.add_custom_button(__('前往整算申请'), () => {
			frappe.set_route('reimbursement-picker');
		});
	},
});

frappe.ui.form.on('Tax Invoice Fuel Mapping', {
	fuel_mappings_add(frm, cdt, cdn) {
		const row = locals[cdt] && locals[cdt][cdn];
		if (row && !row.uom) {
			frappe.model.set_value(cdt, cdn, 'uom', '升');
		}
	},
	item_code(frm, cdt, cdn) {
		const row = locals[cdt] && locals[cdt][cdn];
		if (!row || !row.item_code) return;
		frappe.db.get_value('Item', row.item_code, ['item_name', 'stock_uom', 'description']).then((r) => {
			const msg = r && r.message ? r.message : null;
			if (!msg) return;
			frappe.model.set_value(cdt, cdn, 'item_name', msg.item_name || '');
			if (msg.stock_uom) {
				frappe.model.set_value(cdt, cdn, 'uom', msg.stock_uom);
			}
			if (!row.spec_model && row.fuel_grade) {
				const gradeDigits = String(row.fuel_grade || '').replace(/#/g, '').trim();
				if (gradeDigits) {
					frappe.model.set_value(cdt, cdn, 'spec_model', `${gradeDigits}#`);
				}
			} else if (!row.spec_model && msg.description) {
				frappe.model.set_value(cdt, cdn, 'spec_model', msg.description);
			}
		});
	},
});
