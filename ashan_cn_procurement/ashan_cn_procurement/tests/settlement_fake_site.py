"""Minimal in-memory Frappe stand-in for executable settlement tests.

The settlement owner lives in ``reimbursement/service.py`` and the picker entry
points in ``services/*_picker_service.py``. Those modules import ``frappe`` (and
the app's own service modules) at import time, so the tests install a fake
``frappe`` package before importing them.

The fake database is a plain in-memory model and ``db.sql`` dispatches on the
table a query actually reads — not on incidental query text — so the tests
assert *behaviour* (amounts, decisions, raised errors) rather than source
spelling. No ERPNext site, document, invoice or payment is touched.
"""

from __future__ import annotations

import contextlib
import copy
import importlib
import sys
import types
from typing import Any
from unittest.mock import patch


class FakeFrappeError(Exception):
    """Stand-in for ``frappe.ValidationError`` raised through ``frappe.throw``."""


class FakePermissionError(Exception):
    pass


class FakeQueryDeadlockError(Exception):
    pass


class Row(dict):
    """``frappe._dict``-like row: dict access plus attribute access."""

    def __getattr__(self, item):
        try:
            return self[item]
        except KeyError as exc:  # pragma: no cover - mirrors frappe._dict
            raise AttributeError(item) from exc

    def __setattr__(self, key, value):
        self[key] = value


def _flt(value, precision=None):
    try:
        parsed = float(value or 0)
    except (TypeError, ValueError):
        parsed = 0.0
    return round(parsed, precision) if precision is not None else parsed


def _cint(value):
    try:
        return int(float(value or 0))
    except (TypeError, ValueError):
        return 0


class FakeMeta:
    def __init__(self, fields):
        self._fields = set(fields)

    def has_field(self, fieldname):
        return fieldname in self._fields


class FakeDoc(Row):
    """Tiny document object: attribute access, ``add_comment``, ``save``/``insert``."""

    def __init__(self, site, doctype, values=None):
        super().__init__(values or {})
        self.site = site
        self.doctype = doctype
        self.saved = 0
        self.inserted = 0

    @property
    def name(self):
        return self.get("name")

    def add_comment(self, comment_type, text, *args, **kwargs):
        self.site.comments.append(
            {
                "reference_doctype": self.doctype,
                "reference_name": self.get("name"),
                "comment_type": comment_type,
                "content": text,
            }
        )

    def save(self, *args, **kwargs):
        self.saved += 1

    def insert(self, *args, **kwargs):
        self.inserted += 1

    def check_permission(self, *args, **kwargs):
        return True


class FakeDB:
    def __init__(self, site):
        self.site = site
        self.rollbacks = 0
        self.set_values = []

    # -- helpers ---------------------------------------------------------
    def table_exists(self, doctype_or_table):
        return doctype_or_table in self.site.existing_tables

    def exists(self, doctype, name=None):
        if doctype == "DocType":
            return (name or "") in self.site.existing_tables
        if name is None:
            return doctype in self.site.existing_tables
        table = self.site.table_for(doctype)
        return (name or "") in table

    def get_value(self, doctype, filters, fieldname="name", as_dict=False):
        rows = self.site.filter_rows(doctype, filters)
        if not rows:
            return None
        row = rows[0]
        if isinstance(fieldname, str):
            return row.get(fieldname)
        payload = {field: row.get(field) for field in fieldname}
        return Row(payload) if as_dict else [payload.get(field) for field in fieldname]

    def set_value(self, doctype, name, values, update_modified=True, **kwargs):
        payload = values if isinstance(values, dict) else {values: kwargs.get("value")}
        self.set_values.append((doctype, name, dict(payload)))
        table = self.site.table_for(doctype)
        if name in table:
            table[name].update(payload)
        return True

    def rollback(self):
        self.rollbacks += 1
        self.site.reset_read_view()

    def sql(self, query, params=None, as_dict=False, **kwargs):
        sql = " ".join(str(query).split())
        self.site.sql_calls.append(sql)
        is_locking = "FOR UPDATE" in sql.upper()
        if is_locking:
            self.site.locking_reads.append(sql)
        else:
            self.site.begin_read_view()
        # A locking read returns the latest committed rows; a plain read is
        # served from the transaction read view.
        self.site._live_read = is_locking
        try:
            return self._dispatch(sql, params)
        finally:
            self.site._live_read = False

    def _dispatch(self, sql, params):
        if "`tabReimbursement Invoice Item`" in sql and "JOIN" in sql.upper():
            return self.site.claim_rows(params)
        if "`tabReimbursement Invoice Item`" in sql:
            return self.site.claim_lock_rows(params)
        if "`tabPayment Entry Reference`" in sql:
            return self.site.payment_reference_rows(params)
        if "`tabPurchase Invoice Item`" in sql:
            return self.site.purchase_invoice_item_rows(params)
        if "`tabPurchase Invoice`" in sql:
            return self.site.purchase_invoice_rows(params)
        if "`tabUser`" in sql:
            return self.site.user_rows(params)
        raise AssertionError(f"fake site does not model this query: {sql[:160]}")


