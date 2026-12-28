#!/usr/bin/env python3
"""Live Playwright & API verification for Permission Center & R4 baseline convergence."""

from __future__ import annotations

import base64
import json
import os
import secrets
import sys
import time
from pathlib import Path
from urllib.parse import quote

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


def _provision_ephemeral_admin() -> tuple[str, str] | None:
    """Create a temporary System Manager account via bench execute when .env has no password."""
    if ADMIN_USER and ADMIN_PWD:
        return None
    from scripts.sync_and_migrate import connect_ssh, run_cmd

    email = "verify.pc.admin.tmp@example.com"
    pwd = f"VerifyAdmin#{secrets.token_hex(6)}"
    _cleanup_ephemeral_admin(email)
    payload = {
        "doc": {
            "doctype": "User",
            "email": email,
            "first_name": "Verify Admin",
            "enabled": 1,
            "user_type": "System User",
            "send_welcome_email": 0,
            "new_password": pwd,
            "roles": [{"role": "System Manager"}, {"role": "Desk User"}],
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
        list_kwargs = json.dumps({"doctype": "User Permission", "filters": {"user": email}, "fields": ["name"]})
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
                del_up = json.dumps({"doctype": "User Permission", "name": row["name"]})
                run_cmd(
                    client,
                    f"docker exec -u frappe -w /home/frappe/frappe-bench erpnext16 "
                    f"bench --site site1.local execute frappe.client.delete --kwargs '{del_up}'",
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
        page.wait_for_load_state("networkidle")
        time.sleep(1.5)


def main() -> int:
    console_errors: list[str] = []
    page_errors: list[str] = []
    failed_requests: list[str] = []
    ephemeral_admin = _provision_ephemeral_admin()
    login_user, login_pwd = ephemeral_admin if ephemeral_admin else (ADMIN_USER, ADMIN_PWD)

    try:
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=True)
            context = browser.new_context(viewport={"width": 1366, "height": 768})
            page = context.new_page()
            page.on("console", lambda msg: console_errors.append(msg.text) if msg.type == "error" else None)
            page.on("pageerror", lambda exc: page_errors.append(str(exc)))
            page.on("response", lambda resp: failed_requests.append(f"{resp.status} {resp.url}") if resp.status >= 400 and "frappe.client.delete" not in resp.url else None)

            print(f"1. Logging in as {login_user} at {SITE_URL}...")
            login_page(page, login_user, login_pwd)

            print("2. Navigating to /desk/permission-center at 1366x768...")
            page.goto(f"{SITE_URL}/desk/permission-center", wait_until="networkidle")
            page.wait_for_selector(".ashan-permission-center-page", timeout=20000)
            page.wait_for_function(
                "() => document.querySelectorAll('#pc-g-list .pc-group-item').length > 0",
                timeout=15000,
            )
            time.sleep(0.8)

            # R1 & R2 UI/UX invariants
            ui_audit = page.evaluate(
                """() => {
                    const root = document.querySelector(".ashan-permission-center-page");
                    const tabs = Array.from(root.querySelectorAll(".pc-main-tab")).map((el) => el.textContent.trim());
                    const text = root.innerText || "";
                    const hasZhParen = /[（）]/.test(text);
                    const hasStaticSample = ["祺富汽配", "张淑芬", "王志强", "ashan.cn", "QF-00", "JZ-00"].some((s) => text.includes(s));
                    const inlineStyles = root.querySelectorAll("[style]").length;
                    const backdrops = Array.from(root.querySelectorAll(".ashan-slide-drawer-backdrop, .ashan-backdrop-modal")).map((el) => {
                        const cs = getComputedStyle(el);
                        return cs.backdropFilter || cs.webkitBackdropFilter || "none";
                    });
                    const docOverflow = document.documentElement.scrollWidth > window.innerWidth;
                    const headerStats = (root.querySelector("#pc-hdr-stats")?.textContent || "").trim();
                    return { tabs, hasZhParen, hasStaticSample, inlineStyles, backdrops, docOverflow, headerStats };
                }"""
            )
            print("UI audit:", json.dumps(ui_audit, ensure_ascii=False))
            assert ui_audit["tabs"] == ["权限组管理", "员工与公司范围"], f"Unexpected tabs: {ui_audit['tabs']}"
            assert not ui_audit["hasZhParen"], "Found explanatory Chinese parentheses in Permission Center UI"
            assert not ui_audit["hasStaticSample"], "Found static sample string in Permission Center UI"
            assert ui_audit["inlineStyles"] == 0, f"Found {ui_audit['inlineStyles']} inline styles"
            assert all(b in ("none", "") for b in ui_audit["backdrops"]), f"Found backdrop-filter: {ui_audit['backdrops']}"
            assert not ui_audit["docOverflow"], "Horizontal document overflow at 1366x768"

            page.screenshot(path=str(OUT_DIR / "permission_center_groups_members_1366.png"))

            # Sub-tab: Permission Matrix
            print("3. Verifying 4-tier matrix sub-tab & switches...")
            page.click("#pc-sub-btn-matrix")
            page.wait_for_selector("#pc-gd-p-tbody tr", timeout=10000)
            matrix_info = page.evaluate(
                """() => {
                    const rows = document.querySelectorAll("#pc-gd-p-tbody tr").length;
                    const confLabel = document.querySelector("#pc-card-conf-rag .ashan-toggle-card-title")?.textContent?.trim();
                    const maskLabel = document.querySelector("#pc-card-mask-stock .ashan-toggle-card-title")?.textContent?.trim();
                    return { rows, confLabel, maskLabel };
                }"""
            )
            print("Matrix info:", json.dumps(matrix_info, ensure_ascii=False))
            assert matrix_info["rows"] >= 15, f"Expected >= 15 pages in matrix, got {matrix_info['rows']}"
            assert matrix_info["confLabel"] == "可看机密费用与受限单据"
            assert matrix_info["maskLabel"] == "库存台账屏蔽单价与金额"
            page.screenshot(path=str(OUT_DIR / "permission_center_matrix_1366.png"))

            # Sub-tab: Members + Roster Picker Modal
            page.click("#pc-sub-btn-members")
            page.click("#pc-btn-add-stf")
            page.wait_for_selector("#pc-picker-modal.is-open #pc-pk-tbody tr", timeout=10000)
            picker_rows = page.locator("#pc-pk-tbody tr").count()
            assert picker_rows >= 3, f"Expected >= 3 dynamic people in picker, got {picker_rows}"
            page.screenshot(path=str(OUT_DIR / "permission_center_picker_1366.png"))
            page.click("#pc-btn-pk-cancel")

            # Main Tab 2: People & Company Scope
            print("4. Verifying People & Company Scope tab and person drawer...")
            page.click("#pc-tab-btn-people")
            page.wait_for_selector("#pc-p-tbody tr", timeout=10000)
            people_text = page.locator("#pc-p-tbody").inner_text()
            assert "吉众" in people_text or "祺富" in people_text, "Dynamic companies missing in people table"
            page.screenshot(path=str(OUT_DIR / "permission_center_people_1366.png"))

            # Open Person Drawer for first clickable row
            first_edit_btn = page.locator(".pc-btn-edit-person:not(:disabled)").first
            first_edit_btn.click()
            page.wait_for_selector("#pc-person-drawer.is-open", timeout=10000)
            page.screenshot(path=str(OUT_DIR / "permission_center_person_drawer_1366.png"))
            page.click("#pc-btn-dr-cancel")

            # Sandbox Drawer
            print("5. Verifying Sandbox & Audit drawers...")
            page.click("#pc-btn-open-sandbox")
            page.wait_for_selector("#pc-sandbox-drawer.is-open", timeout=10000)
            page.wait_for_function(
                "() => ['200 允许', '403 拒绝访问'].includes((document.querySelector('#pc-sb-verdict')?.textContent || '').trim())",
                timeout=10000,
            )
            page.screenshot(path=str(OUT_DIR / "permission_center_sandbox_1366.png"))
            page.click("#pc-btn-sb-close")

            # Audit Drawer
            page.click("#pc-btn-open-audit")
            page.wait_for_selector("#pc-audit-drawer.is-open", timeout=10000)
            page.screenshot(path=str(OUT_DIR / "permission_center_audit_1366.png"))
            page.click("#pc-btn-au-close")

            # Verify bootstrap API & baseline_status & unrelated users intact
            print("6. Verifying bootstrap payload and unrelated User Permissions...")
            boot_resp = api_call(
                page,
                "ashan_cn_procurement.services.authorization_service.get_permission_center_bootstrap",
                {},
                "GET",
            )
            assert boot_resp["ok"], f"Bootstrap API failed: {boot_resp}"
            msg = boot_resp["data"]["message"]
            assert msg["baseline_status"]["purchase_roles_stripped"] is True, msg["baseline_status"]
            assert msg["baseline_status"]["accounting_workspace_restricted"] is True, msg["baseline_status"]
            groups_by_name = {g["group_name"]: g for g in msg["groups"]}
            assert "财务组" in groups_by_name and len(groups_by_name["财务组"]["perms"]) >= 8, groups_by_name.get("财务组")
            assert "总经办全览组" in groups_by_name and len(groups_by_name["总经办全览组"]["perms"]) >= 20, groups_by_name.get("总经办全览组")
            assert len(msg["audits"]) >= 1, "Expected >= 1 persisted audit record"
            by_uid = {row["user_id"]: row for row in msg["people"] if row.get("user_id")}
            assert by_uid["lichuanfeng@tianjinjizhong.com"]["scope_companies"] == ["天津吉众科技有限公司"]
            assert by_uid["mi@tianjinqifu.com"]["scope_companies"] == ["天津祺富机械加工有限公司"]

            # Create ephemeral test users via Administrator REST API to verify live R4 runtime behavior, then delete.
            ephemeral_pwd = "TempVerify#2026"
            stock_uid = "verify.stock.tmp@example.com"
            purchase_uid = "verify.purchase.tmp@example.com"

            def ensure_temp_user(email: str, role: str) -> None:
                cleanup_temp_user(email)
                res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "User",
                            "email": email,
                            "first_name": role,
                            "enabled": 1,
                            "user_type": "System User",
                            "send_welcome_email": 0,
                            "new_password": ephemeral_pwd,
                            "roles": [{"role": role}, {"role": "Desk User"}],
                        }
                    },
                    "POST",
                )
                assert res["ok"], f"Failed to create temp user {email}: {res}"
                up_res = api_call(
                    page,
                    "frappe.client.insert",
                    {
                        "doc": {
                            "doctype": "User Permission",
                            "user": email,
                            "allow": "Company",
                            "for_value": "天津吉众科技有限公司",
                            "apply_to_all_doctypes": 1,
                        }
                    },
                    "POST",
                )
                assert up_res["ok"], f"Failed to create temp User Permission for {email}: {up_res}"

            def cleanup_temp_user(email: str) -> None:
                existing_ups = api_call(
                    page,
                    "frappe.client.get_list",
                    {"doctype": "User Permission", "filters": {"user": email}, "fields": ["name"]},
                    "GET",
                )
                for row in (existing_ups.get("data", {}).get("message") or []):
                    api_call(page, "frappe.client.delete", {"doctype": "User Permission", "name": row["name"]}, "POST")
                existing_users = api_call(
                    page,
                    "frappe.client.get_list",
                    {"doctype": "User", "filters": {"name": email}, "fields": ["name"]},
                    "GET",
                )
                if existing_users.get("data", {}).get("message"):
                    api_call(page, "frappe.client.delete", {"doctype": "User", "name": email}, "POST")

            try:
                print("7. Testing live Stock User amount masking on stock-ledger-workbench...")
                ensure_temp_user(stock_uid, "Stock User")
                s_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                s_page = s_ctx.new_page()
                login_page(s_page, stock_uid, ephemeral_pwd)
                s_page.goto(f"{SITE_URL}/desk/stock-ledger-workbench", wait_until="networkidle")
                s_page.wait_for_selector(".sl-mode-seg", timeout=15000)
                time.sleep(1.0)
                amt_hidden = s_page.evaluate(
                    """() => {
                        const btn = document.querySelector(".sl-mode-seg .ashan-segment-btn[data-mode='amount']");
                        if (!btn) return true;
                        return btn.classList.contains("ashan-hidden") || getComputedStyle(btn).display === "none";
                    }"""
                )
                assert amt_hidden, "Amount toggle button must remain hidden for Stock User"
                sum_resp = api_call(
                    s_page,
                    "ashan_cn_procurement.ashan_cn_procurement.page.stock_ledger_workbench.stock_ledger_workbench.get_stock_summary",
                    {"company": "天津吉众科技有限公司", "from_date": "2026-12-01", "to_date": "2026-12-28"},
                    "GET",
                )
                assert sum_resp["ok"], f"Stock summary failed for Stock User: {sum_resp}"
                sum_msg = sum_resp["data"]["message"]
                assert sum_msg["can_view_amount"] is False
                assert sum_msg["mask_stock_amount"] is True
                for banned_k in ("total_opening_val", "total_in_val", "total_out_val", "total_closing_val"):
                    assert banned_k not in (sum_msg.get("kpis") or {}), f"Leaked {banned_k}"
                for item in (sum_msg.get("items") or [])[:5]:
                    for banned_k in ("opening_rate", "opening_val", "in_rate", "in_val", "out_rate", "out_val", "closing_rate", "closing_val"):
                        assert banned_k not in item, f"Leaked {banned_k} on item"
                s_page.screenshot(path=str(OUT_DIR / "stock_user_masked_1366.png"))
                s_ctx.close()

                print("8. Testing live Purchase User block on restricted finance pages & APIs...")
                ensure_temp_user(purchase_uid, "Purchase User")
                p_ctx = browser.new_context(viewport={"width": 1366, "height": 768})
                p_page = p_ctx.new_page()
                login_page(p_page, purchase_uid, ephemeral_pwd)

                blocked_endpoints = [
                    ("ashan_cn_procurement.ashan_cn_procurement.page.qifu_billing_workbench.qifu_billing_workbench.get_qifu_billing_data", {"period_month": "2026-12"}, "POST"),
                    ("ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.get_jizhong_billing_data", {"period_month": "2026-12"}, "POST"),
                    ("ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_picker_overview_kpis", {}, "GET"),
                    ("ashan_cn_procurement.services.wire_transfer_service.get_wire_transfer_overview_kpis", {}, "GET"),
                    ("ashan_cn_procurement.services.authorization_service.get_permission_center_bootstrap", {}, "GET"),
                ]
                for ep, ep_args, http_m in blocked_endpoints:
                    r = api_call(p_page, ep, ep_args, http_m)
                    assert r["status"] == 403, f"Expected 403 for Purchase User calling {ep}, got {r}"

                p_ctx.close()
            finally:
                cleanup_temp_user(stock_uid)
                cleanup_temp_user(purchase_uid)

            browser.close()
    finally:
        if ephemeral_admin:
            _cleanup_ephemeral_admin(ephemeral_admin[0])

    if failed_requests:
        print("Failed HTTP requests:", failed_requests)
    assert not failed_requests, f"Unexpected HTTP >=400 responses: {failed_requests}"
    assert not console_errors, f"Browser console errors detected: {console_errors}"
    assert not page_errors, f"Uncaught page errors detected: {page_errors}"
    print("ALL LIVE PLAYWRIGHT & API VERIFICATIONS PASSED!")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
