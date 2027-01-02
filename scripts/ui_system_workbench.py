#!/usr/bin/env python3
"""Build a read-only Ashan UI catalog and privacy-preserving page audit bundle.

The catalog is derived from the canonical UI Kit. Page audits delegate to the
existing capture_ui_context implementation, which emits synthetic wireframes
and redacted structural metadata rather than live screenshots or page text.
"""
from __future__ import annotations

import argparse
import ast
import hashlib
import html
import json
import re
import subprocess
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
CSS_PATH = ROOT / "ashan_cn_procurement/ashan_cn_procurement/public/css/ashan_ui_kit.css"
JS_PATH = ROOT / "ashan_cn_procurement/ashan_cn_procurement/public/js/ashan_ui_kit.js"
REUSE_PATH = ROOT / ".agents/rules/30_current_code_reuse_catalog.md"
RULE_PATHS = [
    ".agents/rules/10_frontend_component_reuse_contract.md",
    ".agents/rules/11_button_and_action_standard.md",
    ".agents/rules/12_table_and_ledger_standard.md",
    ".agents/rules/13_dialog_and_form_standard.md",
    ".agents/rules/14_module_ui_standard.md",
    ".agents/rules/15_adaptive_viewport_ledger_ux_standard.md",
]
TOKEN_RE = re.compile(r"(--[a-zA-Z][a-zA-Z0-9_-]*)\s*:\s*([^;{}]+);")
API_RE = re.compile(r"(?:window\.)?AshanUI\.([A-Za-z_$][\w$]*)\s*=")
REF_RE = re.compile(r"(?:window\.)?AshanUI\.([A-Za-z_$][\w$]*)")
PAGE_LABEL_RE = re.compile(r"[a-z][a-z0-9]*(?:[-_][a-z][a-z0-9]*){0,9}")


def classify_token(name: str, value: str = "") -> str:
    """Group a CSS custom property without mistaking border declarations for colors."""
    key = name.removeprefix("--ashan-").lower()
    if "table" in key or "column" in key:
        return "table"
    if any(part in key for part in ("shadow", "elevation")):
        return "elevation"
    if "radius" in key:
        return "shape"
    if "border" in key and re.search(r"\b(?:solid|dashed|dotted)\b|\d+(?:px|rem)\s+", value):
        return "border"
    if any(part in key for part in ("font", "line-height", "letter-spacing", "weight")):
        return "typography"
    if any(part in key for part in ("space", "gap", "padding", "margin")):
        return "spacing"
    if any(part in key for part in ("color", "surface", "border", "action", "text", "bg", "shell")):
        return "color"
    return "other"


def _facade_methods(js: str) -> set[str]:
    """Recognize the Kit's multiline Object.assign convention, excluding deeper callbacks."""
    block = re.compile(
        r"^(?P<indent>[ \t]*)(?:window\.)?AshanUI\s*=\s*Object\.assign\("
        r"(?:window\.)?AshanUI\s*\|\|\s*\{\},\s*\{(?P<body>.*?)^(?P=indent)\}\);",
        re.M | re.S,
    )
    names = set()
    for match in block.finditer(js):
        entries = re.findall(r"^([ \t]+)([\w$]+)\s*:\s*(function\b)?", match["body"], re.M)
        if entries:
            depth = min(len(indent) for indent, _, _ in entries)
            names.update(name for indent, name, fn in entries if fn and len(indent) == depth)
    return names


PRINT_JS_MARKERS = {
    "browser": re.compile(r"\.print\s*\("),
    "frappe_printview": re.compile(r"/printview\?"),
    "voucher_preview": re.compile(r"\bopenReimbursementPrintPreview\s*\("),
    "schema_preview": re.compile(r"\bopenPrintSchemaPreview\s*\("),
    "excel_payload": re.compile(r"\bprintExcelPayload\s*\("),
}
PRINT_PY_CALLS = {"render_doctype_voucher", "render_schema_template", "render_excel_print_template",
                  "_build_merged_voucher_and_invoice_pdf", "get_print", "get_pdf"}


