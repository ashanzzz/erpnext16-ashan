import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import capture_ui_context


class SilentHandler(SimpleHTTPRequestHandler):
    def log_message(self, _format, *_args):
        pass


class CaptureUiContextSanitizationTests(unittest.TestCase):
    def test_safe_url_removes_credentials_query_fragment_and_record_path(self):
        value = "https://user:password@example.test/app/employee/EMP-2026-00123?token=secret#private"
        self.assertEqual(capture_ui_context.safe_url(value), "https://example.test/app/[page]")
        self.assertNotIn("password", capture_ui_context.safe_url(value))
        self.assertNotIn("EMP-2026-00123", capture_ui_context.safe_url(value))

    def test_safe_url_keeps_only_api_category_not_resource_name(self):
        value = "https://example.test/api/resource/Ashan%20Salary/SAL-2026-001?name=private"
        self.assertEqual(capture_ui_context.safe_url(value), "https://example.test/api/[path omitted]")


    def test_safe_request_url_keeps_endpoint_and_drops_record_context(self):
        url = "https://erp.example/api/method/ashan_cn_procurement.services.payroll.get_data?employee=EMP-001&token=secret"
        safe = capture_ui_context.safe_request_url(url)
        self.assertEqual(safe, "https://erp.example/api/method/ashan_cn_procurement.services.payroll.get_data")
        self.assertNotIn("EMP-001", safe)
        self.assertNotIn("secret", safe)

    def test_socket_origin_error_is_categorized_without_echoing_private_details(self):
        manifest = capture_ui_context.build_manifest(
            "https://erp.example/desk/print-template-studio",
            {"width": 1366, "height": 768},
            {"elements": []}, [],
            [{"kind": "console_error", "category": capture_ui_context._safe_error_category("Error connecting to socket.io: Invalid origin"), "source": "https://erp.example/assets/desk.bundle.ABC123.js?secret=x", "line": 582, "message": "raw server details must not be stored"}],
            [], [],
            page_label="print-template-studio",
            landed_url="https://erp.example/desk/print-template-studio",
            route_evidence={"router_available": True, "route_readable": True, "target_page_matches": True},
        )
        encoded = json.dumps(manifest, ensure_ascii=False)
        self.assertEqual(manifest["dom"]["errors"][0]["category"], "socket_origin_error")
        self.assertNotIn("raw server details", encoded)
        self.assertNotIn("secret", encoded)

    def test_socket_poll_connect_diagnostics_keep_only_origin_host_relation_booleans(self):
        observations = capture_ui_context._safe_observations([
            {
                "method": "GET",
                "url": "http://erp.example:6888/socket.io/?EIO=4&sid=private-session-id&token=secret",
                "status": 200,
                "resource_type": "xhr",
                "exception_class": None,
                "socket_poll_connect": True,
                "request_origin_host_matches_host": False,
                "request_has_origin": False,
                "request_has_host": True,
                "origin": "http://secret.example",
                "host": "erp.example:6888",
                "message": "private employee data",
            }
        ], "http_errors")
        encoded = json.dumps(observations, ensure_ascii=False)
        for private_value in ("private-session-id", "secret.example", "employee data", "token"):
            self.assertNotIn(private_value, encoded)
        self.assertEqual(observations[0]["socket_poll_connect"], True)
        self.assertEqual(observations[0]["request_origin_host_matches_host"], False)
        self.assertEqual(observations[0]["request_has_origin"], False)
        self.assertEqual(observations[0]["request_has_host"], True)

    def test_error_observations_keep_only_safe_categories_and_frappe_exception_types(self):
        manifest = capture_ui_context.build_manifest(
            "https://erp.example/app/payroll/EMP-001?token=secret",
            {"width": 1366, "height": 768},
            {"elements": []},
            [],
            [{"kind": "console_error", "category": "type_error", "source": "https://erp.example/assets/desk.bundle.ABC123.js?token=secret", "line": 582, "column": 44092, "message": "employee=Alice"}],
            [],
            [{"method": "POST", "url": "https://erp.example/api/method/ashan_cn_procurement.services.payroll.get_data?employee=EMP-001", "status": 417, "resource_type": "xhr", "exception_class": "ValidationError", "message": "Alice payroll secret"}],
        )
        encoded = json.dumps(manifest, ensure_ascii=False)
        for private_value in ("EMP-001", "secret", "Alice", "payroll secret"):
            self.assertNotIn(private_value, encoded)
        self.assertEqual(manifest["dom"]["errors"][0]["category"], "type_error")
        self.assertEqual(manifest["dom"]["errors"][0]["source"], "/assets/desk.bundle.ABC123.js")
        self.assertEqual(manifest["dom"]["http_errors"][0]["exception_class"], "ValidationError")
        self.assertIn("/api/method/ashan_cn_procurement.services.payroll.get_data", manifest["dom"]["http_errors"][0]["url"])

    def test_safe_url_keeps_safe_root_and_login_route_categories(self):
        self.assertEqual(capture_ui_context.safe_url("https://erp.example/"), "https://erp.example/")
        self.assertEqual(capture_ui_context.safe_url("https://erp.example/login?next=/private"), "https://erp.example/login")

    def test_route_verification_marks_malformed_url_unverified(self):
        self.assertEqual(
            capture_ui_context._safe_route_verification("https://[invalid", {}),
            {
                "status": "unverified",
                "frappe_router_available": False,
                "route_readable": False,
                "target_page_matches": None,
            },
        )

    def test_navigation_status_distinguishes_loaded_page_login_and_redirect(self):
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "http://erp.example:6888/desk/payroll-settlement-workbench?company=private",
                "http://erp.example:6888/desk/payroll-settlement-workbench",
                {"router_available": True, "route_readable": True, "target_page_matches": True},
                "payroll-settlement-workbench",
            ),
            "matched",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "https://erp.example/desk/payroll-settlement-workbench",
                "https://erp.example/login?next=/desk/payroll-settlement-workbench",
            ),
            "login_redirect",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "https://erp.example/desk/payroll-settlement-workbench",
                "https://erp.example/app/home",
            ),
            "redirected",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "http://erp.example:6888/desk/print-template-studio",
                "http://erp.example:6888/desk/ashan-cn-procurement/print-template-studio",
                {"router_available": True, "route_readable": True, "target_page_matches": True},
                "print-template-studio",
            ),
            "matched",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "http://erp.example:6888/desk/print-template-studio",
                "http://attacker.example/desk/ashan-cn-procurement/print-template-studio",
                {"router_available": True, "route_readable": True, "target_page_matches": True},
                "print-template-studio",
            ),
            "redirected",
        )
        desk_url = "https://erp.example/desk/payroll-settlement-workbench"
        self.assertEqual(
            capture_ui_context.classify_navigation(
                desk_url,
                desk_url,
                {"router_available": False},
                "payroll-settlement-workbench",
            ),
            "route_unverified",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                desk_url,
                desk_url,
                {"router_available": True, "route_readable": True, "target_page_matches": False},
                "payroll-settlement-workbench",
            ),
            "route_mismatch",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                desk_url,
                desk_url,
                {"router_available": True, "route_readable": True, "target_page_matches": True},
                "payroll-settlement-workbench",
            ),
            "matched",
        )
        evidence = {"router_available": True, "route_readable": True, "target_page_matches": True, "route": ["private-page", "INV-1001"]}
        manifest = capture_ui_context.build_manifest(
            desk_url,
            {"width": 1366, "height": 768},
            {"elements": []}, [], [], [], [],
            page_label="payroll-settlement-workbench",
            landed_url=desk_url,
            route_evidence=evidence,
        )
        encoded = json.dumps(manifest, ensure_ascii=False)
        self.assertNotIn("private-page", encoded)
        self.assertNotIn("INV-1001", encoded)
        self.assertTrue(manifest["navigation"]["route_verification"]["target_page_matches"])
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "https://erp.example/app/print-studio/INV-1001",
                "https://erp.example/app/print-studio/INV-1001",
                None,
                "print-template-studio",
            ),
            "route_unverified",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "https://erp.example/app/print-studio/INV-1001",
                "https://erp.example/app/print-studio/INV-1001",
                {"router_available": True, "route_readable": True, "target_page_matches": False},
                "print-template-studio",
            ),
            "route_mismatch",
        )
        self.assertEqual(
            capture_ui_context.classify_navigation(
                "https://erp.example/app/print-studio/INV-1001",
                "https://erp.example/app/print-studio/INV-1001",
                {"router_available": True, "route_readable": True, "target_page_matches": True},
                "print-template-studio",
            ),
            "matched",
        )

    def test_manifest_records_only_safe_landing_route_and_navigation_status(self):
        manifest = capture_ui_context.build_manifest(
            "https://erp.example/desk/payroll-settlement-workbench?company=private",
            {"width": 1366, "height": 768},
            {"elements": []}, [], [], [], [],
            page_label="payroll-settlement-workbench",
            landed_url="https://erp.example/login?employee=Alice&token=secret",
        )
        self.assertEqual(manifest["navigation"]["status"], "login_redirect")
        self.assertEqual(manifest["navigation"]["landed_url"], "https://erp.example/login")
        self.assertEqual(
            manifest["navigation"]["route_verification"],
            {
                "status": "unverified",
                "frappe_router_available": False,
                "route_readable": False,
                "target_page_matches": None,
            },
        )
        app_manifest = capture_ui_context.build_manifest(
            "https://erp.example/app/print-studio/INV-1001",
            {"width": 1366, "height": 768},
            {"elements": []}, [], [], [], [],
            page_label="print-template-studio",
            landed_url="https://erp.example/app/print-studio/INV-1001",
        )
        self.assertEqual(app_manifest["navigation"]["status"], "route_unverified")
        self.assertEqual(app_manifest["navigation"]["route_verification"]["status"], "unverified")
        encoded = json.dumps(manifest, ensure_ascii=False)
        for private_value in ("Alice", "secret", "private"):
            self.assertNotIn(private_value, encoded)

    def test_private_lan_http_requires_explicit_opt_in(self):
        url = "http://192.168.8.11:6888/desk/print-template-studio"
        with self.assertRaisesRegex(ValueError, "--allow-insecure-http"):
            capture_ui_context.validate_target_url(url)
        capture_ui_context.validate_target_url(url, allow_insecure_http=True)

    def test_insecure_http_opt_in_does_not_allow_public_ip_or_hostname(self):
        for url in ("http://8.8.8.8/desk", "http://203.0.113.10/desk", "http://erp.example/desk"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                capture_ui_context.validate_target_url(url, allow_insecure_http=True)

    def test_insecure_http_still_rejects_url_credentials(self):
        with self.assertRaisesRegex(ValueError, "must not contain credentials"):
            capture_ui_context.validate_target_url(
                "http://user:secret@192.168.8.11:6888/desk",
                allow_insecure_http=True,
            )

    def test_capture_rejects_extreme_viewports(self):
        with self.assertRaises(ValueError):
            capture_ui_context.capture("https://erp.example/app/test", Path(tempfile.gettempdir()) / "invalid-ui-view", viewport_width=10000)

    def test_safe_url_handles_ipv6_and_invalid_values(self):
        self.assertEqual(capture_ui_context.safe_url("https://[::1]:8443/app/print-studio"), "https://[::1]:8443/app/[page]")
        self.assertEqual(capture_ui_context.safe_url("not a url"), "[URL REDACTED]")

    def test_manifest_keeps_structural_elements_and_drops_page_text(self):
        manifest = capture_ui_context.build_manifest(
            "https://example.test/app/print-studio",
            {"width": 1366, "height": 768},
            {"elements": [{"tag": "button", "text": "Private salary data", "dom_path": [{"tag": "main", "sibling_index": 1}, {"tag": "td", "sibling_index": 2, "text": "Private employee label"}], "table_index": 1, "table_row_index": 2, "table_column_index": 3, "bounds": {"x": 1, "y": 2, "width": 100, "height": 40}}]},
            [],
            [],
            [],
            [],
        )
        encoded = json.dumps(manifest, ensure_ascii=False)
        self.assertEqual(manifest["schema_version"], 7)
        self.assertEqual(manifest["dom"]["elements"][0]["bounds"]["width"], 100)
        self.assertEqual(manifest["dom"]["elements"][0]["dom_path"], [{"tag": "main", "sibling_index": 1}, {"tag": "td", "sibling_index": 2}])
        self.assertEqual(manifest["dom"]["elements"][0]["table_column_index"], 3)
        self.assertNotIn("Private", encoded)
        self.assertNotIn("text", manifest["dom"]["elements"][0])

    def test_manifest_is_sanitized_recursively(self):
        manifest = capture_ui_context.build_manifest(
            "https://user:secret@example.test/app/print-studio/EMP-2026-0001?sid=private",
            {"width": 1366, "height": 768},
            {"controls": [{"text": "13800138000", "role": "button"}], "elements": [{"tag": "button", "text": "13800138000", "role": "button", "bounds": {"x": 1, "y": 2, "width": 30, "height": 40}}]},
            [{"text": "SINV-2026-0001"}],
            [{"kind": "uncaught_page_error", "message": "password=secret"}],
            [],
            [],
            page_label="print-template-studio",
        )
        encoded = json.dumps(manifest, ensure_ascii=False)
        for private_value in ("secret", "EMP-2026-0001", "13800138000", "SINV-2026-0001", "Payroll"):
            self.assertNotIn(private_value, encoded)
        self.assertIn("/app/[page]", manifest["url"])
        self.assertEqual(manifest["schema_version"], 7)
        self.assertEqual(manifest["page_label"], "print-template-studio")
        self.assertEqual(manifest["dom"]["errors"][0], {"kind": "uncaught_page_error"})

    def test_manifest_rejects_sensitive_or_unexpected_page_label(self):
        common = ("https://example.test/app/private", {"width": 1366, "height": 768}, {"elements": []}, [], [], [], [])
        for label in ("EMP-2026-0001", "employee@example.test", "Payroll 页面", "a" * 81):
            with self.subTest(label=label):
                manifest = capture_ui_context.build_manifest(*common, page_label=label)
                self.assertIsNone(manifest["page_label"])
                self.assertNotIn(label, json.dumps(manifest, ensure_ascii=False))

PLAYWRIGHT_AVAILABLE = importlib.util.find_spec("playwright") is not None


@unittest.skipUnless(PLAYWRIGHT_AVAILABLE, "Playwright package is not installed")
class CaptureUiContextLocalBrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        try:
            from playwright.sync_api import sync_playwright

            with sync_playwright() as playwright:
                browser_path = Path(playwright.chromium.executable_path)
            if not browser_path.exists():
                raise unittest.SkipTest("Playwright Chromium is not installed")
        except ImportError as exc:
            raise unittest.SkipTest("Playwright package is not installed") from exc

        cls.site = tempfile.TemporaryDirectory(prefix="ui-capture-test-")
        html = """<!doctype html><html><head><title>Private Payroll Alice</title><style>.live-background{background:#ff00ff}.plain-overflow-label{text-overflow:ellipsis}.clipped-private-label{width:50px;height:20px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.clipped-table-label{display:block;width:30px;height:16px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}</style></head>
        <body class="live-background"><main><h1>Print template center</h1><button>Save template</button>
        <label for="labeled-check">Private employee label</label><input id="labeled-check" type="checkbox">
        <button aria-label="Private named action"></button><button id="unnamed-action"><svg aria-hidden="true"></svg></button>
        <input value="private@example.test">
        <div class="invoice-summary">Customer Alice INV-2026-0001</div>
        <div class="plain-overflow-label">Short label</div>
        <div class="clipped-private-label">A private value that must be masked</div>
        <table><thead><tr><th>Document</th></tr></thead><tbody>
        <tr><td><span class="clipped-table-label">INV-2026-0001</span></td><td>13800138000</td></tr></tbody></table>
        <canvas id="private-canvas" width="200" height="30"></canvas><div id="shadow-host"></div>
        <script>
        const canvas = document.querySelector('#private-canvas');
        const context = canvas.getContext('2d'); context.fillStyle = ['#00ff00'].join(''); context.fillRect(0, 0, 200, 30);
        const root = document.querySelector('#shadow-host').attachShadow({mode: 'open'});
        root.innerHTML = '<button>Private shadow action</button><span>Shadow payroll data</span>';
        </script></main></body></html>"""
        Path(cls.site.name, "index.html").write_text(html, encoding="utf-8")
        class IndexHandler(SilentHandler):
            def translate_path(self, _path):
                return str(Path(self.directory, "index.html"))

        handler = partial(IndexHandler, directory=cls.site.name)
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/synthetic/print-studio/INV-2026-0001"

    @classmethod
    def tearDownClass(cls):
        if hasattr(cls, "server"):
            cls.server.shutdown()
            cls.server.server_close()
        if hasattr(cls, "thread"):
            cls.thread.join(timeout=2)
        if hasattr(cls, "site"):
            cls.site.cleanup()

    def test_socket_poll_connect_response_records_header_relation_without_request_values(self):
        self.assertIn("socket_poll_connect", capture_ui_context.SAFE_FIELD_NAMES)
        self.assertIn("request_origin_host_matches_host", capture_ui_context.SAFE_FIELD_NAMES)
        self.assertIn("socket_poll_connect", capture_ui_context.SAFE_BOOL_FIELDS)
        safe = capture_ui_context._safe_observations(
            [{
                "method": "GET",
                "url": "http://erp.example:6888/socket.io/?sid=PRIVATE&token=SECRET",
                "status": 200,
                "resource_type": "xhr",
                "socket_poll_connect": True,
                "request_origin_host_matches_host": False,
                "request_has_origin": False,
                "request_has_host": True,
                "origin": "http://private.example",
                "host": "erp.example:6888",
            }],
            "http_errors",
        )
        encoded = json.dumps(safe, ensure_ascii=False)
        self.assertTrue(safe[0]["socket_poll_connect"])
        self.assertFalse(safe[0]["request_origin_host_matches_host"])
        for private_value in ("PRIVATE", "SECRET", "private.example"):
            self.assertNotIn(private_value, encoded)

    def test_local_capture_writes_sanitized_json_and_viewport_screenshot(self):
        with tempfile.TemporaryDirectory(prefix="ui-evidence-test-") as directory:
            result = capture_ui_context.capture(self.url, Path(directory), viewport_width=1024, viewport_height=640, page_label="print-template-studio")
            manifest = json.loads((result / "ui-context.json").read_text(encoding="utf-8"))
            screenshot = result / "ui-screenshot.png"
            self.assertTrue(screenshot.is_file())
            self.assertGreater(screenshot.stat().st_size, 1000)
            self.assertEqual(manifest["viewport"], {"width": 1024, "height": 640})
            self.assertEqual(manifest["page_label"], "print-template-studio")
            self.assertEqual(manifest["navigation"]["status"], "matched")
            self.assertEqual(manifest["navigation"]["landed_url"], manifest["url"])
            self.assertEqual(manifest["navigation"]["route_verification"]["status"], "not_applicable")
            controls = manifest["dom"]["controls"]
            self.assertTrue(controls[1]["has_accessible_name"], "Associated labels must count as accessible names")
            self.assertTrue(controls[2]["has_accessible_name"], "aria-label must count as an accessible name")
            self.assertFalse(controls[3]["has_accessible_name"], "Decorative SVG alone must not name an action")
            self.assertTrue(controls[5]["has_accessible_name"], "Open-shadow button text must count as an accessible name")
            self.assertTrue(any(segment["tag"] == "shadow-root" for segment in controls[5]["dom_path"]))
            self.assertEqual(self.png_first_pixel(screenshot), (248, 250, 252))
            encoded = json.dumps(manifest, ensure_ascii=False)
            for private_value in ("private@example.test", "13800138000", "INV-2026-0001", "Alice", "Payroll"):
                self.assertNotIn(private_value, encoded)
            self.assertEqual(manifest["url"], "http://127.0.0.1:%d/[path omitted]" % self.server.server_port)
            self.assertIn("elements", manifest["dom"])
            self.assertGreaterEqual(sum(item.get("tag") == "button" for item in manifest["dom"]["controls"]), 2)
            overflow = manifest["dom"]["overflow"]
            self.assertTrue(any(item.get("truncated") for item in overflow))
            table_cell = next(item for item in overflow if item.get("tag") == "span" and item.get("table_column_index") == 1)
            self.assertEqual(table_cell["table_index"], 1)
            self.assertEqual(table_cell["table_row_index"], 2)
            self.assertTrue(table_cell["dom_path"])
            self.assertTrue(all(item.get("horizontal_overflow") or item.get("vertical_overflow") for item in overflow))
            self.assertFalse(manifest["dom"]["viewport_scroll"]["horizontal_overflow"])

    @staticmethod
    def png_first_pixel(path):
        try:
            from PIL import Image
        except ImportError as exc:
            raise unittest.SkipTest("Pillow is required to inspect the synthetic PNG pixel.") from exc
        with Image.open(path) as image:
            rgb = image.convert("RGB")
            pixels = set(rgb.get_flattened_data() if hasattr(rgb, "get_flattened_data") else rgb.getdata())
            if (255, 0, 255) in pixels or (0, 255, 0) in pixels:
                raise AssertionError("The synthetic screenshot must not retain live page pixels.")
            return rgb.getpixel((0, 0))


if __name__ == "__main__":
    unittest.main()
