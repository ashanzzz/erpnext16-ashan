"""Capture a privacy-preserving layout wireframe and structural UI manifest."""

from __future__ import annotations

import argparse
import json
import math
import ipaddress
import re
import sys
from datetime import datetime, timezone
from pathlib import Path
from tempfile import gettempdir
from typing import Any
from urllib.parse import urlsplit, urlunsplit


SAFE_TAGS = {
    "a", "article", "aside", "button", "canvas", "dd", "details", "dialog", "div",
    "dl", "dt", "fieldset", "footer", "form", "h1", "h2", "h3", "h4", "header",
    "input", "label", "li", "main", "nav", "ol", "option", "p", "section", "select", "span",
    "shadow-root", "summary", "table", "tbody", "td", "textarea", "tfoot", "th", "thead", "tr", "ul",
}
SAFE_ROLES = {
    "alert", "alertdialog", "button", "checkbox", "combobox", "dialog", "grid", "gridcell",
    "link", "list", "listbox", "menu", "menubar", "menuitem", "navigation", "option",
    "radio", "region", "row", "search", "status", "tab", "tablist", "tabpanel", "textbox",
    "toolbar", "tree", "treeitem",
}
SAFE_INPUT_TYPES = {
    "button", "checkbox", "color", "date", "datetime-local", "email", "file", "hidden",
    "month", "number", "password", "radio", "range", "search", "submit", "tel", "text",
    "time", "url", "week",
}
SAFE_DISPLAY = {"block", "contents", "flex", "flow-root", "grid", "inline", "inline-block", "inline-flex", "inline-grid", "list-item", "none", "table", "table-cell", "table-row"}
SAFE_METHODS = {"GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS", "HEAD"}
SAFE_RESOURCE_TYPES = {"document", "stylesheet", "image", "media", "font", "script", "texttrack", "xhr", "fetch", "eventsource", "websocket", "manifest", "other"}
SAFE_OVERFLOW_MODES = {"visible", "auto", "scroll", "hidden", "clip"}
SAFE_ERROR_CATEGORIES = {
    "resource_load_failure", "socket_origin_error", "type_error", "reference_error", "syntax_error",
    "range_error", "promise_rejection", "uncaught_error", "other_console_error",
}
TRUSTED_PRIVATE_HTTP_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "fc00::/7")
)
SAFE_FRAPPE_EXCEPTIONS = {
    "AuthenticationError", "BadRequest", "DataError", "DoesNotExistError",
    "DuplicateEntryError", "InvalidRequest", "LinkValidationError", "MandatoryError",
    "PermissionError", "TimestampMismatchError", "ValidationError",
}


def safe_url(value: str) -> str:
    """Keep only origin and broad route category; paths may contain record IDs."""
    try:
        parts = urlsplit(value)
        host = parts.hostname or ""
        if not parts.scheme or not host:
            return "[URL REDACTED]"
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = f":{parts.port}" if parts.port else ""
        except ValueError:
            port = ""
        path_parts = [part for part in parts.path.split("/") if part]
        route = "/" if not path_parts else "/[path omitted]"
        if len(path_parts) >= 2 and path_parts[0].lower() == "app":
            route = "/app/[page]"
        elif path_parts and path_parts[0].lower() == "api":
            route = "/api/[path omitted]"
        elif path_parts and path_parts[0].lower() == "assets":
            route = "/assets/[path omitted]"
        elif path_parts and path_parts[0].lower() in {"login", "desk"}:
            route = f"/{path_parts[0].lower()}"
        return urlunsplit((parts.scheme.lower(), f"{host}{port}", route, "", ""))
    except (TypeError, ValueError):
        return "[URL REDACTED]"


def classify_navigation(
    requested_url: str,
    landed_url: str,
    route_evidence: dict[str, Any] | None = None,
    page_label: str | None = None,
) -> str:
    """Classify URL and Frappe SPA route evidence without retaining route text."""
    try:
        requested = urlsplit(requested_url)
        landed = urlsplit(landed_url)
        if not requested.hostname or not landed.hostname or not requested.path or not landed.path:
            return "unknown"
        if landed.path.lower().rstrip("/") == "/login":
            return "login_redirect"

        def origin(parts: Any) -> tuple[str, str, int | None]:
            scheme = parts.scheme.lower()
            hostname = (parts.hostname or "").lower()
            try:
                port = parts.port
            except ValueError:
                return scheme, hostname, None
            if port is None:
                port = 443 if scheme == "https" else 80 if scheme == "http" else None
            return scheme, hostname, port

        requested_path = requested.path.rstrip("/") or "/"
        landed_path = landed.path.rstrip("/") or "/"
        if origin(requested) != origin(landed):
            return "redirected"

        segments = [part for part in requested.path.split("/") if part]
        is_frappe_route = bool(segments and segments[0].lower() in {"app", "desk"})
        router_available = isinstance(route_evidence, dict) and route_evidence.get("router_available") is True
        route_required = is_frappe_route or router_available
        if requested_path != landed_path:
            # Desk may canonicalize a shorthand /desk/<page> URL to
            # /desk/<module>/<page>. Trust only same-origin Frappe route evidence.
            if (
                route_required
                and _safe_page_label(page_label)
                and router_available
                and route_evidence.get("route_readable") is True
                and route_evidence.get("target_page_matches") is True
            ):
                return "matched"
            return "redirected"
        if not route_required:
            return "matched"
        if (
            not _safe_page_label(page_label)
            or not router_available
            or route_evidence.get("route_readable") is not True
            or not isinstance(route_evidence.get("target_page_matches"), bool)
        ):
            return "route_unverified"
        return "matched" if route_evidence["target_page_matches"] else "route_mismatch"
    except (TypeError, ValueError):
        return "unknown"


