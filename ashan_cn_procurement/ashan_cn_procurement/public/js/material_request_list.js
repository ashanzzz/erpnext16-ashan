/* ==========================================================================
   采购申请列表页定制 (Material Request List View)
   ========================================================================== */

const prevMrList = frappe.listview_settings['Material Request'] || {};
const prevMrOnload = prevMrList.onload;
const prevMrFields = Array.isArray(prevMrList.add_fields) ? prevMrList.add_fields : [];

frappe.listview_settings['Material Request'] = Object.assign({}, prevMrList, {
    add_fields: Array.from(new Set([
        ...prevMrFields,
        "custom_doc_details",
        "material_request_type",
        "schedule_date",
        "status",
    ])),

    onload: function(listview) {
        if (typeof prevMrOnload === 'function') {
            prevMrOnload.call(this, listview);
        }
        window.AshanUI?.syncListViewWithWorkContext?.(listview, "Material Request");
        const flags = window.AshanUI?.getProcurementP2PFlags?.() || {};
        const btnLabel = flags.stage_po_workbench ? __("采购订单") : __("采购执行");
        listview.page.add_inner_button(btnLabel, function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("po") || ["procurement-execution-workbench", "mr_to_po"];
            frappe.set_route(...route);
        });
    },

    formatters: Object.assign({}, prevMrList.formatters || {}, {
        custom_doc_details: function(value, df, doc) {
            if (typeof ashan !== 'undefined' && ashan.doc_details && ashan.doc_details.render_badges) {
                return ashan.doc_details.render_badges(value || (doc && doc.custom_doc_details) || "");
            }
            return value || "";
        }
    })
});
