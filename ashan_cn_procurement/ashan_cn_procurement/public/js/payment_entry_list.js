/* ==========================================================================
   付款凭证列表页定制 (Payment Entry List View)
   ========================================================================== */

const prevPeList = frappe.listview_settings['Payment Entry'] || {};
const prevPeOnload = prevPeList.onload;
const prevPeFields = Array.isArray(prevPeList.add_fields) ? prevPeList.add_fields : [];

frappe.listview_settings['Payment Entry'] = Object.assign({}, prevPeList, {
    add_fields: Array.from(new Set([
        ...prevPeFields,
        "payment_type",
        "party_type",
        "party",
        "party_name",
        "paid_amount",
        "posting_date",
        "reference_no",
        "status",
    ])),

    onload: function(listview) {
        if (typeof prevPeOnload === 'function') {
            prevPeOnload.call(this, listview);
        }
        window.AshanUI?.syncListViewWithWorkContext?.(listview, "Payment Entry");
        listview.page.add_inner_button(__("整算单据"), function() {
            const route = window.AshanUI?.resolveProcurementRoute?.("rr") || ["procurement-execution-workbench", "pi_to_rr"];
            frappe.set_route(...route);
        });
        listview.page.add_inner_button(__("付款工作台"), function() {
            const flags = window.AshanUI?.getProcurementP2PFlags?.() || {};
            const route = flags.native_pe
                ? (flags.stage_rr_pay_split ? ["payment-entry-workbench"] : ["procurement-execution-workbench", "pi_to_pay"])
                : (window.AshanUI?.resolveProcurementRoute?.("pe") || ["procurement-execution-workbench", "pi_to_pay"]);
            frappe.set_route(...route);
        });
    }
});
