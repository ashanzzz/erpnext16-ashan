/* ==========================================================================
   物资入库单列表页定制 (Purchase Receipt List View)
   ========================================================================== */

const prevPrList = frappe.listview_settings['Purchase Receipt'] || {};
const prevPrOnload = prevPrList.onload;
const prevPrFields = Array.isArray(prevPrList.add_fields) ? prevPrList.add_fields : [];

frappe.listview_settings['Purchase Receipt'] = Object.assign({}, prevPrList, {
    add_fields: Array.from(new Set([
        ...prevPrFields,
        "custom_doc_details",
        "supplier_name",
        "posting_date",
        "grand_total",
        "status",
    ])),

    onload: function(listview) {
        if (typeof prevPrOnload === 'function') {
            prevPrOnload.call(this, listview);
        }
        window.AshanUI?.syncListViewWithWorkContext?.(listview, "Purchase Receipt");
        listview.page.add_inner_button(__("发票登记"), function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("pi") || ["procurement-execution-workbench", "pr_to_pi"];
            frappe.set_route(...route);
        });
    },

    formatters: Object.assign({}, prevPrList.formatters || {}, {
        custom_doc_details: function(value, df, doc) {
            if (typeof ashan !== 'undefined' && ashan.doc_details && ashan.doc_details.render_badges) {
                return ashan.doc_details.render_badges(value || (doc && doc.custom_doc_details) || "");
            }
            return value || "";
        }
    })
});
