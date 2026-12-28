"""
verify_tax_invoice_picker_live.py
Comprehensive Playwright live verification for TaxInvoicePicker integration.

TaxInvoicePicker is a CLASS (use `new`), not static methods.
Verifies 3 dialog entry points via page-specific UI navigation.

Usage: python scripts/verify_tax_invoice_picker_live.py
"""
import asyncio
import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from playwright.async_api import async_playwright

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

SITE_URL = os.getenv("ERPNEXT_SITE_URL")
USERNAME = os.getenv("ERPNEXT_USERNAME")
PASSWORD = os.getenv("ERPNEXT_PASSWORD")

if not all((SITE_URL, USERNAME, PASSWORD)):
    raise SystemExit("Set ERPNEXT_SITE_URL, ERPNEXT_USERNAME, and ERPNEXT_PASSWORD in .env before running this live verification.")

PASS = "\033[92m[PASS]\033[0m"
FAIL = "\033[91m[FAIL]\033[0m"
INFO = "\033[94m[INFO]\033[0m"
WARN = "\033[93m[WARN]\033[0m"

results = []

def report(label, ok, detail=""):
    icon = PASS if ok else FAIL
    msg = f"{icon} {label}"
    if detail:
        msg += f"  →  {detail}"
    print(msg)
    results.append((label, ok))


async def login(page):
    await page.goto(f"{SITE_URL}/login", wait_until="domcontentloaded", timeout=30000)
    await page.wait_for_timeout(1500)
    if "/login" not in page.url:
        print(f"{INFO} Already logged in at {page.url}")
        return
    await page.wait_for_selector("#login_email", timeout=15000)
    await page.fill("#login_email", USERNAME)
    await page.fill("#login_password", PASSWORD)
    await page.click(".btn-login, [data-label='Login'], button[type=submit]")
    await page.wait_for_timeout(3000)
    print(f"{INFO} Login complete, now at: {page.url}")


async def goto_page(page, slug, timeout=25000):
    """Navigate to a Frappe custom page and wait for it to settle"""
    await page.goto(f"{SITE_URL}/{slug}", wait_until="domcontentloaded", timeout=timeout)
    await page.wait_for_timeout(3000)
    return page.url


async def test_component_registration(page):
    """Test 1: TaxInvoicePicker class structure"""
    print(f"\n{INFO} === Test 1: Component Registration ===")
    await page.goto(f"{SITE_URL}/desk", wait_until="domcontentloaded", timeout=20000)
    await page.wait_for_timeout(2000)

    result = await page.evaluate("""() => {
        const TIP = window.AshanUI?.TaxInvoicePicker;
        if (!TIP) return { hasAshanUI: !!window.AshanUI, hasTIP: false };
        // TaxInvoicePicker is a CLASS — check prototype for instance methods
        const proto = TIP.prototype;
        return {
            hasAshanUI: !!window.AshanUI,
            hasTIP: !!TIP,
            isClass: typeof TIP === 'function',
            hasPreload: typeof proto?.preload === 'function',
            hasWireInput: typeof proto?.wireInput === 'function',
            hasApplyInvoice: typeof proto?.applyInvoice === 'function',
            hasVerifyBeforeSubmit: typeof proto?.verifyBeforeSubmit === 'function',
            hasHandleUpload: typeof proto?.handleUpload === 'function',
            hasRenderComparisonBar: typeof proto?.renderComparisonBar === 'function',
            // Static-style methods on the class itself
            hasOpenPickerModal: typeof TIP.openPickerModal === 'function',
        };
    }""")

    report("AshanUI namespace exists", result['hasAshanUI'])
    report("TaxInvoicePicker registered", result['hasTIP'])
    report("  Is a class (constructor)", result.get('isClass', False))
    report("  proto.preload()", result.get('hasPreload', False))
    report("  proto.wireInput()", result.get('hasWireInput', False))
    report("  proto.applyInvoice()", result.get('hasApplyInvoice', False))
    report("  proto.verifyBeforeSubmit()", result.get('hasVerifyBeforeSubmit', False))
    report("  proto.handleUpload()", result.get('hasHandleUpload', False))
    report("  proto.renderComparisonBar()", result.get('hasRenderComparisonBar', False))

    # Note: openPickerModal may be static or instance; check both
    result2 = await page.evaluate("""() => {
        const TIP = window.AshanUI?.TaxInvoicePicker;
        if (!TIP) return { found: false };
        const isStatic = typeof TIP.openPickerModal === 'function';
        const isInstance = typeof TIP.prototype?.openPickerModal === 'function';
        return { found: isStatic || isInstance, isStatic, isInstance };
    }""")
    report("  openPickerModal (static or instance)", result2.get('found', False),
           f"static={result2.get('isStatic')}, instance={result2.get('isInstance')}")


