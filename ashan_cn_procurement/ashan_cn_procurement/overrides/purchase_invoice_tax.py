import frappe
from frappe import _
from frappe.utils import cint, flt
from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import PurchaseInvoice


NO_INVOICE_SUPPLIER = "无票供应商"
OTHER_SUPPLIER = "其他供应商"
LEGACY_OTHER_SUPPLIER = "其它供应商"


def ensure_no_invoice_supplier() -> str:
    """Return canonical 无票供应商 Supplier name, creating it if absent."""
    if frappe.db.exists("Supplier", NO_INVOICE_SUPPLIER):
        return NO_INVOICE_SUPPLIER
    by_name = frappe.db.get_value("Supplier", {"supplier_name": NO_INVOICE_SUPPLIER}, "name")
    if by_name:
        return by_name

    if not frappe.has_permission("Supplier", "create"):
        frappe.throw(_("系统缺少「{0}」供应商档案，且当前账号没有创建供应商权限，请联系管理员初始化。").format(NO_INVOICE_SUPPLIER), frappe.PermissionError)

    supp = frappe.new_doc("Supplier")
    supp.supplier_name = NO_INVOICE_SUPPLIER
    supp.supplier_group = (
        "All Supplier Groups"
        if frappe.db.exists("Supplier Group", "All Supplier Groups")
        else (frappe.db.get_value("Supplier Group", {}, "name") or "All Supplier Groups")
    )
    supp.supplier_type = "Company"
    supp.insert()
    return supp.name


def ensure_other_supplier() -> str:
    """Return canonical 其他供应商 Supplier name, creating it if absent."""
    if frappe.db.exists("Supplier", OTHER_SUPPLIER):
        return OTHER_SUPPLIER
    by_name = frappe.db.get_value("Supplier", {"supplier_name": OTHER_SUPPLIER}, "name")
    if by_name:
        return by_name

    if not frappe.has_permission("Supplier", "create"):
        frappe.throw(_("系统缺少「{0}」供应商档案，且当前账号没有创建供应商权限，请联系管理员初始化。").format(OTHER_SUPPLIER), frappe.PermissionError)

    supp = frappe.new_doc("Supplier")
    supp.supplier_name = OTHER_SUPPLIER
    supp.supplier_group = (
        "All Supplier Groups"
        if frappe.db.exists("Supplier Group", "All Supplier Groups")
        else (frappe.db.get_value("Supplier Group", {}, "name") or "All Supplier Groups")
    )
    supp.supplier_type = "Company"
    supp.insert()
    return supp.name


class AshanPurchaseInvoice(PurchaseInvoice):
    """Allow cross-supplier Purchase Receipt billing exclusively for 无发票 + 无票供应商."""

    def validate_with_previous_doc(self):
        inv_type = (self.get("custom_invoice_type") or "").strip()
        if inv_type == "无发票" and (self.get("supplier") or "").strip() == NO_INVOICE_SUPPLIER:
            super(PurchaseInvoice, self).validate_with_previous_doc(
                {
                    "Purchase Order": {
                        "ref_dn_field": "purchase_order",
                        "compare_fields": [["company", "="], ["currency", "="]],
                    },
                    "Purchase Order Item": {
                        "ref_dn_field": "po_detail",
                        "compare_fields": [["project", "="], ["item_code", "="], ["uom", "="]],
                        "is_child_table": True,
                        "allow_duplicate_prev_row_id": True,
                    },
                    "Purchase Receipt": {
                        "ref_dn_field": "purchase_receipt",
                        "compare_fields": [["company", "="], ["currency", "="]],
                    },
                    "Purchase Receipt Item": {
                        "ref_dn_field": "pr_detail",
                        "compare_fields": [["project", "="], ["item_code", "="], ["uom", "="]],
                        "is_child_table": True,
                    },
                }
            )
            if (
                cint(frappe.db.get_single_value("Buying Settings", "maintain_same_rate"))
                and not self.is_return
                and not self.is_internal_supplier
            ):
                self.validate_rate_with_reference_doc(
                    [
                        ["Purchase Order", "purchase_order", "po_detail"],
                        ["Purchase Receipt", "purchase_receipt", "pr_detail"],
                    ]
                )
            return
        super().validate_with_previous_doc()


