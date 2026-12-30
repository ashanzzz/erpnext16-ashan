/* ==========================================================================
   ERPNext 16 采购发票 - 极简中文化布局、发票类型/防重联动、0闪烁纯数字金额与全双向智能倒算引擎
   1. 彻底根治表头与单元格 (CNY) 闪烁（源头拦截法）：
      - 拦截 frappe.ui.form.Form.prototype.set_currency_labels，在采购发票 items 子表头生成前直接阻止拼接 (CNY)，从源头实现 0 毫秒无闪烁！
      - 全局拦截 frappe.form.formatters.Currency，采购发票明细表格中仅返回格式化的纯财务数字 (如 100.00, 200.00)，彻底去除多余的 (CNY) 后缀
   2. 仅展示核心字段与清晰分类：
      - 【基本信息】：单据编号 (naming_series)、记账日期 (posting_date)、记账时间 (posting_time)、修改单据日期 (set_posting_time)、业务模式 (custom_biz_mode)、受限单据 (custom_is_restricted_doc)、受限组 (custom_restriction_group)
      - 【供应商与发票信息】：供应商 (supplier)、发票类型 (custom_invoice_type)、发票号 (bill_no)、发票日期 (bill_date)
      - 【开票明细与金额】：物料明细 (items) + 清爽中文财务汇总卡片
   3. 严格发票业务规则联动：
      - 【无发票】：禁止输入发票号，自动清空并锁定为只读；
      - 【专用发票 / 普通发票】：强制必填发票号与发票日期，且失焦实时+保存时后端全局防重校验！
   4. 核心计算：录入含税单价/价税合计/未税单价/税率/数量均实现 0 毫秒双向智能倒算
   ========================================================================== */

frappe.provide("ashan.tax");

ashan.tax._is_calculating = false;

// 格式化纯金额数字（如 200.00 或 1,234.56，去重货币符号）
ashan.tax.format_money = function(val) {
    return (flt(val, 2)).toLocaleString('zh-CN', {
        minimumFractionDigits: 2,
        maximumFractionDigits: 2
    });
};

// -------------------------------------------------------------
// 1. 【源头级 0 毫秒拦截】彻底防止表头与单元格 CNY 闪烁
// -------------------------------------------------------------

// (1) 拦截表单表头 Currency 标签拼接，阻止 ERPNext 向 items 字段追加 (CNY)
if (frappe.ui && frappe.ui.form && frappe.ui.form.Form && !frappe.ui.form.Form.prototype._ashan_currency_intercepted) {
    const orig_set_currency_labels = frappe.ui.form.Form.prototype.set_currency_labels;
    frappe.ui.form.Form.prototype.set_currency_labels = function(fields_list, currency, parentfield) {
        if (this.doc && this.doc.doctype === "Purchase Invoice" && parentfield === "items") {
            // 采购发票明细表格保持纯净标签，直接返回，绝不拼接 (CNY)
            return;
        }
        return orig_set_currency_labels.apply(this, arguments);
    };
    frappe.ui.form.Form.prototype._ashan_currency_intercepted = true;
}

// (2) 拦截 Currency 单元格格式化器，在采购发票明细中仅输出纯数字
if (frappe.form && frappe.form.formatters && !frappe.form.formatters._ashan_currency_patched) {
    const orig_currency_formatter = frappe.form.formatters.Currency;
    frappe.form.formatters.Currency = function(value, df, options, doc) {
        if (df && (df.parent === "Purchase Invoice Item" || (doc && doc.doctype === "Purchase Invoice Item"))) {
            if (value === undefined || value === null || value === "") return "";
            return ashan.tax.format_money(value);
        }
        return orig_currency_formatter(value, df, options, doc);
    };
    frappe.form.formatters._ashan_currency_patched = true;
}

// 获取公司进项税科目
ashan.tax.get_vat_account = function(frm, callback) {
    if (frm._vat_account) {
        callback && callback(frm._vat_account);
        return;
    }
    frappe.db.get_list("Account", {
        filters: { account_type: "Tax", company: frm.doc.company },
        fields: ["name"],
        limit: 1
    }).then(res => {
        if (res && res.length) {
            frm._vat_account = res[0].name;
            callback && callback(frm._vat_account);
        } else {
            callback && callback("");
        }
    });
};

// 子表格表头标签深度净化
ashan.tax.clean_grid_headers = function(frm) {
    // 严格按用户标准定义列头文案与顺序:
    // 明细编号 | 物料编码 | 物料名称 | 规格 | 数量 | 不含税单价 | 税率 | 未税金额 | 税额 | 价税合计 | 备注
    const label_map = {
        "item_code": "物料编码",
        "item_name": "物料名称",
        "description": "规格",
        "qty": "数量",
        "rate": "不含税单价",
        "custom_tax_rate": "税率",
        "amount": "未税金额",
        "custom_tax_amount": "税额",
        "custom_gross_amount": "价税合计",
        "custom_line_remark": "备注"
    };

    $('[data-fieldname="items"] .grid-heading-row .grid-static-col').each(function() {
        const fn = $(this).attr("data-fieldname");
        if (label_map[fn]) {
            $(this).attr("title", label_map[fn]);
            $(this).find(".static-area").text(label_map[fn]);
        }
    });

    if (frm && frm.fields_dict && frm.fields_dict.items && frm.fields_dict.items.grid) {
        var grid = frm.fields_dict.items.grid;
        if (typeof grid.set_column_disp === "function") {
            grid.set_column_disp("custom_gross_rate", false);
            grid.set_column_disp("custom_line_remark", true);
        }
        
        // 确保备注 (custom_line_remark) 始终出现在 user_defined_columns 末尾 (价税合计后面是备注！)
        if (grid.user_defined_columns && grid.user_defined_columns.length > 0) {
            var hasRemark = grid.user_defined_columns.some(function(col) {
                return (col.fieldname === "custom_line_remark");
            });
            if (!hasRemark) {
                var dfRemark = grid.fields_map["custom_line_remark"];
                if (dfRemark) {
                    dfRemark.columns = 2;
                    grid.user_defined_columns.push(dfRemark);
                    grid.visible_columns = [];
                    grid.setup_visible_columns();
                    grid.refresh();
                }
            }
        }
    }
};

// 发票类型与发票号联动控制
ashan.tax.NO_INVOICE_SUPPLIER = "无票供应商";