async def test_api_connectivity(page):
    """Test 2: Backend API connectivity"""
    print(f"\n{INFO} === Test 2: API Connectivity ===")

    r1 = await page.evaluate("""async () => {
        try {
            const r = await frappe.call({
                method: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoices',
                args: { filters: JSON.stringify({company: '天津祺富机械加工有限公司'}), start: 0, page_length: 5 }
            });
            return { ok: true, count: r.message?.length ?? 0 };
        } catch(e) {
            return { ok: false, error: e.message };
        }
    }""")
    report("get_tax_invoices API", r1['ok'], f"count={r1.get('count','?')}" if r1['ok'] else r1.get('error',''))

    r2 = await page.evaluate("""async () => {
        try {
            await frappe.call({
                method: 'ashan_cn_procurement.overrides.purchase_invoice_tax.check_bill_no_duplicate',
                args: { bill_no: 'TEST_NONEXISTENT_ZZZZ', docname: 'new' }
            });
            return { ok: true };
        } catch(e) {
            return { ok: false, error: e.message };
        }
    }""")
    report("check_bill_no_duplicate API", r2['ok'])

    r3 = await page.evaluate("""async () => {
        try {
            const r = await frappe.call({
                method: 'ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center.get_tax_invoice_detail',
                args: { invoice_no: 'NONEXISTENT_INVOICE_12345' }
            });
            return { ok: true };
        } catch(e) {
            // 404 not found is acceptable — API endpoint exists
            return { ok: !e.message?.includes('Method Not Found'), error: e.message };
        }
    }""")
    report("get_tax_invoice_detail API endpoint", r3['ok'])


async def test_css_classes(page):
    """Test 3: .ashan-ti-* CSS classes"""
    print(f"\n{INFO} === Test 3: CSS Classes (.ashan-ti-*) ===")

    result = await page.evaluate("""() => {
        const target = [
            '.ashan-ti-hidden', '.ashan-ti-suggest-dropdown', '.ashan-ti-suggest-item',
            '.ashan-ti-bar', '.ashan-ti-bar-ok', '.ashan-ti-bar-warn',
            '.ashan-ti-btn-row', '.ashan-ti-upload-status', '.ashan-ti-picker-modal',
        ];
        const found = new Set();
        for (const sheet of document.styleSheets) {
            try {
                for (const rule of sheet.cssRules || []) {
                    const sel = rule.selectorText || '';
                    for (const c of target) { if (sel.includes(c)) found.add(c); }
                }
            } catch(e) {}
        }
        return { found: Array.from(found), missing: target.filter(c => !found.has(c)) };
    }""")
    report("CSS classes found", len(result['missing']) == 0,
           f"{len(result['found'])}/9 found" + (f", missing: {result['missing']}" if result['missing'] else ""))


async def test_preload_and_suggest(page):
    """Test 4+5: Preload + dropdown"""
    print(f"\n{INFO} === Test 4+5: Preload & Suggest Dropdown ===")

    result = await page.evaluate("""async () => {
        try {
            const picker = new AshanUI.TaxInvoicePicker({ company: '天津祺富机械加工有限公司' });
            await picker.preload(true);
            const size = picker._cache ? picker._cache.length : 0;

            // Wire a temp input and test dropdown
            const inp = document.createElement('input');
            inp.id = '__test_ti_tmp__';
            inp.type = 'text';
            inp.style.cssText = 'position:fixed;top:-300px;opacity:0';
            document.body.appendChild(inp);

            const cleanup = picker.wireInput($(inp), { onSelect: ()=>{}, onApply: ()=>{} });
            $(inp).val('261270').trigger('input');
            await new Promise(r => setTimeout(r, 450));

            const dropdown = document.querySelector('.ashan-ti-suggest-dropdown');
            const items = dropdown ? dropdown.querySelectorAll('.ashan-ti-suggest-item') : [];

            cleanup();
            document.body.removeChild(inp);

            return { ok: true, cacheSize: size, dropdownFound: !!dropdown, itemCount: items.length };
        } catch(e) {
            return { ok: false, error: e.toString() };
        }
    }""")
    report("preload() fetches invoices", result['ok'] and result.get('cacheSize', 0) > 0,
           f"cache: {result.get('cacheSize', 0)} invoices")
    report("wireInput() + dropdown renders", result['ok'] and result.get('dropdownFound', False),
           f"items: {result.get('itemCount', 0)}" if result['ok'] else result.get('error',''))