class FakeSite:
    """In-memory business data for the settlement services."""

    def __init__(self):
        self.purchase_invoices = {}
        self.purchase_invoice_items = {}
        self.reimbursement_requests = {}
        self.reimbursement_items = []
        self.tax_invoices = {}
        self.payment_entries = {}
        self.payment_entry_references = []
        self.reservations = {}
        self.comments = []
        self.logged_errors = []
        self.sql_calls = []
        self.locking_reads = []
        self.existing_tables = {
            "Purchase Invoice",
            "Purchase Invoice Item",
            "Reimbursement Request",
            "Reimbursement Invoice Item",
            "Reimbursement Source Reservation",
            "Tax Invoice",
            "Payment Entry",
            "Payment Entry Reference",
            "Comment",
        }
        self.meta_fields = {
            "Purchase Invoice": {"custom_invoice_type", "custom_biz_mode"},
            "Reimbursement Request": {"custom_biz_mode", "reimbursement_payee"},
            "Reimbursement Invoice Item": {"custom_line_remark"},
        }
        # REPEATABLE READ model: captured by the first plain read inside
        # ``snapshot_isolation()``, bypassed by every locking read.
        self.read_view = None
        self._isolation = False
        self._live_read = False
        self.db = FakeDB(self)

    # -- data helpers ----------------------------------------------------
    def add_purchase_invoice(
        self,
        name,
        *,
        company="祺富",
        supplier="供应商A",
        bill_no="12345678",
        bill_date="2026-12-01",
        posting_date="2026-12-01",
        grand_total=1000.0,
        outstanding_amount=1000.0,
        docstatus=1,
        custom_invoice_type="专用发票",
        custom_biz_mode="",
    ):
        self.purchase_invoices[name] = {
            "name": name,
            "company": company,
            "supplier": supplier,
            "bill_no": bill_no,
            "bill_date": bill_date,
            "posting_date": posting_date,
            "grand_total": grand_total,
            "outstanding_amount": outstanding_amount,
            "docstatus": docstatus,
            "custom_invoice_type": custom_invoice_type,
            "custom_biz_mode": custom_biz_mode,
        }

    def add_reimbursement_request(
        self,
        name,
        *,
        company="祺富",
        docstatus=1,
        posting_date="2026-12-01",
        owner="tester@example.com",
        title="整算单",
        total_amount=100.0,
        outstanding_amount=100.0,
        paid_amount=0.0,
        payment_status="未付款",
        custom_biz_mode="报销",
    ):
        self.reimbursement_requests[name] = {
            "name": name,
            "company": company,
            "docstatus": docstatus,
            "posting_date": posting_date,
            "owner": owner,
            "title": title,
            "total_amount": total_amount,
            "outstanding_amount": outstanding_amount,
            "paid_amount": paid_amount,
            "payment_status": payment_status,
            "custom_biz_mode": custom_biz_mode,
        }

    def add_claim(self, rr_name, pi_name, amount, *, item_name=None, invoice_no=None, idx=1):
        self.reimbursement_items.append(
            {
                "parent": rr_name,
                "source_pi": pi_name,
                "source_pi_item": item_name,
                "invoice_no": invoice_no or (self.purchase_invoices.get(pi_name) or {}).get("bill_no", ""),
                "amount": amount,
                "idx": idx,
            }
        )

    def add_payment(self, pe_name, pi_name, amount, *, docstatus=1, posting_date="2026-12-05"):
        self.payment_entries[pe_name] = {
            "name": pe_name,
            "docstatus": docstatus,
            "posting_date": posting_date,
            "paid_amount": amount,
        }
        self.payment_entry_references.append(
            {
                "parent": pe_name,
                "reference_doctype": "Purchase Invoice",
                "reference_name": pi_name,
                "allocated_amount": amount,
            }
        )

    _TABLE_ATTRS = {
        "Purchase Invoice": "purchase_invoices",
        "Purchase Invoice Item": "purchase_invoice_items",
        "Tax Invoice": "tax_invoices",
        "Reimbursement Request": "reimbursement_requests",
        "Reimbursement Invoice Item": "reimbursement_items",
        "Reimbursement Source Reservation": "reservations",
        "Payment Entry": "payment_entries",
        "Payment Entry Reference": "payment_entry_references",
    }

    def table_for(self, doctype):
        """Live table, i.e. the writer side of the fake site."""
        attr = self._TABLE_ATTRS.get(doctype)
        return getattr(self, attr) if attr else {}

    # -- REPEATABLE READ model -------------------------------------------
    @contextlib.contextmanager
    def snapshot_isolation(self):
        """Model one MariaDB ``REPEATABLE READ`` transaction.

        The read view is captured by the first plain (non-locking) read and never
        refreshed afterwards, while ``FOR UPDATE`` reads always return the latest
        committed rows. That is exactly the trap that made "lock the invoice, then
        SELECT the occupancy" unsound: data committed by another transaction in
        between is invisible to the plain read. Writes made by the test inside the
        block stand in for a competing transaction committing.
        """
        previous = (self.read_view, self._isolation)
        self.read_view = None
        self._isolation = True
        try:
            yield self
        finally:
            self.read_view, self._isolation = previous

    def begin_read_view(self):
        """Freeze the read view on the first plain read of the transaction."""
        if self._isolation and self.read_view is None:
            self.read_view = {
                attr: copy.deepcopy(getattr(self, attr))
                for attr in set(self._TABLE_ATTRS.values())
            }

    def reset_read_view(self):
        self.read_view = None

    def _data(self, attr):
        if self._live_read:
            return getattr(self, attr)
        if self.read_view is not None and attr in self.read_view:
            return self.read_view[attr]
        return getattr(self, attr)

    def read_table_for(self, doctype):
        """Table as the current read view sees it (plain reads)."""
        attr = self._TABLE_ATTRS.get(doctype)
        return self._data(attr) if attr else {}

    def filter_rows(self, doctype, filters):
        rows = list(self.read_table_for(doctype).values())
        if not isinstance(filters, dict):
            return rows
        for field, condition in filters.items():
            if isinstance(condition, (list, tuple)) and len(condition) == 2 and isinstance(condition[0], str):
                operator, value = condition
                if operator == "in":
                    allowed = set(value or [])
                    rows = [row for row in rows if row.get(field) in allowed]
                elif operator == "<":
                    rows = [row for row in rows if _cint(row.get(field)) < _cint(value)]
                elif operator == "=":
                    rows = [row for row in rows if row.get(field) == value]
                continue
            if isinstance(condition, (list, tuple)):
                rows = [row for row in rows if row.get(field) in set(condition)]
                continue
            rows = [row for row in rows if row.get(field) == condition]
        return rows

    # -- SQL result builders --------------------------------------------
    def _names_param(self, params):
        if isinstance(params, dict):
            for key in ("names", "pis", "pi_names", "owners", "bill_nos"):
                if key in params:
                    return list(params[key] or [])
            return []
        if isinstance(params, (list, tuple)):
            if len(params) == 1 and isinstance(params[0], (list, tuple)):
                return list(params[0])
            return list(params)
        return []

    def purchase_invoice_rows(self, params):
        table = self._data("purchase_invoices")
        if isinstance(params, dict) and "bills" in params:
            return [Row(name=row["name"]) for row in table.values()
                    if row["company"] == params["company"] and row["bill_no"] in params["bills"]
                    and row["docstatus"] < 2][:1]
        if isinstance(params, dict) and "candidate_bills" in params:
            return [Row(dict(row)) for row in table.values()
                    if row["bill_no"] in params["candidate_bills"] and row["docstatus"] < 2
                    and row["company"] in params["candidate_companies"]]
        return [
            Row(dict(table[name]))
            for name in self._names_param(params)
            if name in table
        ]

    def claim_lock_rows(self, params):
        names = set(self._names_param(params))
        return [
            Row({"name": f"{row['parent']}-{row['idx']}", "source_pi": row["source_pi"]})
            for row in self._data("reimbursement_items")
            if row["source_pi"] in names
        ]

    def claim_rows(self, params):
        names = set(self._names_param(params))
        excluded = (params or {}).get("exclude_rr") if isinstance(params, dict) else None
        requests = self._data("reimbursement_requests")
        rows = []
        for item in self._data("reimbursement_items"):
            rr = requests.get(item["parent"]) or {}
            by_number = (not item["source_pi"] and isinstance(params, dict)
                         and (item["invoice_no"] or "").strip() in params.get("bill_nos", []))
            if not rr or (item["source_pi"] not in names and not by_number):
                continue
            if params.get("company") and rr.get("company") != params["company"]:
                continue
            if _cint(rr.get("docstatus")) >= 2:
                continue
            if excluded and item["parent"] == excluded:
                continue
            rows.append(
                Row(
                    {
                        "rr_name": item["parent"],
                        "company": rr.get("company"),
                        "docstatus": _cint(rr.get("docstatus")),
                        "posting_date": rr.get("posting_date"),
                        "owner": rr.get("owner"),
                        "title": rr.get("title"),
                        "rr_total_amount": _flt(rr.get("total_amount"), 2),
                        "rr_outstanding_amount": _flt(rr.get("outstanding_amount"), 2),
                        "rr_paid_amount": _flt(rr.get("paid_amount"), 2),
                        "payment_status": rr.get("payment_status"),
                        "custom_biz_mode": rr.get("custom_biz_mode"),
                        "source_pi": item["source_pi"],
                        "source_pi_item": item["source_pi_item"],
                        "invoice_no": item["invoice_no"],
                        "amount": _flt(item["amount"], 2),
                        "occupied_amount": _flt(item["amount"], 2),
                    }
                )
            )
        return rows

    def purchase_invoice_item_rows(self, params):
        names = set(self._names_param(params))
        table = self._data("purchase_invoice_items")
        return [Row(dict(row)) for name, row in table.items() if name in names]

    def payment_reference_rows(self, params):
        names = set(self._names_param(params))
        payment_entries = self._data("payment_entries")
        rows = []
        for ref in self._data("payment_entry_references"):
            pe = payment_entries.get(ref["parent"]) or {}
            if ref["reference_name"] not in names:
                continue
            if _cint(pe.get("docstatus")) >= 2:
                continue
            rows.append(
                Row(
                    {
                        "purchase_invoice": ref["reference_name"],
                        "payment_entry": ref["parent"],
                        "payment_docstatus": _cint(pe.get("docstatus")),
                        "posting_date": pe.get("posting_date"),
                        "allocated_amount": _flt(ref.get("allocated_amount"), 2),
                        "paid_amount": _flt(pe.get("paid_amount"), 2),
                    }
                )
            )
        return rows

    def user_rows(self, params):
        return [
            Row({"name": name, "full_name": name})
            for name in self._names_param(params)
        ]