ashan.tax.handle_invoice_type = function(frm) {
    if (!frm || !frm.fields_dict) return;
    const inv_type = (frm.doc.custom_invoice_type || "").trim();

    if (inv_type === "无发票") {
        if (frm.doc.supplier && frm.doc.supplier !== ashan.tax.NO_INVOICE_SUPPLIER) {
            frm._prev_supplier_before_no_inv = frm.doc.supplier;
        }
        if (frm.doc.supplier !== ashan.tax.NO_INVOICE_SUPPLIER) {
            frm.set_value("supplier", ashan.tax.NO_INVOICE_SUPPLIER);
        }
        frm.set_df_property("supplier", "read_only", 1);
        if (frm.doc.bill_no) {
            frm.set_value("bill_no", "");
        }
        frm.set_df_property("bill_no", "read_only", 1);
        frm.set_df_property("bill_no", "reqd", 0);
        frm.set_df_property("bill_date", "reqd", 0);
        frm.set_df_property("bill_no", "description", __("发票类型为【无发票】，供应商已锁定为「无票供应商」，无需填写发票号"));
        (frm.doc.items || []).forEach(function(row) {
            if (flt(row.custom_tax_rate) !== 0 || flt(row.custom_tax_amount) !== 0) {
                frappe.model.set_value(row.doctype, row.name, {
                    custom_tax_rate: 0,
                    custom_tax_amount: 0
                });
            }
        });
        ashan.tax.sync_taxes_and_totals(frm);
    } else if (inv_type === "专用发票" || inv_type === "普通发票") {
        frm.set_df_property("supplier", "read_only", 0);
        if (frm.doc.supplier === ashan.tax.NO_INVOICE_SUPPLIER && frm._prev_supplier_before_no_inv) {
            frm.set_value("supplier", frm._prev_supplier_before_no_inv);
        }
        frm.set_df_property("bill_no", "read_only", 0);
        frm.set_df_property("bill_no", "reqd", 1);
        frm.set_df_property("bill_date", "reqd", 1);
        frm.set_df_property("bill_no", "description", __("必须填写发票号（系统自动防重校验）"));
    } else {
        frm.set_df_property("supplier", "read_only", 0);
        frm.set_df_property("bill_no", "read_only", 0);
        frm.set_df_property("bill_no", "reqd", 0);
        frm.set_df_property("bill_date", "reqd", 0);
        frm.set_df_property("bill_no", "description", "");
    }
};

// 实时发票号防重校验
ashan.tax.check_bill_no_duplicate = function(frm) {
    const bill_no = (frm.doc.bill_no || "").trim();
    const inv_type = (frm.doc.custom_invoice_type || "").trim();
    if (!bill_no || inv_type === "无发票") return;

    frappe.call({
        method: "ashan_cn_procurement.overrides.purchase_invoice_tax.check_bill_no_duplicate",
        args: {
            bill_no: bill_no,
            docname: frm.doc.name
        },
        callback: function(r) {
            if (r.message && r.message.is_duplicate) {
                frappe.msgprint({
                    title: __("发票号重复警告"),
                    indicator: "red",
                    message: r.message.message
                });
                frm.set_df_property("bill_no", "description", `<span class="ashan-tax-dup-warning">该发票号已被单据 ${r.message.duplicate_name} 占用！</span>`);
            } else {
                frm.set_df_property("bill_no", "description", "<span class='ashan-tax-dup-ok'>发票号可用，无重复</span>");
            }
        }
    });
};

// 精简与中文化重构采购发票表单界面
ashan.tax.simplify_invoice_form = function(frm) {
    if (!frm || !frm.fields_dict) return;

    // 1. 隐藏非必要的冗余字段与 Sections (含表单内的摘要字段)
    const FIELDS_TO_HIDE = [
        "due_date", "is_paid", "is_return", "custom_items_summary",
        "return_against", "update_outstanding_for_self", "update_billed_amount_in_purchase_order",
        "update_billed_amount_in_purchase_receipt", "apply_tds", "amended_from",
        "supplier_name", "tax_id", "column_break1",
        "custom_restriction_root_doctype", "custom_restriction_root_name", "custom_restriction_note",
        "cost_center", "project", "currency", "conversion_rate", "use_transaction_date_exchange_rate",
        "buying_price_list", "price_list_currency", "plc_conversion_rate", "ignore_pricing_rule",
        "update_stock", "is_subcontracted", "scan_barcode",
        "total_qty", "total", "base_total", "net_total", "base_net_total",
        "taxes_and_charges", "shipping_rule", "tax_category", "taxes",
        "total_taxes_and_charges", "base_total_taxes_and_charges",
        "grand_total", "base_grand_total", "rounding_adjustment", "base_rounding_adjustment",
        "rounded_total", "base_rounded_total", "outstanding_amount", "disable_rounded_total",
        "in_words", "base_in_words", "total_advance", "write_off_amount", "base_write_off_amount",
        "additional_discount_percentage", "discount_amount", "base_discount_amount",
        "section_break_26", "accounting_dimensions_section", "currency_and_price_list", "sec_warehouse",
        "taxes_section", "totals", "totals_section", "base_totals_section",
        "section_break_ttrv", "section_tax_withholding_entry", "section_break_44",
        "sec_tax_breakup", "pricing_rule_details", "raw_materials_supplied",
        "payments_section", "advances_section", "write_off", "section_addresses",
        "company_shipping_address_section", "company_billing_address_section",
        "payment_schedule_section", "terms_section_break", "status_section",
        "accounting_details_section", "subscription_section", "automation_section",
        "printing_settings", "sb_14", "additional_info_section",
        "payments_tab", "address_and_contact_tab", "terms_tab", "more_info_tab", "connections_tab"
    ];

    FIELDS_TO_HIDE.forEach(f => {
        if (frm.fields_dict[f]) {
            frm.toggle_display(f, false);
            frm.set_df_property(f, "hidden", 1);
        }
    });

    // 2. 显式释放并展示受限单据、受限组、修改单据日期等核心字段
    const canToggleRestricted = Boolean(frappe.boot && frappe.boot.ashan_can_view_confidential);
    const FIELDS_TO_SHOW = [
        "posting_date", "posting_time", "set_posting_time",
        "custom_biz_mode", "custom_invoice_type",
        "supplier", "bill_no", "bill_date", "items"
    ];
    if (canToggleRestricted) {
        FIELDS_TO_SHOW.push("custom_is_restricted_doc", "custom_restriction_group");
    } else {
        ["custom_is_restricted_doc", "custom_restriction_group"].forEach(f => {
            if (frm.fields_dict[f]) {
                frm.toggle_display(f, false);
                frm.set_df_property(f, "hidden", 1);
            }
        });
    }
    if (frm.is_new()) {
        FIELDS_TO_SHOW.push("naming_series");
    }
    const needsCompanyPicker = Boolean(frm.is_new() || !frm.doc.company);
    if (frm.fields_dict["company"]) {
        frm.toggle_display("company", needsCompanyPicker);
        frm.set_df_property("company", "hidden", needsCompanyPicker ? 0 : 1);
        frm.set_df_property("company", "reqd", needsCompanyPicker ? 1 : 0);
    }
    FIELDS_TO_SHOW.forEach(f => {
        if (frm.fields_dict[f]) {
            frm.toggle_display(f, true);
            frm.set_df_property(f, "hidden", 0);
        }
    });

    if (frm.is_new() && frm.fields_dict["naming_series"]) {
        frm.set_df_property("naming_series", "label", "单据编号 (Series)");
    }

    // 3. 优化标签名与分类标题
    frm.set_df_property("naming_series", "label", "单据编号 (Series)");
    frm.set_df_property("posting_date", "label", "记账日期");
    frm.set_df_property("posting_time", "label", "记账时间");
    frm.set_df_property("set_posting_time", "label", "修改单据日期");
    frm.set_df_property("custom_biz_mode", "label", "业务模式");
    frm.set_df_property("custom_invoice_type", "label", "发票类型");
    frm.set_df_property("custom_is_restricted_doc", "label", "受限单据");
    frm.set_df_property("custom_restriction_group", "label", "受限组");
    frm.set_df_property("supplier", "label", "供应商");
    frm.set_df_property("bill_no", "label", "发票号 (供应商发票号)");
    frm.set_df_property("bill_date", "label", "发票日期");
    
    frm.set_df_property("supplier_invoice_details", "label", "供应商与发票信息");
    frm.toggle_display("supplier_invoice_details", true);
    frm.toggle_display("items_section", true);

    // 4. 刷新 items 表头；字段可见性由服务端集中配置，不在 JS 中隐藏。
    ashan.tax.clean_grid_headers(frm);

    // 5. 联动发票类型规则
    ashan.tax.handle_invoice_type(frm);

    // 6. 注入优化样式
    ashan.tax.inject_form_css();
};

