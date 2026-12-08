# -*- coding: utf-8 -*-
"""Ensure line remark metadata exists and backfill missing MR provenance on PR/PI items."""

import frappe

from ashan_cn_procurement.setup import setup_procurement_line_remark_metadata


def execute():
    """Install/update Custom Field metadata and backfill MR provenance onto PR and PI items."""
    setup_procurement_line_remark_metadata()

    if frappe.db.table_exists("Purchase Receipt Item") and frappe.db.table_exists("Purchase Order Item"):
        frappe.db.sql(
            """
            UPDATE `tabPurchase Receipt Item` pri
            INNER JOIN `tabPurchase Order Item` poi ON poi.name = pri.purchase_order_item
            SET
                pri.material_request = COALESCE(NULLIF(pri.material_request, ''), poi.material_request),
                pri.material_request_item = COALESCE(NULLIF(pri.material_request_item, ''), poi.material_request_item)
            WHERE (COALESCE(pri.material_request, '') = '' OR COALESCE(pri.material_request_item, '') = '')
              AND (COALESCE(poi.material_request, '') != '' OR COALESCE(poi.material_request_item, '') != '')
            """
        )

    if frappe.db.table_exists("Purchase Invoice Item"):
        if frappe.db.table_exists("Purchase Receipt Item"):
            frappe.db.sql(
                """
                UPDATE `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Receipt Item` pri ON pri.name = pii.pr_detail
                SET
                    pii.material_request = COALESCE(NULLIF(pii.material_request, ''), pri.material_request),
                    pii.material_request_item = COALESCE(NULLIF(pii.material_request_item, ''), pri.material_request_item)
                WHERE (COALESCE(pii.material_request, '') = '' OR COALESCE(pii.material_request_item, '') = '')
                  AND (COALESCE(pri.material_request, '') != '' OR COALESCE(pri.material_request_item, '') != '')
                """
            )
        if frappe.db.table_exists("Purchase Order Item"):
            frappe.db.sql(
                """
                UPDATE `tabPurchase Invoice Item` pii
                INNER JOIN `tabPurchase Order Item` poi ON poi.name = pii.po_detail
                SET
                    pii.material_request = COALESCE(NULLIF(pii.material_request, ''), poi.material_request),
                    pii.material_request_item = COALESCE(NULLIF(pii.material_request_item, ''), poi.material_request_item)
                WHERE (COALESCE(pii.material_request, '') = '' OR COALESCE(pii.material_request_item, '') = '')
                  AND (COALESCE(poi.material_request, '') != '' OR COALESCE(poi.material_request_item, '') != '')
                """
            )

    if frappe.db.table_exists("Material Request Item"):
        for doctype in ("Purchase Order Item", "Purchase Receipt Item", "Purchase Invoice Item"):
            if not frappe.db.table_exists(doctype):
                continue
            meta = frappe.get_meta(doctype)
            if not meta.has_field("custom_line_remark"):
                continue
            frappe.db.sql(
                f"""
                UPDATE `tab{doctype}` child
                INNER JOIN `tabMaterial Request Item` mri ON mri.name = child.material_request_item
                SET child.custom_line_remark = mri.custom_line_remark
                WHERE COALESCE(TRIM(child.custom_line_remark), '') = ''
                  AND COALESCE(TRIM(mri.custom_line_remark), '') != ''
                """
            )

    frappe.clear_cache()
