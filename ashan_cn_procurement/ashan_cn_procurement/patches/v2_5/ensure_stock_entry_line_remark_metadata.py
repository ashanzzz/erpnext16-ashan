# -*- coding: utf-8 -*-
"""Ensure Stock Entry Detail custom_line_remark exists and backfill MR provenance/remarks."""

import frappe

from ashan_cn_procurement.setup import setup_procurement_line_remark_metadata


def execute():
    """Create Stock Entry Detail.custom_line_remark and backfill MR provenance and remarks."""
    setup_procurement_line_remark_metadata()

    if not frappe.db.table_exists("Stock Entry Detail"):
        return

    if frappe.db.table_exists("Purchase Receipt Item"):
        frappe.db.sql(
            """
            UPDATE `tabStock Entry Detail` sed
            INNER JOIN `tabStock Entry` se ON se.name = sed.parent
            INNER JOIN `tabPurchase Receipt Item` pri
                ON pri.parent = se.purchase_receipt_no
                AND pri.item_code = sed.item_code
            SET
                sed.material_request = COALESCE(NULLIF(sed.material_request, ''), pri.material_request),
                sed.material_request_item = COALESCE(NULLIF(sed.material_request_item, ''), pri.material_request_item),
                sed.po_detail = COALESCE(NULLIF(sed.po_detail, ''), pri.purchase_order_item)
            WHERE COALESCE(se.purchase_receipt_no, '') != ''
              AND (
                  COALESCE(sed.material_request, '') = ''
                  OR COALESCE(sed.material_request_item, '') = ''
                  OR COALESCE(sed.po_detail, '') = ''
              )
              AND (
                  COALESCE(pri.material_request, '') != ''
                  OR COALESCE(pri.material_request_item, '') != ''
                  OR COALESCE(pri.purchase_order_item, '') != ''
              )
            """
        )

    if frappe.db.table_exists("Purchase Order Item"):
        frappe.db.sql(
            """
            UPDATE `tabStock Entry Detail` sed
            INNER JOIN `tabPurchase Order Item` poi ON poi.name = sed.po_detail
            SET
                sed.material_request = COALESCE(NULLIF(sed.material_request, ''), poi.material_request),
                sed.material_request_item = COALESCE(NULLIF(sed.material_request_item, ''), poi.material_request_item)
            WHERE COALESCE(sed.po_detail, '') != ''
              AND (COALESCE(sed.material_request, '') = '' OR COALESCE(sed.material_request_item, '') = '')
              AND (COALESCE(poi.material_request, '') != '' OR COALESCE(poi.material_request_item, '') != '')
            """
        )

    meta = frappe.get_meta("Stock Entry Detail")
    if meta.has_field("custom_line_remark") and frappe.db.table_exists("Material Request Item"):
        frappe.db.sql(
            """
            UPDATE `tabStock Entry Detail` sed
            INNER JOIN `tabMaterial Request Item` mri ON mri.name = sed.material_request_item
            SET sed.custom_line_remark = mri.custom_line_remark
            WHERE COALESCE(TRIM(sed.custom_line_remark), '') = ''
              AND COALESCE(TRIM(mri.custom_line_remark), '') != ''
            """
        )

    frappe.clear_cache()
