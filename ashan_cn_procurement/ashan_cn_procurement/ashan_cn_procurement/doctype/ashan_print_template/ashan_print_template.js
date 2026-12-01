frappe.ui.form.on("Ashan Print Template", {
    refresh(frm) {
        if (!frm.is_new()) {
            frm.add_custom_button(__("在可视化模板设计器中打开"), function () {
                frappe.set_route("print-template-studio", {
                    template: frm.doc.name,
                    doctype: frm.doc.target_doctype,
                });
            });
        }
    },
});