// 注入极简表单 CSS
ashan.tax.inject_form_css = function() {
    if ($("#ashan-simplified-invoice-style").length) return;
    const css = `
    <style id="ashan-simplified-invoice-style">
        /* 全局默认容器宽度提升为 1200px 并保持完美居中 */
        :root, [data-theme="light"], [data-theme="dark"], body {
            --page-max-width: 1200px !important;
        }
        body:not(.full-width) .std-form-layout .section-head,
        body:not(.full-width) .std-form-layout .section-body,
        body:not(.full-width) .form-section-description {
            max-width: var(--page-max-width) !important;
            margin-left: auto !important;
            margin-right: auto !important;
        }
        body:not(.full-width) [data-page-route="Workspaces"] .layout-main {
            max-width: var(--page-max-width) !important;
            margin: auto !important;
        }

        /* 针对采购发票页面隐藏头部 tabs、due_date、总数行 */
        [data-page-route*="Purchase Invoice"] .header-items .nav-tabs,
        [data-page-route*="Purchase Invoice"] .nav-tabs,
        [data-page-route*="Purchase Invoice"] .form-tabs,
        [data-page-route*="Purchase Invoice"] .form-tabs-list,
        [data-page-route*="Purchase Invoice"] .form-tab,
        [data-page-route*="Purchase Invoice"] [data-fieldname="due_date"],
        [data-page-route*="Purchase Invoice"] [data-fieldname="total_qty"],
        [data-page-route*="Purchase Invoice"] [data-fieldname="total"],
        [data-page-route*="Purchase Invoice"] [data-fieldname="section_break_26"],
        .page-container[data-page-route*="Purchase Invoice"] [data-fieldname="due_date"] {
            display: none !important;
        }
        /* 供应商与发票信息分区标题美化 */
        [data-page-route*="Purchase Invoice"] .section-head {
            font-size: 14.5px !important;
            font-weight: 700 !important;
            color: #1e293b !important;
            padding-bottom: 8px !important;
            margin-top: 16px !important;
            border-bottom: 1.5px solid #e2e8f0 !important;
        }

        /* 子表行编辑抽屉美化 */
        .grid-row-open .form-in-grid {
            background-color: #fafbfc;
            border-radius: 8px;
            padding: 16px !important;
            border: 1px solid #e2e8f0;
        }
        .grid-row-open .section-head {
            font-size: 13.5px !important;
            font-weight: 700 !important;
            color: #1e293b !important;
            padding-bottom: 6px !important;
            margin-top: 10px !important;
            border-bottom: 1px solid #e2e8f0 !important;
        }
    </style>
    `;
    $("head").append(css);
};

// 汇总整单税费并渲染清爽汇总卡片
ashan.tax.sync_taxes_and_totals = function(frm) {
    if (!frm || !frm.doc || !frm.doc.items) return;

    let total_tax = 0;
    let net_total = 0;
    let grand_total = 0;
    let rate_breakdown = {};

    frm.doc.items.forEach(row => {
        const row_net = flt(row.amount, 2);
        const row_tax = flt(row.custom_tax_amount, 2);
        const row_gross = flt(row.custom_gross_amount || (row_net + row_tax), 2);
        const rate_key = (row.custom_tax_rate !== undefined && row.custom_tax_rate !== null ? row.custom_tax_rate : 13) + "%";

        net_total += row_net;
        total_tax += row_tax;
        grand_total += row_gross;

        if (!rate_breakdown[rate_key]) {
            rate_breakdown[rate_key] = { net: 0, tax: 0, gross: 0 };
        }
        rate_breakdown[rate_key].net += row_net;
        rate_breakdown[rate_key].tax += row_tax;
        rate_breakdown[rate_key].gross += row_gross;
    });

    total_tax = flt(total_tax, 2);
    net_total = flt(net_total, 2);
    grand_total = flt(grand_total, 2);

    ashan.tax.get_vat_account(frm, function(vat_acc) {
        if (vat_acc) {
            if (!frm.doc.taxes || frm.doc.taxes.length === 0) {
                const tax_row = frm.add_child("taxes");
                tax_row.charge_type = "Actual";
                tax_row.account_head = vat_acc;
                tax_row.tax_amount = total_tax;
                tax_row.description = "进项税额 (增值税)";
                tax_row.category = "Total";
                tax_row.add_deduct_tax = "Add";
            } else {
                const tax_row = frm.doc.taxes[0];
                tax_row.charge_type = "Actual";
                tax_row.account_head = vat_acc;
                tax_row.tax_amount = total_tax;
                tax_row.description = "进项税额 (增值税)";
            }
            frm.refresh_field("taxes");
        }

        ashan.tax.render_tax_breakdown(frm, net_total, total_tax, grand_total, rate_breakdown);
    });
};

