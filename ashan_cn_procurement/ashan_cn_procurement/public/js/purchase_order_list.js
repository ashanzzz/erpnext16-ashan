/* ==========================================================================
   采购订单列表页定制 (Purchase Order List View)
   ========================================================================== */

const prevPoList = frappe.listview_settings['Purchase Order'] || {};
const prevPoOnload = prevPoList.onload;
const prevPoFields = Array.isArray(prevPoList.add_fields) ? prevPoList.add_fields : [];

frappe.listview_settings['Purchase Order'] = Object.assign({}, prevPoList, {
    add_fields: Array.from(new Set([
        ...prevPoFields,
        "custom_doc_details",
        "supplier_name",
        "transaction_date",
        "grand_total",
        "status",
    ])),

    onload: function(listview) {
        if (typeof prevPoOnload === 'function') {
            prevPoOnload.call(this, listview);
        }
        window.AshanUI?.syncListViewWithWorkContext?.(listview, "Purchase Order");
        listview.page.add_inner_button(__("收货入库"), function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("pr") || ["material-receipt-workbench", "po_to_pr"];
            frappe.set_route(...route);
        });
        listview.page.add_inner_button(__("发票登记"), function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("pi") || ["procurement-execution-workbench", "pr_to_pi"];
            frappe.set_route(...route);
        });
    },

    formatters: Object.assign({}, prevPoList.formatters || {}, {
        custom_doc_details: function(value, df, doc) {
            if (typeof ashan !== 'undefined' && ashan.doc_details && ashan.doc_details.render_badges) {
                return ashan.doc_details.render_badges(value || (doc && doc.custom_doc_details) || "");
            }
            return value || "";
        }
    })
});
