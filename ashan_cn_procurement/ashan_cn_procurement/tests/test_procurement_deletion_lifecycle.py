"""Tests for permission-driven physical deletion, downstream blocking, audit logging, and overview auth guards."""

from __future__ import annotations

import json
from types import SimpleNamespace
import unittest
from unittest.mock import MagicMock, patch

import frappe
from ashan_cn_procurement.overrides import document_lifecycle
from ashan_cn_procurement.services import (
    procurement_flow_overview_service as pfos,
    procurement_picker_service as pps,
)


class _DummyDoc:
    def __init__(self, **kwargs):
        self.__dict__.update(kwargs)
        self.flags = SimpleNamespace()
        self.comments = []

    def get(self, key, default=None):
        return self.__dict__.get(key, default)

    def add_comment(self, comment_type, text):
        self.comments.append((comment_type, text))


class TestProcurementDeletionLifecycle(unittest.TestCase):
    def test_draft_deletion_bypasses_submitted_guard(self):
        doc = _DummyDoc(doctype="Material Request", name="MR-DRAFT-1", docstatus=0, company="C1")
        with patch.object(document_lifecycle, "record_document_deletion_audit") as mock_audit:
            document_lifecycle.prevent_submitted_or_cancelled_doc_deletion(doc)
        mock_audit.assert_not_called()

    def test_submitted_deletion_blocked_without_delete_permission(self):
        doc = _DummyDoc(doctype="Material Request", name="MR-SUB-1", docstatus=1, company="C1")
        with (
            patch.object(document_lifecycle.frappe, "session", SimpleNamespace(user="staff@example.com")),
            patch.object(document_lifecycle.frappe, "has_permission", return_value=False),
        ):
            with self.assertRaises(frappe.PermissionError):
                document_lifecycle.prevent_submitted_or_cancelled_doc_deletion(doc)

    def test_submitted_deletion_blocked_when_downstream_links_exist(self):
        doc = _DummyDoc(doctype="Material Request", name="MR-SUB-2", docstatus=1, company="C1")
        with (
            patch.object(document_lifecycle.frappe, "session", SimpleNamespace(user="buyer@example.com")),
            patch.object(document_lifecycle.frappe, "has_permission", return_value=True),
            patch.object(
                document_lifecycle,
                "find_active_downstream_links",
                return_value=["采购订单: PO-0001"],
            ),
        ):
            with self.assertRaises(frappe.ValidationError):
                document_lifecycle.prevent_submitted_or_cancelled_doc_deletion(doc)

    def test_submitted_deletion_allowed_with_delete_perm_and_writes_audit_log(self):
        doc = _DummyDoc(
            doctype="Purchase Order",
            name="PO-SUB-3",
            docstatus=2,
            company="天津祺富机械加工有限公司",
            owner="buyer@example.com",
            posting_date="2026-12-29",
            supplier="测试供应商",
            grand_total=1280.50,
            title="测试删单",
        )
        inserted_payloads = []

        def fake_get_doc(*args, **kwargs):
            if len(args) == 1 and isinstance(args[0], dict):
                inserted_payloads.append(args[0])
                return MagicMock()
            return SimpleNamespace(time_zone="Asia/Shanghai")

        with (
            patch.object(document_lifecycle.frappe, "session", SimpleNamespace(user="buyer@example.com")),
            patch.object(document_lifecycle.frappe, "has_permission", return_value=True),
            patch.object(document_lifecycle, "find_active_downstream_links", return_value=[]),
            patch.object(document_lifecycle, "now_datetime", return_value="2026-12-29 21:30:00"),
            patch.object(document_lifecycle.frappe.db, "exists", return_value=True),
            patch.object(document_lifecycle.frappe, "get_doc", side_effect=fake_get_doc),
        ):
            document_lifecycle.prevent_submitted_or_cancelled_doc_deletion(doc)

        self.assertEqual(len(inserted_payloads), 1)
        log_row = inserted_payloads[0]
        self.assertEqual(log_row["doctype"], "Ashan Doc Map Log")
        self.assertEqual(log_row["doc_key"], "DEL:Purchase Order:PO-SUB-3")
        self.assertEqual(log_row["target_doctype"], "Purchase Order")
        self.assertEqual(log_row["v16_name"], "PO-SUB-3")
        self.assertEqual(log_row["action"], "Remove")
        self.assertEqual(log_row["actor"], "buyer@example.com")
        detail = json.loads(log_row["detail"])
        self.assertEqual(detail["company"], "天津祺富机械加工有限公司")
        self.assertEqual(detail["amount"], 1280.5)

    def test_delete_procurement_document_blocks_downstream_even_with_cascade_arg(self):
        preview_stub = {
            "target_doc": {"doctype": "Material Request", "doctype_label": "采购申请单", "name": "MR-1", "docstatus": 1},
            "has_downstream": True,
            "cascade_count": 2,
            "cascade_list": [
                {"doctype": "Purchase Order", "doctype_label": "采购订单", "name": "PO-1"},
                {"doctype": "Material Request", "doctype_label": "采购申请单", "name": "MR-1"},
            ],
            "can_delete": True,
            "missing_permissions": [],
        }
        with patch.object(pps, "preview_document_cascade_deletion", return_value=preview_stub):
            with self.assertRaises(frappe.ValidationError):
                pps.delete_procurement_document("Material Request", "MR-1", cascade=1)

    def test_delete_procurement_document_allows_non_manager_with_delete_permission(self):
        preview_stub = {
            "target_doc": {"doctype": "Material Request", "doctype_label": "采购申请单", "name": "MR-2", "docstatus": 1},
            "has_downstream": False,
            "cascade_count": 1,
            "cascade_list": [
                {"doctype": "Material Request", "doctype_label": "采购申请单", "name": "MR-2"},
            ],
            "can_delete": True,
            "missing_permissions": [],
        }
        mr_doc = _DummyDoc(doctype="Material Request", name="MR-2", docstatus=1, company="C1")
        mr_doc.cancel = MagicMock()

        with (
            patch.object(pps, "preview_document_cascade_deletion", return_value=preview_stub),
            patch.object(pps.frappe, "get_doc", return_value=mr_doc),
            patch.object(pps.frappe, "has_permission", side_effect=lambda dt, ptype, doc=None: ptype == "delete"),
            patch.object(pps.frappe, "delete_doc") as mock_delete,
        ):
            res = pps.delete_procurement_document("Material Request", "MR-2", cascade=0)

        self.assertTrue(res["success"])
        self.assertEqual(res["deleted_count"], 1)
        self.assertTrue(mr_doc.flags.ignore_permissions)
        mr_doc.cancel.assert_called_once()
        mock_delete.assert_called_once_with("Material Request", "MR-2", ignore_permissions=False)

    def test_overview_endpoints_reject_guest_caller(self):
        with patch.object(pfos.frappe, "session", SimpleNamespace(user="Guest")):
            with self.assertRaises(frappe.PermissionError):
                pfos.get_procurement_flow_overview()
            with self.assertRaises(frappe.PermissionError):
                pfos.get_procurement_flow_node_records("mr")
