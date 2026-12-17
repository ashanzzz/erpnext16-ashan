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
    """Allow cross-supplier Purchase Receipt billing and tax-inclusive PO/PR tax separation."""

    @staticmethod
    def _is_tax_inclusive_ref_match(pi_row, parent_total_taxes, ref_rate, ref_amount=None):
        """Return True when a Purchase Invoice item cleanly separates tax out of a zero-tax PO/PR row."""
        if flt(parent_total_taxes) > 0.0001:
            return False
        has_separated_tax = flt(pi_row.get("custom_tax_rate")) > 0 or flt(pi_row.get("custom_tax_amount")) > 0
        if not has_separated_tax:
            return False
        gross_rate = flt(pi_row.get("custom_gross_rate"))
        gross_amt = flt(pi_row.get("custom_gross_amount"))
        qty = flt(pi_row.get("qty"))
        if gross_rate > 0 and abs(gross_rate - flt(ref_rate)) < 0.02:
            return True
        if qty > 0 and gross_amt > 0 and abs(gross_amt - flt(qty * flt(ref_rate), 2)) <= 0.05:
            return True
        if ref_amount is not None and gross_amt > 0 and qty > 0 and abs(gross_amt - flt(ref_amount)) <= 0.05:
            if abs(gross_amt / qty - flt(ref_rate)) < 0.05:
                return True
        return False

    @classmethod
    def _resolve_effective_billed_amt(cls, pii, parent_total_taxes, ref_rate, ref_amount=None) -> float:
        """Return custom_gross_amount when a tax-split PI bills a zero-tax inclusive PO/PR row."""
        billed = flt(pii.get("amount"))
        if (
            ref_rate is not None
            and (
                abs(flt(ref_rate) - flt(pii.get("rate"))) >= 0.01
                or (ref_amount is not None and abs(flt(ref_amount) - flt(pii.get("amount"))) >= 0.01)
            )
            and cls._is_tax_inclusive_ref_match(pii, parent_total_taxes, ref_rate, ref_amount)
        ):
            return flt(pii.get("custom_gross_amount"))
        return billed

    @staticmethod
    def _fetch_ref_taxes_and_items(ref_dt, parent_names, detail_names):
        if ref_dt == "Purchase Order":
            parents = frappe.db.sql(
                """
                SELECT name, total_taxes_and_charges
                FROM `tabPurchase Order`
                WHERE name IN %(names)s
                """,
                {"names": tuple(parent_names)},
                as_dict=True,
            )
            items = frappe.db.sql(
                """
                SELECT name, parent, rate, amount
                FROM `tabPurchase Order Item`
                WHERE name IN %(names)s
                """,
                {"names": tuple(detail_names)},
                as_dict=True,
            )
        elif ref_dt == "Purchase Receipt":
            parents = frappe.db.sql(
                """
                SELECT name, total_taxes_and_charges
                FROM `tabPurchase Receipt`
                WHERE name IN %(names)s
                """,
                {"names": tuple(parent_names)},
                as_dict=True,
            )
            items = frappe.db.sql(
                """
                SELECT name, parent, rate, amount
                FROM `tabPurchase Receipt Item`
                WHERE name IN %(names)s
                """,
                {"names": tuple(detail_names)},
                as_dict=True,
            )
        else:
            parents, items = [], []

        return (
            {row.name: flt(row.total_taxes_and_charges) for row in parents},
            {row.name: row for row in items},
        )

    def validate_rate_with_reference_doc(self, ref_details):
        for ref_dt, ref_dn_field, ref_link_field in ref_details:
            linked_items = [
                d for d in (self.get("items") or []) if d.get(ref_dn_field) and d.get(ref_link_field)
            ]
            if not linked_items:
                continue

            parent_names = sorted({d.get(ref_dn_field) for d in linked_items})
            detail_names = sorted({d.get(ref_link_field) for d in linked_items})
            parent_taxes, ref_rows = self._fetch_ref_taxes_and_items(ref_dt, parent_names, detail_names)

            saved_rates = []
            try:
                for d in linked_items:
                    ref_row = ref_rows.get(d.get(ref_link_field))
                    if not ref_row:
                        continue
                    p_tax = parent_taxes.get(d.get(ref_dn_field), 0.0)
                    if self._is_tax_inclusive_ref_match(d, p_tax, ref_row.rate, ref_row.amount):
                        saved_rates.append((d, d.rate))
                        d.rate = ref_row.rate
                super().validate_rate_with_reference_doc([[ref_dt, ref_dn_field, ref_link_field]])
            finally:
                for d, orig_rate in saved_rates:
                    d.rate = orig_rate

    def get_pr_details_billed_amt(self):
        pr_details = sorted({d.get("pr_detail") for d in (self.get("items") or []) if d.get("pr_detail")})
        if not pr_details:
            return {}

        pri_rows_list = frappe.db.sql(
            """
            SELECT name, parent, rate, amount
            FROM `tabPurchase Receipt Item`
            WHERE name IN %(names)s
            """,
            {"names": tuple(pr_details)},
            as_dict=True,
        )
        pri_rows = {row.name: row for row in pri_rows_list}
        pr_names = sorted({row.parent for row in pri_rows.values() if row.parent})
        pr_taxes = (
            {
                row.name: flt(row.total_taxes_and_charges)
                for row in frappe.db.sql(
                    """
                    SELECT name, total_taxes_and_charges
                    FROM `tabPurchase Receipt`
                    WHERE name IN %(names)s
                    """,
                    {"names": tuple(pr_names)},
                    as_dict=True,
                )
            }
            if pr_names
            else {}
        )
        pii_rows = frappe.db.sql(
            """
            SELECT pr_detail, qty, rate, amount,
                   custom_tax_rate, custom_tax_amount,
                   custom_gross_rate, custom_gross_amount
            FROM `tabPurchase Invoice Item`
            WHERE pr_detail IN %(names)s AND docstatus = 1
            """,
            {"names": tuple(pr_details)},
            as_dict=True,
        )

        pr_details_billed_amt = {}
        for pii in pii_rows:
            pri = pri_rows.get(pii.pr_detail)
            billed = self._resolve_effective_billed_amt(
                pii,
                pr_taxes.get(pri.parent, 0.0) if pri else 0.0,
                pri.rate if pri else None,
                pri.amount if pri else None,
            )
            pr_details_billed_amt[pii.pr_detail] = pr_details_billed_amt.get(pii.pr_detail, 0.0) + billed

        return pr_details_billed_amt

    def on_submit(self):
        from ashan_cn_procurement.services.procurement_picker_service import (
            backfill_po_from_purchase_invoice,
        )

        backfill_po_from_purchase_invoice(self)
        super().on_submit()

    def update_billing_status_in_pr(self, update_modified=True):
        super().update_billing_status_in_pr(update_modified=update_modified)
        if self.is_return and not self.update_billed_amount_in_purchase_receipt:
            return
        po_details = sorted({
            d.get("po_detail")
            for d in (self.get("items") or [])
            if d.get("po_detail") and not d.get("pr_detail")
        })
        if po_details:
            reconcile_po_billed_amt_on_prs(po_details, update_modified=update_modified)

    def update_qty(self, update_modified=True):
        super().update_qty(update_modified=update_modified)
        po_details = sorted({d.get("po_detail") for d in (self.get("items") or []) if d.get("po_detail")})
        if not po_details or not getattr(self, "status_updater", None):
            return

        poi_rows_list = frappe.db.sql(
            """
            SELECT name, parent, rate, amount
            FROM `tabPurchase Order Item`
            WHERE name IN %(names)s
            """,
            {"names": tuple(po_details)},
            as_dict=True,
        )
        poi_rows = {row.name: row for row in poi_rows_list}
        po_names = sorted({row.parent for row in poi_rows.values() if row.parent})
        po_taxes = (
            {
                row.name: flt(row.total_taxes_and_charges)
                for row in frappe.db.sql(
                    """
                    SELECT name, total_taxes_and_charges
                    FROM `tabPurchase Order`
                    WHERE name IN %(names)s
                    """,
                    {"names": tuple(po_names)},
                    as_dict=True,
                )
            }
            if po_names
            else {}
        )
        tax_inclusive_po_details = [
            name for name, row in poi_rows.items() if po_taxes.get(row.parent, 0.0) <= 0.0001
        ]
        if not tax_inclusive_po_details:
            return

        pii_rows = frappe.db.sql(
            """
            SELECT pii.po_detail, pii.parent, pii.qty, pii.rate, pii.amount,
                   pii.custom_tax_rate, pii.custom_tax_amount,
                   pii.custom_gross_rate, pii.custom_gross_amount
            FROM `tabPurchase Invoice Item` pii
            INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
            WHERE pii.po_detail IN %(po_details)s
              AND (pi.docstatus = 1 OR pi.name = %(cur_name)s)
              AND (pi.is_return = 0 OR pi.update_billed_amount_in_purchase_order = 1)
            """,
            {"po_details": tuple(tax_inclusive_po_details), "cur_name": self.name or ""},
            as_dict=True,
        )
        if cint(self.docstatus) != 1:
            pii_rows = [r for r in pii_rows if r.parent != self.name]

        totals_by_po_detail = {name: 0.0 for name in tax_inclusive_po_details}
        for pii in pii_rows:
            poi = poi_rows.get(pii.po_detail)
            billed = self._resolve_effective_billed_amt(
                pii,
                0.0,
                poi.rate if poi else None,
                poi.amount if poi else None,
            )
            totals_by_po_detail[pii.po_detail] += billed

        changed = False
        for po_detail, total_billed in totals_by_po_detail.items():
            frappe.db.set_value(
                "Purchase Order Item",
                po_detail,
                "billed_amt",
                total_billed,
                update_modified=update_modified,
            )
            changed = True

        if changed:
            self._update_percent_field_in_targets(self.status_updater[0], update_modified)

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