def enforce_no_invoice_supplier_and_zero_tax(doc):
    """When custom_invoice_type is 无发票, lock supplier to 无票供应商, clear bill_no, and lock tax to 0."""
    inv_type = (doc.get("custom_invoice_type") or "").strip()
    if inv_type != "无发票":
        return

    doc.supplier = ensure_no_invoice_supplier()
    doc.supplier_name = NO_INVOICE_SUPPLIER
    if doc.get("bill_no"):
        doc.bill_no = ""
    for item in (doc.get("items") or []):
        item.custom_tax_rate = 0.0
        item.custom_tax_amount = 0.0
    if hasattr(doc, "taxes"):
        doc.set("taxes", [])

def get_company_vat_account(company):
    tax_acc = frappe.db.get_value("Account", {"account_type": "Tax", "company": company})
    if not tax_acc:
        tax_acc = frappe.db.get_value("Account", {"account_name": ["like", "%税%"], "company": company, "is_group": 0})
    if not tax_acc:
        tax_acc = frappe.db.get_value("Account", {"account_name": ["like", "%VAT%"], "company": company, "is_group": 0})
    return tax_acc

def validate_invoice_type_and_bill_no(doc):
    """
    管控发票类型与发票号的业务规则：
    1. 无发票：禁止输入发票号，自动清空发票号，强制锁定供应商为「无票供应商」及 0% 税率。
    2. 专用发票 / 普通发票：强制必填发票号，且全公司/系统内防重校验。
    """
    inv_type = (doc.custom_invoice_type or "").strip()
    bill_no = (doc.bill_no or "").strip()

    if inv_type == "无发票":
        enforce_no_invoice_supplier_and_zero_tax(doc)
    elif inv_type in ["专用发票", "普通发票"]:
        if not bill_no:
            frappe.throw(_("发票类型为【{0}】时，必须填写【发票号】！").format(inv_type))
        
        # 全单据查重（排除当前单据和已作废 docstatus=2 的单据）
        duplicate = frappe.db.sql("""
            SELECT name, supplier, bill_date, posting_date
            FROM `tabPurchase Invoice`
            WHERE bill_no = %s AND name != %s AND docstatus < 2
            LIMIT 1
        """, (bill_no, doc.name or ""), as_dict=True)

        if duplicate:
            dup_doc = duplicate[0]
            frappe.throw(_(
                "发票号【{0}】已在采购发票【{1}】（供应商：{2}，记账日期：{3}）中录入，禁止重复使用！"
            ).format(bill_no, dup_doc.name, dup_doc.supplier or "", dup_doc.posting_date or ""))