// 渲染清爽简明的财务汇总卡片
ashan.tax.render_tax_breakdown = function(frm, net, tax, grand, breakdown) {
    let $wrapper = frm.get_field("items")?.$wrapper;
    if (!$wrapper || !$wrapper.length) return;

    $wrapper.find("#ashan-tax-breakdown-card").remove();

    let breakdown_chips = Object.keys(breakdown).map(k => {
        return `<span class="ashan-tax-chip">
            税率 <b>${k}</b> (未税: ${ashan.tax.format_money(breakdown[k].net)}元, 税额: ${ashan.tax.format_money(breakdown[k].tax)}元)
        </span>`;
    }).join("");

    let html = `
    <div id="ashan-tax-breakdown-card" class="ashan-tax-card">
        <div class="ashan-tax-card-row">
            <div class="ashan-tax-card-metrics">
                <div>
                    <span class="ashan-tax-metric-label">未税金额：</span>
                    <span class="ashan-tax-metric-net">${ashan.tax.format_money(net)} 元</span>
                </div>
                <div>
                    <span class="ashan-tax-metric-label">税额：</span>
                    <span class="ashan-tax-metric-tax">${ashan.tax.format_money(tax)} 元</span>
                </div>
                <div>
                    <span class="ashan-tax-metric-label">当前单据合计金额：</span>
                    <span class="ashan-tax-metric-grand">${ashan.tax.format_money(grand)} 元</span>
                </div>
            </div>
            <div class="ashan-tax-card-chips">
                ${breakdown_chips}
            </div>
        </div>
    </div>
    `;

    $wrapper.find(".grid-footer").after(html);
};

// -------------------------------------------------------------
// 核心计算函数集
// -------------------------------------------------------------

// 1. 根据【含税单价 gross_rate】倒算
ashan.tax.calc_by_gross_rate = function(frm, cdt, cdn) {
    if (ashan.tax._is_calculating) return;
    ashan.tax._is_calculating = true;
    try {
        const row = locals[cdt][cdn];
        const qty = flt(row.qty) || 1.0;
        const gross_rate = flt(row.custom_gross_rate);
        const tax_rate = flt(row.custom_tax_rate !== undefined && row.custom_tax_rate !== null ? row.custom_tax_rate : 13);

        const gross_amount = flt(qty * gross_rate, 2);
        const net_amount = tax_rate >= 0 ? flt(gross_amount / (1.0 + tax_rate / 100.0), 2) : gross_amount;
        const net_rate = qty ? flt(net_amount / qty, 4) : 0;
        const tax_amount = flt(gross_amount - net_amount, 2);

        frappe.model.set_value(cdt, cdn, {
            rate: net_rate,
            amount: net_amount,
            custom_gross_amount: gross_amount,
            custom_tax_amount: tax_amount
        });
    } finally {
        ashan.tax._is_calculating = false;
    }
    ashan.tax.sync_taxes_and_totals(frm);
    ashan.tax.clean_grid_headers(frm);
};

// 2. 根据【价税合计 gross_amount】倒算 (用户修改总价格)
ashan.tax.calc_by_gross_amount = function(frm, cdt, cdn) {
    if (ashan.tax._is_calculating) return;
    ashan.tax._is_calculating = true;
    try {
        const row = locals[cdt][cdn];
        const qty = flt(row.qty) || 1.0;
        const gross_amount = flt(row.custom_gross_amount);
        const tax_rate = flt(row.custom_tax_rate !== undefined && row.custom_tax_rate !== null ? row.custom_tax_rate : 13);

        const gross_rate = qty ? flt(gross_amount / qty, 4) : 0;
        const net_amount = tax_rate >= 0 ? flt(gross_amount / (1.0 + tax_rate / 100.0), 2) : gross_amount;
        const net_rate = qty ? flt(net_amount / qty, 4) : 0;
        const tax_amount = flt(gross_amount - net_amount, 2);

        frappe.model.set_value(cdt, cdn, {
            custom_gross_rate: gross_rate,
            rate: net_rate,
            amount: net_amount,
            custom_tax_amount: tax_amount
        });
    } finally {
        ashan.tax._is_calculating = false;
    }
    ashan.tax.sync_taxes_and_totals(frm);
    ashan.tax.clean_grid_headers(frm);
};

// 3. 根据【不含税单价 rate】正算
ashan.tax.calc_by_net_rate = function(frm, cdt, cdn) {
    if (ashan.tax._is_calculating) return;
    ashan.tax._is_calculating = true;
    try {
        const row = locals[cdt][cdn];
        const qty = flt(row.qty) || 1.0;
        const net_rate = flt(row.rate);
        const tax_rate = flt(row.custom_tax_rate !== undefined && row.custom_tax_rate !== null ? row.custom_tax_rate : 13);

        const net_amount = flt(qty * net_rate, 2);
        const tax_amount = flt(net_amount * (tax_rate / 100.0), 2);
        const gross_amount = flt(net_amount + tax_amount, 2);
        const gross_rate = qty ? flt(gross_amount / qty, 4) : 0;

        frappe.model.set_value(cdt, cdn, {
            amount: net_amount,
            custom_gross_rate: gross_rate,
            custom_gross_amount: gross_amount,
            custom_tax_amount: tax_amount
        });
    } finally {
        ashan.tax._is_calculating = false;
    }
    ashan.tax.sync_taxes_and_totals(frm);
    ashan.tax.clean_grid_headers(frm);
};

// 4. 税额微调 (支持发票尾差)
ashan.tax.calc_by_tax_amount = function(frm, cdt, cdn) {
    if (ashan.tax._is_calculating) return;
    ashan.tax._is_calculating = true;
    try {
        const row = locals[cdt][cdn];
        const qty = flt(row.qty) || 1.0;
        const net_amount = flt(row.amount);
        const tax_amount = flt(row.custom_tax_amount);
        const gross_amount = flt(net_amount + tax_amount, 2);
        const gross_rate = qty ? flt(gross_amount / qty, 4) : 0;

        frappe.model.set_value(cdt, cdn, {
            custom_gross_amount: gross_amount,
            custom_gross_rate: gross_rate
        });
    } finally {
        ashan.tax._is_calculating = false;
    }
    ashan.tax.sync_taxes_and_totals(frm);
    ashan.tax.clean_grid_headers(frm);
};

// -------------------------------------------------------------
// 事件监听注册
// -------------------------------------------------------------

ashan.tax.is_mr_origin_row = function(row) {
    return Boolean(row && (row.material_request || row.material_request_item));
};

ashan.tax.lock_mr_origin_line_remarks = function(frm) {
    if (!frm || !frm.fields_dict || !frm.fields_dict.items || !frm.fields_dict.items.grid) return;
    const grid = frm.fields_dict.items.grid;
    (grid.grid_rows || []).forEach(function(grid_row) {
        if (!grid_row || !grid_row.doc) return;
        const locked = ashan.tax.is_mr_origin_row(grid_row.doc);
        if (typeof grid_row.toggle_editable === "function") {
            grid_row.toggle_editable("custom_line_remark", !locked);
        }
    });
};

ashan.tax.can_view_commercial = function() {
    if (window.frappe && frappe.boot && Object.prototype.hasOwnProperty.call(frappe.boot, "ashan_can_view_commercial")) {
        return Boolean(frappe.boot.ashan_can_view_commercial);
    }
    return false;
};