def build_frappe_module(site: FakeSite) -> types.ModuleType:
    """Build a ``frappe`` module bound to ``site``."""
    frappe_module = types.ModuleType("frappe")
    frappe: Any = frappe_module
    frappe._ = lambda text, *args, **kwargs: text
    frappe.__dict__["_dict"] = Row
    frappe.ValidationError = FakeFrappeError
    frappe.PermissionError = FakePermissionError
    frappe.QueryDeadlockError = FakeQueryDeadlockError
    frappe.logged_errors = site.logged_errors

    def _throw(message="", exc=None, *args, **kwargs):
        raise FakeFrappeError(str(message))

    frappe.throw = _throw
    frappe.db = site.db
    frappe.session = types.SimpleNamespace(user="tester@example.com")
    frappe.flags = types.SimpleNamespace()

    frappe.get_meta = lambda doctype: FakeMeta(site.meta_fields.get(doctype, set()))

    def _log_error(*args, **kwargs):
        site.logged_errors.append(kwargs.get("message") or (args[0] if args else ""))

    frappe.log_error = _log_error
    frappe.get_traceback = lambda: "traceback"

    def _get_doc(*args, **kwargs):
        if args and isinstance(args[0], dict):
            payload = dict(args[0])
            return FakeDoc(site, payload.get("doctype") or "", payload)
        doctype = args[0]
        name = args[1] if len(args) > 1 else None
        table = site.table_for(doctype)
        return FakeDoc(site, doctype, dict(table.get(name) or {"name": name}))

    frappe.get_doc = _get_doc
    frappe.new_doc = lambda doctype: FakeDoc(site, doctype, {"doctype": doctype})
    frappe.delete_doc = lambda *args, **kwargs: None
    frappe.copy_doc = lambda doc: FakeDoc(site, doc.doctype, dict(doc))

    def _get_all(doctype, **kwargs):
        filters = kwargs.get("filters") or {}
        rows = site.filter_rows(doctype, filters)
        pluck = kwargs.get("pluck")
        if pluck:
            return [row.get(pluck) for row in rows]
        return [Row(dict(row)) for row in rows]

    frappe.get_all = _get_all
    frappe.get_list = _get_all
    frappe.parse_json = lambda value: value

    def _whitelist(*dargs, **dkwargs):
        if len(dargs) == 1 and callable(dargs[0]) and not dkwargs:
            return dargs[0]

        def decorator(function):
            return function

        return decorator

    frappe.whitelist = _whitelist
    frappe.has_permission = lambda *args, **kwargs: True
    frappe.only_for = lambda *args, **kwargs: None
    frappe.msgprint = lambda *args, **kwargs: None
    frappe.enqueue = lambda *args, **kwargs: None
    frappe.sendmail = lambda *args, **kwargs: None
    frappe.get_roles = lambda *args, **kwargs: ["System Manager"]
    frappe.get_cached_doc = _get_doc
    frappe.get_cached_value = lambda doctype, name, fieldname="name": site.db.get_value(
        doctype, {"name": name}, fieldname
    )
    frappe.local = types.SimpleNamespace()
    frappe.form_dict = {}
    frappe.request = types.SimpleNamespace()
    frappe.defaults = types.SimpleNamespace(get_global_default=lambda key: None)
    frappe.logger = lambda *args, **kwargs: types.SimpleNamespace(
        warning=lambda *a, **k: None,
        info=lambda *a, **k: None,
        error=lambda *a, **k: None,
        debug=lambda *a, **k: None,
    )
    frappe.clear_cache = lambda *args, **kwargs: None
    frappe.get_attr = lambda path: _Anything(path)
    frappe.safe_eval = lambda expr, *args, **kwargs: None
    # Anything else the framework surface provides (rare, import-time only)
    # resolves to an inert stub so unrelated app modules stay importable.
    frappe_module.__getattr__ = lambda name: _Anything(f"frappe.{name}")

    model = types.ModuleType("frappe.model")
    document = types.ModuleType("frappe.model.document")
    document.Document = FakeDoc
    model.document = document
    frappe.model = model
    frappe.__dict__["_"] = lambda text, *args, **kwargs: text

    utils = types.ModuleType("frappe.utils")
    utils.flt = _flt
    utils.cint = _cint
    utils.nowdate = lambda: "2026-12-10"
    utils.getdate = lambda value: value
    utils.now_datetime = lambda: types.SimpleNamespace(strftime=lambda fmt: "2026-12-10 12:00:00")
    frappe.utils = utils
    return frappe_module


