# -*- coding: utf-8 -*-
# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Idempotently migrate Restricted Access Groups to 14-flag permissions & split restricted-doc fields."""

from __future__ import annotations

import json

import frappe

from ashan_cn_procurement.services.authorization_service import (
    _parse_page_permissions_json,
    resync_all_active_permission_groups,
)
from ashan_cn_procurement.setup import setup_stock_restricted_custom_fields


def execute() -> None:
    """Reload schema, backfill 14-flag JSON & split confidential flags, and resync Custom DocPerms."""
    frappe.reload_doc("ashan_cn_procurement", "doctype", "restricted_access_group")
    frappe.reload_doc("ashan_cn_procurement", "doctype", "restricted_access_group_user")
    setup_stock_restricted_custom_fields()

    if frappe.db.table_exists("Restricted Access Group"):
        names = frappe.get_all("Restricted Access Group", pluck="name")
        for gname in names:
            doc = frappe.get_doc("Restricted Access Group", gname)
            changed = False

            legacy_conf = int(doc.get("allow_confidential") or 0)
            if (
                legacy_conf == 1
                and int(doc.get("allow_confidential_staff") or 0) == 0
                and int(doc.get("allow_confidential_manager") or 0) == 0
            ):
                doc.allow_confidential_staff = 1
                doc.allow_confidential_manager = 1
                changed = True

            normalized_perms = _parse_page_permissions_json(doc.get("page_permissions_json"))
            new_json = json.dumps(normalized_perms, ensure_ascii=False, sort_keys=True)
            if new_json != (doc.get("page_permissions_json") or ""):
                doc.page_permissions_json = new_json
                changed = True

            if changed:
                doc.save()

    resync_all_active_permission_groups()
    frappe.clear_cache()