def _safe_route_verification(
    requested_url: str,
    route_evidence: dict[str, Any] | None,
) -> dict[str, Any]:
    """Expose only boolean Frappe route evidence; never serialize route values."""
    # Fail closed: malformed URLs cannot prove a route is non-Frappe.
    is_frappe_route = True
    try:
        parts = urlsplit(requested_url)
        segments = [part for part in parts.path.split("/") if part]
        is_frappe_route = bool(segments and segments[0].lower() in {"app", "desk"})
    except (TypeError, ValueError):
        pass

    evidence = route_evidence if isinstance(route_evidence, dict) else {}
    router_available = evidence.get("router_available") is True
    route_readable = router_available and evidence.get("route_readable") is True
    match = evidence.get("target_page_matches")
    if not isinstance(match, bool):
        match = None
    required = is_frappe_route or router_available
    status = "not_applicable"
    if required:
        status = "verified" if route_readable and match is not None else "unverified"
    return {
        "status": status,
        "frappe_router_available": router_available,
        "route_readable": route_readable,
        "target_page_matches": match,
    }


def safe_source_url(value: str) -> str:
    """Keep a static JS/CSS asset basename for source navigation without query data."""
    try:
        parts = urlsplit(value)
        if parts.path.startswith("/assets/"):
            basename = parts.path.rsplit("/", 1)[-1]
            if re.fullmatch(r"[A-Za-z0-9_.-]{1,120}\.(?:js|css)", basename, re.IGNORECASE):
                return f"/assets/{basename}"
    except (TypeError, ValueError):
        pass
    return safe_url(value)


def safe_request_url(value: str) -> str:
    """Keep API method/DocType routing context while dropping record IDs and queries."""
    try:
        parts = urlsplit(value)
        if not parts.scheme or not parts.hostname:
            return "[URL REDACTED]"
        host = parts.hostname
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        try:
            port = f":{parts.port}" if parts.port else ""
        except ValueError:
            port = ""
        path_parts = [part for part in parts.path.split("/") if part]
        route = None
        if len(path_parts) >= 2 and path_parts[0].lower() == "api":
            if path_parts[1].lower() == "method":
                method = ".".join(path_parts[2:])
                if re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*(?:\.[A-Za-z_][A-Za-z0-9_]*)+", method):
                    route = f"/api/method/{method}"
                else:
                    route = "/api/method/[method]"
            elif path_parts[1].lower() == "resource":
                doctype = path_parts[2] if len(path_parts) >= 3 else ""
                if re.fullmatch(r"[A-Za-z][A-Za-z0-9_ ]{0,79}", doctype):
                    route = f"/api/resource/{doctype}/[record]" if len(path_parts) >= 4 else f"/api/resource/{doctype}"
                else:
                    route = "/api/resource/[doctype]"
        if route is None:
            return safe_url(value)
        return urlunsplit((parts.scheme.lower(), f"{host}{port}", route, "", ""))
    except (TypeError, ValueError):
        return "[URL REDACTED]"


def _safe_error_category(message_text: Any) -> str:
    """Classify a browser error using fixed labels; never serialize its message."""
    text = str(message_text or "").lower()
    if "invalid origin" in text and "socket.io" in text:
        return "socket_origin_error"
    if "failed to load resource" in text or "net::err_" in text:
        return "resource_load_failure"
    for error_name in ("typeerror", "referenceerror", "syntaxerror", "rangeerror"):
        if error_name in text:
            return error_name.replace("error", "_error")
    if "uncaught (in promise)" in text or "unhandled promise rejection" in text:
        return "promise_rejection"
    if "uncaught" in text:
        return "uncaught_error"
    return "other_console_error"