def reconcile_po_billed_amt_on_prs(po_details: list[str], pr_doc=None, update_modified: bool = True) -> list[str]:
    """Align PR.billed_amt when tax-inclusive PRs are billed via PO-level tax-separated Purchase Invoices."""
    po_detail_names = sorted({str(x).strip() for x in (po_details or []) if str(x or "").strip()})
    if not po_detail_names:
        return []

    pr_details = frappe.db.sql(
        """
        SELECT pri.name, pri.parent, pri.qty, pri.amount, pri.rate, pri.billed_amt,
               pri.purchase_order_item, COALESCE(pr.total_taxes_and_charges, 0) AS pr_total_taxes
        FROM `tabPurchase Receipt Item` pri
        INNER JOIN `tabPurchase Receipt` pr ON pr.name = pri.parent
        WHERE pri.purchase_order_item IN %(po_details)s
          AND pr.docstatus = 1
          AND pr.is_return = 0
        ORDER BY TIMESTAMP(pr.posting_date, pr.posting_time) ASC, pr.name ASC, pri.idx ASC
        """,
        {"po_details": tuple(po_detail_names)},
        as_dict=True,
    )
    if not pr_details:
        return []

    if not any(flt(r.pr_total_taxes) <= 0.0001 for r in pr_details):
        return []

    po_pii_rows = frappe.db.sql(
        """
        SELECT pii.name, pii.po_detail, pii.qty, pii.rate, pii.amount,
               pii.custom_tax_rate, pii.custom_tax_amount,
               pii.custom_gross_rate, pii.custom_gross_amount
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        WHERE pii.po_detail IN %(po_details)s
          AND pi.docstatus = 1
          AND COALESCE(pii.pr_detail, '') = ''
          AND pi.update_stock = 0
          AND (pi.is_return = 0 OR pi.update_billed_amount_in_purchase_order = 1)
        ORDER BY pi.posting_date ASC, pi.name ASC, pii.idx ASC
        """,
        {"po_details": tuple(po_detail_names)},
        as_dict=True,
    )
    if not po_pii_rows or not any(
        flt(r.custom_tax_rate) > 0 or flt(r.custom_tax_amount) > 0 for r in po_pii_rows
    ):
        return []

    from erpnext.accounts.doctype.purchase_invoice.purchase_invoice import (
        set_qty_and_amount_net_of_returns,
    )
    from erpnext.stock.doctype.purchase_receipt.purchase_receipt import (
        update_billing_percentage,
    )

    set_qty_and_amount_net_of_returns(pr_details)
    pri_names = [row.name for row in pr_details]
    pr_row_map = {row.name: row for row in pr_details}
    direct_pii_rows = frappe.db.sql(
        """
        SELECT pii.pr_detail, pii.qty, pii.rate, pii.amount,
               pii.custom_tax_rate, pii.custom_tax_amount,
               pii.custom_gross_rate, pii.custom_gross_amount
        FROM `tabPurchase Invoice Item` pii
        INNER JOIN `tabPurchase Invoice` pi ON pi.name = pii.parent
        WHERE pii.pr_detail IN %(pri_names)s
          AND pi.docstatus = 1
        """,
        {"pri_names": tuple(pri_names)},
        as_dict=True,
    )
    direct_billed_map: dict[str, float] = {}
    for pii in direct_pii_rows:
        pri = pr_row_map.get(pii.pr_detail)
        eff = AshanPurchaseInvoice._resolve_effective_billed_amt(
            pii,
            flt(pri.pr_total_taxes) if pri else 0.0,
            pri.rate if pri else None,
            pri.amount if pri else None,
        )
        direct_billed_map[pii.pr_detail] = direct_billed_map.get(pii.pr_detail, 0.0) + eff

    po_pool: dict[str, list] = {}
    for r in po_pii_rows:
        r._rem_factor = 1.0
        po_pool.setdefault(r.po_detail, []).append(r)

    updated_prs: list[str] = []
    for pri in pr_details:
        direct_billed = flt(direct_billed_map.get(pri.name, 0.0))
        new_billed = direct_billed
        pool_rows = po_pool.get(pri.purchase_order_item, [])
        if pool_rows and direct_billed < flt(pri.net_amount):
            rem_qty_sum = sum(flt(r.qty) * r._rem_factor for r in pool_rows if r._rem_factor > 1e-9)
            eff_amt_sum = sum(
                AshanPurchaseInvoice._resolve_effective_billed_amt(
                    r, flt(pri.pr_total_taxes), pri.rate, pri.amount
                ) * r._rem_factor
                for r in pool_rows
                if r._rem_factor > 1e-9
            )
            if eff_amt_sum > 0.0001:
                if not direct_billed and rem_qty_sum > flt(pri.net_qty) > 0:
                    add_amt = flt(eff_amt_sum * flt(pri.net_qty)) / flt(rem_qty_sum)
                    consume_ratio = min(1.0, flt(pri.net_qty) / flt(rem_qty_sum))
                else:
                    pending_to_bill = flt(pri.net_amount) - direct_billed
                    add_amt = min(pending_to_bill, eff_amt_sum)
                    consume_ratio = min(1.0, add_amt / eff_amt_sum)
                new_billed += add_amt
                for r in pool_rows:
                    r._rem_factor = max(0.0, r._rem_factor * (1.0 - consume_ratio))

        if abs(flt(pri.billed_amt) - flt(new_billed)) > 0.005:
            new_billed_val = flt(new_billed, frappe.get_precision("Purchase Receipt Item", "billed_amt") or 2)
            if pr_doc and pri.parent == pr_doc.name:
                target_row = next((it for it in pr_doc.items if it.name == pri.name), None)
                if target_row:
                    target_row.db_set("billed_amt", new_billed_val, update_modified=update_modified)
            else:
                frappe.db.set_value(
                    "Purchase Receipt Item",
                    pri.name,
                    "billed_amt",
                    new_billed_val,
                    update_modified=update_modified,
                )
            updated_prs.append(pri.parent)

    adjust_incoming_rate = frappe.db.get_single_value(
        "Buying Settings", "set_landed_cost_based_on_purchase_invoice_rate"
    )
    for pr_name in set(updated_prs):
        target_pr = pr_doc if (pr_doc and pr_name == pr_doc.name) else frappe.get_lazy_doc("Purchase Receipt", pr_name)
        update_billing_percentage(
            target_pr, update_modified=update_modified, adjust_incoming_rate=adjust_incoming_rate
        )

    return sorted(set(updated_prs))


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
            # 发票类型一律来自权威快照（税局发票 > 采购发票类型 > 发票号码），
            # 绝不用「普通发票」这类默认值把无票发票伪装成有票。
            "custom_invoice_type": snapshot.get("invoice_type") or "",
            "invoice_type": snapshot.get("invoice_type") or "",
            "invoice_group": snapshot.get("invoice_group") or "",
            "effective_fund_rail": snapshot.get("effective_fund_rail") or "",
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

    def _is_vat_tax_row(t, target_vat_acc):
        return bool(
            (target_vat_acc and t.account_head == target_vat_acc)
            or "进项" in (t.description or "")
            or "VAT" in (t.description or "")
        )

    def _assign_item_amounts(it, net_r, net_a, gross_r, gross_a, tax_a):
        it.custom_gross_rate = gross_r
        it.custom_gross_amount = gross_a
        it.rate = net_r
        it.base_rate = to_base(net_r, 9)
        it.amount = net_a
        it.base_amount = to_base(net_a, 2)
        it.net_rate = net_r
        it.net_amount = net_a
        it.base_net_rate = to_base(net_r, 9)
        it.base_net_amount = to_base(net_a, 2)
        it.custom_tax_amount = tax_a

    for item in doc.items:
        qty = flt(item.qty) or 1.0
        has_explicit_tax_rate = item.custom_tax_rate is not None and item.custom_tax_rate != ""
        tax_rate = 0.0 if is_no_invoice else (flt(item.custom_tax_rate) if has_explicit_tax_rate else 13.0)
        item.custom_tax_rate = tax_rate

        pres_net = flt(item.amount, 2)
        pres_tax = flt(item.custom_tax_amount, 2)
        pres_gross = flt(item.custom_gross_amount, 2)
        has_pres_tax = item.custom_tax_amount is not None and item.custom_tax_amount != ""
        tax_matches_rate = (
            abs(pres_tax) <= 0.01
            if tax_rate == 0.0
            else abs(pres_tax - flt(pres_net * (tax_rate / 100.0), 2)) <= 0.05
        )

        # 0. 调用方显式传入对齐的净额/税额/价税合计三元组（保留税票尾差微调，不丢失 0% 或 9 位单价精度）
        if (
            pres_net > 0
            and has_pres_tax
            and pres_gross > 0
            and abs((pres_net + pres_tax) - pres_gross) <= 0.02
            and (not is_no_invoice or pres_tax == 0)
            and tax_matches_rate
        ):
            net_amount = pres_net
            tax_amount = flt(pres_gross - net_amount, 2)
            gross_amount = pres_gross
            net_rate = (
                flt(item.rate, 9)
                if flt(item.rate) > 0 and abs(flt(qty * flt(item.rate), 2) - net_amount) <= 0.02
                else flt(net_amount / qty, 9)
            )
            gross_rate = (
                flt(item.custom_gross_rate, 9)
                if flt(item.custom_gross_rate) > 0
                and abs(flt(qty * flt(item.custom_gross_rate), 2) - gross_amount) <= 0.02
                else flt(gross_amount / qty, 9)
            )
            _assign_item_amounts(item, net_rate, net_amount, gross_rate, gross_amount, tax_amount)

        # 1. 录入了价税合计 (custom_gross_amount)
        elif flt(item.custom_gross_amount) > 0 and (
            not flt(item.custom_gross_rate)
            or abs(flt(item.custom_gross_amount, 2) - flt(qty * flt(item.custom_gross_rate), 2)) > 0.01
        ):
            gross_amount = flt(item.custom_gross_amount, 2)
            gross_rate = flt(gross_amount / qty, 9)
            if (
                not is_no_invoice
                and pres_net > 0
                and pres_tax > 0
                and abs((pres_net + pres_tax) - gross_amount) <= 0.02
                and (not has_explicit_tax_rate or tax_rate > 0)
                and (not has_explicit_tax_rate or tax_matches_rate)
            ):
                net_amount = pres_net
                tax_amount = flt(gross_amount - net_amount, 2)
                if tax_rate <= 0 and net_amount > 0 and tax_amount > 0:
                    tax_rate = flt(tax_amount / net_amount * 100.0, 2)
                    item.custom_tax_rate = tax_rate
            else:
                net_amount = flt(gross_amount / (1.0 + tax_rate / 100.0), 2) if tax_rate > 0 else gross_amount
                tax_amount = flt(gross_amount - net_amount, 2)
            net_rate = flt(net_amount / qty, 9)
            _assign_item_amounts(item, net_rate, net_amount, gross_rate, gross_amount, tax_amount)

        # 2. 录入了含税单价 (custom_gross_rate)
        elif flt(item.custom_gross_rate) > 0:
            gross_rate = flt(item.custom_gross_rate, 9)
            gross_amount = flt(qty * gross_rate, 2)
            net_amount = flt(gross_amount / (1.0 + tax_rate / 100.0), 2) if tax_rate > 0 else gross_amount
            net_rate = flt(net_amount / qty, 9)
            tax_amount = flt(gross_amount - net_amount, 2)
            _assign_item_amounts(item, net_rate, net_amount, gross_rate, gross_amount, tax_amount)

        # 3. 录入了不含税单价 (rate)
        elif flt(item.rate) > 0:
            net_rate = flt(item.rate, 9)
            net_amount = flt(qty * net_rate, 2)
            if not is_no_invoice and not has_explicit_tax_rate and pres_tax > 0 and net_amount > 0:
                tax_amount = pres_tax
                tax_rate = flt(tax_amount / net_amount * 100.0, 2)
                item.custom_tax_rate = tax_rate
            else:
                tax_amount = flt(net_amount * (tax_rate / 100.0), 2)
            gross_amount = flt(net_amount + tax_amount, 2)
            gross_rate = flt(gross_amount / qty, 9)
            _assign_item_amounts(item, net_rate, net_amount, gross_rate, gross_amount, tax_amount)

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
        kept_taxes = []
        has_vat = False
        for t in doc.taxes or []:
            if _is_vat_tax_row(t, vat_acc):
                if has_vat:
                    continue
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
            kept_taxes.append(t)

        if len(kept_taxes) != len(doc.taxes or []):
            doc.set("taxes", kept_taxes)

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
    elif total_tax <= 0 and (doc.taxes or []):
        kept_taxes = [t for t in (doc.taxes or []) if not _is_vat_tax_row(t, vat_acc)]
        if len(kept_taxes) != len(doc.taxes or []):
            doc.set("taxes", kept_taxes)
    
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