@frappe.whitelist()
def check_bill_no_duplicate(bill_no=None, docname=None, pi_name=None, exclude_rr_name=None):
    """
    前端失焦时即时异步查重与额度查询 API（同时支持按发票号 bill_no 或采购发票号 pi_name 查询占用明细）
    """
    from ashan_cn_procurement.reimbursement.service import (
        get_purchase_invoice_quota_snapshot,
        is_real_invoice_no,
    )

    pi_name_clean = (pi_name or "").strip()
    bill_no_clean = (bill_no or "").strip()

    if not pi_name_clean and (not bill_no_clean or not is_real_invoice_no(bill_no_clean)):
        return {"is_duplicate": False}

    duplicate = None
    if pi_name_clean:
        duplicate = frappe.db.sql("""
            SELECT name, company, supplier, bill_no, bill_date, posting_date, docstatus, custom_invoice_type
            FROM `tabPurchase Invoice`
            WHERE name = %s AND docstatus < 2
            LIMIT 1
        """, (pi_name_clean,), as_dict=True)
    else:
        duplicate = frappe.db.sql("""
            SELECT name, company, supplier, bill_no, bill_date, posting_date, docstatus, custom_invoice_type
            FROM `tabPurchase Invoice`
            WHERE bill_no = %s AND name != %s AND docstatus < 2
            LIMIT 1
        """, (bill_no_clean, docname or ""), as_dict=True)

    if duplicate:
        dup = duplicate[0]
        snapshot = get_purchase_invoice_quota_snapshot(dup.name, exclude_rr_name=exclude_rr_name) or {}
        return {
            "is_duplicate": True,
            "message": _("发票号【{0}】已在采购发票【{1}】（供应商：{2}，记账日期：{3}）中录入，禁止重复新建发票！").format(
                dup.bill_no or bill_no_clean, dup.name, dup.supplier or "", dup.posting_date or ""
            ),
            "duplicate_name": dup.name,
            "pi_name": dup.name,
            "bill_no": dup.bill_no or bill_no_clean,
            "company": dup.company,
            "supplier": dup.supplier,
            "bill_date": str(dup.bill_date or ""),
            "posting_date": str(dup.posting_date or ""),
            "docstatus": int(dup.docstatus or 0),
            "custom_invoice_type": dup.custom_invoice_type or "普通发票",
            "grand_total": flt(snapshot.get("grand_total", 0.0), 2),
            "outstanding_amount": flt(snapshot.get("outstanding_amount", 0.0), 2),
            "occupied_amount": flt(snapshot.get("occupied_amount", 0.0), 2),
            "available_amount": flt(snapshot.get("available_amount", 0.0), 2),
            "is_overclaimed": bool(snapshot.get("is_overclaimed")),
            "overclaimed_amount": flt(snapshot.get("overclaimed_amount", 0.0), 2),
            "occupancies": snapshot.get("occupancies") or [],
        }

    # Check unlinked Reimbursement Requests matching bill_no when no Purchase Invoice exists
    if bill_no_clean:
        unlinked = frappe.db.sql("""
            SELECT rr.name AS rr_name, rr.company, rr.docstatus, rr.posting_date, rr.owner,
                   rr.title, rr.total_amount, rr.outstanding_amount, rr.payment_status, rr.custom_biz_mode,
                   SUM(rii.amount) AS occupied_amount
            FROM `tabReimbursement Invoice Item` rii
            INNER JOIN `tabReimbursement Request` rr ON rr.name = rii.parent
            WHERE rr.docstatus < 2
              AND TRIM(COALESCE(rii.invoice_no, '')) = %s
              AND (%s = '' OR rr.name != %s)
            GROUP BY rr.name
            ORDER BY rr.docstatus ASC, rr.posting_date DESC
        """, (bill_no_clean, exclude_rr_name or "", exclude_rr_name or ""), as_dict=True)
        if unlinked:
            from ashan_cn_procurement.reimbursement.service import _classify_rr_biz_mode, _classify_rr_status
            occupancies = [{
                "rr_name": r.rr_name,
                "company": r.company,
                "docstatus": int(r.docstatus or 0),
                "posting_date": str(r.posting_date or ""),
                "owner": r.owner or "",
                "owner_fullname": frappe.db.get_value("User", r.owner, "full_name") or r.owner or "-",
                "title": r.title or "",
                "biz_mode_label": _classify_rr_biz_mode(r.custom_biz_mode, r.title),
                "status_label": _classify_rr_status(int(r.docstatus or 0), flt(r.outstanding_amount), r.payment_status),
                "occupied_amount": flt(r.occupied_amount, 2),
            } for r in unlinked]
            occ_sum = flt(sum(o["occupied_amount"] for o in occupancies), 2)
            return {
                "is_duplicate": True,
                "message": _("发票号【{0}】已被整算单【{1}】占用（¥{2:,.2f}）。").format(
                    bill_no_clean, occupancies[0]["rr_name"], occ_sum
                ),
                "bill_no": bill_no_clean,
                "pi_name": "",
                "grand_total": occ_sum,
                "occupied_amount": occ_sum,
                "available_amount": 0.0,
                "is_overclaimed": len(occupancies) > 1,
                "occupancies": occupancies,
            }

    return {"is_duplicate": False}

def update_items_summary(doc):
    """
    自动汇总发票明细物料至 custom_items_summary 字段，便于在列表页快速查看与搜索
    """
    if not getattr(doc, "items", None):
        doc.custom_items_summary = ""
        return

    item_strs = []
    for it in doc.items:
        name = (it.item_name or it.item_code or "").strip()
        if not name:
            continue
        qty = flt(it.qty)
        qty_str = f"{qty:g}"
        item_strs.append(f"{name} (x{qty_str})")

    if not item_strs:
        doc.custom_items_summary = ""
    elif len(item_strs) > 3:
        doc.custom_items_summary = f"{item_strs[0]} 等 {len(item_strs)} 项"
    else:
        doc.custom_items_summary = "、".join(item_strs)

