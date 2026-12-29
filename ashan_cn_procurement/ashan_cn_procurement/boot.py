"""Desk boot customizations for the Ashan business application."""

from __future__ import annotations

import frappe

from ashan_cn_procurement.navigation_config import (
    get_procurement_p2p_flags,
    resolve_login_home_route,
)


BUSINESS_SIDEBAR_NAMES = {
    "home",
    "my business",
    "accounting and finance",
    "ashan cn procurement",
    "company compliance center",
    "procurement management",
    "property and lease",
    "stock and inventory",
    "vehicle fuel hub",
}
SYSTEM_MANAGEMENT_LABEL = "系统管理"
SYSTEM_MANAGEMENT_URLS = {
    "/desk/client-script",
    "/desk/customize-form/Customize%20Form",
    "/desk/server-script",
    "/desk/system-settings",
}

# Navigation visibility follows actual ERPNext read permission and module policy
# instead of a second hard-coded role matrix. Mutation capability remains
# server-authoritative in each service.
PAGE_READ_DOCTYPES = {
    "procurement-flow-overview": (
        "Material Request",
        "Purchase Order",
        "Purchase Receipt",
        "Purchase Invoice",
    ),
    "material-request-workbench": ("Material Request",),
    "purchase-order-workbench": ("Material Request", "Purchase Order"),
    "procurement-execution-workbench": (
        "Material Request",
        "Purchase Order",
        "Purchase Receipt",
        "Purchase Invoice",
    ),
    "material-receipt-workbench": ("Purchase Order", "Purchase Receipt"),
    "contract-workbench": ("Procurement Contract",),
    "monthly-settlement-picker": (
        "Purchase Order",
        "Purchase Receipt",
        "Purchase Invoice",
    ),
    "wire-transfer-picker": ("Purchase Invoice", "Payment Entry"),
    "reimbursement-picker": ("Reimbursement Request",),
    "purchase-invoice-center": ("Purchase Invoice",),
    "payment-entry-workbench": ("Purchase Invoice", "Payment Entry"),
    "stock-issue-workbench": ("Stock Entry",),
    "stock-ledger-workbench": ("Stock Entry",),
    "qifu-billing-workbench": ("Purchase Invoice", "Reimbursement Request", "Payment Entry"),
    "jizhong-billing-workbench": ("Purchase Invoice", "Reimbursement Request", "Payment Entry"),
}

PAGE_MODULE_POLICY = {
    "tax-invoice-center": ("tax_invoice", ("Tax Invoice",)),
    "meal-settlement-workbench": ("payroll", ("Ashan Monthly Meal Settlement",)),
    "qifu-hr-salary-workbench": ("payroll", ()),
    "jizhong-hr-salary-workbench": ("payroll", ()),
    "property-settlement-workbench": ("property", ("Property Monthly Settlement",)),
    "lease-settlement-workbench": ("property", ("Property Lease", "Property Monthly Settlement")),
    "oil-card-ledger": ("oil_card", ("Oil Card",)),
    "vehicle-toll-ledger": ("oil_card", ("Vehicle Toll Monthly Sheet", "Oil Card")),
    "environmental-management": ("compliance", ("Environmental Compliance Item",)),
    "special-equipment-center": ("compliance", ("Special Equipment",)),
}

COMPANY_SPECIFIC_PAGES = {
    "qifu-billing-workbench": "天津祺富机械加工有限公司",
    "qifu-hr-salary-workbench": "天津祺富机械加工有限公司",
    "jizhong-billing-workbench": "天津吉众科技有限公司",
    "jizhong-hr-salary-workbench": "天津吉众科技有限公司",
}


def _is_company_allowed_for_item(user: str, target_company: str) -> bool:
    """Ensure company-bound sidebar entries stay hidden when user lacks that company scope."""
    from ashan_cn_procurement.services.authorization_service import get_allowed_companies

    allowed = get_allowed_companies(user)
    if allowed is None:
        return True
    return target_company in allowed


def _can_read_any(doctypes: tuple[str, ...]) -> bool:
    return any(
        frappe.db.exists("DocType", doctype) and frappe.has_permission(doctype, "read")
        for doctype in doctypes
    )