ashan.tax.redact_material_request_commercial_ui = function(frm) {
    if (!frm || frm.doctype !== "Material Request") return;
    if (ashan.tax.can_view_commercial()) return;

    const grid = frm.fields_dict && frm.fields_dict.items && frm.fields_dict.items.grid;
    if (grid && typeof grid.set_column_disp === "function") {
        ["rate", "amount", "base_rate", "base_amount"].forEach(function(fn) {
            grid.set_column_disp(fn, false);
        });
    }
    if (frm.$wrapper) {
        const commercialRe = /(rate|net_rate|amount|grand_total|supplier|price|单价|金额|总价|供应商|¥|￥)/i;
        frm.$wrapper.find(".timeline-items .timeline-item").each(function() {
            const $item = $(this);
            const txt = $item.text() || "";
            if (commercialRe.test(txt) && ($item.find(".version-diff").length || /修改|更改|changed|updated|edited/i.test(txt))) {
                $item.addClass("ashan-hidden");
            }
        });
    }
};

ashan.tax.populate_child_item_with_defaults = async function(frm, values) {
    const row = frm.add_child("items");
    await frappe.model.set_value(row.doctype, row.name, {
        item_code: values.item_code,
        qty: flt(values.qty) || 1,
        uom: values.uom || values.stock_uom || "",
    });
    if (!row.warehouse || (frm.doc.doctype === "Purchase Invoice" && !row.expense_account)) {
        try {
            await frm.script_manager.trigger("item_code", row.doctype, row.name);
        } catch (e) {}
    }
    const patch = {
        item_name: values.item_name || row.item_name || values.item_code,
        description: values.description || row.description || "",
        qty: flt(values.qty) || 1,
    };
    if (values.uom) {
        patch.uom = values.uom;
        patch.stock_uom = values.stock_uom || values.uom;
        patch.conversion_factor = flt(values.conversion_factor) || 1;
    }
    if (values.rate !== undefined && values.rate !== null) {
        patch.rate = flt(values.rate, 9);
    }
    if (values.warehouse) patch.warehouse = values.warehouse;
    if (values.schedule_date) patch.schedule_date = values.schedule_date;
    if (values.material_request) patch.material_request = values.material_request;
    if (values.material_request_item) patch.material_request_item = values.material_request_item;
    if (values.purchase_order) patch.purchase_order = values.purchase_order;
    if (values.purchase_order_item) patch.purchase_order_item = values.purchase_order_item;
    if (values.po_detail) patch.po_detail = values.po_detail;
    if (values.purchase_receipt) patch.purchase_receipt = values.purchase_receipt;
    if (values.pr_detail) patch.pr_detail = values.pr_detail;
    if (values.custom_tax_rate !== undefined && values.custom_tax_rate !== null) {
        patch.custom_tax_rate = flt(values.custom_tax_rate, 2);
    }
    if (values.custom_line_remark) patch.custom_line_remark = values.custom_line_remark;
    await frappe.model.set_value(row.doctype, row.name, patch);
    return row;
};

ashan.tax.open_mr_item_picker = function(frm) {
    if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
    const showCommercial = ashan.tax.can_view_commercial();
    const esc = AshanUI.escapeHtml;
    const cols = [
        { key: "item_code", label: "物料编码", cls: "col-w-item-code", format: (r) => esc(r.item_code || "-") },
        { key: "item_name", label: "物料名称", cls: "col-w-item-name", format: (r) => esc(r.item_name || "-") },
        { key: "spec", label: "规格", cls: "col-w-spec", format: (r) => esc(r.spec || r.description || "-") },
        { key: "uom", label: "单位", cls: "col-w-uom", format: (r) => esc(r.uom || r.stock_uom || "-") },
    ];
    if (showCommercial) {
        cols.push({
            key: "rate",
            label: "参考单价",
            cls: "ashan-numeric-cell",
            format: (r) => esc(AshanUI.formatRate ? AshanUI.formatRate(r.rate) : String(r.rate || 0)),
        });
    }
    AshanUI.openP2PUpstreamPicker(frm, {
        title: __("物料检索选单"),
        subtitle: __("支持按物料编码、名称或规格快速检索，批量填入物料申请明细"),
        method: "ashan_cn_procurement.services.procurement_picker_service.search_picker_items",
        rowKey: "item_code",
        autoClose: true,
        searchPlaceholder: __("输入物料编码、名称或规格搜索..."),
        columns: cols,
        onSelect: async (selectedRows) => {
            const schedDate = frm.doc.schedule_date || (AshanUI.getWorkDate ? AshanUI.getWorkDate() : frappe.datetime.get_today());
            for (const item of selectedRows) {
                await ashan.tax.populate_child_item_with_defaults(frm, {
                    item_code: item.item_code,
                    item_name: item.item_name,
                    description: item.spec || item.description || item.item_name,
                    uom: item.uom || item.stock_uom || "Nos",
                    stock_uom: item.stock_uom || item.uom || "Nos",
                    qty: 1,
                    rate: showCommercial ? flt(item.rate, 9) : undefined,
                    warehouse: item.default_warehouse || "",
                    schedule_date: schedDate,
                });
            }
            frm.refresh_field("items");
            ashan.tax.redact_material_request_commercial_ui(frm);
        },
    });
};

