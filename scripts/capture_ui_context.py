"""Capture a privacy-preserving layout wireframe and structural UI manifest."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path
from tempfile import gettempdir

from ui_capture_helpers import (
    SAFE_TAGS, SAFE_ROLES, SAFE_INPUT_TYPES, SAFE_DISPLAY, SAFE_METHODS, SAFE_RESOURCE_TYPES, SAFE_OVERFLOW_MODES, SAFE_ERROR_CATEGORIES, TRUSTED_PRIVATE_HTTP_NETWORKS, SAFE_FRAPPE_EXCEPTIONS, SAFE_BOOL_FIELDS, SAFE_NUMBER_FIELDS, SAFE_FIELD_NAMES, LAYOUT_CAPTURE_SCRIPT, safe_url, classify_navigation, _safe_route_verification, safe_source_url, safe_request_url, _safe_error_category, _safe_frappe_exception, validate_target_url, _safe_string, _safe_layout_value, _safe_observations, _safe_page_label, build_manifest, _num, build_wireframe_svg, run_capture
)


def capture(
    url: str,
    output: Path,
    storage_state: Path | None = None,
    viewport_width: int = 1366,
    viewport_height: int = 768,
    allow_insecure_http: bool = False,
    page_label: str | None = None,
) -> Path:
    """Capture a synthetic wireframe, structural JSON, and safe diagnostics."""
    return run_capture(
        url,
        output,
        storage_state=storage_state,
        viewport_width=viewport_width,
        viewport_height=viewport_height,
        allow_insecure_http=allow_insecure_http,
        page_label=page_label,
    )


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="ERPNext Desk page URL to inspect")
    parser.add_argument("--output", type=Path, default=Path(gettempdir()) / "erpnext16-ui-context", help="Evidence directory (defaults outside the repository)")
    parser.add_argument("--storage-state", type=Path, help="Optional local-only Playwright auth state; never commit it")
    parser.add_argument("--page-label", help="Optional non-sensitive code page name (for example print-template-studio); URL paths remain redacted")
    parser.add_argument("--allow-insecure-http", action="store_true", help="Allow plain HTTP only for private IP addresses on a trusted LAN")
    parser.add_argument("--viewport-width", type=int, default=1366, help="Viewport width in CSS pixels (320–4096)")
    parser.add_argument("--viewport-height", type=int, default=768, help="Viewport height in CSS pixels (240–4096)")
    args = parser.parse_args()
    try:
        validate_target_url(args.url, allow_insecure_http=args.allow_insecure_http)
    except ValueError as exc:
        parser.error(str(exc))
    try:
        result = capture(
            args.url,
            args.output,
            storage_state=args.storage_state,
            viewport_width=args.viewport_width,
            viewport_height=args.viewport_height,
            allow_insecure_http=args.allow_insecure_http,
            page_label=args.page_label,
        )
    except Exception as exc:  # noqa: BLE001 - command-line error boundary
        print(f"Capture failed: {exc}", file=sys.stderr)
        return 1
    print(f"UI context captured: {result.resolve()}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