def _print_sites(root: Path, files: list[Path]) -> list[dict[str, Any]]:
    """Return review locations only. Do not copy names, payloads, URLs or template contents."""
    sites = []
    for path in sorted(files):
        relative = path.relative_to(root)
        if "tests" in relative.parts or path.name.startswith("test_") or path.suffix not in (".js", ".py"):
            continue
        text = path.read_text(encoding="utf-8-sig")
        if path.suffix == ".js":
            for line, source in enumerate(text.splitlines(), 1):
                if source.lstrip().startswith(("//", "*")):
                    continue
                for kind, marker in PRINT_JS_MARKERS.items():
                    for _match in marker.finditer(source):
                        sites.append({"path": relative.as_posix(), "kind": kind, "line": line})
            continue
        if not any(key in text for key in (*PRINT_PY_CALLS, "print_area", "print_title_rows")):
            continue
        for node in ast.walk(ast.parse(text, filename=str(relative))):
            if isinstance(node, ast.Call):
                kind = getattr(node.func, "id", None) or getattr(node.func, "attr", None)
                if kind not in PRINT_PY_CALLS:
                    continue
            elif isinstance(node, ast.Attribute) and isinstance(node.ctx, ast.Store) and node.attr in {"print_area", "print_title_rows"}:
                kind = node.attr
            else:
                continue
            sites.append({"path": relative.as_posix(), "kind": kind, "line": node.lineno})
    return sorted(sites, key=lambda row: (row["path"], row["line"], row["kind"]))


def source_inventory(root: Path, *, tracked_only: bool = False) -> dict[str, Any]:
    """Index source declarations without importing the app, contacting a site or copying records."""
    if tracked_only:
        paths = subprocess.check_output(["git", "ls-files", "-z", "--", "."], cwd=root)
        files = [root / name for name in paths.decode("utf-8").split("\0") if name]
    else:
        files = [path for path in root.rglob("*") if path.is_file()]
    module = root / root.name
    surfaces = []
    for kind in ("page", "doctype", "report", "workspace", "workspace_sidebar"):
        for path in sorted(f for f in files if f.suffix == ".json" and f.is_relative_to(module / kind)):
            data = json.loads(path.read_text(encoding="utf-8-sig"))
            fields = ("name", "doctype", "istable", "issingle", "public", "ref_doctype", "report_type")
            row = {key: data[key] for key in fields if key in data}
            row["path"] = path.relative_to(root).as_posix()
            row["roles"] = sorted({item["role"] for item in data.get("roles", []) if item.get("role")})
            row["docperm_roles"] = sorted({item["role"] for item in data.get("permissions", []) if item.get("role")})
            surfaces.append(row)

    rpc = []
    hooks = {}
    for path in sorted(f for f in files if f.suffix == ".py"):
        relative = path.relative_to(root)
        if "tests" in relative.parts or path.name.startswith("test_"):
            continue
        tree = ast.parse(path.read_text(encoding="utf-8-sig"), filename=str(relative))
        for node in tree.body:
            if relative == Path("hooks.py") and isinstance(node, ast.Assign):
                for target in node.targets:
                    if isinstance(target, ast.Name) and target.id in {
                        "app_include_js", "app_include_css", "doctype_js", "doctype_list_js"
                    }:
                        hooks[target.id] = ast.literal_eval(node.value)
            if not isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            for decorator in node.decorator_list:
                if not isinstance(decorator, ast.Call) or ast.unparse(decorator.func) != "frappe.whitelist":
                    continue
                methods = next((ast.literal_eval(k.value) for k in decorator.keywords if k.arg == "methods"), None)
                rpc.append({"path": relative.as_posix(), "function": node.name, "methods": methods})
    extensions = sorted(path.relative_to(root).as_posix() for folder, pattern in (
        ("custom", "*.json"), ("fixtures", "*.json"), ("www", "*.html")
    ) for path in files if path.is_relative_to(root / folder) and path.match(pattern))
    return {"schema_version": 1, "scope": "source_only", "surfaces": surfaces,
            "hooks": hooks, "extensions": extensions, "rpc": rpc, "print_sites": _print_sites(root, files)}