ashan.tax.open_po_from_mr_picker = function(frm) {
    if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
    const esc = AshanUI.escapeHtml;
    AshanUI.openP2PUpstreamPicker(frm, {
        title: __("从物料申请选单"),
        subtitle: __("勾选待采购物料申请行导入采购订单（单张采购订单仅支持同一供应商）"),
        method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_material_request_items",
        args: { filters: { match_status: "pending" } },
        rowKey: "mri_name",
        enforceSingleSupplier: true,
        getSupplier: (r) => String(r.supplier || r.default_supplier || "").trim(),
        autoClose: true,
        searchPlaceholder: __("搜索申请单号、物料、规格、备注或默认供应商..."),
        columns: [
            { key: "mr_name", label: "申请单号", cls: "col-w-docname", format: (r) => esc(r.mr_name || "-") },
            { key: "transaction_date", label: "申请日期", cls: "col-w-date", format: (r) => esc(r.transaction_date || "-") },
            { key: "item_name", label: "物料名称", cls: "col-w-item-name", format: (r) => esc([r.item_code, r.item_name].filter(Boolean).join(" · ")) },
            { key: "spec", label: "规格", cls: "col-w-spec", format: (r) => esc(r.spec || "-") },
            { key: "supplier", label: "默认供应商", cls: "col-w-supplier", format: (r) => esc(r.supplier || r.default_supplier || "-") },
            { key: "pending_qty", label: "待采数量", cls: "ashan-numeric-cell", format: (r) => esc(`${flt(r.pending_qty, 2)} ${r.uom || ""}`.trim()) },
            { key: "remarks", label: "源头备注", cls: "col-w-remarks", format: (r) => esc(r.remarks || r.custom_line_remark || "-") },
        ],
        onSelect: async (selectedRows) => {
            const firstSupplier = selectedRows.map((r) => String(r.supplier || r.default_supplier || "").trim()).find(Boolean);
            if (!frm.doc.supplier && firstSupplier) {
                await frm.set_value("supplier", firstSupplier);
            }
            const existingMris = new Set((frm.doc.items || []).map((it) => it.material_request_item).filter(Boolean));
            for (const row of selectedRows) {
                if (row.mri_name && existingMris.has(row.mri_name)) continue;
                await ashan.tax.populate_child_item_with_defaults(frm, {
                    item_code: row.item_code,
                    item_name: row.item_name,
                    description: row.spec || row.description || "",
                    qty: flt(row.pending_qty) || flt(row.qty) || 1,
                    uom: row.uom || "Nos",
                    stock_uom: row.uom || "Nos",
                    rate: flt(row.rate, 9),
                    warehouse: row.warehouse || "",
                    schedule_date: row.schedule_date || frm.doc.schedule_date || (AshanUI.getWorkDate ? AshanUI.getWorkDate() : frappe.datetime.get_today()),
                    material_request: row.mr_name,
                    material_request_item: row.mri_name,
                    custom_line_remark: row.remarks || row.custom_line_remark || "",
                });
                if (row.mri_name) existingMris.add(row.mri_name);
            }
            frm.refresh_field("items");
            ashan.tax.lock_mr_origin_line_remarks(frm);
        },
    });
};

ashan.tax.open_pr_from_po_picker = function(frm) {
    if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
    const esc = AshanUI.escapeHtml;
    AshanUI.openP2PUpstreamPicker(frm, {
        title: __("从采购订单选单"),
        subtitle: __("勾选待入库采购订单明细导入收货入库单（单张入库单仅支持同一供应商）"),
        method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_order_items",
        args: { filters: { match_status: "pending" } },
        rowKey: "poi_name",
        enforceSingleSupplier: true,
        autoClose: true,
        searchPlaceholder: __("搜索订单号、供应商、物料、规格或备注..."),
        columns: [
            { key: "po_name", label: "采购订单", cls: "col-w-docname", format: (r) => esc(r.po_name || "-") },
            { key: "po_date", label: "订单日期", cls: "col-w-date", format: (r) => esc(r.po_date || "-") },
            { key: "supplier", label: "供应商", cls: "col-w-supplier", format: (r) => esc(r.supplier || "-") },
            { key: "item_name", label: "物料名称", cls: "col-w-item-name", format: (r) => esc([r.item_code, r.item_name].filter(Boolean).join(" · ")) },
            { key: "spec", label: "规格", cls: "col-w-spec", format: (r) => esc(r.spec || "-") },
            { key: "pending_qty", label: "待入库数量", cls: "ashan-numeric-cell", format: (r) => esc(`${flt(r.pending_qty, 2)} ${r.uom || ""}`.trim()) },
            { key: "remarks", label: "备注", cls: "col-w-remarks", format: (r) => esc(r.remarks || r.custom_line_remark || "-") },
        ],
        onSelect: async (selectedRows) => {
            const firstSupplier = selectedRows.map((r) => String(r.supplier || "").trim()).find(Boolean);
            if (!frm.doc.supplier && firstSupplier) {
                await frm.set_value("supplier", firstSupplier);
            }
            const existingPois = new Set((frm.doc.items || []).map((it) => it.purchase_order_item).filter(Boolean));
            for (const row of selectedRows) {
                if (row.poi_name && existingPois.has(row.poi_name)) continue;
                await ashan.tax.populate_child_item_with_defaults(frm, {
                    item_code: row.item_code,
                    item_name: row.item_name,
                    description: row.spec || row.description || "",
                    qty: flt(row.pending_qty) || flt(row.qty) || 1,
                    uom: row.uom || "Nos",
                    stock_uom: row.uom || "Nos",
                    rate: flt(row.rate, 9),
                    warehouse: row.warehouse || "",
                    purchase_order: row.po_name,
                    purchase_order_item: row.poi_name,
                    material_request: row.material_request || "",
                    material_request_item: row.material_request_item || "",
                    custom_line_remark: row.remarks || row.custom_line_remark || "",
                });
                if (row.poi_name) existingPois.add(row.poi_name);
            }
            frm.refresh_field("items");
            ashan.tax.lock_mr_origin_line_remarks(frm);
        },
    });
};

ashan.tax.open_pi_from_pr_picker = function(frm) {
    if (!window.AshanUI || typeof AshanUI.openP2PUpstreamPicker !== "function") return;
    const esc = AshanUI.escapeHtml;
    AshanUI.openP2PUpstreamPicker(frm, {
        title: __("从采购入库选单"),
        subtitle: __("勾选待开票采购入库单或未入库采购订单导入采购发票（单张发票仅支持同一供应商）"),
        method: "ashan_cn_procurement.services.procurement_picker_service.get_pending_purchase_receipt_items",
        args: { filters: { match_status: "pending" } },
        rowKey: (r) => r.pri_name || r.poi_name,
        enforceSingleSupplier: true,
        autoClose: true,
        searchPlaceholder: __("搜索入库单号、订单号、供应商、物料或规格..."),
        columns: [
            { key: "doc_name", label: "来源单号", cls: "col-w-docname", format: (r) => esc(r.pr_name || r.po_name || "-") },
            { key: "pr_date", label: "单据日期", cls: "col-w-date", format: (r) => esc(r.pr_date || r.po_date || "-") },
            { key: "supplier", label: "供应商", cls: "col-w-supplier", format: (r) => esc(r.supplier || "-") },
            { key: "item_name", label: "物料名称", cls: "col-w-item-name", format: (r) => esc([r.item_code, r.item_name].filter(Boolean).join(" · ")) },
            { key: "spec", label: "规格", cls: "col-w-spec", format: (r) => esc(r.spec || "-") },
            { key: "pending_qty", label: "待开票数量", cls: "ashan-numeric-cell", format: (r) => esc(`${flt(r.pending_qty, 2)} ${r.uom || ""}`.trim()) },
            { key: "pending_amount", label: "待开票金额", cls: "ashan-money-cell", format: (r) => esc(AshanUI.formatMoney(r.pending_amount || 0)) },
        ],
        onSelect: async (selectedRows) => {
            const firstSupplier = selectedRows.map((r) => String(r.supplier || "").trim()).find(Boolean);
            if (!frm.doc.supplier && firstSupplier) {
                await frm.set_value("supplier", firstSupplier);
            }
            const existingPris = new Set((frm.doc.items || []).map((it) => it.pr_detail).filter(Boolean));
            const existingPois = new Set((frm.doc.items || []).map((it) => it.po_detail).filter(Boolean));
            const isNoInv = (frm.doc.custom_invoice_type || "").trim() === "无发票";
            for (const row of selectedRows) {
                if (row.pri_name && existingPris.has(row.pri_name)) continue;
                if (!row.pri_name && row.poi_name && existingPois.has(row.poi_name)) continue;
                const qty = flt(row.pending_qty) || flt(row.qty) || 1;
                const rate = flt(row.rate, 9);
                const taxRate = isNoInv ? 0 : flt(row.tax_rate !== undefined && row.tax_rate !== null ? row.tax_rate : 13, 2);
                const child = await ashan.tax.populate_child_item_with_defaults(frm, {
                    item_code: row.item_code,
                    item_name: row.item_name,
                    description: row.spec || row.description || "",
                    qty: qty,
                    uom: row.uom || "Nos",
                    stock_uom: row.uom || "Nos",
                    rate: rate,
                    custom_tax_rate: taxRate,
                    warehouse: row.warehouse || "",
                    purchase_receipt: row.pr_name || "",
                    pr_detail: row.pri_name || "",
                    purchase_order: row.purchase_order || row.po_name || "",
                    po_detail: row.po_detail || row.poi_name || "",
                    material_request: row.material_request || "",
                    material_request_item: row.material_request_item || "",
                    custom_line_remark: row.remarks || row.custom_line_remark || "",
                });
                if (child && child.doctype && child.name) {
                    ashan.tax.calc_by_net_rate(frm, child.doctype, child.name);
                }
                if (row.pri_name) existingPris.add(row.pri_name);
                if (row.poi_name) existingPois.add(row.poi_name);
            }
            frm.refresh_field("items");
            ashan.tax.sync_taxes_and_totals(frm);
            ashan.tax.lock_mr_origin_line_remarks(frm);
        },
    });
};

