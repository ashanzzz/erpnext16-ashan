"""Capture a privacy-conscious UI evidence bundle for Codex review."""

from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit, urlunsplit


REDACTED_TEXT = re.compile(
    r"(?i)(password|token|secret|api[_ -]?key|薪资|工资|身份证|银行卡|"
    r"[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|1[3-9]\d{9}|\b\d{6,}\b)"
)


def safe_url(value: str) -> str:
    """Remove query strings and fragments from a URL before recording it."""
    parts = urlsplit(value)
    host = parts.hostname or ""
    if ":" in host and not host.startswith("["):
        host = f"[{host}]"
    try:
        port = f":{parts.port}" if parts.port else ""
    except ValueError:
        port = ""
    return urlunsplit((parts.scheme, f"{host}{port}", parts.path, "", ""))


def redact_text(value: str, limit: int = 240) -> str:
    """Replace likely sensitive snippets and bound captured UI text."""
    normalized = re.sub(r"\s+", " ", value).strip()
    if REDACTED_TEXT.search(normalized):
        return "[已脱敏]"
    return normalized[:limit]


def sanitize_value(value: Any) -> Any:
    """Recursively remove likely secrets and personal identifiers from captured data."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, dict):
        return {key: sanitize_value(item) for key, item in value.items()}
    return value


def build_manifest(url: str, title: str, viewport: dict[str, int], dom: dict[str, Any],
                   overflow: list[dict[str, Any]], console_errors: list[str]) -> dict[str, Any]:
    """Create a stable, secret-free UI context manifest."""
    return {
        "schema_version": 1,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "url": safe_url(url),
        "title": redact_text(title),
        "viewport": viewport,
        "dom": sanitize_value(dom),
        "overflow": sanitize_value(overflow),
        "console_errors": sanitize_value(console_errors),
    }


def capture(url: str, output: Path, manifest_path: Path | None = None, storage_state: Path | None = None) -> Path:
    """Capture screenshot, DOM/style summary, overflow checks and task prompt."""
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("需要安装 Playwright Python 包并准备 Chromium 浏览器。") from exc

    output.mkdir(parents=True, exist_ok=True)
    console_errors: list[str] = []
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        context_options: dict[str, Any] = {"viewport": {"width": 1366, "height": 768}, "device_scale_factor": 1}
        if storage_state:
            context_options["storage_state"] = str(storage_state)
        context = browser.new_context(**context_options)
        page = context.new_page()
        page.on("console", lambda message: console_errors.append(message.text) if message.type == "error" else None)
        page.on("pageerror", lambda error: console_errors.append(str(error)))
        page.goto(url, wait_until="networkidle", timeout=45000)
        page.wait_for_timeout(500)
        page.evaluate(r"""() => {
            const safeTextParents = new Set(['H1', 'H2', 'H3', 'H4', 'LABEL', 'BUTTON', 'TH', 'NAV']);
            document.querySelectorAll('input, textarea, select, [contenteditable="true"]').forEach((el) => {
                el.setAttribute('data-ui-capture-redacted', 'true');
                if ('value' in el) el.value = '';
                el.textContent = '';
            });
            const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
            const textNodes = [];
            while (walker.nextNode()) textNodes.push(walker.currentNode);
            for (const node of textNodes) {
                const parent = node.parentElement;
                if (!parent || !node.textContent.trim()) continue;
                if (safeTextParents.has(parent.closest('h1,h2,h3,h4,label,button,th,nav')?.tagName)) continue;
                node.textContent = '[数据已隐藏]';
            }
            for (const el of document.querySelectorAll('[title], [aria-label]')) {
                for (const attr of ['title', 'aria-label']) {
                    const value = el.getAttribute(attr);
                    if (value && /[\w.+-]+@[\w.-]+\.[A-Za-z]{2,}|1[3-9]\d{9}|\b\d{6,}\b|工资|薪资|身份证|银行卡/i.test(value)) {
                        el.setAttribute(attr, '[数据已隐藏]');
                    }
                }
            }
        }""")
        dom = page.evaluate("""() => ({
            headings: [...document.querySelectorAll('h1,h2,h3')].slice(0, 40).map((el) => ({
                level: el.tagName.toLowerCase(), text: (el.innerText || '').trim().slice(0, 160)
            })),
            regions: [...document.querySelectorAll('main, section, [role="main"], [data-region]')].slice(0, 80).map((el) => {
                const style = getComputedStyle(el);
                return { tag: el.tagName.toLowerCase(), role: el.getAttribute('role'), name: (el.getAttribute('aria-label') || el.querySelector('h1,h2,h3')?.innerText || '').trim().slice(0, 120), className: String(el.className || '').slice(0, 160), display: style.display, gridTemplateColumns: style.gridTemplateColumns, gap: style.gap, fontSize: style.fontSize };
            }),
            controls: [...document.querySelectorAll('button,a,[role="button"]')].slice(0, 100).map((el) => ({
                tag: el.tagName.toLowerCase(), text: (el.innerText || el.getAttribute('aria-label') || '').trim().slice(0, 100), disabled: Boolean(el.disabled)
            }))
        })""")
        overflow = page.evaluate("""() => [...document.querySelectorAll('body *')].filter((el) => {
            const s = getComputedStyle(el);
            return (s.overflow === 'hidden' || s.textOverflow === 'ellipsis') && el.scrollWidth > el.clientWidth + 1;
        }).slice(0, 100).map((el) => ({ tag: el.tagName.toLowerCase(), className: String(el.className || '').slice(0, 120), width: el.clientWidth, scrollWidth: el.scrollWidth, text: (el.innerText || '').trim().slice(0, 100) }))""")
        title = page.title()
        page.screenshot(path=str(output / "ui-screenshot.png"), full_page=True)
        browser.close()

    manifest = build_manifest(url, title, {"width": 1366, "height": 768}, dom, overflow, console_errors)
    if manifest_path:
        try:
            manifest["ui_manifest"] = sanitize_value(json.loads(manifest_path.read_text(encoding="utf-8")))
        except (OSError, json.JSONDecodeError) as exc:
            raise ValueError(f"UI manifest 无法读取：{manifest_path}") from exc
    (output / "ui-context.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    prompt = """# Codex UI 调整任务