def clean_item_descriptions(doc):
    """
    彻底杜绝采购发票明细行 description / item_name / remarks 包含 <div><p> 等 HTML 包装标签。
    统一清洗为纯净纯文本。
    """
    import html
    import re
    
    for fld in ["remarks", "title", "custom_items_summary"]:
        val = getattr(doc, fld, None)
        if val and ("<" in str(val) and ">" in str(val)):
            cleaned = re.sub(r"<[^>]+>", " ", str(val))
            cleaned = html.unescape(cleaned)
            cleaned = re.sub(r"\s+", " ", cleaned).strip()
            setattr(doc, fld, cleaned)

    if getattr(doc, "items", None):
        for item in doc.items:
            for it_fld in ["description", "item_name"]:
                val = getattr(item, it_fld, None)
                if val and ("<" in str(val) and ">" in str(val)):
                    cleaned = re.sub(r"<[^>]+>", " ", str(val))
                    cleaned = html.unescape(cleaned)
                    cleaned = re.sub(r"\s+", " ", cleaned).strip()
                    setattr(item, it_fld, cleaned)

def calculate_china_line_taxes(doc, method=None):
    clean_item_descriptions(doc)
    enforce_no_invoice_supplier_and_zero_tax(doc)
    if not doc.items:
        update_items_summary(doc)
        return

    is_no_invoice = (doc.get("custom_invoice_type") or "").strip() == "无发票"
    net_total = 0.0
    total_tax = 0.0
    grand_total = 0.0
    conversion_rate = flt(getattr(doc, "conversion_rate", 0)) or 1.0

    def to_base(value, precision=2):
        return flt(flt(value) * conversion_rate, precision)

    for item in doc.items:
        qty = flt(item.qty) or 1.0
        tax_rate = 0.0 if is_no_invoice else (
            flt(item.custom_tax_rate) if (item.custom_tax_rate is not None and item.custom_tax_rate != "") else 13.0
        )
        item.custom_tax_rate = tax_rate

        # 1. 录入了价税合计 (custom_gross_amount)
        if flt(item.custom_gross_amount) > 0 and (not flt(item.custom_gross_rate) or flt(item.custom_gross_amount) != flt(qty * flt(item.custom_gross_rate), 2)):
            gross_amount = flt(item.custom_gross_amount, 2)
            gross_rate = flt(gross_amount / qty, 4)
            pres_net = flt(item.amount, 2)
            pres_tax = flt(item.custom_tax_amount, 2)
            if pres_net > 0 and pres_tax > 0 and abs((pres_net + pres_tax) - gross_amount) <= 0.02:
                net_amount = pres_net
                tax_amount = flt(gross_amount - net_amount, 2)
                if tax_rate <= 0 and net_amount > 0 and tax_amount > 0:
                    tax_rate = flt(tax_amount / net_amount * 100.0, 2)
                    item.custom_tax_rate = tax_rate
            else:
                net_amount = flt(gross_amount / (1.0 + tax_rate / 100.0), 2) if tax_rate >= 0 else gross_amount
                tax_amount = flt(gross_amount - net_amount, 2)
            net_rate = flt(net_amount / qty, 4)

            item.custom_gross_rate = gross_rate
            item.rate = net_rate
            item.base_rate = to_base(net_rate, 4)
            item.amount = net_amount
            item.base_amount = to_base(net_amount, 2)
            item.net_rate = net_rate
            item.net_amount = net_amount
            item.base_net_rate = to_base(net_rate, 4)
            item.base_net_amount = to_base(net_amount, 2)
            item.custom_tax_amount = tax_amount

        # 2. 录入了含税单价 (custom_gross_rate)
        elif flt(item.custom_gross_rate) > 0:
            gross_rate = flt(item.custom_gross_rate)
            gross_amount = flt(qty * gross_rate, 2)
            net_amount = flt(gross_amount / (1.0 + tax_rate / 100.0), 2) if tax_rate >= 0 else gross_amount
            net_rate = flt(net_amount / qty, 4)
            tax_amount = flt(gross_amount - net_amount, 2)

            item.rate = net_rate
            item.base_rate = to_base(net_rate, 4)
            item.amount = net_amount
            item.base_amount = to_base(net_amount, 2)
            item.net_rate = net_rate
            item.net_amount = net_amount
            item.base_net_rate = to_base(net_rate, 4)
            item.base_net_amount = to_base(net_amount, 2)
            item.custom_gross_amount = gross_amount
            item.custom_tax_amount = tax_amount

        # 3. 录入了不含税单价 (rate)
        elif flt(item.rate) > 0:
            net_rate = flt(item.rate)
            net_amount = flt(qty * net_rate, 2)
            pres_tax = flt(item.custom_tax_amount, 2)
            if tax_rate <= 0 and pres_tax > 0 and net_amount > 0:
                tax_amount = pres_tax
                tax_rate = flt(tax_amount / net_amount * 100.0, 2)
                item.custom_tax_rate = tax_rate
            else:
                tax_amount = flt(net_amount * (tax_rate / 100.0), 2)
            gross_amount = flt(net_amount + tax_amount, 2)
            gross_rate = flt(gross_amount / qty, 4)

            item.base_rate = to_base(net_rate, 4)
            item.amount = net_amount
            item.base_amount = to_base(net_amount, 2)
            item.net_rate = net_rate
            item.net_amount = net_amount
            item.base_net_rate = to_base(net_rate, 4)
            item.base_net_amount = to_base(net_amount, 2)
            item.custom_gross_rate = gross_rate
            item.custom_gross_amount = gross_amount
            item.custom_tax_amount = tax_amount

        net_total += flt(item.amount, 2)
        total_tax += flt(item.custom_tax_amount, 2)
        grand_total += flt(item.custom_gross_amount, 2)

    total_tax = flt(total_tax, 2)
    net_total = flt(net_total, 2)
    grand_total = flt(grand_total, 2)

    doc.net_total = net_total
    doc.base_net_total = to_base(net_total)
    doc.total = net_total
    doc.base_total = to_base(net_total)

    # 同步原生 taxes 子表
    vat_acc = get_company_vat_account(doc.company)
    if total_tax > 0 and vat_acc:
        has_vat = False
        for t in (doc.taxes or []):
            if t.account_head == vat_acc or "进项" in (t.description or "") or "VAT" in (t.description or ""):
                t.charge_type = "Actual"
                t.account_head = vat_acc
                t.tax_amount = total_tax
                t.tax_amount_after_discount_on_invoice = total_tax
                t.base_tax_amount = to_base(total_tax)
                t.base_tax_amount_after_discount_on_invoice = to_base(total_tax)
                t.total = grand_total
                t.base_total = to_base(grand_total)
                t.description = "进项税额 (增值税)"
                has_vat = True
                break
        
        if not has_vat:
            doc.append("taxes", {
                "charge_type": "Actual",
                "account_head": vat_acc,
                "tax_amount": total_tax,
                "tax_amount_after_discount_on_invoice": total_tax,
                "base_tax_amount": to_base(total_tax),
                "base_tax_amount_after_discount_on_invoice": to_base(total_tax),
                "total": grand_total,
                "base_total": to_base(grand_total),
                "description": "进项税额 (增值税)",
                "category": "Total",
                "add_deduct_tax": "Add"
            })
    
    doc.total_taxes_and_charges = total_tax
    doc.base_total_taxes_and_charges = to_base(total_tax)
    doc.grand_total = grand_total
    doc.base_grand_total = to_base(grand_total)
    doc.rounded_total = grand_total
    doc.base_rounded_total = to_base(grand_total)
    # outstanding_amount is maintained by ERPNext's normal invoice lifecycle;
    # do not overwrite it during validation because submitted/payment state may
    # already exist and because account currency can differ from invoice currency.

    # 4. 自动生成开票物料明细摘要
    update_items_summary(doc)

