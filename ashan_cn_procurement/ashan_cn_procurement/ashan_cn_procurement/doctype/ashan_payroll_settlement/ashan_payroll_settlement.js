// Copyright (c) 2026, Ashan and contributors
// For license information, please see license.txt

frappe.ui.form.on('Ashan Payroll Settlement', {
    refresh(frm) {
        if (!['已核定锁定', '已发放', '已归档发放'].includes(frm.doc.status)) return;
        frm.disable_save();
        frm.set_intro(__('该薪酬账期已核定或发放，旧版月结单只读。'), 'orange');
        (frm.meta.fields || []).forEach((field) => {
            if (field.fieldname && field.fieldtype !== 'Section Break' && field.fieldtype !== 'Column Break') {
                frm.set_df_property(field.fieldname, 'read_only', 1);
            }
        });
    }
});