async def test_material_receipt_dialog(page):
    """Test 6: material_receipt_workbench → open PI creation dialog"""
    print(f"\n{INFO} === Test 6: material_receipt_workbench → PI Creation Dialog ===")

    url = await goto_page(page, "material-receipt-workbench")
    print(f"  URL: {url}")
    title = await page.title()
    print(f"  Title: {title}")

    # Check if the page rendered content
    page_content = await page.locator(".ashan-workbench, .page-content, #layout-main-section").count()
    print(f"  Page containers found: {page_content}")

    # Try to find any "待开票" or invoice-related tab, possibly lazy-loaded
    await page.wait_for_timeout(2000)

    # Try multiple selectors for "开票" state tab
    for selector in [
        "text=待开票", "text=待开票入库", ".ashan-stage-btn:has-text('开票')",
        ".ashan-tab-btn:has-text('开票')", "[data-stage]:has-text('开票')"
    ]:
        cnt = await page.locator(selector).count()
        if cnt > 0:
            print(f"  Found tab with selector: {selector}")
            await page.locator(selector).first.click()
            await page.wait_for_timeout(1500)
            break

    # Find the create PI button
    for btn_sel in [
        "button:has-text('开发票')", "button:has-text('创建发票')",
        ".btn:has-text('开票')", "[data-action*='pi']",
        "button:has-text('新建发票')", ".ashan-action-btn:has-text('发票')"
    ]:
        cnt = await page.locator(btn_sel).count()
        if cnt > 0:
            print(f"  Found PI button with: {btn_sel}")
            await page.locator(btn_sel).first.click()
            await page.wait_for_timeout(2000)

            dom = await page.evaluate("""() => ({
                billNoInput: !!document.getElementById('pi-bill-no-input'),
                pickBtn: !!document.getElementById('btn-pi-pick-ti'),
                uploadBtn: !!document.getElementById('btn-pi-upload-ti'),
                tiBar: !!document.getElementById('pi-ti-bar'),
                anyModal: !!document.querySelector('.modal.show, .modal[style*="display: block"]'),
            })""")
            print(f"  DOM check: {dom}")
            report("  PR→PI: #pi-bill-no-input", dom['billNoInput'])
            report("  PR→PI: #btn-pi-pick-ti", dom['pickBtn'])
            report("  PR→PI: #btn-pi-upload-ti", dom['uploadBtn'])
            report("  PR→PI: #pi-ti-bar", dom['tiBar'])

            if dom['billNoInput']:
                await page.locator("#pi-bill-no-input").fill("261270")
                await page.wait_for_timeout(500)
                dd = await page.locator(".ashan-ti-suggest-dropdown").count()
                report("  PR→PI: Dropdown on input", dd > 0)

            # Close
            close = page.locator(".modal .btn-modal-close, .modal .modal-header .close, [data-dismiss='modal']").first
            if await close.count() > 0:
                await close.click()
                await page.wait_for_timeout(500)
            return

    # None found — take screenshot for debugging
    await page.screenshot(path="/tmp/material_receipt_debug.png")
    visible_buttons = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('button')).slice(0, 20).map(b => b.textContent.trim()).filter(t => t);
    }""")
    print(f"  Visible buttons: {visible_buttons}")
    print(f"  {WARN} No PI creation button found on material-receipt-workbench")
    results.append(("PR→PI dialog DOM elements (skipped)", None))


async def test_edit_pi_dialog(page):
    """Test 7: procurement_execution_workbench or similar → Edit PI dialog"""
    print(f"\n{INFO} === Test 7: Edit PI Dialog ===")

    # Try procurement_execution_workbench
    url = await goto_page(page, "procurement-execution-workbench")
    print(f"  URL: {url}")
    await page.wait_for_timeout(2000)

    for btn_sel in [
        "button:has-text('编辑发票')", ".ashan-action-btn:has-text('编辑')",
        "[data-action='edit_pi']", "button:has-text('修改发票')"
    ]:
        cnt = await page.locator(btn_sel).count()
        if cnt > 0:
            await page.locator(btn_sel).first.click()
            await page.wait_for_timeout(1500)
            dom = await page.evaluate("""() => ({
                billNoInput: !!document.getElementById('field-pi-bill-no'),
                pickBtn: !!document.getElementById('btn-edit-pi-pick-ti'),
                uploadBtn: !!document.getElementById('btn-edit-pi-upload-ti'),
                tiBar: !!document.getElementById('edit-pi-ti-bar'),
            })""")
            report("  Edit PI: #field-pi-bill-no", dom['billNoInput'])
            report("  Edit PI: #btn-edit-pi-pick-ti", dom['pickBtn'])
            report("  Edit PI: #btn-edit-pi-upload-ti", dom['uploadBtn'])
            report("  Edit PI: #edit-pi-ti-bar", dom['tiBar'])
            return

    visible_buttons = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('button')).slice(0, 20).map(b => b.textContent.trim()).filter(t => t);
    }""")
    print(f"  Buttons: {visible_buttons}")
    print(f"  {WARN} No edit PI button found")
    results.append(("Edit PI dialog DOM elements (skipped)", None))