def _safe_frappe_exception(response: Any) -> str | None:
    """Return a whitelisted Frappe exception class, never the raw server message."""
    try:
        payload = response.json()
    except Exception:  # noqa: BLE001 - response may not contain JSON
        return None
    if not isinstance(payload, dict):
        return None
    raw_type = " ".join(str(payload.get(key) or "") for key in ("exc_type", "exception"))
    for exception_name in SAFE_FRAPPE_EXCEPTIONS:
        if re.search(rf"(?:frappe\.exceptions\.)?{re.escape(exception_name)}(?:['<>:, ]|$)", raw_type):
            return exception_name
    return None


def validate_target_url(value: str, allow_insecure_http: bool = False) -> None:
    """Allow HTTPS, loopback HTTP, or explicitly approved private-IP HTTP."""
    parts = urlsplit(value)
    if parts.username is not None or parts.password is not None:
        raise ValueError("URL must not contain credentials; authenticate with a local Playwright storage-state file.")
    if not parts.hostname:
        raise ValueError("URL must include a valid hostname or IP address.")
    if parts.scheme == "https":
        return
    if parts.scheme != "http":
        raise ValueError("Use HTTPS, or an approved HTTP development/LAN page.")
    if parts.hostname.lower() == "localhost":
        return
    try:
        address = ipaddress.ip_address(parts.hostname)
    except ValueError:
        address = None
    if address is not None and address.is_loopback:
        return
    if (
        allow_insecure_http
        and address is not None
        and any(
            address.version == network.version and address in network
            for network in TRUSTED_PRIVATE_HTTP_NETWORKS
        )
    ):
        return
    if allow_insecure_http:
        raise ValueError("Insecure HTTP is allowed only for a private IP address; use HTTPS for hostnames or public addresses.")
    raise ValueError("Use HTTPS or loopback HTTP. For a private-IP LAN site, pass --allow-insecure-http explicitly.")


def _safe_string(key: str, value: Any) -> str | None:
    """Keep only small, fixed-vocabulary structural strings."""
    if not isinstance(value, str):
        return None
    lowered = value.lower()
    if key == "tag":
        return lowered if lowered in SAFE_TAGS else "custom"
    if key == "role":
        return lowered if lowered in SAFE_ROLES else ("other" if lowered else "")
    if key == "type":
        return lowered if lowered in SAFE_INPUT_TYPES else "other"
    if key == "display":
        return lowered if lowered in SAFE_DISPLAY else "other"
    if key == "method":
        upper = value.upper()
        return upper if upper in SAFE_METHODS else "OTHER"
    if key == "resource_type":
        return lowered if lowered in SAFE_RESOURCE_TYPES else "other"
    if key == "kind":
        return value if value in {"console_error", "uncaught_page_error"} else "other"
    if key == "overflow_mode":
        return lowered if lowered in SAFE_OVERFLOW_MODES else "other"
    return None


SAFE_BOOL_FIELDS = {
    "visible", "disabled", "required", "has_accessible_name", "text_present", "truncated",
    "horizontal_overflow", "vertical_overflow", "request_origin_host_matches_host",
    "request_has_origin", "request_has_host", "socket_poll_connect",
}
SAFE_NUMBER_FIELDS = {
    "x", "y", "width", "height", "client_width", "scroll_width", "client_height", "scroll_height",
    "row_count", "column_count", "header_count", "text_length", "status",
    "gap_px", "font_px", "sibling_index", "table_index", "table_row_index", "table_column_index",
}
SAFE_FIELD_NAMES = {
    "tag", "role", "type", "display", "method", "resource_type", "kind", "visible", "disabled",
    "required", "has_accessible_name", "text_present", "truncated", "horizontal_overflow",
    "vertical_overflow", "overflow_x_mode", "overflow_y_mode", "x", "y", "width", "height", "client_width", "scroll_width",
    "client_height", "scroll_height", "row_count", "column_count", "header_count", "text_length",
    "status", "gap_px", "font_px", "sibling_index", "table_index", "table_row_index", "table_column_index",
    "dom_path", "bounds", "headings", "regions", "controls",
    "request_origin_host_matches_host", "request_has_origin", "request_has_host", "socket_poll_connect",
    "tables", "elements", "overflow", "text_lines", "errors", "network_failures", "http_errors", "viewport_scroll", "viewport",
}