def build_catalog(css: str, js: str, reuse_doc: str = "") -> dict[str, Any]:
    """Extract UI Kit tokens and documented/referenced AshanUI members read-only."""
    clean_css = re.sub(r"/\*.*?\*/", "", css, flags=re.S)
    token_modes: dict[str, dict[str, str]] = {}
    for selector, body in re.findall(r"([^{}]+)\{([^{}]*)\}", clean_css, flags=re.S):
        selector = " ".join(selector.split())
        mode = "light" if ":root" in selector else "dark" if 'data-theme="dark"' in selector else None
        if mode is None:
            continue
        for match in TOKEN_RE.finditer(body):
            name, value = match.group(1), " ".join(match.group(2).split())
            token_modes.setdefault(name, {})[mode] = value
    tokens = []
    for name, values in token_modes.items():
        display_value = values.get("light", values.get("dark", ""))
        tokens.append({
            "name": name,
            "value": display_value,
            "modes": values,
            "category": classify_token(name, display_value),
        })
    members = sorted(set(API_RE.findall(js)) | set(REF_RE.findall(js)) | _facade_methods(js), key=str.casefold)
    documented_reuse = sorted(set(REF_RE.findall(reuse_doc)), key=str.casefold)
    return {
        "schema_version": 1,
        "read_only": True,
        "source_of_truth": [
            "ashan_cn_procurement/ashan_cn_procurement/public/css/ashan_ui_kit.css",
            "ashan_cn_procurement/ashan_cn_procurement/public/js/ashan_ui_kit.js",
            ".agents/rules/30_current_code_reuse_catalog.md",
        ],
        "sources": {
            "css_sha256": hashlib.sha256(css.encode("utf-8")).hexdigest(),
            "js_sha256": hashlib.sha256(js.encode("utf-8")).hexdigest(),
            "reuse_doc_sha256": hashlib.sha256(reuse_doc.encode("utf-8")).hexdigest(),
        },
        "tokens": sorted(tokens, key=lambda item: (item["category"], item["name"])),
        "documented_reuse": [name for name in documented_reuse if name in members],
        "detected_members": members,
        "rules": RULE_PATHS,
        "limitations": [
            "Catalog is an index of source definitions, not proof that every page uses them.",
            "Page audit images are synthetic geometry wireframes; no live pixels or page text are stored.",
            "Overflow and browser diagnostics require explicit page URLs and an optional local Playwright storage state.",
        ],
    }


def _safe_json(value: Any) -> str:
    """Serialize JSON safely for embedding in a script data block."""
    return json.dumps(value, ensure_ascii=False, separators=(",", ":")).replace("<", "\\u003c").replace(">", "\\u003e").replace("&", "\\u0026")