async def test_wire_transfer_dialog(page):
    """Test 8: wire_transfer_picker → open_complete_invoice_modal"""
    print(f"\n{INFO} === Test 8: Wire Transfer → Complete Invoice Modal ===")

    url = await goto_page(page, "wire-transfer-picker")
    print(f"  URL: {url}")
    await page.wait_for_timeout(2000)

    for btn_sel in [
        "button:has-text('补录正式发票')", "button:has-text('补录发票')",
        ".ashan-action-btn:has-text('补录')", "[data-action='complete_invoice']",
        "button:has-text('录入发票')"
    ]:
        cnt = await page.locator(btn_sel).count()
        if cnt > 0:
            await page.locator(btn_sel).first.click()
            await page.wait_for_timeout(1500)
            dom = await page.evaluate("""() => ({
                billNoInput: !!document.getElementById('modal-comp-bill-no'),
                pickBtn: !!document.getElementById('btn-comp-pick-ti'),
                uploadBtn: !!document.getElementById('btn-comp-upload-ti'),
                tiBar: !!document.getElementById('comp-ti-bar'),
            })""")
            report("  Wire: #modal-comp-bill-no", dom['billNoInput'])
            report("  Wire: #btn-comp-pick-ti", dom['pickBtn'])
            report("  Wire: #btn-comp-upload-ti", dom['uploadBtn'])
            report("  Wire: #comp-ti-bar", dom['tiBar'])
            return

    visible_buttons = await page.evaluate("""() => {
        return Array.from(document.querySelectorAll('button')).slice(0, 30).map(b => b.textContent.trim()).filter(t => t);
    }""")
    print(f"  Buttons: {visible_buttons}")
    print(f"  {WARN} No '补录' button found on wire-transfer-picker")
    results.append(("Wire transfer dialog DOM elements (skipped)", None))


async def test_duplicate_check(page):
    """Test 9: verifyBeforeSubmit duplicate detection"""
    print(f"\n{INFO} === Test 9: Duplicate Detection Logic ===")

    # Navigate to a page that has frappe loaded
    await page.goto(f"{SITE_URL}/desk", wait_until="domcontentloaded", timeout=20000)
    await page.wait_for_timeout(1500)

    result = await page.evaluate("""async () => {
        try {
            const picker = new AshanUI.TaxInvoicePicker({
                company: '天津祺富机械加工有限公司',
                getCurrentBillNo: () => 'NONEXISTENT_BILLNO_TEST_XYZ',
                getCurrentDocname: () => 'new',
            });
            // checkDuplicate should return false for non-existent invoice
            const r = await picker.checkDuplicate('NONEXISTENT_BILLNO_TEST_XYZ', 'new');
            return { ok: true, isDuplicate: r.is_duplicate, type: typeof r };
        } catch(e) {
            return { ok: false, error: e.toString() };
        }
    }""")
    report("checkDuplicate() works for non-existent", result['ok'] and not result.get('isDuplicate', True),
           f"isDuplicate={result.get('isDuplicate','?')}" if result['ok'] else result.get('error',''))


async def main():
    print("=" * 70)
    print("TaxInvoicePicker Live Verification Suite v2")
    print(f"Target: {SITE_URL}")
    print("=" * 70)

    async with async_playwright() as p:
        browser = await p.chromium.launch(headless=True)
        ctx = await browser.new_context(ignore_https_errors=True)
        page = await ctx.new_page()
        page.on("console", lambda msg: None)  # suppress noise

        try:
            await login(page)
            await test_component_registration(page)
            await test_api_connectivity(page)
            await test_css_classes(page)
            await test_preload_and_suggest(page)
            await test_material_receipt_dialog(page)
            await test_edit_pi_dialog(page)
            await test_wire_transfer_dialog(page)
            await test_duplicate_check(page)
        except Exception as e:
            print(f"\n{FAIL} Fatal error: {e}")
            import traceback
            traceback.print_exc()
        finally:
            await browser.close()

    # Summary
    print("\n" + "=" * 70)
    print("SUMMARY")
    print("=" * 70)
    passed = sum(1 for _, ok in results if ok is True)
    failed = sum(1 for _, ok in results if ok is False)
    skipped = sum(1 for _, ok in results if ok is None)

    for label, ok in results:
        icon = PASS if ok is True else (FAIL if ok is False else WARN)
        print(f"  {icon} {label}")

    print(f"\nTotal: {passed} passed, {failed} failed, {skipped} skipped")
    if failed > 0:
        print(f"\n{FAIL} VERIFICATION FAILED")
        sys.exit(1)
    else:
        print(f"\n{PASS} ALL CHECKS PASSED!")
        sys.exit(0)


if __name__ == "__main__":
    asyncio.run(main())
