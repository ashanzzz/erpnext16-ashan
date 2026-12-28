/* ==========================================================================
   整算申请列表页定制 (Reimbursement Request List View)
   ========================================================================== */

const prevRrList = frappe.listview_settings['Reimbursement Request'] || {};
const prevRrOnload = prevRrList.onload;
const prevRrFields = Array.isArray(prevRrList.add_fields) ? prevRrList.add_fields : [];

frappe.listview_settings['Reimbursement Request'] = Object.assign({}, prevRrList, {
    add_fields: Array.from(new Set([
        ...prevRrFields,
        "custom_doc_details",
        "title",
        "applicant",
        "posting_date",
        "total_tax_inclusive_amount",
        "status",
    ])),

    onload: function(listview) {
        if (typeof prevRrOnload === 'function') {
            prevRrOnload.call(this, listview);
        }
        listview.page.add_inner_button(__("采购执行"), function() {
            frappe.set_route("procurement-execution-workbench", "pi_to_rr");
        });
    },

    formatters: Object.assign({}, prevRrList.formatters || {}, {
        custom_doc_details: function(value, df, doc) {
            if (typeof ashan !== 'undefined' && ashan.doc_details && ashan.doc_details.render_badges) {
                return ashan.doc_details.render_badges(value || (doc && doc.custom_doc_details) || "");
            }
            return value || "";
        }
    })
});
