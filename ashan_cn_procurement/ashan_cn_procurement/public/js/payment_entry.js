/* ==========================================================================
   ERPNext 16 付款凭证原生表单扩展 (Payment Entry Form)
   1. 顶部挂载 P2P 专属流转时间线 (AshanUI.mountP2PDocumentTimeline)
   2. 严格限定仅 payment_type === "Pay" 时挂载「从未付款发票选单」「从整算单选单」
   3. 整算单选单自动展开名下未付款 Purchase Invoice 写入 references，并强制单供应商校验
   ========================================================================== */

(function () {
    "use strict";

    const BTN_PI_PICKER = __("从未付款发票选单");
    const BTN_RR_PICKER = __("从整算单选单");

    function sync_restricted_field_visibility(frm) {
        const canRestrict = Boolean(frappe.boot && frappe.boot.ashan_can_view_confidential);
        if (frm && frm.fields_dict && frm.fields_dict.custom_is_restricted_doc) {
            frm.toggle_display("custom_is_restricted_doc", canRestrict);
            frm.set_df_property("custom_is_restricted_doc", "hidden", canRestrict ? 0 : 1);
        }
    }

    function sync_pay_picker_buttons(frm) {
        if (!frm || !frm.doc || !frm.page) return;
        frm.remove_custom_button(BTN_PI_PICKER);
        frm.remove_custom_button(BTN_RR_PICKER);

        if (frm.doc.payment_type !== "Pay" || frm.doc.docstatus !== 0) {
            return;
        }

        frm.add_custom_button(BTN_PI_PICKER, function () {
            open_unpaid_invoice_picker(frm);
        });
        frm.add_custom_button(BTN_RR_PICKER, function () {
            open_reimbursement_picker(frm);
        });
    }

    async function ensure_supplier_party(frm, supplier) {
        if (!supplier) return;
        if (frm.doc.party_type !== "Supplier") {
            await frm.set_value("party_type", "Supplier");
        }
        if (frm.doc.party !== supplier) {
            await frm.set_value("party", supplier);
        }
    }

    async function append_invoice_references(frm, invoiceRows, refNoForRr) {
        const existingPis = new Set(
            (frm.doc.references || [])
                .filter((r) => r.reference_doctype === "Purchase Invoice" && r.reference_name)
                .map((r) => r.reference_name)
        );

        for (const inv of invoiceRows) {
            const piName = String(inv.pi_name || inv.name || "").trim();
            const outstanding = flt(inv.outstanding_amount, 2);
            if (!piName || outstanding <= 0.0001 || existingPis.has(piName)) continue;

            const ref = frm.add_child("references");
            await frappe.model.set_value(ref.doctype, ref.name, {
                reference_doctype: "Purchase Invoice",
                reference_name: piName,
                total_amount: flt(inv.grand_total || outstanding, 2),
                outstanding_amount: outstanding,
                allocated_amount: outstanding,
            });
            existingPis.add(piName);
        }

        if (refNoForRr) {
            await frm.set_value("reference_no", refNoForRr);
            if (!frm.doc.reference_date) {
                const workDate = frm.doc.posting_date
                    || (window.AshanUI && AshanUI.getWorkDate ? AshanUI.getWorkDate() : frappe.datetime.get_today());
                await frm.set_value("reference_date", workDate);
            }
        }

        frm.refresh_field("references");

        const totalAllocated = flt(
            (frm.doc.references || []).reduce((acc, r) => acc + flt(r.allocated_amount, 2), 0),
            2
        );
        if (totalAllocated > 0) {
            await frm.set_value("paid_amount", totalAllocated);
            await frm.set_value("received_amount", totalAllocated);
        }
    }

    function open_unpaid_invoice_picker(frm) {
        if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
        const esc = AshanUI.escapeHtml;
        AshanUI.openP2PUpstreamPicker(frm, {
            title: __("从未付款发票选单"),
            subtitle: __("勾选待付款采购发票写入付款参考明细（单张付款凭证仅支持同一供应商）"),
            method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_payment_invoices",
            args: { filters: { match_status: "pending" } },
            rowKey: "pi_name",
            enforceSingleSupplier: true,
            matchFormSupplier: false,
            autoClose: true,
            searchPlaceholder: __("搜索发票单号、供应商或税票号..."),
            columns: [
                { key: "pi_name", label: "采购发票", cls: "col-w-docname", format: (r) => esc(r.pi_name || "-") },
                { key: "posting_date", label: "记账日期", cls: "col-w-date", format: (r) => esc(r.posting_date || "-") },
                { key: "bill_no", label: "发票号", cls: "col-w-bill-no", format: (r) => esc(r.bill_no || "-") },
                { key: "supplier", label: "供应商", cls: "col-w-supplier", format: (r) => esc(r.supplier || "-") },
                { key: "grand_total", label: "发票总额", cls: "ashan-money-cell", format: (r) => esc(AshanUI.formatMoney(r.grand_total || 0)) },
                { key: "outstanding_amount", label: "待付金额", cls: "ashan-money-cell", format: (r) => esc(AshanUI.formatMoney(r.outstanding_amount || 0)) },
            ],
            validateSelection: (selectedRows) => {
                const suppliers = Array.from(new Set(selectedRows.map((r) => String(r.supplier || "").trim()).filter(Boolean)));
                if (suppliers.length !== 1) {
                    frappe.msgprint({
                        title: __("供应商校验未通过"),
                        indicator: "orange",
                        message: __("单张付款凭证仅支持同一供应商，请按供应商分别选单。"),
                    });
                    return false;
                }
                if (frm.doc.party_type === "Supplier" && frm.doc.party && frm.doc.party !== suppliers[0]) {
                    frappe.msgprint({
                        title: __("供应商不一致"),
                        indicator: "orange",
                        message: __("所选发票供应商（{0}）与当前付款对象（{1}）不一致。", [suppliers[0], frm.doc.party]),
                    });
                    return false;
                }
                return true;
            },
            onSelect: async (selectedRows) => {
                const supplier = String(selectedRows[0] && selectedRows[0].supplier || "").trim();
                await ensure_supplier_party(frm, supplier);
                await append_invoice_references(frm, selectedRows, "");
            },
        });
    }

    function open_reimbursement_picker(frm) {
        if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
        const esc = AshanUI.escapeHtml;

        function extract_unpaid_invoices(selectedRRs) {
            const out = [];
            for (const rr of selectedRRs || []) {
                const subs = Array.isArray(rr.sub_invoices) ? rr.sub_invoices : [];
                for (const sub of subs) {
                    if (flt(sub.outstanding_amount) > 0.0001) {
                        out.push(sub);
                    }
                }
            }
            return out;
        }

        AshanUI.openP2PUpstreamPicker(frm, {
            title: __("从整算单选单"),
            subtitle: __("选择待付款整算单后，自动将其名下未付款采购发票写入付款明细（仅支持单供应商整算单）"),
            method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_payment_reimbursement_rows",
            args: { filters: {} },
            rowKey: "rr_name",
            autoClose: true,
            searchPlaceholder: __("搜索整算单号、申请人、用途或供应商..."),
            columns: [
                { key: "rr_name", label: "整算单号", cls: "col-w-docname", format: (r) => esc(r.rr_name || "-") },
                { key: "posting_date", label: "申请日期", cls: "col-w-date", format: (r) => esc(r.posting_date || "-") },
                { key: "applicant", label: "申请人", cls: "col-w-user", format: (r) => esc(r.applicant || "-") },
                { key: "supplier", label: "涉及供应商", cls: "col-w-supplier", format: (r) => esc(r.supplier || "-") },
                { key: "pi_count", label: "关联发票数", cls: "col-w-item-count", format: (r) => esc(String(r.pi_count || 0)) },
                { key: "outstanding_amount", label: "待付金额", cls: "ashan-money-cell", format: (r) => esc(AshanUI.formatMoney(r.outstanding_amount || 0)) },
            ],
            validateSelection: (selectedRows) => {
                const unpaidInvoices = extract_unpaid_invoices(selectedRows);
                if (!unpaidInvoices.length) {
                    frappe.msgprint({
                        title: __("无可核销发票"),
                        indicator: "orange",
                        message: __("所选整算单名下暂无待付款采购发票。"),
                    });
                    return false;
                }
                const suppliers = Array.from(
                    new Set(unpaidInvoices.map((inv) => String(inv.supplier || "").trim()).filter(Boolean))
                );
                if (suppliers.length !== 1) {
                    frappe.msgprint({
                        title: __("供应商校验未通过"),
                        indicator: "orange",
                        message: __("单张付款凭证仅支持同一供应商；多供应商整算单请拆单或使用电汇工作台分别付款。"),
                    });
                    return false;
                }
                if (frm.doc.party_type === "Supplier" && frm.doc.party && frm.doc.party !== suppliers[0]) {
                    frappe.msgprint({
                        title: __("供应商不一致"),
                        indicator: "orange",
                        message: __("整算单发票供应商（{0}）与当前付款对象（{1}）不一致。", [suppliers[0], frm.doc.party]),
                    });
                    return false;
                }
                return true;
            },
            onSelect: async (selectedRows) => {
                const unpaidInvoices = extract_unpaid_invoices(selectedRows);
                const supplier = String(unpaidInvoices[0] && unpaidInvoices[0].supplier || "").trim();
                const rrRefNo = selectedRows.map((r) => String(r.rr_name || "").trim()).filter(Boolean).join(", ");
                await ensure_supplier_party(frm, supplier);
                await append_invoice_references(frm, unpaidInvoices, rrRefNo);
            },
        });
    }

    frappe.ui.form.on("Payment Entry", {
        refresh: function (frm) {
            window.AshanUI?.mountP2PDocumentTimeline?.(frm);
            sync_restricted_field_visibility(frm);
            sync_pay_picker_buttons(frm);
        },
        payment_type: function (frm) {
            sync_pay_picker_buttons(frm);
        },
    });
})();
