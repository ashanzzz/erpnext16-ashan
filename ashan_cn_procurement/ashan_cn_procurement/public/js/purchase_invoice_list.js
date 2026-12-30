/* ==========================================================================
   采购发票列表页定制 (Purchase Invoice List View)
   ========================================================================== */

const prevPiList = frappe.listview_settings['Purchase Invoice'] || {};
const prevPiOnload = prevPiList.onload;
frappe.listview_settings['Purchase Invoice'] = Object.assign({}, prevPiList, {
    onload: function(listview) {
        if (typeof prevPiOnload === 'function') {
            prevPiOnload(listview);
        }
        window.AshanUI?.syncListViewWithWorkContext?.(listview, "Purchase Invoice");
        listview.page.add_inner_button(__("付款报销"), function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("rr") || ["procurement-execution-workbench", "pi_to_rr"];
            frappe.set_route(...route);
        });
    }
});