def validate_invoice_month_not_locked(doc):
    """
    检查发票所属月份（票据日期/记账日期）是否已执行发票月度核定关账锁定
    """
    if not doc.company:
        return

    from ashan_cn_procurement.services.invoice_closing_service import is_invoice_month_locked

    periods_to_check = set()
    if doc.bill_date:
        periods_to_check.add(str(doc.bill_date)[:7])
    if doc.posting_date:
        periods_to_check.add(str(doc.posting_date)[:7])

    for p in periods_to_check:
        if is_invoice_month_locked(doc.company, p):
            frappe.throw(
                _("【🔒 发票月度核定锁定】主体【{0}】在账期【{1}】的发票台账已完成月度核定并锁定，禁止新建、修改或提交该月份的发票！<br><br>如需补录发票，请联系财务主管在总控中枢【月度任务】中反审核解锁。").format(
                    doc.company, p
                )
            )

def validate_purchase_invoice_taxes(doc, method=None):
    # 0. 校验发票所属月份是否已核定锁定
    validate_invoice_month_not_locked(doc)
    # 1. 校验发票类型与发票号
    validate_invoice_type_and_bill_no(doc)
    # 2. 计算多税率与进项税额
    calculate_china_line_taxes(doc, method)
    # 3. 自动更新物料明细摘要
    update_items_summary(doc)
