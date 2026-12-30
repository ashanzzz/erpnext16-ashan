#!/usr/bin/env python3
"""Live Playwright & API E2E verification for v2.2.0 native P2P workflow."""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import time
from pathlib import Path

from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))
load_dotenv(PROJECT_ROOT / ".env")

SITE_URL = (os.getenv("ERPNEXT_SITE_URL") or "").rstrip("/")
ADMIN_USER = os.getenv("ERPNEXT_USERNAME") or ""
ADMIN_PWD = os.getenv("ERPNEXT_PASSWORD") or ""

if not SITE_URL:
    raise SystemExit("ERPNEXT_SITE_URL must be configured in .env")

OUT_DIR = PROJECT_ROOT / "temp_screenshots"
OUT_DIR.mkdir(parents=True, exist_ok=True)

RETAINED_MODULES = [
    ("monthly-settlement-picker", "月结补录"),
    ("wire-transfer-picker", "自办电汇"),
    ("procurement-flow-overview", "采购总览"),
    ("tax-invoice-center", "税局发票中心"),
    ("stock-ledger-workbench", "库存流水"),
    ("qifu-billing-workbench", "祺富账单"),
    ("jizhong-billing-workbench", "吉众账单"),
    ("monthly-closing-center", "月度封账"),
    ("permission-center", "权限中心"),
]

NATIVE_MODULES = [
    ("Material Request", "material-request", "物料检索选单"),
    ("Purchase Order", "purchase-order", "从物料申请选单"),
    ("Purchase Receipt", "purchase-receipt", "从采购订单选单"),
    ("Purchase Invoice", "purchase-invoice", "从采购入库选单"),
    ("Reimbursement Request", "reimbursement-request", "获取未付款发票"),
    ("Payment Entry", "payment-entry", "从未付款发票选单"),
]

ALL_NATIVE_FLAGS = {
    "native_mr": True,
    "native_po": True,
    "native_pr": True,
    "native_pi": True,
    "native_rr": True,
    "native_pe": True,
}

REDACTION_BANNED_KEYS = {
    "rate",
    "net_rate",
    "custom_gross_rate",
    "amount",
    "net_amount",
    "grand_total",
    "outstanding_amount",
    "paid_amount",
    "supplier",
    "supplier_name",
    "party",
    "party_name",
    "seller_name",
    "account_name",
}


def _provision_ephemeral_admin() -> tuple[str, str] | None:
    """Create a temporary System Manager account via bench execute when .env has no password."""
    if ADMIN_USER and ADMIN_PWD:
        return None
    from scripts.sync_and_migrate import connect_ssh, run_cmd

    email = "verify.p2p.admin.tmp@example.com"
    pwd = f"VerifyP2P#{secrets.token_hex(6)}"
    _cleanup_ephemeral_admin(email)
    payload = {
        "doc": {
            "doctype": "User",
            "email": email,
            "first_name": "Verify P2P Admin",
            "enabled": 1,
            "user_type": "System User",
            "send_welcome_email": 0,
            "new_password": pwd,
            "roles": [
                {"role": "System Manager"},
                {"role": "Desk User"},
                {"role": "Accounts Manager"},
                {"role": "Purchase Manager"},
                {"role": "Stock Manager"},
                {"role": "Sales Manager"},
                {"role": "HR Manager"},
            ],
        }
    }
    b64 = base64.b64encode(json.dumps(payload, ensure_ascii=False).encode("utf-8")).decode("ascii")
    client = connect_ssh()
    try:
        run_cmd(
            client,
            f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 sh -lc "
            f"'kw=$(echo {b64} | base64 -d); bench --site site1.local execute frappe.client.insert --kwargs \"$kw\"'",
        )
    finally:
        client.close()
    return email, pwd


def _cleanup_ephemeral_admin(email: str | None) -> None:
    if not email:
        return
    from scripts.sync_and_migrate import connect_ssh, run_cmd

    client = connect_ssh()
    try:
        for dt_link, flt_field in (("User Permission", "user"), ("Ashan Doc Map Log", "actor")):
            list_kwargs = json.dumps({"doctype": dt_link, "filters": {flt_field: email}, "fields": ["name"]})
            out, _, _ = run_cmd(
                client,
                f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 "
                f"bench --site site1.local execute frappe.client.get_list --kwargs '{list_kwargs}'",
                check=False,
            )
            try:
                rows = json.loads(out.strip().splitlines()[-1]) if out.strip() else []
            except Exception:
                rows = []
            for row in rows:
                if isinstance(row, dict) and row.get("name"):
                    del_kw = json.dumps({"doctype": dt_link, "name": row["name"]})
                    run_cmd(
                        client,
                        f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 "
                        f"bench --site site1.local execute frappe.client.delete --kwargs '{del_kw}'",
                        check=False,
                    )
        user_exists_kw = json.dumps({"doctype": "User", "filters": {"name": email}, "fields": ["name"]})
        u_out, _, _ = run_cmd(
            client,
            f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 "
            f"bench --site site1.local execute frappe.client.get_list --kwargs '{user_exists_kw}'",
            check=False,
        )
        try:
            u_rows = json.loads(u_out.strip().splitlines()[-1]) if u_out.strip() else []
        except Exception:
            u_rows = []
        if u_rows:
            del_user = json.dumps({"doctype": "User", "name": email})
            run_cmd(
                client,
                f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 "
                f"bench --site site1.local execute frappe.client.delete --kwargs '{del_user}'",
                check=False,
            )
    finally:
        client.close()


def api_call(page, method: str, args: dict | None = None, http_method: str = "GET") -> dict:
    """Invoke Frappe RPC through the authenticated browser context."""
    return page.evaluate(
        """async ({ method, args, httpMethod }) => {
            const url = `/api/method/${method}`;
            if (httpMethod === "GET") {
                const params = new URLSearchParams();
                for (const [k, v] of Object.entries(args || {})) {
                    params.append(k, typeof v === "object" ? JSON.stringify(v) : String(v));
                }
                const fullUrl = params.toString() ? `${url}?${params.toString()}` : url;
                const resp = await fetch(fullUrl, { credentials: "same-origin" });
                const data = await resp.json().catch(() => ({}));
                return { status: resp.status, ok: resp.ok, data };
            }
            const resp = await fetch(url, {
                method: "POST",
                credentials: "same-origin",
                headers: {
                    "Content-Type": "application/json",
                    "X-Frappe-CSRF-Token": (window.frappe && frappe.csrf_token) || "",
                },
                body: JSON.stringify(args || {}),
            });
            const data = await resp.json().catch(() => ({}));
            return { status: resp.status, ok: resp.ok, data };
        }""",
        {"method": method, "args": args or {}, "httpMethod": http_method},
    )


def login_page(page, username: str, password: str) -> None:
    page.goto(f"{SITE_URL}/login", wait_until="networkidle")
    if page.locator("#login_email").is_visible():
        page.fill("#login_email", username)
        page.fill("#login_password", password)
        page.click("button[type='submit']")
        page.wait_for_url(lambda url: "/login" not in url, timeout=25000)
        page.wait_for_load_state("networkidle")
        time.sleep(0.8)


def _collect_dict_keys(obj) -> set[str]:
    keys: set[str] = set()
    if isinstance(obj, dict):
        for k, v in obj.items():
            keys.add(str(k))
            keys.update(_collect_dict_keys(v))
    elif isinstance(obj, list):
        for item in obj:
            keys.update(_collect_dict_keys(item))
    return keys