def _safe_layout_value(value: Any, key: str = "") -> Any:
    """Whitelist structural metadata; arbitrary page text and keys are never serialized."""
    if isinstance(value, dict):
        clean = {}
        for field, item in value.items():
            if field not in SAFE_FIELD_NAMES:
                continue
            safe = _safe_layout_value(item, field)
            if safe is not None:
                clean[field] = safe
        return clean
    if isinstance(value, (list, tuple)):
        return [_safe_layout_value(item) for item in value[:200]]
    if key in {"tag", "role", "type", "display", "method", "resource_type", "kind"}:
        return _safe_string(key, value)
    if key in {"overflow_x_mode", "overflow_y_mode"}:
        return _safe_string("overflow_mode", value)
    if key in SAFE_BOOL_FIELDS and isinstance(value, bool):
        return value
    if key in SAFE_NUMBER_FIELDS and isinstance(value, (int, float)) and math.isfinite(value):
        return round(value, 1) if isinstance(value, float) else value
    return None


def _safe_observations(items: list[Any], kind: str) -> list[dict[str, Any]]:
    """Return privacy-safe diagnostics without console text, record IDs, or raw failures."""
    result = []
    for item in items[:100]:
        if not isinstance(item, dict):
            continue
        safe = {}
        if kind == "errors":
            safe["kind"] = item.get("kind") if item.get("kind") in {"console_error", "uncaught_page_error"} else "console_error"
            if item.get("category") in SAFE_ERROR_CATEGORIES:
                safe["category"] = item["category"]
            if isinstance(item.get("source"), str):
                safe["source"] = safe_source_url(item["source"])
            for field in ("line", "column"):
                value = item.get(field)
                if isinstance(value, int) and 0 <= value <= 10_000_000:
                    safe[field] = value
            result.append(safe)
            continue
        method = _safe_string("method", item.get("method"))
        resource_type = _safe_string("resource_type", item.get("resource_type"))
        if method:
            safe["method"] = method
        if resource_type:
            safe["resource_type"] = resource_type
        if isinstance(item.get("url"), str):
            safe["url"] = safe_request_url(item["url"])
        status = item.get("status")
        if isinstance(status, int) and 0 <= status <= 599:
            safe["status"] = status
        for field in ("request_origin_host_matches_host", "request_has_origin", "request_has_host", "socket_poll_connect"):
            value = item.get(field)
            if isinstance(value, bool):
                safe[field] = value
        if item.get("exception_class") in SAFE_FRAPPE_EXCEPTIONS:
            safe["exception_class"] = item["exception_class"]
        result.append(safe)
    return result


def _safe_page_label(value: str | None) -> str | None:
    """Keep an explicit code-page label while excluding arbitrary page text."""
    label = (value or "").strip().lower()
    if re.fullmatch(r"(?=.{1,80}$)[a-z][a-z0-9]*(?:[-_][a-z][a-z0-9]*)*", label):
        return label
    return None


