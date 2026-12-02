import os
import sys
import requests
from pathlib import Path
from dotenv import load_dotenv

if sys.platform == "win32" and hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8")

PROJECT_ROOT = Path(__file__).resolve().parents[1]
load_dotenv(PROJECT_ROOT / ".env")

SITE_URL = os.getenv("ERPNEXT_SITE_URL", "http://192.168.8.11:6888")
TOKEN = os.getenv("ERPNEXT_TOKEN")
HEADERS = {"Authorization": TOKEN}

# 1. 测试核定封账与解锁（不写入测试报销单以保持账套纯净）
res_lock = requests.post(
    f"{SITE_URL}/api/method/ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.toggle_jizhong_billing_lock",
    headers=HEADERS,
    json={"period_month": "2026-07", "lock": 1},
    timeout=10,
)
print("Lock toggle status:", res_lock.status_code, res_lock.json().get("message"))

res_jz_locked = requests.post(
    f"{SITE_URL}/api/method/ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.get_jizhong_billing_data",
    headers=HEADERS,
    json={"period_month": "2026-07"},
    timeout=10,
)
is_locked = res_jz_locked.json().get("message", {}).get("is_locked")
print("Verified is_locked in workbench data:", is_locked)
assert is_locked == 1, "Failed to verify locked state"

requests.post(
    f"{SITE_URL}/api/method/ashan_cn_procurement.ashan_cn_procurement.page.jizhong_billing_workbench.jizhong_billing_workbench.toggle_jizhong_billing_lock",
    headers=HEADERS,
    json={"period_month": "2026-07", "lock": 0},
    timeout=10,
)
print("Restored to unlocked (pending) status successfully!")