请基于 `ui-context.json`、`ui-screenshot.png` 和项目的 UI 治理规范分析目标页面。

要求：先检查目标 Page、AshanUI 与 canonical CSS/JS；只做必要调整，不创建第二套 UI Kit；不得修改业务数据或触发业务提交；遵守无 inline style、无装饰 Emoji、键盘可操作、低配设备性能要求。修改后运行项目规定的治理和目标页测试，并报告截图、溢出检查与控制台错误。
"""
    (output / "codex-task.md").write_text(prompt, encoding="utf-8")
    return output


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="需要检查的 ERPNext Desk 页面 URL")
    parser.add_argument("--output", type=Path, default=Path("ui-context"), help="证据输出目录")
    parser.add_argument("--manifest", type=Path, help="可选的 UI Studio 任务包 JSON")
    parser.add_argument("--storage-state", type=Path, help="可选的 Playwright 登录态 JSON；仅本机使用，不要提交到 Git")
    args = parser.parse_args()
    parts = urlsplit(args.url)
    if parts.username is not None or parts.password is not None:
        parser.error("URL 不得包含用户名或密码；请通过本机 Playwright 登录态文件认证。")
    if parts.scheme != "https" and not (parts.scheme == "http" and parts.hostname in {"localhost", "127.0.0.1"}):
        parser.error("仅允许 HTTPS 页面，或 localhost/127.0.0.1 本地开发页面。")
    try:
        result = capture(args.url, args.output, args.manifest, args.storage_state)
    except Exception as exc:  # noqa: BLE001 - command-line error boundary
        print(f"捕获失败：{exc}", file=sys.stderr)
        return 1
    print(f"UI context captured: {result.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