def build_manifest(
    url: str,
    viewport: dict[str, int],
    dom: dict[str, Any],
    overflow: list[dict[str, Any]],
    console_errors: list[Any],
    network_failures: list[dict[str, Any]],
    http_errors: list[dict[str, Any]],
    page_label: str | None = None,
    landed_url: str | None = None,
    route_evidence: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Create a structural-only manifest; no user-visible strings are included."""
    safe_viewport = {
        key: value for key, value in viewport.items()
        if key in {"width", "height"} and isinstance(value, int) and 0 < value <= 16384
    }
    clean_dom = _safe_layout_value(dom)
    clean_dom["overflow"] = _safe_layout_value(overflow)
    clean_dom["errors"] = _safe_observations(console_errors, "errors")
    clean_dom["network_failures"] = _safe_observations(network_failures, "network_failures")
    clean_dom["http_errors"] = _safe_observations(http_errors, "http_errors")
    return {
        "schema_version": 7,
        "captured_at": datetime.now(timezone.utc).isoformat(),
        "page_label": _safe_page_label(page_label),
        "url": safe_url(url),
        "navigation": {
            "status": classify_navigation(url, landed_url, route_evidence, page_label) if landed_url else "not_recorded",
            "landed_url": safe_url(landed_url) if landed_url else "[URL REDACTED]",
            "route_verification": _safe_route_verification(url, route_evidence),
        },
        "viewport": safe_viewport,
        "screenshot_mode": "synthetic_layout_wireframe",
        "text_content_included": False,
        "dom": clean_dom,
    }


LAYOUT_CAPTURE_SCRIPT = r"""() => {
    const round = (value) => Math.round(Number(value || 0) * 10) / 10;
    const rectOf = (rect) => ({x: round(rect.x), y: round(rect.y), width: round(rect.width), height: round(rect.height)});
    const rectFor = (el) => rectOf(el.getBoundingClientRect());
    const domPathOf = (el) => {
        const path = [];
        let current = el;
        while (current && path.length < 12) {
            const parent = current.parentElement;
            const siblings = parent ? Array.from(parent.children).filter(node => node.tagName === current.tagName) : [];
            const siblingIndex = parent ? Math.max(1, siblings.indexOf(current) + 1) : 1;
            path.unshift({tag: tagOf(current), sibling_index: siblingIndex});
            if (parent) {
                current = parent;
                continue;
            }
            const root = current.getRootNode?.();
            if (root?.host) {
                path.unshift({tag: 'shadow-root', sibling_index: 1});
                current = root.host;
            } else {
                current = null;
            }
        }
        return path;
    };
    const tablePositionOf = (el) => {
        const table = el.tagName === 'TABLE' ? el : el.closest?.('table');
        if (!table) return {};
        const root = table.getRootNode?.() || document;
        const tableIndex = Math.max(1, Array.from(root.querySelectorAll('table')).indexOf(table) + 1);
        const cell = el.matches?.('td,th') ? el : el.closest?.('td,th');
        const row = cell?.closest('tr');
        const position = {table_index: tableIndex};
        if (row) {
            position.table_row_index = Array.from(table.querySelectorAll('tr')).indexOf(row) + 1;
            position.table_column_index = Array.from(row.children).indexOf(cell) + 1;
        }
        return position;
    };
    const visible = (el) => {
        const style = getComputedStyle(el);
        const rect = el.getBoundingClientRect();
        return style.display !== 'none' && style.visibility !== 'hidden' && Number(style.opacity || 1) > 0 && rect.width > 0 && rect.height > 0;
    };
    const allowedRoles = new Set(['alert','alertdialog','button','checkbox','combobox','dialog','grid','gridcell','link','list','listbox','menu','menubar','menuitem','navigation','option','radio','region','row','search','status','tab','tablist','tabpanel','textbox','toolbar','tree','treeitem']);
    const tagOf = (el) => {
        const tag = el.tagName.toLowerCase();
        return tag.includes('-') || el.hasAttribute('is') ? 'custom' : tag;
    };
    const roleOf = (el) => {
        const explicit = (el.getAttribute('role') || '').trim().toLowerCase();
        if (explicit) return allowedRoles.has(explicit) ? explicit : 'other';
        const tag = el.tagName.toLowerCase();
        if (tag === 'button') return 'button';
        if (tag === 'a' && el.hasAttribute('href')) return 'link';
        if (tag === 'select') return 'combobox';
        if (tag === 'textarea' || tag === 'input') return 'textbox';
        return '';
    };
    const hasAccessibleName = (el) => {
        const hasText = (node) => Boolean((node?.textContent || '').trim());
        if ((el.getAttribute('aria-label') || '').trim() || (el.getAttribute('title') || '').trim()) return true;
        const labelledBy = (el.getAttribute('aria-labelledby') || '').split(/\s+/).filter(Boolean);
        const root = el.getRootNode();
        if (labelledBy.some((id) => hasText(root.getElementById?.(id)))) return true;
        if (el.labels && [...el.labels].some(hasText)) return true;
        if (el.closest('label') && hasText(el.closest('label'))) return true;
        if ((el.getAttribute('type') || '').toLowerCase() === 'image' && (el.getAttribute('alt') || '').trim()) return true;
        if (el.querySelector('img[alt], area[alt]') && [...el.querySelectorAll('img[alt], area[alt]')].some((node) => (node.getAttribute('alt') || '').trim())) return true;
        if (el.querySelector('svg title') && [...el.querySelectorAll('svg title')].some(hasText)) return true;
        if (['button', 'a'].includes(el.tagName.toLowerCase()) && hasText(el)) return true;
        if (['button', 'submit', 'reset'].includes((el.getAttribute('type') || '').toLowerCase()) && (el.value || '').trim()) return true;
        return false;
    };
    const textRects = [];
    const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
    while (walker.nextNode()) {
        const node = walker.currentNode;
        if (!node.textContent.trim()) continue;
        const parent = node.parentElement;
        if (!parent || !visible(parent) || parent.closest('script,style,noscript,template,svg,canvas')) continue;
        const range = document.createRange();
        range.selectNodeContents(node);
        const box = range.getBoundingClientRect();
        if (box.width >= 3 && box.height >= 2) textRects.push(rectOf(box));
        if (textRects.length >= 300) break;
    }
    const selectors = 'header,nav,main,aside,section,article,form,fieldset,table,thead,tbody,tfoot,tr,th,td,button,a,[role],input,select,textarea,label,div';
    const candidateElements = [];
    const collectOpenShadowElements = (root) => {
        for (const el of root.querySelectorAll(selectors)) candidateElements.push(el);
        for (const host of root.querySelectorAll('*')) {
            if (host.shadowRoot) collectOpenShadowElements(host.shadowRoot);
        }
    };
    collectOpenShadowElements(document);
    const elements = [];
    for (const el of candidateElements) {
        if (!visible(el)) continue;
        const tag = tagOf(el);
        const style = getComputedStyle(el);
        const rect = rectFor(el);
        if (rect.width < 1 || rect.height < 1) continue;
        const isControl = el.matches('button,a,[role="button"],input,select,textarea');
        const isLandmark = el.matches('header,nav,main,aside,section,article,form,fieldset,[role="main"],[role="navigation"],[role="region"]');
        const isTablePart = el.matches('table,thead,tbody,tfoot,tr,th,td');
        const isLayout = el.tagName === 'DIV' && ['flex','grid','inline-flex','inline-grid'].includes(style.display);
        if (!isControl && !isLandmark && !isTablePart && !isLayout) continue;
        const rawType = (el.getAttribute('type') || '').toLowerCase();
        const controlType = ['button','checkbox','color','date','datetime-local','email','file','hidden','month','number','password','radio','range','search','submit','tel','text','time','url','week'].includes(rawType) ? rawType : (isControl ? 'other' : '');
        const item = {
            tag,
            role: roleOf(el),
            type: controlType,
            display: ['block','contents','flex','flow-root','grid','inline','inline-block','inline-flex','inline-grid','list-item','none','table','table-cell','table-row'].includes(style.display) ? style.display : 'other',
            visible: true,
            bounds: rect,
            dom_path: domPathOf(el),
            ...tablePositionOf(el),
            text_present: Boolean((el.innerText || '').trim()),
            text_length: (el.innerText || '').trim().length,
            has_accessible_name: hasAccessibleName(el),
            disabled: Boolean(el.disabled || el.getAttribute('aria-disabled') === 'true'),
            required: Boolean(el.required || el.getAttribute('aria-required') === 'true'),
        };
        if (isTablePart) {
            if (el.tagName === 'TABLE') {
                item.row_count = el.querySelectorAll('tbody tr').length;
                item.column_count = el.querySelectorAll('thead th, thead td').length || el.querySelectorAll('tr:first-child th, tr:first-child td').length;
                item.header_count = el.querySelectorAll('thead th, thead td').length;
            }
        }
        if (isLayout) {
            const gap = parseFloat(style.gap);
            if (Number.isFinite(gap)) item.gap_px = round(gap);
        }
        elements.push(item);
        if (elements.length >= 500) break;
    }
    const overflow = [];
    const overflowCandidates = [];
    const collectOpenShadowOverflow = (root) => {
        for (const el of root.querySelectorAll('*')) overflowCandidates.push(el);
        for (const host of root.querySelectorAll('*')) {
            if (host.shadowRoot) collectOpenShadowOverflow(host.shadowRoot);
        }
    };
    collectOpenShadowOverflow(document);
    for (const el of overflowCandidates) {
        if (!visible(el)) continue;
        const style = getComputedStyle(el);
        const horizontal = el.scrollWidth > el.clientWidth + 1;
        const vertical = el.scrollHeight > el.clientHeight + 1;
        const overflowX = style.overflowX;
        const overflowY = style.overflowY;
        const clipsX = horizontal && ['hidden', 'clip'].includes(overflowX);
        const clipsY = vertical && ['hidden', 'clip'].includes(overflowY);
        const scrollsX = horizontal && ['auto', 'scroll'].includes(overflowX);
        const scrollsY = vertical && ['auto', 'scroll'].includes(overflowY);
        const truncated = style.textOverflow === 'ellipsis' && clipsX;
        if (!clipsX && !clipsY && !scrollsX && !scrollsY) continue;
        overflow.push({tag: tagOf(el), bounds: rectFor(el), dom_path: domPathOf(el), ...tablePositionOf(el), client_width: el.clientWidth, scroll_width: el.scrollWidth, client_height: el.clientHeight, scroll_height: el.scrollHeight, truncated, horizontal_overflow: horizontal, vertical_overflow: vertical, overflow_x_mode: overflowX, overflow_y_mode: overflowY});
        if (overflow.length >= 100) break;
    }
    return {
        elements,
        headings: elements.filter(item => ['h1','h2','h3','h4'].includes(item.tag)).slice(0, 40),
        regions: elements.filter(item => ['header','nav','main','aside','section','article','form','fieldset','custom'].includes(item.tag) || ['region','navigation'].includes(item.role)).slice(0, 80),
        controls: elements.filter(item => ['button','a','input','select','textarea'].includes(item.tag) || item.role === 'button').slice(0, 160),
        tables: elements.filter(item => item.tag === 'table').slice(0, 40),
        text_lines: textRects,
        overflow,
        viewport_scroll: {width: document.documentElement.scrollWidth, height: document.documentElement.scrollHeight, horizontal_overflow: document.documentElement.scrollWidth > window.innerWidth + 1, vertical_overflow: document.documentElement.scrollHeight > window.innerHeight + 1},
    };
}"""


def _num(value: Any, maximum: float) -> float:
    """Clamp a numeric SVG coordinate to the current viewport."""
    try:
        number = float(value)
    except (TypeError, ValueError):
        return 0.0
    if not math.isfinite(number):
        return 0.0
    return min(max(number, 0.0), maximum)


def build_wireframe_svg(dom: dict[str, Any], width: int, height: int) -> str:
    """Render a synthetic wireframe using geometry only, never live page pixels or text."""
    width = min(max(int(width), 1), 16384)
    height = min(max(int(height), 1), 16384)
    shapes = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">', '<rect width="100%" height="100%" fill="#f8fafc"/>']
    elements = dom.get("elements", []) if isinstance(dom, dict) else []
    for item in elements[:500]:
        if not isinstance(item, dict) or not isinstance(item.get("bounds"), dict):
            continue
        bounds = item["bounds"]
        x = _num(bounds.get("x"), width)
        y = _num(bounds.get("y"), height)
        w = _num(bounds.get("width"), width)
        h = _num(bounds.get("height"), height)
        if w < 1 or h < 1 or x >= width or y >= height:
            continue
        tag = item.get("tag", "")
        is_control = tag in {"button", "input", "select", "textarea", "a"} or item.get("role") == "button"
        is_table = tag in {"table", "thead", "tbody", "tfoot", "tr", "th", "td"}
        fill = "#eef2f7" if is_control else ("#f1f5f9" if is_table else "#ffffff")
        stroke = "#7c8da3" if is_control else "#cbd5e1"
        shapes.append(f'<rect x="{x:g}" y="{y:g}" width="{w:g}" height="{h:g}" rx="2" fill="{fill}" fill-opacity="0.72" stroke="{stroke}" stroke-width="1"/>')
    for bounds in dom.get("text_lines", [])[:300] if isinstance(dom, dict) else []:
        if not isinstance(bounds, dict):
            continue
        x = _num(bounds.get("x"), width)
        y = _num(bounds.get("y"), height)
        w = _num(bounds.get("width"), width)
        h = _num(bounds.get("height"), height)
        if w < 3 or h < 2 or x >= width or y >= height:
            continue
        line_height = min(4.0, max(2.0, h / 4.0))
        shapes.append(f'<rect x="{x:g}" y="{y + (h - line_height) / 2:g}" width="{w:g}" height="{line_height:g}" rx="1" fill="#64748b" fill-opacity="0.78"/>')
    shapes.append("</svg>")
    return "".join(shapes)


def run_capture(
    url: str,
    output: Path,
    storage_state: Path | None = None,
    viewport_width: int = 1366,
    viewport_height: int = 768,
    allow_insecure_http: bool = False,
    page_label: str | None = None,
) -> Path:
    """Capture a synthetic wireframe, structural JSON, and safe diagnostics."""
    validate_target_url(url, allow_insecure_http=allow_insecure_http)
    if (
        isinstance(viewport_width, bool)
        or isinstance(viewport_height, bool)
        or not isinstance(viewport_width, int)
        or not isinstance(viewport_height, int)
        or not 320 <= viewport_width <= 4096
        or not 240 <= viewport_height <= 4096
    ):
        raise ValueError("Viewport must be within width 320–4096 and height 240–4096 pixels.")
    try:
        from playwright.sync_api import sync_playwright
    except ImportError as exc:
        raise RuntimeError("Install Playwright and its Chromium browser to capture UI evidence.") from exc

    output.mkdir(parents=True, exist_ok=True)
    console_errors: list[dict[str, str]] = []
    network_failures: list[dict[str, str]] = []
    http_errors: list[dict[str, Any]] = []
    landed_url: str | None = None
    route_evidence: dict[str, Any] | None = None
    viewport = {"width": viewport_width, "height": viewport_height}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True)
        try:
            context_options: dict[str, Any] = {"viewport": viewport, "device_scale_factor": 1}
            if storage_state:
                context_options["storage_state"] = str(storage_state)
            context = browser.new_context(**context_options)
            page = context.new_page()
            def record_console_error(message: Any) -> None:
                if message.type != "error" or len(console_errors) >= 100:
                    return
                location = message.location or {}
                console_errors.append({
                    "kind": "console_error",
                    "category": _safe_error_category(message.text),
                    "source": location.get("url", ""),
                    "line": location.get("lineNumber"),
                    "column": location.get("columnNumber"),
                })

            def record_page_error(error: Any) -> None:
                if len(console_errors) >= 100:
                    return
                console_errors.append({
                    "kind": "uncaught_page_error",
                    "category": _safe_error_category(getattr(error, "name", "")),
                })

            def record_network_failure(request: Any) -> None:
                if len(network_failures) < 100:
                    network_failures.append({
                        "method": request.method,
                        "url": request.url,
                        "resource_type": request.resource_type,
                    })

            def record_http_error(response: Any) -> None:
                request_path = urlsplit(response.url).path
                socket_poll_connect = (
                    request_path.startswith("/socket.io/")
                    and response.request.method == "GET"
                    and "transport=polling" in response.url
                    and bool(urlsplit(response.url).query)
                    and response.status == 200
                )
                if (response.status < 400 and not socket_poll_connect) or len(http_errors) >= 100:
                    return
                headers = response.request.all_headers()
                origin_host = urlsplit(headers.get("origin", "")).hostname
                request_host = headers.get("host", "").split(":", 1)[0] or None
                http_errors.append({
                    "method": response.request.method,
                    "url": response.url,
                    "status": response.status,
                    "resource_type": response.request.resource_type,
                    "exception_class": _safe_frappe_exception(response),
                    "request_origin_host_matches_host": bool(origin_host and request_host and origin_host.lower() == request_host.lower()),
                    "request_has_origin": bool(headers.get("origin")),
                    "request_has_host": bool(headers.get("host")),
                    "socket_poll_connect": socket_poll_connect,
                })

            page.on("console", record_console_error)
            page.on("pageerror", record_page_error)
            page.on("requestfailed", record_network_failure)
            page.on("response", record_http_error)
            page.goto(url, wait_until="domcontentloaded", timeout=45000)
            try:
                page.wait_for_load_state("networkidle", timeout=10000)
            except Exception:  # noqa: BLE001 - long polling should not block UI evidence capture
                pass
            page.wait_for_timeout(500)
            landed_url = page.url
            route_evidence = page.evaluate(
                """expected => {
                    const app = window.frappe;
                    if (!app) return {router_available: false, route_readable: false, target_page_matches: null};
                    if (typeof app.get_route !== "function") return {router_available: true, route_readable: false, target_page_matches: null};
                    try {
                        const route = app.get_route();
                        if (!Array.isArray(route)) return {router_available: true, route_readable: false, target_page_matches: null};
                        const normalize = value => String(value).toLowerCase().replace(/[^a-z0-9]+/g, "-").replace(/^-|-$/g, "");
                        const target = normalize(expected || "");
                        return {
                            router_available: true,
                            route_readable: true,
                            target_page_matches: target ? route.some(part => normalize(part) === target) : null,
                        };
                    } catch (_) {
                        return {router_available: true, route_readable: false, target_page_matches: null};
                    }
                }""",
                _safe_page_label(page_label),
            )
            dom = page.evaluate(LAYOUT_CAPTURE_SCRIPT)
            svg = build_wireframe_svg(dom, viewport["width"], viewport["height"])
            wireframe_page = context.new_page()
            wireframe_page.set_content(
                "<!doctype html><html><head><style>html,body{margin:0;padding:0;background:#f8fafc}</style></head>"
                f"<body>{svg}</body></html>",
                wait_until="load",
            )
            wireframe_page.screenshot(path=str(output / "ui-screenshot.png"), full_page=False)
            wireframe_page.close()
            page.close()
            context.close()
        finally:
            browser.close()

    manifest = build_manifest(
        url,
        viewport,
        dom,
        dom.get("overflow", []),
        console_errors,
        network_failures,
        http_errors,
        page_label=page_label,
        landed_url=landed_url,
        route_evidence=route_evidence,
    )
    (output / "ui-context.json").write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    safe_page_label = _safe_page_label(page_label) or "unlabeled"
    prompt = f"""# Codex UI review task

Review the `{safe_page_label}` page using `ui-context.json` and `ui-screenshot.png`. Check `navigation.status` first; `login_redirect`, `redirected`, `route_mismatch`, or `route_unverified` means the requested Desk page was not verified. The screenshot is a synthetic layout wireframe; it contains geometry placeholders, not page text or live image pixels. Use the page label, structural roles, control states, table dimensions, DOM breadcrumbs, table row/column indices, overflow candidates, and safe error counts as evidence. The page label is passed explicitly; URL paths remain redacted. DOM breadcrumbs contain only allowlisted tag names and sibling indices; they never include IDs, classes, labels, or user data.

Inspect the target Page, AshanUI, and canonical CSS/JS first. Make only necessary changes; do not create another UI kit, alter business data, or submit transactions. Follow the no-inline-style, no-decorative-emoji, keyboard-accessibility, and low-end-device performance rules. Run the required governance checks and targeted page tests, then report the wireframe, overflow findings, error counts, and network status codes.
"""
    (output / "codex-task.md").write_text(prompt, encoding="utf-8")
    return output