def render_catalog_html(manifest: dict[str, Any]) -> str:
    """Render a dependency-free, keyboard-accessible read-only token/API browser."""
    token_rows = []
    for index, token in enumerate(manifest["tokens"]):
        name = html.escape(token["name"])
        value = html.escape(token["value"])
        category = html.escape(token["category"])
        preview = f'<span class="color-swatch swatch-{index}" aria-label="颜色预览"></span>' if category == "color" else ""
        token_rows.append(
            f'<article class="token-row" data-search="{name.lower()} {value.lower()} {category}">'
            f'<div class="token-identity">{preview}<code>{name}</code></div>'
            f'<span class="token-category">{category}</span><code class="token-value">{value}</code></article>'
        )
    api_rows = [
        f'<li class="api-row" data-search="{html.escape(name.lower())}"><code>AshanUI.{html.escape(name)}</code></li>'
        for name in manifest["documented_reuse"]
    ]
    member_rows = [
        f'<li class="api-row" data-search="{html.escape(name.lower())}"><code>AshanUI.{html.escape(name)}</code></li>'
        for name in manifest["detected_members"] if name not in manifest["documented_reuse"]
    ]
    light_tokens = [f"  {token['name']}: {token['modes'].get('light', token['value'])};" for token in manifest["tokens"]]
    dark_tokens = [f"  {token['name']}: {token['modes']['dark']};" for token in manifest["tokens"] if "dark" in token["modes"]]
    vars_css = ":root {\n" + "\n".join(light_tokens) + "\n}\n.theme-dark {\n" + "\n".join(dark_tokens) + "\n}\n"
    swatch_css = "\n".join(
        f".swatch-{i} {{ background: var({token['name']}, #ffffff); }}"
        for i, token in enumerate(manifest["tokens"]) if token["category"] == "color"
    )
    data = _safe_json(manifest)
    return f'''<!doctype html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>Ashan UI 系统目录</title><style>
{vars_css}{swatch_css}
*{{box-sizing:border-box}}body{{margin:0;background:var(--ashan-shell-bg,#f6f8fb);color:var(--ashan-text,#0f172a);font:14px/1.5 var(--ashan-font-family-ui,Arial,sans-serif)}}
main{{max-width:1180px;margin:0 auto;padding:24px}}h1{{font-size:22px;margin:0 0 6px}}h2{{font-size:17px;margin:24px 0 10px}}p{{color:var(--ashan-text-muted,#64748b)}}
.header,.panel,.toolbar,.token-row,.api-row{{background:var(--ashan-surface,#fff);border:1px solid var(--ashan-border,#e2e8f0);border-radius:var(--ashan-radius-md,8px)}}.header,.panel{{padding:18px}}.header p{{margin:4px 0}}
.toolbar{{display:flex;gap:12px;align-items:center;padding:12px;margin-top:14px}}input[type=search]{{flex:1;min-width:220px;height:40px;padding:0 12px;border:1px solid var(--ashan-border-strong,#cbd5e1);border-radius:6px;font:inherit}}
button{{min-height:40px;padding:0 14px;border:1px solid var(--ashan-border-strong,#cbd5e1);border-radius:6px;background:var(--ashan-surface,#fff);color:inherit;font:inherit;cursor:pointer}}button:focus-visible,input:focus-visible{{outline:3px solid var(--ashan-action,#2563eb);outline-offset:2px}}
.grid{{display:grid;grid-template-columns:minmax(0,1fr) minmax(280px,.72fr);gap:16px;margin-top:16px}}.token-list,.api-list{{display:grid;gap:6px;max-height:62vh;overflow:auto}}.token-row{{display:grid;grid-template-columns:minmax(200px,1fr) 100px minmax(130px,.7fr);gap:12px;align-items:center;padding:9px 12px;border-radius:4px}}
.token-identity{{display:flex;gap:9px;align-items:center;min-width:0}}.token-category{{color:var(--ashan-text-secondary,#334155);font-size:12px}}.token-value{{overflow-wrap:anywhere;color:var(--ashan-text-secondary,#334155)}}.color-swatch{{width:24px;height:24px;flex:none;border:1px solid var(--ashan-border-strong,#cbd5e1);border-radius:4px}}
.api-row{{list-style:none;padding:9px 12px;border-radius:4px}}.api-list{{list-style:none;margin:0;padding:0}}code{{font-family:var(--ashan-font-family-mono,monospace);font-size:12px}}footer code{{overflow-wrap:anywhere}}.notice{{padding:10px 12px;background:var(--ashan-surface,#fff);border-left:3px solid var(--ashan-action,#2563eb)}}.hidden{{display:none!important}}.footer{{margin-top:16px}}.theme-dark{{background:var(--ashan-shell-bg,#111827);color:var(--ashan-text,#f9fafb)}}.count{{font-variant-numeric:tabular-nums;color:var(--ashan-text-muted,#64748b)}}
@media(max-width:800px){{main{{padding:14px}}.grid{{grid-template-columns:1fr}}.token-row{{grid-template-columns:minmax(0,1fr) 70px}}.token-value{{grid-column:1/-1}}.toolbar{{flex-wrap:wrap}}input[type=search]{{flex-basis:100%}}}}
</style></head><body><main class="ashan-ui-catalog">
<header class="header"><h1>Ashan UI 系统目录</h1><p>只读索引：内容从共享 UI Kit 生成，不会写回或修改生产样式。</p><p id="source-summary" class="count"></p></header>
<div class="toolbar"><label for="catalog-search">筛选 Token 与 API</label><input id="catalog-search" type="search" autocomplete="off" placeholder="输入名称、类别或值"><button id="toggle-theme" type="button" aria-pressed="false">预览深色配色</button><button id="copy-manifest" type="button">复制 AI 规范 JSON</button></div>
<div class="grid"><section class="panel" aria-labelledby="tokens-title"><h2 id="tokens-title">设计 Token</h2><p id="token-count" class="count"></p><div id="token-list" class="token-list">{''.join(token_rows)}</div></section>
<section class="panel" aria-labelledby="api-title"><h2 id="api-title">已登记的 AshanUI 复用项</h2><p id="api-count" class="count"></p><ul id="api-list" class="api-list">{''.join(api_rows)}</ul><details><summary>源码中检测到的其他成员</summary><ul class="api-list">{''.join(member_rows)}</ul></details><h2>页面视觉检查</h2><p class="notice">页面检查使用现有的脱敏结构采集器：输出几何线框、溢出指标和浏览器错误，不保存实际页面像素、页面文字或业务数据。</p><p>运行：<code>python scripts/ui_system_workbench.py --page 页面标签=https://测试站点/desk/页面路由 --storage-state 本地登录态.json</code></p><p>使用前提：仅对已授权的测试环境运行；存储态文件只放在本机。</p></section></div>
<footer class="panel footer"><strong>规范来源</strong><ul>{''.join(f'<li><code>{html.escape(rule)}</code></li>' for rule in RULE_PATHS)}</ul></footer>
<script id="manifest-data" type="application/json">{data}</script><script>
const manifest=JSON.parse(document.getElementById('manifest-data').textContent);
const search=document.getElementById('catalog-search');
const tokenRows=[...document.querySelectorAll('.token-row')];const apiRows=[...document.querySelectorAll('#api-list .api-row')];const allSearchRows=[...document.querySelectorAll('.api-row')];
function applyFilter(){{const q=search.value.trim().toLowerCase();for(const row of [...tokenRows,...allSearchRows])row.classList.toggle('hidden',!row.dataset.search.includes(q));document.getElementById('token-count').textContent=`${{tokenRows.filter(r=>!r.classList.contains('hidden')).length}} / ${{tokenRows.length}} 项`;document.getElementById('api-count').textContent=`${{apiRows.filter(r=>!r.classList.contains('hidden')).length}} / ${{apiRows.length}} 项`;}}
search.addEventListener('input',applyFilter);applyFilter();
document.getElementById('toggle-theme').addEventListener('click',event=>{{const enabled=document.querySelector('main').classList.toggle('theme-dark');event.currentTarget.setAttribute('aria-pressed',String(enabled));event.currentTarget.textContent=enabled?'预览浅色配色':'预览深色配色';}});
document.getElementById('source-summary').textContent=`${{manifest.tokens.length}} 个 Token · ${{manifest.documented_reuse.length}} 个登记复用项 · 只读模式`;
document.getElementById('copy-manifest').addEventListener('click',async()=>{{const button=document.getElementById('copy-manifest');try{{await navigator.clipboard.writeText(JSON.stringify(manifest,null,2));button.textContent='已复制 AI 规范 JSON';}}catch(_error){{button.textContent='复制失败，请使用 manifest.json';}}}});
</script></main></body></html>'''


