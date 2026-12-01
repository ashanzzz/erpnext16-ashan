import os
import sys
from pathlib import Path
from dotenv import load_dotenv
from playwright.sync_api import sync_playwright

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

SITE_URL = os.getenv("ERPNEXT_SITE_URL", "http://192.168.8.11:6888")
USERNAME = os.getenv("ERPNEXT_USERNAME", "dev@example.invalid")
USER_PWD = os.getenv("ERPNEXT_PASSWORD", "")
BROWSER_EXECUTABLE_PATH = os.getenv("PLAYWRIGHT_BROWSER_EXECUTABLE_PATH")

out_dir = PROJECT_ROOT / "temp_screenshots"
out_dir.mkdir(parents=True, exist_ok=True)

with sync_playwright() as p:
    launch_options = {"headless": True}
    if BROWSER_EXECUTABLE_PATH:
        launch_options["executable_path"] = BROWSER_EXECUTABLE_PATH
    browser = p.chromium.launch(**launch_options)
    page = browser.new_page(viewport={"width": 1600, "height": 1000})

    errors = []
    def record_console_error(msg):
        if msg.type == "error":
            txt = msg.text
            if "favicon" not in txt and "socket.io" not in txt and "map" not in txt:
                errors.append(txt)
                print(f"[CONSOLE ERROR] {txt}")

    page.on("console", record_console_error)
    page.on("pageerror", lambda err: (errors.append(str(err)), print(f"[PAGE ERROR] {err}")))
    page.on("response", lambda resp: print(f"[HTTP {resp.status}] {resp.url}") if resp.status >= 400 else None)

    print("Logging into Frappe Desk...")
    page.goto(f"{SITE_URL}/login")
    page.fill("#login_email", USERNAME)
    page.fill("#login_password", USER_PWD)
    with page.expect_response(lambda r: "/api/method/login" in r.url, timeout=20000) as login_resp_info:
        page.click("button.btn-login")
    login_resp = login_resp_info.value
    print(f"Login API status: {login_resp.status}")
    page.wait_for_url(lambda url: "/login" not in url, timeout=20000)

    print("Navigating to /desk/reimbursement-picker...")
    nav_resp = page.goto(f"{SITE_URL}/desk/reimbursement-picker", wait_until="domcontentloaded", timeout=25000)
    if nav_resp and nav_resp.status >= 400:
        print(f"ERROR BODY SAMPLE:\n{nav_resp.text()[:3000]}")
    page.wait_for_selector("#reim-data-table", timeout=20000)
    page.wait_for_timeout(1500)

    print("Clicking '新建整算' button...")
    page.click("#reim-open-create-modal-btn")
    page.wait_for_selector("#ashan-ws-drawer.ashan-dialog-abgs.is-open", timeout=10000)
    page.wait_for_timeout(500)

    # 1. 验证右侧工作区抽屉外壳
    modal = page.locator("#ashan-ws-drawer.ashan-dialog-abgs.is-open")
    assert modal.is_visible(), "Workspace drawer with .ashan-dialog-abgs should be visible"
    print("[PASS] Workspace drawer with .ashan-dialog-abgs is visible")

    # 2. 验证顶栏标题与关闭按钮
    title_text = page.locator("#ashan-ws-drawer-title").text_content()
    assert "整算申请明细" in title_text, f"Drawer title should contain '整算申请明细', got: {title_text}"
    print(f"[PASS] Drawer title: {title_text}")

    # 2b. 验证前置「支出方式」三态切换器 (默认报销，支持现金 / 报销 / 电汇并联动发票模式)
    exp_seg = page.locator("#modal-reim-expense-mode-segmented")
    assert exp_seg.is_visible(), "Leading expense mode segmented control should be visible"
    assert exp_seg.locator('.reim-segment-btn.active').get_attribute("data-expense-mode") == "报销"
    page.click('#modal-reim-mode-segmented .reim-segment-btn[data-mode="no_invoice"]')
    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="电汇申请"]')
    assert page.locator('#modal-reim-mode-segmented .reim-segment-btn.active').get_attribute("data-mode") == "invoice", "Switching to wire should default to invoice mode"
    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="现金"]')
    assert exp_seg.locator('.reim-segment-btn.active').get_attribute("data-expense-mode") == "现金"
    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="报销"]')
    print("[PASS] Leading expense mode toggle [现金 | 报销 | 电汇] & invoice mode linkage verified")

    close_btn = page.locator("#ashan-ws-drawer-close-btn")
    assert close_btn.is_visible(), "Top close button #ashan-ws-drawer-close-btn should be visible"
    print("[PASS] Top close button #ashan-ws-drawer-close-btn is visible")

    # 2c. 验证列表「报销人」列、新建弹窗「报销人」可搜索下拉与底部快捷新增，以及抽屉内防遮挡
    thead_main = page.locator("#reim-table-head").text_content() or ""
    assert "报销人" in thead_main and "制单人" in thead_main, f"Main table should have 报销人 and 制单人, got: {thead_main}"
    assert page.locator("#reim-manage-payees-btn").is_visible(), "Toolbar payee manager button should be visible"
    assert page.locator("#modal-reim-payee-group").is_visible(), "Payee field should be visible in 报销 mode"

    # 验证可搜索下拉与底部快捷新增（直接输入创建 + 空输入小弹窗）
    payee_input = page.locator("#modal-reim-payee")
    payee_input.click()
    page.wait_for_selector(".ashan-payee-suggest-dropdown.is-open", timeout=5000)
    create_btn = page.locator(".ashan-payee-suggest-dropdown.is-open .ashan-payee-suggest-create-btn")
    assert create_btn.is_visible(), "Bottom quick-create button should be visible in payee dropdown"
    assert "快捷新增报销人" in (create_btn.text_content() or ""), f"Unexpected empty create text: {create_btn.text_content()}"

    temp_quick_payee = "测试快捷新增_E2E"
    payee_input.fill(temp_quick_payee)
    page.wait_for_timeout(150)
    if f"新增报销人「{temp_quick_payee}」" in (create_btn.text_content() or ""):
        with page.expect_response(lambda r: "quick_create_reimbursement_payee" in r.url, timeout=10000):
            create_btn.click()
        page.wait_for_timeout(300)
    else:
        page.locator(f".ashan-payee-suggest-dropdown.is-open .ashan-payee-suggest-item[data-name='{temp_quick_payee}']").click()
        page.wait_for_timeout(200)
    assert payee_input.input_value() == temp_quick_payee, f"Expected auto-selected {temp_quick_payee}, got: {payee_input.input_value()}"

    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="现金"]')
    assert not page.locator("#modal-reim-payee-group").is_visible(), "Payee field should hide in 现金 mode"
    assert payee_input.input_value() == "", "Payee value should clear in 现金 mode"
    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="电汇申请"]')
    assert not page.locator("#modal-reim-payee-group").is_visible(), "Payee field should hide in 电汇 mode"
    page.click('#modal-reim-expense-mode-segmented .reim-segment-btn[data-expense-mode="报销"]')
    assert page.locator("#modal-reim-payee-group").is_visible(), "Payee field should show again in 报销 mode"
    print("[PASS] 报销人 searchable dropdown, inline quick-create, and visibility toggle verified")

    # 3. 验证单据抬头核心要素对称卡片
    context_card = page.locator(".ashan-po-context-card")
    assert context_card.is_visible(), ".ashan-po-context-card should be visible"
    
    rr_name = page.locator("#field-reim-name").input_value()
    status_text = page.locator("#field-reim-docstatus").text_content().strip()
    date_val = page.locator("#modal-reim-date").input_value()
    applicant_val = page.locator("#modal-reim-applicant").input_value()
    
    creator_label = page.locator(".ashan-po-context-card label").nth(5).text_content().strip()
    assert "制单人" in creator_label, f"Expected 制单人 in label, got {creator_label}"
    print(f"[PASS] 6 Core Elements: RR Name={rr_name}, Status={status_text}, Date={date_val}, Creator={applicant_val}")
    assert "RR-" in rr_name, f"Expected RR- in name, got {rr_name}"
    assert "新建单据" in status_text, f"Expected '新建单据', got {status_text}"

    # 4. 验证发票列表与添加发票按钮
    inv_section = page.locator(".reim-invoice-section")
    assert inv_section.is_visible(), ".reim-invoice-section should be visible"
    add_inv_btn = page.locator("#modal-reim-add-inv-btn")
    assert add_inv_btn.is_visible(), "Add invoice button should be visible"
    assert "\u2795" not in add_inv_btn.text_content(), "Add invoice button should not have emoji"
    print("[PASS] Invoice section and add button verified (zero emoji)")

    # 5. 验证费用明细表格
    table = page.locator(".reim-inv-table.ashan-po-item-table")
    assert table.is_visible(), ".reim-inv-table.ashan-po-item-table should be visible"
    
    thead_text = table.locator("thead").text_content()
    assert "物料名称" in thead_text, f"Thead should have '物料名称', got: {thead_text}"
    assert "数量" in thead_text and "单价" in thead_text, "Thead should have 数量 and 单价"
    print("[PASS] Single-line clean thead verified with required markers")

    # 6. 验证底部三阶操作按钮
    btn_cancel = page.locator("#btn-reim-dialog-cancel")
    btn_draft = page.locator("#btn-reim-dialog-draft")
    btn_submit = page.locator("#btn-reim-dialog-submit")
    assert btn_cancel.is_visible() and btn_cancel.text_content().strip() == "取消", "Cancel button missing"
    assert btn_draft.is_visible() and btn_draft.text_content().strip() == "保存为草稿", "Draft button missing"
    assert btn_submit.is_visible() and btn_submit.text_content().strip() == "保存为正式单据", "Submit button missing"
    print("[PASS] 3-Tier Footer buttons verified: [取消] | [保存为草稿] | [保存为正式单据]")

    # 6b. 打开「报销人管理」弹窗并验证置顶于抽屉之上、不被遮挡、可删除测试数据且关闭后抽屉保持打开
    page.click("#modal-reim-manage-payee-btn")
    page.wait_for_selector(".modal.show #ashan-payee-new-input", timeout=8000)
    page.wait_for_timeout(400)
    stack_info = page.evaluate("""() => {
        const drawer = document.querySelector('#ashan-ws-drawer');
        const modal = document.querySelector('.modal.show');
        const dlg = modal ? modal.querySelector('.modal-dialog') : null;
        const rect = dlg ? dlg.getBoundingClientRect() : null;
        const hit = rect ? document.elementFromPoint(rect.left + rect.width / 2, rect.top + 40) : null;
        return {
            drawerZ: drawer ? parseInt(getComputedStyle(drawer).zIndex, 10) : 0,
            modalZ: modal ? parseInt(getComputedStyle(modal).zIndex, 10) : 0,
            hitInsideModal: Boolean(hit && modal && modal.contains(hit)),
        };
    }""")
    assert stack_info["modalZ"] > stack_info["drawerZ"], f"Modal must stack above drawer, got {stack_info}"
    assert stack_info["hitInsideModal"], f"Modal center was occluded by drawer! {stack_info}"
    assert page.locator(".modal.show #ashan-payee-add-btn").is_visible(), "Payee add button should be visible"
    page.screenshot(path=str(out_dir / "reimbursement_payee_manager.png"))

    # 清理刚才快捷新增的测试报销人，并验证二次确认框也能正常置于最前不被遮挡
    del_btn = page.locator(f".modal.show .ashan-payee-del-btn[data-name='{temp_quick_payee}']")
    assert del_btn.is_visible(), "Temp quick payee row should be visible inside manager"
    del_btn.click()
    page.wait_for_selector(".modal.show .modal-footer .btn-primary:not(.hide)", timeout=8000)
    with page.expect_response(lambda r: "delete_reimbursement_payee" in r.url, timeout=10000):
        page.locator(".modal.show .modal-footer .btn-primary:not(.hide)").last.click()
    page.wait_for_timeout(400)
    assert page.locator(f".modal.show .ashan-payee-del-btn[data-name='{temp_quick_payee}']").count() == 0

    page.locator(".modal.show .btn-secondary:has-text('关闭')").last.click()
    page.wait_for_timeout(300)
    assert page.locator("#ashan-ws-drawer.is-open").is_visible(), "Workspace drawer should remain open after closing payee manager"
    print(f"[PASS] 报销人管理 stacking above drawer & confirm delete verified: {stack_info}")

    # 截取弹窗实机全景图
    screenshot_path = out_dir / "reimbursement_modal_abgs.png"
    page.screenshot(path=str(screenshot_path))
    print(f"[PASS] Screenshot saved to {screenshot_path}")

    browser.close()

    non_socket_errors = [e for e in errors if "socket.io" not in e]
    if non_socket_errors:
        print(f"FAILED: {len(non_socket_errors)} console errors found: {non_socket_errors}")
        sys.exit(1)
    else:
        print("\nALL REIMBURSEMENT MODAL VERIFICATIONS PASSED! 0 console errors.")