def _cleanup_temp_user(admin_page, email: str) -> None:
    existing_ups = api_call(
        admin_page,
        "frappe.client.get_list",
        {"doctype": "User Permission", "filters": {"user": email}, "fields": ["name"]},
        "GET",
    )
    for row in existing_ups.get("data", {}).get("message") or []:
        api_call(admin_page, "frappe.client.delete", {"doctype": "User Permission", "name": row["name"]}, "POST")
    existing_users = api_call(
        admin_page,
        "frappe.client.get_list",
        {"doctype": "User", "filters": {"name": email}, "fields": ["name"]},
        "GET",
    )
    if existing_users.get("data", {}).get("message"):
        api_call(admin_page, "frappe.client.delete", {"doctype": "User", "name": email}, "POST")


def _ensure_temp_user(admin_page, email: str, password: str, roles: list[str], companies: list[str]) -> None:
    _cleanup_temp_user(admin_page, email)
    role_rows = [{"role": r} for r in roles]
    res = api_call(
        admin_page,
        "frappe.client.insert",
        {
            "doc": {
                "doctype": "User",
                "email": email,
                "first_name": email.split("@")[0],
                "enabled": 1,
                "user_type": "System User",
                "send_welcome_email": 0,
                "new_password": password,
                "roles": role_rows,
            }
        },
        "POST",
    )
    assert res["ok"], f"Failed to create temp user {email}: {res}"
    for idx, comp in enumerate(companies):
        up_res = api_call(
            admin_page,
            "frappe.client.insert",
            {
                "doc": {
                    "doctype": "User Permission",
                    "user": email,
                    "allow": "Company",
                    "for_value": comp,
                    "is_default": 1 if idx == 0 else 0,
                    "apply_to_all_doctypes": 1,
                }
            },
            "POST",
        )
        assert up_res["ok"], f"Failed to assign Company User Permission {comp} to {email}: {up_res}"


def _cleanup_doc(admin_page, doctype: str, name: str) -> None:
    if not name:
        return
    got = api_call(admin_page, "frappe.client.get", {"doctype": doctype, "name": name}, "GET")
    if not got.get("ok"):
        return
    doc = got.get("data", {}).get("message") or {}
    if int(doc.get("docstatus") or 0) == 1:
        api_call(admin_page, "frappe.client.cancel", {"doctype": doctype, "name": name}, "POST")
    api_call(admin_page, "frappe.client.delete", {"doctype": doctype, "name": name}, "POST")


def _assert_clean_page_metrics(page, label: str, *, check_picker_inline: bool = False) -> None:
    audit = page.evaluate(
        """(checkPickerInline) => {
            const styleAttr = "st" + "yle";
            const docOverflow = document.documentElement.scrollWidth > window.innerWidth + 1;
            const tlHost = document.querySelector(".ashan-p2p-timeline-host");
            const tlInlineCount = tlHost ? tlHost.querySelectorAll("[" + styleAttr + "]").length : 0;
            const pickerModal = document.querySelector(".ashan-p2p-picker-dialog.show, .ashan-p2p-picker-dialog");
            const pickerInlineCount = (checkPickerInline && pickerModal)
                ? pickerModal.querySelectorAll("[" + styleAttr + "]").length
                : 0;
            const backdrops = Array.from(document.querySelectorAll(".modal-backdrop, .ashan-slide-drawer-backdrop, .ashan-backdrop-modal")).map((el) => {
                const cs = getComputedStyle(el);
                return cs.backdropFilter || cs.webkitBackdropFilter || "none";
            });
            const bodyText = (document.body.innerText || "").trim();
            return {
                docOverflow,
                tlExists: Boolean(tlHost),
                tlInlineCount,
                pickerInlineCount,
                backdrops,
                bodyLen: bodyText.length,
            };
        }""",
        check_picker_inline,
    )
    assert not audit["docOverflow"], f"[{label}] Horizontal document overflow at 1366x768: {audit}"
    assert audit["tlInlineCount"] == 0, f"[{label}] Inline styles found inside .ashan-p2p-timeline-host: {audit}"
    assert audit["pickerInlineCount"] == 0, f"[{label}] Inline styles found inside picker dialog: {audit}"
    assert all(b in ("none", "") for b in audit["backdrops"]), f"[{label}] backdrop-filter blur detected: {audit}"
    assert audit["bodyLen"] > 20, f"[{label}] Page rendered empty content"


def _href_matches_slug(href: str, slug: str) -> bool:
    path = (href or "").split("?", 1)[0].split("#", 1)[0].rstrip("/")
    clean_slug = slug.strip("/")
    return path == f"/desk/{clean_slug}" or (path.startswith("/desk/") and path.endswith(f"/{clean_slug}"))


def _inspect_sidebar(page) -> dict:
    page.wait_for_selector(".body-sidebar .sidebar-items", timeout=20000)
    time.sleep(0.8)
    return page.evaluate(
        """() => {
            const root = document.querySelector(".body-sidebar .sidebar-items");
            const sections = Array.from(root?.querySelectorAll(":scope > .section-item") || []);
            const outSections = sections.map((sec) => {
                const secLabel = (sec.querySelector(":scope > .standard-sidebar-item .sidebar-item-label")?.textContent || "").trim();
                const links = Array.from(sec.querySelectorAll(":scope > .sidebar-child-item a[href]")).map((a) => {
                    const label = (a.querySelector(".sidebar-item-label")?.textContent || a.textContent || "").trim();
                    const href = a.getAttribute("href") || "";
                    const badge = a.querySelector(".ashan-sidebar-count-badge");
                    const badgeText = badge ? (badge.textContent || "").trim() : "";
                    return { label, href, hasBadge: Boolean(badge), badgeText };
                });
                return { label: secLabel, links };
            });
            const allLinks = outSections.flatMap((s) => s.links.map((l) => ({ ...l, section: s.label })));
            return { sections: outSections, allLinks };
        }"""
    )


def _set_work_context_company(page, company: str) -> None:
    res = page.evaluate(
        """async (comp) => {
            if (window.AshanWorkContext && typeof AshanWorkContext.setCompany === "function") {
                await AshanWorkContext.setCompany(comp);
                return AshanWorkContext.getCompany();
            }
            return null;
        }""",
        company,
    )
    time.sleep(0.6)
    assert res is not None, "AshanWorkContext.setCompany is unavailable"


def _click_sidebar_company(page, company: str) -> None:
    clicked = page.evaluate(
        """(comp) => {
            const seg = document.querySelector("#ashan-sidebar-company-segmented");
            if (seg) {
                const btns = Array.from(seg.querySelectorAll(".ashan-sidebar-company-seg-btn"));
                const target = btns.find((b) => (b.dataset.company || "") === comp);
                if (target) {
                    target.click();
                    return "segmented";
                }
            }
            const sel = document.querySelector("#ashan-sidebar-company-select");
            if (sel) {
                sel.value = comp;
                sel.dispatchEvent(new Event("change", { bubbles: true }));
                return "select";
            }
            return "";
        }""",
        company,
    )
    if not clicked:
        _set_work_context_company(page, company)
    else:
        time.sleep(0.8)