def parse_page_spec(spec: str) -> tuple[str, str]:
    """Validate the non-sensitive label and split a LABEL=URL argument."""
    label, sep, url = spec.partition("=")
    if not sep or not PAGE_LABEL_RE.fullmatch(label) or not url.startswith(("https://", "http://")):
        raise ValueError("Page must use LABEL=https://host/route with a simple code label.")
    return label, url


def _audit_summary(context_path: Path) -> dict[str, Any]:
    """Read the already-redacted context and summarize objective layout signals."""
    manifest = json.loads((context_path / "ui-context.json").read_text(encoding="utf-8"))
    dom = manifest.get("dom", {})
    overflow = dom.get("overflow", [])
    viewport_scroll = dom.get("viewport_scroll", {})
    errors = dom.get("errors", [])
    return {
        "page_label": manifest.get("page_label"),
        "viewport": manifest.get("viewport", {}),
        "navigation": manifest.get("navigation", {}).get("status"),
        "elements": len(dom.get("elements", [])),
        "controls": len(dom.get("controls", [])),
        "tables": len(dom.get("tables", [])),
        "overflow_candidates": len(overflow),
        "truncated_candidates": sum(bool(item.get("truncated")) for item in overflow),
        "viewport_horizontal_overflow": bool(viewport_scroll.get("horizontal_overflow")),
        "browser_error_categories": sorted({item.get("category", "unknown") for item in errors}),
        "http_error_count": len(dom.get("http_errors", [])),
        "network_failure_count": len(dom.get("network_failures", [])),
        "wireframe": str(context_path / "ui-screenshot.png"),
        "context": str(context_path / "ui-context.json"),
        "privacy_note": "Synthetic wireframe; no live page pixels, page text, or business values.",
    }