ashan.tax.open_tax_invoice_picker_for_form = function(frm) {
    if (!window.AshanUI || !AshanUI.TaxInvoicePicker) return;
    if (typeof AshanUI.canReadTaxInvoices === "function" && !AshanUI.canReadTaxInvoices()) return;
    const picker = new AshanUI.TaxInvoicePicker({
        company: frm.doc.company || "",
        supplier: frm.doc.supplier || "",
    });
    picker.openPickerModal({
        onSelect: async (taxDoc) => {
            if (!taxDoc) return;
            const mappedType = picker.mapInvoiceType(taxDoc.invoice_type);
            if (mappedType) {
                await frm.set_value("custom_invoice_type", mappedType);
            }
            if (taxDoc.invoice_no) {
                await frm.set_value("bill_no", taxDoc.invoice_no);
            }
            if (taxDoc.issue_date) {
                await frm.set_value("bill_date", taxDoc.issue_date);
            }
            if (!frm.doc.supplier && (taxDoc.matched_supplier || taxDoc.seller_name)) {
                await frm.set_value("supplier", taxDoc.matched_supplier || taxDoc.seller_name);
            }
            const taxRate = picker.computeTaxRate(taxDoc);
            for (const row of (frm.doc.items || [])) {
                await frappe.model.set_value(row.doctype, row.name, "custom_tax_rate", taxRate);
                ashan.tax.calc_by_net_rate(frm, row.doctype, row.name);
            }
            ashan.tax.sync_taxes_and_totals(frm);
        },
    });
};

frappe.ui.form.on("Material Request", {
    refresh: function(frm) {
        window.AshanUI?.mountP2PDocumentTimeline?.(frm);
        const canRestrict = Boolean(frappe.boot && frappe.boot.ashan_can_view_confidential);
        if (frm.fields_dict && frm.fields_dict.custom_is_restricted_doc) {
            frm.toggle_display("custom_is_restricted_doc", canRestrict);
            frm.set_df_property("custom_is_restricted_doc", "hidden", canRestrict ? 0 : 1);
        }
        ashan.tax.redact_material_request_commercial_ui(frm);
        if (frm.doc && frm.doc.docstatus === 0) {
            frm.remove_custom_button(__("物料检索选单"));
            frm.add_custom_button(__("物料检索选单"), function() {
                ashan.tax.open_mr_item_picker(frm);
            });
        }
    }
});

frappe.ui.form.on("Purchase Order", {
    refresh: function(frm) {
        window.AshanUI?.mountP2PDocumentTimeline?.(frm);
        ashan.tax.lock_mr_origin_line_remarks(frm);
        const canRestrict = Boolean(frappe.boot && frappe.boot.ashan_can_view_confidential);
        if (frm.fields_dict["custom_is_restricted_doc"]) {
            frm.toggle_display("custom_is_restricted_doc", canRestrict);
            frm.set_df_property("custom_is_restricted_doc", "hidden", canRestrict ? 0 : 1);
        }
        if (frm.doc && frm.doc.docstatus === 0) {
            frm.remove_custom_button(__("从物料申请选单"));
            frm.add_custom_button(__("从物料申请选单"), function() {
                ashan.tax.open_po_from_mr_picker(frm);
            });
        }
    }
});

frappe.ui.form.on("Purchase Order Item", {
    form_render: function(frm) {
        ashan.tax.lock_mr_origin_line_remarks(frm);
    }
});

frappe.ui.form.on("Purchase Receipt Item", {
    form_render: function(frm) {
        ashan.tax.lock_mr_origin_line_remarks(frm);
    }
});

// -------------------------------------------------------------
// 彻底杜绝 items 行 description / item_name 带有 <div><p> 等 HTML 标签
// -------------------------------------------------------------
function clean_item_html_description(row) {
    if (!row) return;
    if (row.description && (row.description.indexOf("<") !== -1 || row.description.indexOf(">") !== -1)) {
        row.description = (frappe.utils.strip_html(row.description) || "").replace(/\s+/g, " ").trim();
    }
    if (row.item_name && (row.item_name.indexOf("<") !== -1 || row.item_name.indexOf(">") !== -1)) {
        row.item_name = (frappe.utils.strip_html(row.item_name) || "").replace(/\s+/g, " ").trim();
    }
}