def main() -> int:
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    probing_expected_error = False

    ephemeral_admin = _provision_ephemeral_admin()
    login_user, login_pwd = ephemeral_admin if ephemeral_admin else (ADMIN_USER, ADMIN_PWD)

    initial_flags: dict | None = None
    initial_role_map: dict | None = None
    initial_user_map: dict | None = None

    emp_uid = "verify.p2p.emp.tmp@example.com"
    buyer_uid = "verify.p2p.buyer.tmp@example.com"
    tmp_pwd = f"TempP2P#{secrets.token_hex(4)}"

    created_docs: list[tuple[str, str]] = []

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()

            def _on_console(msg):
                if msg.type == "error" and not probing_expected_error:
                    console_errors.append(msg.text)

            def _on_pageerror(exc):
                if not probing_expected_error:
                    page_errors.append(str(exc))

            def _on_response(resp):
                if not probing_expected_error and resp.status >= 400 and "frappe.client.delete" not in resp.url:
                    failed_requests.append(f"{resp.status} {resp.url}")

            page.on("console", _on_console)
            page.on("pageerror", _on_pageerror)
            page.on("response", _on_response)

            print(f"0. Logging in as {login_user} at {SITE_URL}...")
            login_page(page, login_user, login_pwd)

            boot_resp = api_call(
                page,
                "ashan_cn_procurement.services.authorization_service.get_permission_center_bootstrap",
                {},
                "GET",
            )
            assert boot_resp["ok"], f"Bootstrap failed: {boot_resp}"
            boot_msg = boot_resp["data"]["message"]
            initial_flags = dict(boot_msg.get("p2p_flags") or {})
            if_owner_policy = boot_msg.get("p2p_if_owner_policy") or {}
            initial_role_map = dict(if_owner_policy.get("role_map") or {})
            initial_user_map = dict(if_owner_policy.get("user_map") or {})
            companies = [c["name"] for c in (boot_msg.get("companies") or []) if c.get("name")]
            assert companies, "No active companies found in ERPNext"
            primary_company = companies[0]
            secondary_company = companies[1] if len(companies) > 1 else companies[0]

            try:
                # ------------------------------------------------------------------
                # TEST 1: 8 Retained Modules + Permission Center (zero regression)
                # ------------------------------------------------------------------
                print("1. [Test 1] Verifying 8 retained modules + permission-center at 1366x768...")
                for slug, title in RETAINED_MODULES:
                    resp = page.goto(f"{SITE_URL}/desk/{slug}", wait_until="networkidle", timeout=30000)
                    assert resp is None or resp.status < 400, f"Retained module {slug} HTTP error: {resp.status if resp else ''}"
                    page.wait_for_selector(".page-container, .layout-main-section", timeout=20000)
                    time.sleep(0.5)
                    _assert_clean_page_metrics(page, f"Retained:{slug}")
                    print(f"   PASS {slug} ({title})")
                page.screenshot(path=str(OUT_DIR / "v220_retained_overview_1366.png"))

                # ------------------------------------------------------------------
                # TEST 2: Feature Flag Gradual Switch & Instant Rollback
                # ------------------------------------------------------------------
                print("2. [Test 2] Verifying P2P feature flag switch, sidebar deduplication, Pay KPI isolation & instant rollback...")
                enable_res = api_call(
                    page,
                    "ashan_cn_procurement.services.authorization_service.set_procurement_p2p_flags",
                    {"p2p_flags": ALL_NATIVE_FLAGS, "rollback_all": 0},
                    "POST",
                )
                assert enable_res["ok"], f"Failed to enable native P2P flags: {enable_res}"

                page.goto(f"{SITE_URL}/desk/Workspaces/Home", wait_until="networkidle", timeout=30000)
                sb_on = _inspect_sidebar(page)
                links_on = sb_on["allLinks"]
                native_hrefs = {l["href"] for l in links_on}
                for expected_slug in (
                    "material-request",
                    "purchase-order",
                    "purchase-receipt",
                    "purchase-invoice",
                    "reimbursement-request",
                ):
                    assert any(_href_matches_slug(h, expected_slug) for h in native_hrefs), (
                        f"Missing native sidebar href /{expected_slug}: {native_hrefs}"
                    )

                legacy_wb_slugs = (
                    "material-request-workbench",
                    "procurement-execution-workbench",
                    "material-receipt-workbench",
                    "purchase-invoice-center",
                    "reimbursement-picker",
                )
                for wb_slug in legacy_wb_slugs:
                    assert not any(_href_matches_slug(h, wb_slug) for h in native_hrefs), (
                        f"Legacy workbench href /{wb_slug} must not remain in native_hrefs when ALL_NATIVE_FLAGS are active: {native_hrefs}"
                    )

                rr_entries = [l for l in links_on if _href_matches_slug(l["href"], "reimbursement-request")]
                assert len(rr_entries) == 1, f"Expected exactly 1 Reimbursement Request sidebar link, got {rr_entries}"
                assert "采购与报销" in rr_entries[0]["section"], f"Reimbursement Request not under 采购与报销: {rr_entries[0]}"
                finance_rr = [
                    l
                    for l in links_on
                    if "财税与结算" in l["section"]
                    and ("整算单据" in l["label"] or _href_matches_slug(l["href"], "reimbursement-request"))
                ]
                assert not finance_rr, f"Duplicate Reimbursement Request found in 财税与结算: {finance_rr}"

                sales_pe = [l for l in links_on if "销售与收款" in l["section"] and "收付款凭证" in l["label"]]
                for spe in sales_pe:
                    assert not spe["hasBadge"], f"Pay KPI badge falsely attached to 销售与收款 -> 收付款凭证: {spe}"

                # Test instant rollback
                rb_res = api_call(
                    page,
                    "ashan_cn_procurement.services.authorization_service.set_procurement_p2p_flags",
                    {"p2p_flags": None, "rollback_all": 1},
                    "POST",
                )
                assert rb_res["ok"], f"Rollback failed: {rb_res}"
                page.goto(f"{SITE_URL}/desk/Workspaces/Home", wait_until="networkidle", timeout=30000)
                sb_off = _inspect_sidebar(page)
                off_hrefs = {l["href"] for l in sb_off["allLinks"]}
                for wb_slug in legacy_wb_slugs:
                    assert any(_href_matches_slug(h, wb_slug) for h in off_hrefs), (
                        f"Rollback did not restore /{wb_slug}: {off_hrefs}"
                    )
                resolved_off = page.evaluate("() => window.AshanUI?.resolveProcurementRoute?.('mr') || []")
                assert resolved_off == ["material-request-workbench"], f"Unexpected rolled-back route: {resolved_off}"

                page.goto(f"{SITE_URL}/desk/procurement-flow-overview", wait_until="networkidle", timeout=30000)
                _assert_clean_page_metrics(page, "Rollback:procurement-flow-overview")

                # Re-enable all native_* flags for Tests 3-6
                re_res = api_call(
                    page,
                    "ashan_cn_procurement.services.authorization_service.set_procurement_p2p_flags",
                    {"p2p_flags": ALL_NATIVE_FLAGS, "rollback_all": 0},
                    "POST",
                )
                assert re_res["ok"], f"Re-enable native P2P flags failed: {re_res}"
                page.goto(f"{SITE_URL}/desk/Workspaces/Home", wait_until="networkidle", timeout=30000)

                # ------------------------------------------------------------------
                # TEST 3: 6 Native Modules UI, Timeline, Pickers & All-Company PI Creation
                # ------------------------------------------------------------------
                print("3. [Test 3] Verifying 6 native modules (List + Form + Timeline + Pickers + All-Company PI)...")
                _set_work_context_company(page, primary_company)
                for dt, slug, picker_btn_label in NATIVE_MODULES:
                    if dt == "Payment Entry":
                        page.evaluate("() => frappe.set_route('List', 'Payment Entry', { payment_type: 'Pay' })")
                        page.wait_for_load_state("networkidle")
                    else:
                        page.goto(f"{SITE_URL}/desk/{slug}", wait_until="networkidle", timeout=30000)
                    page.wait_for_selector(".ashan-p2p-list-stats-strip", timeout=20000)
                    time.sleep(0.5)
                    _assert_clean_page_metrics(page, f"NativeList:{dt}")

                    # Open New Form
                    if dt == "Payment Entry":
                        page.evaluate("() => frappe.new_doc('Payment Entry', { payment_type: 'Pay' })")
                    elif dt == "Reimbursement Request":
                        page.evaluate(
                            """(comp) => frappe.new_doc('Reimbursement Request', { company: comp })""",
                            primary_company,
                        )
                    else:
                        page.evaluate("(d) => frappe.new_doc(d)", dt)
                    page.wait_for_selector(".ashan-p2p-timeline-host", timeout=20000)
                    time.sleep(0.6)

                    # Verify picker button exists & opens modal
                    btn = page.locator("button", has_text=picker_btn_label).first
                    assert btn.is_visible(), f"[{dt}] Picker button '{picker_btn_label}' not visible"
                    btn.click()
                    if dt == "Reimbursement Request":
                        page.wait_for_selector(".rr-picker-modal", timeout=15000)
                        time.sleep(0.3)
                        _assert_clean_page_metrics(page, f"NativeForm:{dt}:Picker", check_picker_inline=True)
                        page.locator(".rr-picker-modal .btn-modal-close, .rr-picker-modal button:has-text('关闭')").first.click()
                    else:
                        page.wait_for_selector(".ashan-p2p-picker-dialog.show, .ashan-p2p-picker-dialog", timeout=15000)
                        time.sleep(0.4)
                        _assert_clean_page_metrics(page, f"NativeForm:{dt}:Picker", check_picker_inline=True)
                        cancel_btn = page.locator(".ashan-p2p-picker-dialog button:has-text('取消'), .ashan-p2p-picker-dialog .btn-modal-close").first
                        cancel_btn.click()
                    time.sleep(0.3)

                    if dt == "Payment Entry":
                        # Verify both Pay pickers are present on Pay and hidden on Receive
                        assert page.locator("button", has_text="从整算单选单").first.is_visible(), "Missing 从整算单选单 on Payment Entry Pay"
                        page.evaluate("() => cur_frm && cur_frm.set_value('payment_type', 'Receive')")
                        time.sleep(0.4)
                        assert page.locator("button", has_text="从未付款发票选单").count() == 0 or not page.locator("button", has_text="从未付款发票选单").first.is_visible(), (
                            "Payment Entry Receive must NOT display 从未付款发票选单"
                        )
                        assert page.locator("button", has_text="从整算单选单").count() == 0 or not page.locator("button", has_text="从整算单选单").first.is_visible(), (
                            "Payment Entry Receive must NOT display 从整算单选单"
                        )

                # Verify Purchase Invoice company field visible & required under All Companies ("")
                _set_work_context_company(page, "")
                page.evaluate("() => frappe.new_doc('Purchase Invoice')")
                page.wait_for_selector(".ashan-p2p-timeline-host", timeout=20000)
                time.sleep(0.5)
                pi_company_state = page.evaluate(
                    """() => {
                        const f = window.cur_frm && cur_frm.fields_dict && cur_frm.fields_dict.company;
                        const el = document.querySelector('[data-fieldname="company"]');
                        return {
                            hasField: Boolean(f),
                            hidden: f ? Number(f.df.hidden || 0) : -1,
                            reqd: f ? Number(f.df.reqd || 0) : -1,
                            domVisible: el ? (getComputedStyle(el).display !== "none" && !el.classList.contains("hide-control")) : false,
                        };
                    }"""
                )
                assert pi_company_state["hasField"] and pi_company_state["hidden"] == 0 and pi_company_state["reqd"] == 1 and pi_company_state["domVisible"], (
                    f"Purchase Invoice company field must remain visible & required under All Companies: {pi_company_state}"
                )
                _set_work_context_company(page, primary_company)
                page.screenshot(path=str(OUT_DIR / "v220_pi_all_company_1366.png"))

                # ------------------------------------------------------------------
                # Discover master data for Tests 4-6
                # ------------------------------------------------------------------
                items_res = api_call(
                    page,
                    "frappe.client.get_list",
                    {"doctype": "Item", "filters": {"is_stock_item": 1, "disabled": 0}, "fields": ["name", "item_name", "stock_uom"], "limit_page_length": 1},
                    "GET",
                )
                item_row = (items_res.get("data", {}).get("message") or [None])[0]
                assert item_row, "No active stock Item found for E2E verification"

                wh_res = api_call(
                    page,
                    "frappe.client.get_list",
                    {"doctype": "Warehouse", "filters": {"company": primary_company, "is_group": 0, "disabled": 0}, "fields": ["name"], "limit_page_length": 1},
                    "GET",
                )
                wh_row = (wh_res.get("data", {}).get("message") or [None])[0]
                assert wh_row, f"No Warehouse found for {primary_company}"

                sup_res = api_call(
                    page,
                    "frappe.client.get_list",
                    {"doctype": "Supplier", "filters": {"disabled": 0, "name": ["!=", "无票供应商"]}, "fields": ["name"], "limit_page_length": 1},
                    "GET",
                )
                sup_row = (sup_res.get("data", {}).get("message") or [None])[0]
                if not sup_row:
                    sup_res = api_call(
                        page,
                        "frappe.client.get_list",
                        {"doctype": "Supplier", "filters": {"disabled": 0}, "fields": ["name"], "limit_page_length": 1},
                        "GET",
                    )
                    sup_row = (sup_res.get("data", {}).get("message") or [None])[0]
                assert sup_row, "No active Supplier found for E2E verification"
                supplier_name = sup_row["name"]

                # Provision ephemeral employee & buyer
                _ensure_temp_user(page, emp_uid, tmp_pwd, ["Desk User", "Employee"], [primary_company])
                _ensure_temp_user(page, buyer_uid, tmp_pwd, ["Desk User", "Purchase User"], [primary_company])

                # Create Admin-owned MR, RR, PO, PR, PI for isolation tests
                today = time.strftime("%Y-%m-%d")
                admin_mr_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Material Request",
                            "material_request_type": "Purchase",
                            "company": primary_company,
                            "transaction_date": today,
                            "schedule_date": today,
                            "set_warehouse": wh_row["name"],
                            "items": [
                                {
                                    "item_code": item_row["name"],
                                    "qty": 2,
                                    "uom": item_row.get("stock_uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                    "schedule_date": today,
                                    "custom_line_remark": "Admin隔离测试MR",
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert admin_mr_res["ok"], f"Failed to insert Admin MR: {admin_mr_res}"
                admin_mr_name = admin_mr_res["data"]["message"]["name"]
                created_docs.append(("Material Request", admin_mr_name))

                admin_rr_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Reimbursement Request",
                            "company": primary_company,
                            "posting_date": today,
                            "title": "Admin隔离测试整算单",
                            "applicant": login_user,
                            "invoice_items": [
                                {
                                    "item_name": item_row.get("item_name") or item_row["name"],
                                    "qty": 1,
                                    "rate": 100.0,
                                    "amount": 100.0,
                                    "supplier": supplier_name,
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert admin_rr_res["ok"], f"Failed to insert Admin RR: {admin_rr_res}"
                admin_rr_name = admin_rr_res["data"]["message"]["name"]
                created_docs.append(("Reimbursement Request", admin_rr_name))

                admin_po_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Order",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "transaction_date": today,
                            "schedule_date": today,
                            "set_warehouse": wh_row["name"],
                            "items": [
                                {
                                    "item_code": item_row["name"],
                                    "qty": 2,
                                    "rate": 50.0,
                                    "uom": item_row.get("stock_uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                    "schedule_date": today,
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert admin_po_res["ok"], f"Failed to insert Admin PO: {admin_po_res}"
                admin_po_name = admin_po_res["data"]["message"]["name"]
                created_docs.append(("Purchase Order", admin_po_name))

                admin_pr_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Receipt",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "posting_date": today,
                            "set_warehouse": wh_row["name"],
                            "items": [
                                {
                                    "item_code": item_row["name"],
                                    "qty": 2,
                                    "rate": 50.0,
                                    "uom": item_row.get("stock_uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert admin_pr_res["ok"], f"Failed to insert Admin PR: {admin_pr_res}"
                admin_pr_name = admin_pr_res["data"]["message"]["name"]
                created_docs.append(("Purchase Receipt", admin_pr_name))

                admin_pi_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Invoice",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "posting_date": today,
                            "custom_invoice_type": "无发票",
                            "items": [
                                {
                                    "item_code": item_row["name"],
                                    "qty": 2,
                                    "rate": 50.0,
                                    "uom": item_row.get("stock_uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert admin_pi_res["ok"], f"Failed to insert Admin PI: {admin_pi_res}"
                admin_pi_name = admin_pi_res["data"]["message"]["name"]
                created_docs.append(("Purchase Invoice", admin_pi_name))

                # ------------------------------------------------------------------
                # TEST 4: MR/RR if_owner & PO/PR/PI Role/User if_owner via Permission Center
                # ------------------------------------------------------------------
                print("4. [Test 4] Verifying MR/RR if_owner isolation & PO/PR/PI role/user if_owner via Permission Center...")
                emp_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                emp_own_mr_name = ""
                try:
                    emp_page = emp_ctx.new_page()
                    login_page(emp_page, emp_uid, tmp_pwd)

                    # Employee creates own MR & RR
                    emp_mr_res = api_call(
                        emp_page,
                        "frappe.client.insert",
                        {
                            "doc": {
                                "doctype": "Material Request",
                                "material_request_type": "Purchase",
                                "company": primary_company,
                                "transaction_date": today,
                                "schedule_date": today,
                                "set_warehouse": wh_row["name"],
                                "items": [
                                    {
                                        "item_code": item_row["name"],
                                        "qty": 3,
                                        "uom": item_row.get("stock_uom") or "Nos",
                                        "warehouse": wh_row["name"],
                                        "schedule_date": today,
                                        "custom_line_remark": "员工本人申请测试",
                                    }
                                ],
                            }
                        },
                        "POST",
                    )
                    assert emp_mr_res["ok"], f"Employee failed to create own MR: {emp_mr_res}"
                    emp_own_mr_name = emp_mr_res["data"]["message"]["name"]
                    created_docs.append(("Material Request", emp_own_mr_name))

                    emp_rr_res = api_call(
                        emp_page,
                        "frappe.client.insert",
                        {
                            "doc": {
                                "doctype": "Reimbursement Request",
                                "company": primary_company,
                                "posting_date": today,
                                "title": "员工本人整算测试",
                                "applicant": emp_uid,
                                "invoice_items": [
                                    {
                                        "item_name": item_row.get("item_name") or item_row["name"],
                                        "qty": 1,
                                        "rate": 25.0,
                                        "amount": 25.0,
                                    }
                                ],
                            }
                        },
                        "POST",
                    )
                    assert emp_rr_res["ok"], f"Employee failed to create own RR: {emp_rr_res}"
                    emp_own_rr_name = emp_rr_res["data"]["message"]["name"]
                    created_docs.append(("Reimbursement Request", emp_own_rr_name))

                    # Verify employee sees own MR/RR, does NOT see Admin MR/RR, and gets 403 on direct get & mr_to_po
                    own_mr_list = api_call(emp_page, "frappe.client.get_list", {"doctype": "Material Request", "filters": {"name": emp_own_mr_name}, "fields": ["name"]}, "GET")
                    assert len(own_mr_list.get("data", {}).get("message") or []) == 1, f"Employee cannot list own MR: {own_mr_list}"
                    other_mr_list = api_call(emp_page, "frappe.client.get_list", {"doctype": "Material Request", "filters": {"name": admin_mr_name}, "fields": ["name"]}, "GET")
                    assert not (other_mr_list.get("data", {}).get("message") or []), f"Admin MR leaked to employee list: {other_mr_list}"

                    other_rr_list = api_call(emp_page, "frappe.client.get_list", {"doctype": "Reimbursement Request", "filters": {"name": admin_rr_name}, "fields": ["name"]}, "GET")
                    assert not (other_rr_list.get("data", {}).get("message") or []), f"Admin RR leaked to employee list: {other_rr_list}"

                    probing_expected_error = True
                    try:
                        get_other_mr = api_call(emp_page, "frappe.client.get", {"doctype": "Material Request", "name": admin_mr_name}, "GET")
                        assert get_other_mr["status"] == 403, f"Expected 403 on other user's MR, got {get_other_mr}"
                        get_other_rr = api_call(emp_page, "frappe.client.get", {"doctype": "Reimbursement Request", "name": admin_rr_name}, "GET")
                        assert get_other_rr["status"] == 403, f"Expected 403 on other user's RR, got {get_other_rr}"
                        mr_to_po_probe = api_call(
                            emp_page,
                            "ashan_cn_procurement.services.procurement_picker_service.get_pending_material_request_items",
                            {"company": primary_company},
                            "GET",
                        )
                        assert mr_to_po_probe["status"] == 403, f"Expected 403 for employee calling mr_to_po, got {mr_to_po_probe}"
                    finally:
                        probing_expected_error = False
                finally:
                    emp_ctx.close()

                # Verify buyer default company-wide PO/PR/PI access, then toggle if_owner by User & by Role via Permission Center
                buyer_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                try:
                    buyer_page = buyer_ctx.new_page()
                    login_page(buyer_page, buyer_uid, tmp_pwd)

                    for dt, dname in (("Purchase Order", admin_po_name), ("Purchase Receipt", admin_pr_name), ("Purchase Invoice", admin_pi_name)):
                        res_list = api_call(buyer_page, "frappe.client.get_list", {"doctype": dt, "filters": {"name": dname}, "fields": ["name"]}, "GET")
                        assert len(res_list.get("data", {}).get("message") or []) == 1, f"Buyer should see company {dt} {dname} by default: {res_list}"

                    # Toggle per-user if_owner via Permission Center UI drawer
                    page.goto(f"{SITE_URL}/desk/permission-center", wait_until="networkidle", timeout=30000)
                    page.wait_for_selector(".ashan-permission-center-page", timeout=20000)
                    page.click("#pc-tab-btn-people")
                    page.wait_for_selector("#pc-p-tbody tr", timeout=15000)
                    page.fill("#pc-p-search", buyer_uid)
                    time.sleep(0.3)
                    page.locator(".pc-btn-edit-person").first.click()
                    page.wait_for_selector("#pc-person-drawer.is-open", timeout=10000)
                    for dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
                        chk = page.locator(f"#pc-dr-p2p-owner-list input.pc-dr-p2p-owner-input[value='{dt}']")
                        if not chk.is_checked():
                            chk.check()
                    page.click("#pc-btn-dr-save")
                    page.wait_for_selector("#pc-person-drawer.is-open", state="hidden", timeout=30000)
                    time.sleep(0.5)

                    # Verify buyer is immediately restricted on PO/PR/PI
                    probing_expected_error = True
                    try:
                        for dt, dname in (("Purchase Order", admin_po_name), ("Purchase Receipt", admin_pr_name), ("Purchase Invoice", admin_pi_name)):
                            res_list = api_call(buyer_page, "frappe.client.get_list", {"doctype": dt, "filters": {"name": dname}, "fields": ["name"]}, "GET")
                            assert not (res_list.get("data", {}).get("message") or []), f"Per-user if_owner failed to hide {dt} {dname}: {res_list}"
                            res_get = api_call(buyer_page, "frappe.client.get", {"doctype": dt, "name": dname}, "GET")
                            assert res_get["status"] == 403, f"Expected 403 for {dt} {dname} under per-user if_owner, got {res_get}"
                    finally:
                        probing_expected_error = False

                    # Uncheck per-user if_owner and verify restoration
                    clear_user_res = api_call(
                        page,
                        "ashan_cn_procurement.services.authorization_service.save_p2p_if_owner_policy",
                        {"target_type": "user", "target_name": buyer_uid, "doctypes": []},
                        "POST",
                    )
                    assert clear_user_res["ok"], f"Failed to clear user if_owner: {clear_user_res}"
                    for dt, dname in (("Purchase Order", admin_po_name), ("Purchase Receipt", admin_pr_name), ("Purchase Invoice", admin_pi_name)):
                        res_list = api_call(buyer_page, "frappe.client.get_list", {"doctype": dt, "filters": {"name": dname}, "fields": ["name"]}, "GET")
                        assert len(res_list.get("data", {}).get("message") or []) == 1, f"Unchecking user if_owner did not restore {dt} {dname}"

                    # Toggle per-role if_owner for Purchase User via Permission Center Role Drawer
                    page.click("#pc-btn-open-role-if-owner")
                    page.wait_for_selector("#pc-role-if-owner-drawer.is-open", timeout=10000)
                    page.fill("#pc-ri-search", "Purchase User")
                    time.sleep(0.2)
                    for dt in ("Purchase Order", "Purchase Receipt", "Purchase Invoice"):
                        r_chk = page.locator(f"#pc-ri-list input.pc-ri-role-chk[data-role-name='Purchase User'][data-p2p-doctype='{dt}']")
                        if not r_chk.is_checked():
                            r_chk.check()
                    with page.expect_response(
                        lambda r: "save_p2p_if_owner_policy" in r.url and r.request.method == "POST",
                        timeout=20000,
                    ) as role_save_resp:
                        page.locator("#pc-ri-list button.pc-btn-save-role-if-owner[data-role-name='Purchase User']").click()
                    assert role_save_resp.value.status == 200, f"Role if_owner UI save failed: {role_save_resp.value.status}"
                    time.sleep(0.3)
                    page.click("#pc-btn-ri-close")

                    probing_expected_error = True
                    try:
                        for dt, dname in (("Purchase Order", admin_po_name), ("Purchase Receipt", admin_pr_name), ("Purchase Invoice", admin_pi_name)):
                            res_list = api_call(buyer_page, "frappe.client.get_list", {"doctype": dt, "filters": {"name": dname}, "fields": ["name"]}, "GET")
                            assert not (res_list.get("data", {}).get("message") or []), f"Per-role if_owner failed to hide {dt} {dname}: {res_list}"
                    finally:
                        probing_expected_error = False

                    # Uncheck per-role if_owner & restore company-wide view
                    clear_role_res = api_call(
                        page,
                        "ashan_cn_procurement.services.authorization_service.save_p2p_if_owner_policy",
                        {"target_type": "role", "target_name": "Purchase User", "doctypes": initial_role_map.get("Purchase User", [])},
                        "POST",
                    )
                    assert clear_role_res["ok"], f"Failed to restore role if_owner: {clear_role_res}"
                    for dt, dname in (("Purchase Order", admin_po_name), ("Purchase Receipt", admin_pr_name), ("Purchase Invoice", admin_pi_name)):
                        res_list = api_call(buyer_page, "frappe.client.get_list", {"doctype": dt, "filters": {"name": dname}, "fields": ["name"]}, "GET")
                        assert len(res_list.get("data", {}).get("message") or []) == 1, f"Restoring role if_owner did not restore {dt} {dname}"
                finally:
                    buyer_ctx.close()

                # ------------------------------------------------------------------
                # TEST 5: Bottom-Left Company Selector Sync
                # ------------------------------------------------------------------
                print("5. [Test 5] Verifying bottom-left company selector sync across native lists & stats...")
                page.goto(f"{SITE_URL}/desk/purchase-invoice", wait_until="networkidle", timeout=30000)
                page.wait_for_selector(".ashan-p2p-list-stats-strip", timeout=20000)
                _click_sidebar_company(page, primary_company)
                time.sleep(0.6)
                pi_single_stats = api_call(
                    page,
                    "ashan_cn_procurement.services.procurement_picker_service.get_p2p_doctype_list_stats",
                    {"doctype": "Purchase Invoice", "company": primary_company},
                    "GET",
                )
                assert pi_single_stats["ok"] and pi_single_stats["data"]["message"]["company"] == primary_company, pi_single_stats
                single_filters = page.evaluate("() => (window.cur_list && cur_list.filter_area && cur_list.filter_area.get()) || []")
                assert any(isinstance(f, list) and len(f) >= 4 and f[1] == "company" and f[3] == primary_company for f in single_filters), (
                    f"Single-company filter missing after sidebar toggle: {single_filters}"
                )

                _click_sidebar_company(page, "")
                time.sleep(0.6)
                all_filters = page.evaluate("() => (window.cur_list && cur_list.filter_area && cur_list.filter_area.get()) || []")
                assert not any(isinstance(f, list) and len(f) >= 2 and f[1] == "company" for f in all_filters), (
                    f"Company filter not cleared under All Companies: {all_filters}"
                )
                pi_all_stats = api_call(
                    page,
                    "ashan_cn_procurement.services.procurement_picker_service.get_p2p_doctype_list_stats",
                    {"doctype": "Purchase Invoice", "company": ""},
                    "GET",
                )
                assert pi_all_stats["ok"] and pi_all_stats["data"]["message"]["total_count"] >= pi_single_stats["data"]["message"]["total_count"], (
                    f"All-company total_count should be >= single-company count: {pi_all_stats} vs {pi_single_stats}"
                )

                # Verify Payment Entry Pay list keeps payment_type = "Pay" across company switches
                page.evaluate("() => frappe.set_route('List', 'Payment Entry', { payment_type: 'Pay' })")
                page.wait_for_selector(".ashan-p2p-list-stats-strip", timeout=20000)
                time.sleep(0.6)
                _click_sidebar_company(page, primary_company)
                time.sleep(0.6)
                pe_filters = page.evaluate("() => (window.cur_list && cur_list.filter_area && cur_list.filter_area.get()) || []")
                assert any(isinstance(f, list) and len(f) >= 4 and f[1] == "payment_type" and f[3] == "Pay" for f in pe_filters), (
                    f"Payment Entry lost payment_type=Pay filter after company switch: {pe_filters}"
                )
                assert any(isinstance(f, list) and len(f) >= 4 and f[1] == "company" and f[3] == primary_company for f in pe_filters), (
                    f"Payment Entry missing company filter: {pe_filters}"
                )

                # Verify unauthorized company access rejected for single-company employee
                emp_scope_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                try:
                    emp_scope_page = emp_scope_ctx.new_page()
                    login_page(emp_scope_page, emp_uid, tmp_pwd)
                    if secondary_company != primary_company:
                        probing_expected_error = True
                        try:
                            unauth_stats = api_call(
                                emp_scope_page,
                                "ashan_cn_procurement.services.procurement_picker_service.get_p2p_doctype_list_stats",
                                {"doctype": "Material Request", "company": secondary_company},
                                "GET",
                            )
                            assert unauth_stats["status"] == 403, f"Unauthorized company stats leaked: {unauth_stats}"
                        finally:
                            probing_expected_error = False
                finally:
                    emp_scope_ctx.close()

                # ------------------------------------------------------------------
                # TEST 6: MR Downstream Timeline & Strict Redaction
                # ------------------------------------------------------------------
                print("6. [Test 6] Verifying MR downstream P2P timeline & strict commercial redaction...")
                assert emp_own_mr_name, "Employee own MR missing for Test 6"
                # Submit employee's MR as admin, then build linked PO -> PR -> PI -> PE
                sub_mr = api_call(
                    page,
                    "frappe.client.get",
                    {"doctype": "Material Request", "name": emp_own_mr_name},
                    "GET",
                )
                mr_doc = sub_mr["data"]["message"]
                mr_item = mr_doc["items"][0]
                if int(mr_doc.get("docstatus") or 0) == 0:
                    mr_sub_res = api_call(page, "frappe.client.submit", {"doc": mr_doc}, "POST")
                    assert mr_sub_res["ok"], f"Failed to submit MR {emp_own_mr_name}: {mr_sub_res}"

                po_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Order",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "transaction_date": today,
                            "schedule_date": today,
                            "set_warehouse": wh_row["name"],
                            "items": [
                                {
                                    "item_code": mr_item["item_code"],
                                    "qty": 3,
                                    "rate": 123.45,
                                    "uom": mr_item.get("uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                    "schedule_date": today,
                                    "material_request": emp_own_mr_name,
                                    "material_request_item": mr_item["name"],
                                    "custom_line_remark": mr_item.get("custom_line_remark") or "",
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert po_res["ok"], f"Failed to insert linked PO: {po_res}"
                linked_po = po_res["data"]["message"]
                created_docs.append(("Purchase Order", linked_po["name"]))
                po_sub = api_call(page, "frappe.client.submit", {"doc": linked_po}, "POST")
                assert po_sub["ok"], f"Failed to submit linked PO: {po_sub}"
                po_doc_sub = po_sub["data"]["message"]
                po_item = po_doc_sub["items"][0]

                pr_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Receipt",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "posting_date": today,
                            "set_warehouse": wh_row["name"],
                            "items": [
                                {
                                    "item_code": po_item["item_code"],
                                    "qty": 3,
                                    "rate": 123.45,
                                    "uom": po_item.get("uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                    "purchase_order": po_doc_sub["name"],
                                    "purchase_order_item": po_item["name"],
                                    "material_request": emp_own_mr_name,
                                    "material_request_item": mr_item["name"],
                                    "custom_line_remark": mr_item.get("custom_line_remark") or "",
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert pr_res["ok"], f"Failed to insert linked PR: {pr_res}"
                linked_pr = pr_res["data"]["message"]
                created_docs.append(("Purchase Receipt", linked_pr["name"]))
                pr_sub = api_call(page, "frappe.client.submit", {"doc": linked_pr}, "POST")
                assert pr_sub["ok"], f"Failed to submit linked PR: {pr_sub}"
                pr_doc_sub = pr_sub["data"]["message"]
                pr_item = pr_doc_sub["items"][0]

                pi_bill_no = f"E2EINV-{secrets.token_hex(4).upper()}"
                pi_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "Purchase Invoice",
                            "company": primary_company,
                            "supplier": supplier_name,
                            "posting_date": today,
                            "custom_invoice_type": "普通发票",
                            "bill_no": pi_bill_no,
                            "bill_date": today,
                            "items": [
                                {
                                    "item_code": pr_item["item_code"],
                                    "qty": 3,
                                    "rate": 123.45,
                                    "uom": pr_item.get("uom") or "Nos",
                                    "warehouse": wh_row["name"],
                                    "purchase_receipt": pr_doc_sub["name"],
                                    "pr_detail": pr_item["name"],
                                    "purchase_order": po_doc_sub["name"],
                                    "po_detail": po_item["name"],
                                    "material_request": emp_own_mr_name,
                                    "material_request_item": mr_item["name"],
                                    "custom_line_remark": mr_item.get("custom_line_remark") or "",
                                }
                            ],
                        }
                    },
                    "POST",
                )
                assert pi_res["ok"], f"Failed to insert linked PI: {pi_res}"
                linked_pi = pi_res["data"]["message"]
                created_docs.append(("Purchase Invoice", linked_pi["name"]))
                pi_sub = api_call(page, "frappe.client.submit", {"doc": linked_pi}, "POST")
                assert pi_sub["ok"], f"Failed to submit linked PI: {pi_sub}"
                pi_doc_sub = pi_sub["data"]["message"]

                # Create linked Payment Entry (if payable & bank/cash account exist)
                acct_res = api_call(
                    page,
                    "frappe.client.get_list",
                    {
                        "doctype": "Account",
                        "filters": {"company": primary_company, "is_group": 0, "account_type": ["in", ["Bank", "Cash"]]},
                        "fields": ["name", "account_currency"],
                        "limit_page_length": 1,
                    },
                    "GET",
                )
                pay_acct = (acct_res.get("data", {}).get("message") or [None])[0]
                if pay_acct and float(pi_doc_sub.get("outstanding_amount") or 0) > 0:
                    out_amt = float(pi_doc_sub["outstanding_amount"])
                    pe_res = api_call(
                        page,
                        "frappe.client.insert",
                        {
                            "doc": {
                                "doctype": "Payment Entry",
                                "payment_type": "Pay",
                                "company": primary_company,
                                "posting_date": today,
                                "party_type": "Supplier",
                                "party": pi_doc_sub["supplier"],
                                "paid_from": pay_acct["name"],
                                "paid_to": pi_doc_sub["credit_to"],
                                "paid_amount": out_amt,
                                "received_amount": out_amt,
                                "reference_no": f"E2E-{emp_own_mr_name}",
                                "reference_date": today,
                                "references": [
                                    {
                                        "reference_doctype": "Purchase Invoice",
                                        "reference_name": pi_doc_sub["name"],
                                        "total_amount": float(pi_doc_sub.get("grand_total") or out_amt),
                                        "outstanding_amount": out_amt,
                                        "allocated_amount": out_amt,
                                    }
                                ],
                            }
                        },
                        "POST",
                    )
                    if pe_res.get("ok"):
                        linked_pe = pe_res["data"]["message"]
                        created_docs.append(("Payment Entry", linked_pe["name"]))
                        api_call(page, "frappe.client.submit", {"doc": linked_pe}, "POST")

                # Admin / Purchase user sees UNREDACTED timeline
                admin_tl = api_call(
                    page,
                    "ashan_cn_procurement.services.procurement_picker_service.get_document_p2p_timeline",
                    {"doctype": "Material Request", "name": emp_own_mr_name},
                    "GET",
                )
                assert admin_tl["ok"], f"Admin timeline failed: {admin_tl}"
                admin_tl_msg = admin_tl["data"]["message"]
                assert admin_tl_msg["redacted"] is False, f"Expected unredacted timeline for Admin: {admin_tl_msg}"
                admin_stages = {s["stage_key"]: s for s in admin_tl_msg["p2p_stages"]}
                assert admin_stages["po"]["docs"] and admin_stages["po"]["docs"][0].get("supplier"), "Admin PO stage missing supplier"
                assert admin_stages["pr"]["docs"] and admin_stages["pi"]["docs"], "Admin PR/PI stage docs missing"

                # Employee sees REDACTED timeline API & native MR Form DOM
                emp_tl_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                try:
                    emp_tl_page = emp_tl_ctx.new_page()
                    login_page(emp_tl_page, emp_uid, tmp_pwd)

                    emp_tl = api_call(
                        emp_tl_page,
                        "ashan_cn_procurement.services.procurement_picker_service.get_document_p2p_timeline",
                        {"doctype": "Material Request", "name": emp_own_mr_name},
                        "GET",
                    )
                    assert emp_tl["ok"], f"Employee timeline failed: {emp_tl}"
                    emp_tl_msg = emp_tl["data"]["message"]
                    assert emp_tl_msg["redacted"] is True, f"Expected redacted=True for employee: {emp_tl_msg}"
                    all_keys = _collect_dict_keys(emp_tl_msg)
                    leaked_keys = all_keys & REDACTION_BANNED_KEYS
                    assert not leaked_keys, f"Redacted timeline API leaked commercial keys: {sorted(leaked_keys)}"

                    emp_stages = {s["stage_key"]: s for s in emp_tl_msg["p2p_stages"]}
                    for st_key in ("po", "pr", "pi"):
                        st_obj = emp_stages[st_key]
                        assert st_obj["docs"], f"Employee MR timeline missing downstream {st_key} docs: {st_obj}"
                        assert st_obj["status_label"] and st_obj["status_label"] != "未开始", f"Invalid {st_key} status: {st_obj}"
                        assert st_obj["qty_summary"] and st_obj["timestamp"], f"Missing qty/timestamp on {st_key}: {st_obj}"
                        for d_entry in st_obj["docs"]:
                            assert d_entry.get("clickable") is False, f"Unauthorized {st_key} doc must not be clickable: {d_entry}"

                    # Open native Material Request Form as employee & verify DOM redaction
                    emp_tl_page.goto(f"{SITE_URL}/desk/material-request/{emp_own_mr_name}", wait_until="networkidle", timeout=30000)
                    emp_tl_page.wait_for_selector(".ashan-p2p-timeline-host .ashan-p2p-stages-strip", timeout=20000)
                    time.sleep(0.8)
                    dom_audit = emp_tl_page.evaluate(
                        """({ supplierName, actualSupplier }) => {
                            const host = document.querySelector(".ashan-p2p-timeline-host");
                            const hostText = host ? (host.innerText || "") : "";
                            const pageText = document.body.innerText || "";
                            const gridVisibleCols = Array.from(
                                document.querySelectorAll('[data-fieldname="items"] .grid-heading-row .grid-static-col')
                            ).filter((el) => getComputedStyle(el).display !== "none").map((el) => el.getAttribute("data-fieldname"));
                            return {
                                hostText,
                                hasRedactedBadge: Boolean(host && host.querySelector(".ashan-p2p-redacted-badge")),
                                supplierLeakedInHost: (supplierName && hostText.includes(supplierName)) || (actualSupplier && hostText.includes(actualSupplier)),
                                supplierLeakedInPage: (supplierName && pageText.includes(supplierName)) || (actualSupplier && pageText.includes(actualSupplier)),
                                amountLeakedInHost: /370\\.35|123\\.45/.test(hostText),
                                amountLeakedInPage: /370\\.35|123\\.45/.test(pageText),
                                gridVisibleCols,
                            };
                        }""",
                        {"supplierName": supplier_name, "actualSupplier": str(pi_doc_sub.get("supplier_name") or supplier_name)},
                    )
                    assert dom_audit["hasRedactedBadge"], f"Missing redacted notice badge on employee MR Form: {dom_audit}"
                    assert not dom_audit["supplierLeakedInHost"] and not dom_audit["supplierLeakedInPage"], (
                        f"Supplier leaked into employee MR Form DOM: {dom_audit}"
                    )
                    assert not dom_audit["amountLeakedInHost"] and not dom_audit["amountLeakedInPage"], (
                        f"Rate/amount leaked into employee MR Form DOM: {dom_audit}"
                    )
                    assert "rate" not in dom_audit["gridVisibleCols"] and "amount" not in dom_audit["gridVisibleCols"], (
                        f"rate/amount columns still visible in employee MR items grid: {dom_audit}"
                    )
                    emp_tl_page.screenshot(path=str(OUT_DIR / "v220_emp_mr_redacted_timeline_1366.png"))
                finally:
                    emp_tl_ctx.close()

            finally:
                print("7. Cleaning up ephemeral test documents, users, policies, and restoring flags...")
                probing_expected_error = True
                try:
                    for dt, dname in reversed(created_docs):
                        _cleanup_doc(page, dt, dname)
                finally:
                    probing_expected_error = False

                if initial_role_map is not None:
                    api_call(
                        page,
                        "ashan_cn_procurement.services.authorization_service.save_p2p_if_owner_policy",
                        {"target_type": "role", "target_name": "Purchase User", "doctypes": initial_role_map.get("Purchase User", [])},
                        "POST",
                    )
                if initial_user_map is not None:
                    api_call(
                        page,
                        "ashan_cn_procurement.services.authorization_service.save_p2p_if_owner_policy",
                        {"target_type": "user", "target_name": buyer_uid, "doctypes": initial_user_map.get(buyer_uid, [])},
                        "POST",
                    )

                probing_expected_error = True
                try:
                    _cleanup_temp_user(page, emp_uid)
                    _cleanup_temp_user(page, buyer_uid)
                finally:
                    probing_expected_error = False

                if initial_flags is not None:
                    api_call(
                        page,
                        "ashan_cn_procurement.services.authorization_service.set_procurement_p2p_flags",
                        {"p2p_flags": initial_flags, "rollback_all": 0},
                        "POST",
                    )

            browser.close()
    finally:
        if ephemeral_admin:
            _cleanup_ephemeral_admin(ephemeral_admin[0])

    if failed_requests:
        print("Failed HTTP requests:", failed_requests)
    assert not failed_requests, f"Unexpected HTTP >=400 responses: {failed_requests}"
    assert not console_errors, f"Browser console errors detected: {console_errors}"
    assert not page_errors, f"Uncaught page errors detected: {page_errors}"
    print("ALL v2.2.0 LIVE P2P E2E VERIFICATIONS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