def _can_view_sidebar_item(item: dict, user: str, is_system_manager: bool, home_route: str) -> bool:
    """Determine if one workspace sidebar item should be visible to the current user."""
    if is_system_manager:
        return True

    link_type = str(item.get("link_type") or "")
    link_to = str(item.get("link_to") or "").strip()

    if link_type == "Workspace":
        # Dedicated single-module operators (e.g. Oil Card Operator landing on oil-card-ledger)
        # do not need a distracting global Home workspace shortcut.
        if link_to == "Home" and home_route != "/desk/Workspaces/Home":
            return False
        return True

    if link_type == "Page":
        if link_to == "permission-center":
            return is_system_manager
        p2p_flags = get_procurement_p2p_flags(getattr(frappe, "conf", None) and frappe.conf.get("ashan_procurement_p2p_flags"))
        if link_to == "purchase-order-workbench" and not p2p_flags["stage_po_workbench"]:
            return False
        if link_to == "payment-entry-workbench" and not p2p_flags["stage_rr_pay_split"]:
            return False
        from ashan_cn_procurement.services.authorization_service import (
            can_access_page,
            can_module_access,
        )

        if link_to and not can_access_page(link_to, "read", user=user):
            return False
        if link_to in COMPANY_SPECIFIC_PAGES and not _is_company_allowed_for_item(
            user, COMPANY_SPECIFIC_PAGES[link_to]
        ):
            return False
        if link_to in PAGE_READ_DOCTYPES:
            return _can_read_any(PAGE_READ_DOCTYPES[link_to])
        if link_to == "monthly-closing-center":
            return (
                any(
                    can_module_access(mod, "read", user=user)
                    for mod in ("payroll", "oil_card", "property", "tax_invoice", "compliance")
                )
                or _can_read_any(("Monthly Invoice Closing", "Ashan Monthly Meal Settlement"))
            )
        if link_to in PAGE_MODULE_POLICY:
            module_key, fallback_doctypes = PAGE_MODULE_POLICY[link_to]
            return can_module_access(module_key, "read", user=user) or (
                bool(fallback_doctypes) and _can_read_any(fallback_doctypes)
            )
        return True

    if link_type == "DocType" and link_to:
        if not (frappe.db.exists("DocType", link_to) and frappe.has_permission(link_to, "read")):
            return False
        filters_text = str(item.get("filters") or "")
        if "%祺富%" in filters_text and not _is_company_allowed_for_item(user, "天津祺富机械加工有限公司"):
            return False
        if "%吉众%" in filters_text and not _is_company_allowed_for_item(user, "天津吉众科技有限公司"):
            return False
        return True

    if link_type == "Report" and link_to:
        ref_doctype = frappe.db.get_value("Report", link_to, "ref_doctype")
        if ref_doctype:
            return bool(frappe.has_permission(ref_doctype, "read"))
        return True

    return True


def _prune_empty_sections(items: list[dict]) -> list[dict]:
    """Drop Section Breaks that have zero visible child links."""
    pruned: list[dict] = []
    pending_section: dict | None = None
    pending_children: list[dict] = []

    def flush_section():
        nonlocal pending_section, pending_children
        if pending_section is not None and pending_children:
            pruned.append(pending_section)
            pruned.extend(pending_children)
        pending_section = None
        pending_children = []

    for item in items:
        if item.get("type") == "Section Break":
            flush_section()
            pending_section = item
        elif pending_section is not None and item.get("child"):
            pending_children.append(item)
        else:
            flush_section()
            pruned.append(item)

    flush_section()
    return pruned


def set_login_redirect(*args, **kwargs):
    """Use the canonical server-side role policy for login redirects."""
    user = frappe.session.user
    roles = frappe.get_roles(user) if user else []
    home_route = resolve_login_home_route(roles, user=user)

    for arg in args:
        if hasattr(arg, "home_page"):
            arg.home_page = home_route
    if getattr(frappe.local, "login_manager", None):
        frappe.local.login_manager.home_page = home_route
    if hasattr(frappe.local, "response"):
        frappe.local.response["home_page"] = home_route


def get_website_user_home_page(user):
    """Return the same canonical destination for website login handling."""
    roles = frappe.get_roles(user) if user else []
    return resolve_login_home_route(roles, user=user).lstrip("/")


