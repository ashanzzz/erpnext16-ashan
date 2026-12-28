# Copyright (c) 2026, Ashan CN Procurement and contributors
# For license information, please see license.txt
"""Static & contract guards against missing modules, broken JS RPC paths, and fuel precision drift."""

from __future__ import annotations

import ast
import re
import unittest
from pathlib import Path

APP_ROOT = Path(__file__).resolve().parents[1]
REPO_APP_ROOT = APP_ROOT.parent


def _resolve_module_path(dotted_module: str) -> Path | None:
    parts = dotted_module.split(".")
    base = REPO_APP_ROOT.joinpath(*parts)
    py_file = base.with_suffix(".py")
    if py_file.is_file():
        return py_file
    init_file = base / "__init__.py"
    if init_file.is_file():
        return init_file
    return None


def _top_level_symbols(py_path: Path) -> tuple[set[str], set[str]]:
    tree = ast.parse(py_path.read_text(encoding="utf-8"), str(py_path))
    all_syms: set[str] = set()
    whitelisted: set[str] = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
            all_syms.add(node.name)
            for dec in node.decorator_list:
                if "whitelist" in ast.unparse(dec):
                    whitelisted.add(node.name)
        elif isinstance(node, ast.ClassDef):
            all_syms.add(node.name)
        elif isinstance(node, ast.Assign):
            for target in node.targets:
                if isinstance(target, ast.Name):
                    all_syms.add(target.id)
                elif isinstance(target, (ast.Tuple, ast.List)):
                    for elt in target.elts:
                        if isinstance(elt, ast.Name):
                            all_syms.add(elt.id)
        elif isinstance(node, ast.AnnAssign) and isinstance(node.target, ast.Name):
            all_syms.add(node.target.id)
        elif isinstance(node, ast.ImportFrom):
            for alias in node.names:
                all_syms.add(alias.asname or alias.name)
        elif isinstance(node, ast.Import):
            for alias in node.names:
                all_syms.add((alias.asname or alias.name).split(".")[0])
    return all_syms, whitelisted