class _Anything:
    """Permissive attribute/call target used by stub submodules."""

    def __init__(self, name="stub"):
        self._name = name

    def __getattr__(self, item):
        if item.startswith("__"):
            raise AttributeError(item)
        return _Anything(f"{self._name}.{item}")

    def __mro_entries__(self, bases):
        # Lets stubbed framework base classes (``class X(StubBase)``) import.
        return (object,)

    def __call__(self, *args, **kwargs):
        return _Anything(f"{self._name}()")


class _PermissiveModule(types.ModuleType):
    """Module whose missing attributes resolve to inert stubs."""

    def __getattr__(self, item):
        if item.startswith("__"):
            raise AttributeError(item)
        return _Anything(f"{self.__name__}.{item}")


def _install_permissive_package(module_name: str) -> types.ModuleType:
    module = _PermissiveModule(module_name)
    module.__path__ = []  # marks it as a package so submodule imports resolve
    sys.modules[module_name] = module
    parent, _, child = module_name.rpartition(".")
    if parent and parent in sys.modules:
        setattr(sys.modules[parent], child, module)
    return module


def load_module(relative_path: str, module_name: str, site: FakeSite):
    """Import one app module with the fake ``frappe`` installed."""
    frappe = build_frappe_module(site)
    frappe.__path__ = []  # package, so ``frappe.core.*`` can be stubbed
    stubs = {"frappe": frappe, "frappe.utils": frappe.utils}
    with patch.dict(sys.modules, stubs):
        if module_name in sys.modules:
            del sys.modules[module_name]
        for _ in range(40):
            try:
                return importlib.import_module(module_name)
            except ModuleNotFoundError as exc:
                missing = exc.name or ""
                if not (missing.startswith("frappe.") or missing.startswith("erpnext")):
                    raise
                _install_permissive_package(missing)
        return importlib.import_module(module_name)