def _process_business_sidebar(
    sidebar_name: str,
    sidebar: dict,
    *,
    user: str,
    is_system_manager: bool,
    home_route: str,
) -> bool:
    """Filter and normalize one business sidebar payload in place."""
    is_business_sidebar = (
        sidebar_name.lower() in BUSINESS_SIDEBAR_NAMES
        or str(sidebar.get("module") or "").lower() == "ashan cn procurement"
    )
    if is_business_sidebar:
        sidebar["title"] = "我的业务"
        sidebar["label"] = "我的业务"

    items = sidebar.get("items", [])
    new_items = []
    has_lease_bench = any(
        "lease-settlement-workbench" in str(item.get("link_to", ""))
        or "lease-settlement-workbench" in str(item.get("url", ""))
        for item in items
    )

    for item in items:
        link_to = str(item.get("link_to", ""))
        url = str(item.get("url", ""))

        # Property Charge Rate was merged into Property Lease.
        if (
            link_to == "Property Charge Rate"
            or "property-charge-rate" in url
            or item.get("label") == "收费标准版本"
        ):
            continue

        # Underlying Tax Invoice DocTypes are consolidated inside tax-invoice-center.
        if (
            link_to in {"Tax Invoice", "Tax Invoice Import Batch", "Tax Invoice Settings"}
            or item.get("label") in {"税局发票档案", "发票导入批次", "发票匹配设置"}
        ):
            continue

        if not is_system_manager and is_business_sidebar:
            if item.get("label") == SYSTEM_MANAGEMENT_LABEL or url in SYSTEM_MANAGEMENT_URLS:
                continue

        if is_business_sidebar and not _can_view_sidebar_item(
            item, user=user, is_system_manager=is_system_manager, home_route=home_route
        ):
            continue

        if is_business_sidebar and item.get("type") == "Section Break":
            # Keep native section icons visible in both expanded mode and collapsed rail.
            item["show_arrow"] = 0
            if item.get("label") == "销售与收款" and item.get("icon") == "shopping-cart":
                item["icon"] = "trending-up"

        if "property-settlement-workbench" in link_to or "property-settlement-workbench" in url:
            item["label"] = "水电费月结工作台"
            new_items.append(item)
            if not has_lease_bench:
                new_items.append({
                    "label": "房租与物业费工作台",
                    "link_type": "Page",
                    "type": "Link",
                    "link_to": "lease-settlement-workbench",
                    "url": "/desk/lease-settlement-workbench",
                    "child": 1,
                    "collapsible": 0,
                    "indent": 0,
                    "keep_closed": 0,
                    "show_arrow": 0,
                    "doctype": "Workspace Sidebar Item",
                })
        else:
            new_items.append(item)

    sidebar["items"] = _prune_empty_sections(new_items) if is_business_sidebar else new_items
    return is_business_sidebar


def boot_session(bootinfo):
    """Inject work context and permission-filtered business navigation metadata."""
    user = frappe.session.user
    roles = frappe.get_roles(user) if user else []
    is_system_manager = user == "Administrator" or "System Manager" in roles
    home_route = resolve_login_home_route(roles, user=user)

    bootinfo.ashan_is_system_manager = is_system_manager
    bootinfo.ashan_home_route = home_route
    bootinfo.ashan_procurement_p2p_flags = get_procurement_p2p_flags(
        getattr(frappe, "conf", None) and frappe.conf.get("ashan_procurement_p2p_flags")
    )
    from ashan_cn_procurement.services.authorization_service import (
        can_manage_bill_folding,
        can_view_confidential_expenses,
        get_user_all_page_capabilities,
    )
    bootinfo.ashan_can_manage_bill_folding = can_manage_bill_folding(user)
    bootinfo.ashan_can_view_confidential = can_view_confidential_expenses(user)
    bootinfo.ashan_page_capabilities = get_user_all_page_capabilities(user)

    if user and user != "Guest":
        from ashan_cn_procurement.services.work_context_service import get_work_context

        bootinfo.ashan_work_context = get_work_context(user)

    # Frappe's boot home_page must be a real Page name. Workspace destinations
    # are represented separately in ashan_home_route and consumed by the small
    # client routing adapter in ashan_cn_sidebar_v2.js.
    bootinfo.home_page = "oil-card-ledger" if home_route == "/desk/oil-card-ledger" else "desktop"

    # Frappe 16.62+ serves sidebars via bootinfo.module_sidebars.
    module_sidebars = bootinfo.get("module_sidebars") or {}
    for sidebar_name, sidebar in list(module_sidebars.items()):
        if not isinstance(sidebar, dict) or "items" not in sidebar:
            continue
        is_business_sidebar = _process_business_sidebar(
            sidebar_name,
            sidebar,
            user=user,
            is_system_manager=is_system_manager,
            home_route=home_route,
        )
        if is_business_sidebar and not any(
            item.get("type") == "Link" for item in (sidebar.get("items") or [])
        ):
            module_sidebars.pop(sidebar_name, None)

    for sidebar_name, sidebar in (bootinfo.get("workspace_sidebar_item") or {}).items():
        if not isinstance(sidebar, dict) or "items" not in sidebar:
            continue
        _process_business_sidebar(
            sidebar_name,
            sidebar,
            user=user,
            is_system_manager=is_system_manager,
            home_route=home_route,
        )