class TestRpcAndImportContracts(unittest.TestCase):
    """Prevent ModuleNotFoundError and non-whitelisted/typoed RPC regressions."""

    def test_all_internal_python_imports_resolve(self):
        missing: list[str] = []
        symbol_cache: dict[Path, tuple[set[str], set[str]]] = {}

        for py_path in sorted(APP_ROOT.rglob("*.py")):
            if "__pycache__" in py_path.parts or "tests" in py_path.parts:
                continue
            tree = ast.parse(py_path.read_text(encoding="utf-8"), str(py_path))
            for node in ast.walk(tree):
                if isinstance(node, ast.Import):
                    for alias in node.names:
                        if alias.name.startswith("ashan_cn_procurement") and not _resolve_module_path(alias.name):
                            missing.append(f"{py_path.relative_to(APP_ROOT)}:{node.lineno} -> {alias.name}")
                elif isinstance(node, ast.ImportFrom):
                    if node.module and node.module.startswith("ashan_cn_procurement"):
                        mod_path = _resolve_module_path(node.module)
                        if not mod_path:
                            missing.append(f"{py_path.relative_to(APP_ROOT)}:{node.lineno} -> {node.module}")
                            continue
                        if mod_path not in symbol_cache:
                            symbol_cache[mod_path] = _top_level_symbols(mod_path)
                        syms, _ = symbol_cache[mod_path]
                        for alias in node.names:
                            if alias.name == "*":
                                continue
                            if alias.name not in syms and not _resolve_module_path(f"{node.module}.{alias.name}"):
                                missing.append(
                                    f"{py_path.relative_to(APP_ROOT)}:{node.lineno} -> {node.module}.{alias.name}"
                                )

        self.assertEqual(missing, [], f"Broken internal Python imports found: {missing}")

    def test_all_hooks_dotted_callables_resolve(self):
        hooks_src = (APP_ROOT / "hooks.py").read_text(encoding="utf-8")
        broken: list[str] = []
        for match in re.finditer(r'["\'](ashan_cn_procurement\.[a-zA-Z0-9_.]+)["\']', hooks_src):
            dotted = match.group(1)
            if _resolve_module_path(dotted):
                continue
            mod_name, _, sym = dotted.rpartition(".")
            mod_path = _resolve_module_path(mod_name)
            if not mod_path:
                broken.append(dotted)
                continue
            syms, _ = _top_level_symbols(mod_path)
            if sym not in syms:
                broken.append(dotted)
        self.assertEqual(broken, [], f"Broken hooks.py dotted targets: {broken}")

    def test_all_js_rpc_endpoints_exist_and_are_whitelisted(self):
        symbol_cache: dict[Path, tuple[set[str], set[str]]] = {}
        broken: list[str] = []
        ignored_constants = {"ashan_cn_procurement.reimbursement_picker_mode"}

        for asset_path in sorted(list(APP_ROOT.rglob("*.js")) + list(APP_ROOT.rglob("*.html"))):
            if "__pycache__" in asset_path.parts or "tests" in asset_path.parts:
                continue
            text = asset_path.read_text(encoding="utf-8", errors="replace")
            for match in re.finditer(r'["\']((?:/api/method/)?ashan_cn_procurement\.[a-zA-Z0-9_.]+)["\']', text):
                raw = match.group(1)
                dotted = raw.replace("/api/method/", "")
                if dotted in ignored_constants:
                    continue
                if _resolve_module_path(dotted) or REPO_APP_ROOT.joinpath(*dotted.split(".")).is_dir():
                    continue
                mod_name, _, sym = dotted.rpartition(".")
                mod_path = _resolve_module_path(mod_name)
                if not mod_path:
                    broken.append(f"MISSING_MODULE {asset_path.relative_to(APP_ROOT)} -> {raw}")
                    continue
                if mod_path not in symbol_cache:
                    symbol_cache[mod_path] = _top_level_symbols(mod_path)
                syms, wl = symbol_cache[mod_path]
                if sym not in syms:
                    broken.append(f"MISSING_FUNC {asset_path.relative_to(APP_ROOT)} -> {raw}")
                elif sym not in wl:
                    broken.append(f"NOT_WHITELISTED {asset_path.relative_to(APP_ROOT)} -> {raw}")

        self.assertEqual(broken, [], f"Broken or un-whitelisted JS RPC endpoints: {broken}")

    def test_fuel_card_builder_and_immutability_contract(self):
        svc_src = (APP_ROOT / "services" / "reimbursement_picker_service.py").read_text(encoding="utf-8")
        js_src = (APP_ROOT / "ashan_cn_procurement" / "page" / "reimbursement_picker" / "reimbursement_picker.js").read_text(
            encoding="utf-8"
        )

        # Both WL-###### autocode and fuel mapping/immutability must coexist in service & UI
        self.assertIn("_apply_wl_autonaming", svc_src)
        self.assertIn("consolidate_fuel_invoice_items", svc_src)
        self.assertIn("normalize_fuel_line", svc_src)
        self.assertIn("_extract_consolidated_tax_invoice_entries", svc_src)
        self.assertIn('"qty": flt(qty, 4) if fuel_line else flt(qty, 6)', svc_src)
        self.assertIn('"rate": flt(rate, 6) if fuel_line else flt(rate, 9)', svc_src)
        self.assertIn("tax_invoice_no and not explicit_source_pi", svc_src)
        self.assertIn("raw_item_name", svc_src)

        self.assertIn("_resolve_configured_fuel_display", svc_src)
        self.assertIn('"remark_locked": False', svc_src)
        self.assertIn('"remark_locked": bool(effective_source_pi or effective_source_pi_item)', svc_src)
        self.assertNotIn("成品油明细备注已被修改", svc_src)

        self.assertIn('default: "WL-######"', js_src)
        self.assertIn("is_row_fuel_locked", js_src)
        self.assertIn("const isRemarkLocked = Boolean(rowSourcePi || rowSourcePiItem", js_src)
        self.assertIn("line_total: lineTotal", js_src)
        self.assertIn("flt(initItem.rate, 9)", js_src)
        self.assertIn("flt(rawRate, 6)", js_src)
        self.assertIn("source_tax_invoice", js_src)
        self.assertIn("source_tax_item", js_src)


if __name__ == "__main__":
    unittest.main()