def run_page_audits(
    pages: list[tuple[str, str]], output: Path, storage_state: Path | None,
    viewports: list[tuple[int, int]], allow_insecure_http: bool,
) -> list[dict[str, Any]]:
    """Run requested read-only page captures over each viewport preset."""
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    import capture_ui_context

    results = []
    for label, url in pages:
        for width, height in viewports:
            target = output / "page-audits" / label / f"{width}x{height}"
            capture_ui_context.capture(
                url, target, storage_state=storage_state,
                viewport_width=width, viewport_height=height,
                allow_insecure_http=allow_insecure_http, page_label=label,
            )
            results.append(_audit_summary(target))
    return results


def parse_viewports(value: str) -> list[tuple[int, int]]:
    """Parse and validate comma-separated WIDTHxHEIGHT presets."""
    presets = []
    for raw in value.split(","):
        match = re.fullmatch(r"(\d{3,4})x(\d{3,4})", raw.strip())
        if not match:
            raise ValueError(f"Invalid viewport preset: {raw}")
        width, height = map(int, match.groups())
        if not 320 <= width <= 4096 or not 240 <= height <= 4096:
            raise ValueError(f"Viewport outside supported range: {raw}")
        presets.append((width, height))
    if not presets:
        raise ValueError("At least one viewport preset is required.")
    return presets


def main(argv: list[str] | None = None) -> int:
    """Build the local catalog and optionally run page layout captures."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--inventory", action="store_true", help="Also index local Desk metadata, hooks and RPC declarations")
    parser.add_argument("--output", type=Path, default=ROOT / "artifacts/ui-system-catalog")
    parser.add_argument("--page", action="append", default=[], metavar="LABEL=URL", help="Authorized read-only page to inspect; repeatable")
    parser.add_argument("--storage-state", type=Path, help="Local-only Playwright auth state; never commit")
    parser.add_argument("--viewports", default="1366x768,1440x900,1920x1080")
    parser.add_argument("--allow-insecure-http", action="store_true", help="Allow HTTP only on trusted private LAN addresses")
    args = parser.parse_args(argv)
    try:
        pages = [parse_page_spec(spec) for spec in args.page]
        viewports = parse_viewports(args.viewports)
        if args.storage_state and not args.storage_state.is_file():
            raise ValueError("Storage state file does not exist.")
        css, js = CSS_PATH.read_text(encoding="utf-8"), JS_PATH.read_text(encoding="utf-8")
        reuse_doc = REUSE_PATH.read_text(encoding="utf-8")
        manifest = build_catalog(css, js, reuse_doc)
        if not manifest["tokens"] or not manifest["detected_members"]:
            raise ValueError("The UI Kit yielded no tokens or public API entries; refusing to emit an empty catalog.")
        inventory = source_inventory(CSS_PATH.parents[2], tracked_only=True) if args.inventory else None
        args.output.mkdir(parents=True, exist_ok=True)
        if inventory is not None:
            (args.output / "inventory.json").write_text(
                json.dumps(inventory, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        (args.output / "manifest.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        (args.output / "index.html").write_text(render_catalog_html(manifest), encoding="utf-8")
        if pages:
            audits = run_page_audits(pages, args.output, args.storage_state, viewports, args.allow_insecure_http)
            report = {"schema_version": 1, "read_only": True, "checks": audits}
            (args.output / "audit-report.json").write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
        print(f"UI catalog: {(args.output / 'index.html').resolve()}")
        print(f"AI manifest: {(args.output / 'manifest.json').resolve()}")
        if pages:
            print(f"Page audit report: {(args.output / 'audit-report.json').resolve()}")
    except (OSError, ValueError, RuntimeError, SyntaxError, subprocess.CalledProcessError) as exc:
        print(f"UI system workbench failed: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