frappe.ui.form.on("Purchase Invoice", {
    onload: function(frm) {
        ashan.tax.simplify_invoice_form(frm);
    },
    refresh: function(frm) {
        window.AshanUI?.mountP2PDocumentTimeline?.(frm);
        ashan.tax.simplify_invoice_form(frm);
        ashan.tax.sync_taxes_and_totals(frm);
        ashan.tax.lock_mr_origin_line_remarks(frm);
        if (frm.doc && frm.doc.docstatus === 0) {
            frm.remove_custom_button(__("从采购入库选单"));
            frm.add_custom_button(__("从采购入库选单"), function() {
                ashan.tax.open_pi_from_pr_picker(frm);
            });
            if (window.AshanUI && typeof AshanUI.canReadTaxInvoices === "function" && AshanUI.canReadTaxInvoices() && AshanUI.TaxInvoicePicker) {
                frm.remove_custom_button(__("税局发票选单"));
                frm.add_custom_button(__("税局发票选单"), function() {
                    ashan.tax.open_tax_invoice_picker_for_form(frm);
                });
            }
        }
    },
    company: function(frm) {
        ashan.tax.simplify_invoice_form(frm);
    },
    custom_invoice_type: function(frm) {
        ashan.tax.handle_invoice_type(frm);
    },
    bill_no: function(frm) {
        ashan.tax.check_bill_no_duplicate(frm);
    },
    validate: function(frm) {
        ashan.tax.sync_taxes_and_totals(frm);
        (frm.doc.items || []).forEach(function(row) {
            clean_item_html_description(row);
        });
        if (frm.doc.custom_items_summary && (frm.doc.custom_items_summary.indexOf("<") !== -1 || frm.doc.custom_items_summary.indexOf(">") !== -1)) {
            frm.doc.custom_items_summary = (frappe.utils.strip_html(frm.doc.custom_items_summary) || "").replace(/\s+/g, " ").trim();
        }
        if (frm.doc.custom_doc_details && (frm.doc.custom_doc_details.indexOf("<") !== -1 || frm.doc.custom_doc_details.indexOf(">") !== -1)) {
            frm.doc.custom_doc_details = (frappe.utils.strip_html(frm.doc.custom_doc_details) || "").replace(/\s+/g, " ").trim();
        }
    }
});

frappe.ui.form.on("Purchase Invoice Item", {
    form_render: function(frm, cdt, cdn) {
        ashan.tax.lock_mr_origin_line_remarks(frm);
    },
    description: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        clean_item_html_description(row);
        frm.refresh_field("items");
    },
    item_code: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        const isNoInv = (frm.doc.custom_invoice_type || "").trim() === "无发票";
        let updates = {};
        if (isNoInv) {
            updates.custom_tax_rate = 0;
        } else if (row.custom_tax_rate === undefined || row.custom_tax_rate === null || row.custom_tax_rate === "") {
            updates.custom_tax_rate = 13;
        }
        if (!flt(row.qty)) {
            updates.qty = 1;
        }
        if (Object.keys(updates).length) {
            frappe.model.set_value(cdt, cdn, updates);
        }
        ashan.tax.clean_grid_headers(frm);
        clean_item_html_description(row);
        setTimeout(function() {
            clean_item_html_description(row);
            frm.refresh_field("items");
        }, 0);
    },

    // 1. 录入含税单价 -> 自动计算价税合计、不含税单价、不含税金额、税额
    custom_gross_rate: function(frm, cdt, cdn) {
        ashan.tax.calc_by_gross_rate(frm, cdt, cdn);
    },

    // 2. 录入价税合计 -> 自动修改含税单价、不含税单价、不含税金额、税额
    custom_gross_amount: function(frm, cdt, cdn) {
        ashan.tax.calc_by_gross_amount(frm, cdt, cdn);
    },

    // 3. 数量变动
    qty: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (flt(row.custom_gross_rate) > 0) {
            ashan.tax.calc_by_gross_rate(frm, cdt, cdn);
        } else if (flt(row.custom_gross_amount) > 0) {
            ashan.tax.calc_by_gross_amount(frm, cdt, cdn);
        } else if (flt(row.rate) > 0) {
            ashan.tax.calc_by_net_rate(frm, cdt, cdn);
        }
    },

    // 4. 税率变动 (13%, 9%, 6%, 0% 等)
    custom_tax_rate: function(frm, cdt, cdn) {
        const row = locals[cdt][cdn];
        if (flt(row.custom_gross_rate) > 0) {
            ashan.tax.calc_by_gross_rate(frm, cdt, cdn);
        } else if (flt(row.custom_gross_amount) > 0) {
            ashan.tax.calc_by_gross_amount(frm, cdt, cdn);
        } else if (flt(row.rate) > 0) {
            ashan.tax.calc_by_net_rate(frm, cdt, cdn);
        }
    },

    // 5. 录入不含税单价 -> 自动正算出税额与价税合计
    rate: function(frm, cdt, cdn) {
        ashan.tax.calc_by_net_rate(frm, cdt, cdn);
    },

    // 6. 税额微调 (解决发票尾差)
    custom_tax_amount: function(frm, cdt, cdn) {
        ashan.tax.calc_by_tax_amount(frm, cdt, cdn);
    },

    items_remove: function(frm) {
        ashan.tax.sync_taxes_and_totals(frm);
        ashan.tax.clean_grid_headers(frm);
    },

    items_add: function(frm, cdt, cdn) {
        const isNoInv = (frm.doc.custom_invoice_type || "").trim() === "无发票";
        frappe.model.set_value(cdt, cdn, {
            custom_tax_rate: isNoInv ? 0 : 13,
            qty: 1
        });
        ashan.tax.clean_grid_headers(frm);
    }
});

frappe.ui.form.on("Purchase Receipt", {
    refresh: function(frm) {
        window.AshanUI?.mountP2PDocumentTimeline?.(frm);
        ashan.tax.lock_mr_origin_line_remarks(frm);
        const canRestrict = Boolean(frappe.boot && frappe.boot.ashan_can_view_confidential);
        if (frm.fields_dict["custom_is_restricted_doc"]) {
            frm.toggle_display("custom_is_restricted_doc", canRestrict);
            frm.set_df_property("custom_is_restricted_doc", "hidden", canRestrict ? 0 : 1);
        }
        if (frm.doc && frm.doc.docstatus === 0) {
            frm.remove_custom_button(__("从采购订单选单"));
            frm.add_custom_button(__("从采购订单选单"), function() {
                ashan.tax.open_pr_from_po_picker(frm);
            });
        }
        if (!frm || frm.is_new() || frm.doc.docstatus !== 1) return;
        const hasUnbilled = (frm.doc.items || []).some((it) => (flt(it.amount) - flt(it.billed_amt)) > 0.01);
        if (!hasUnbilled || cint(frm.doc.custom_no_invoice_supplier) === 1) return;
        frm.add_custom_button(__("勾选无票供应商并生票"), function() {
            frappe.confirm(
                __("确认将该入库单【{0}】勾选为无票供应商，并自动生成入库日期（{1}）相同、供应商为「无票供应商」的无票采购发票？", [frm.doc.name, frm.doc.posting_date]),
                function() {
                    frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.update_quick_purchase_receipt",
                        args: { name: frm.doc.name, no_invoice_supplier: 1 },
                        callback: function(r) {
                            if (r.message && r.message.success) {
                                frappe.show_alert({ message: r.message.message, indicator: "green" }, 5);
                                frm.reload_doc();
                            }
                        }
                    });
                }
            );
        });
    }
});
