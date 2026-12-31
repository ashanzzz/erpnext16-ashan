/* Ashan business sidebar: Frappe-native, deterministic, permission-friendly. */
(function () {
    "use strict";

    const SIDEBAR_NAME = "My Business";
    // Frappe 16.62 replaced the client-side resolver with a server-driven "shell" model and
    // folded the legacy "My Business" sidebar into a single Sidebar document named after the
    // module. Point the unified business menu at that record.
    const UNIFIED_SHELL = "Ashan CN Procurement";
    const BUSINESS_MODULES = new Set([
        "setup", "buying", "stock", "accounts", "selling", "hr",
        "ashan_cn_procurement", "ashan cn procurement",
    ]);
    const BUSINESS_SIDEBAR_TITLES = new Set([
        "home", "my business", "accounting and finance", "ashan cn procurement",
        "company compliance center", "procurement management",
        "property and lease", "stock and inventory", "vehicle fuel hub", "我的业务",
    ]);
    const STORAGE_PREFIX = "ashan.sidebar.open.";
    const LAST_SECTION_KEY = "ashan.sidebar.last-section";
    const KPI_TTL_MS = 60 * 1000;
    const KPI_ROUTES = {
        "material-request-workbench": "material-request-workbench",
        "procurement-execution-workbench": "procurement-execution-workbench",
        "material-receipt-workbench": "material-receipt-workbench",
        "stock-issue-workbench": "stock-issue-workbench",
        "environmental-management": "environmental-management",
        "special-equipment-center": "special-equipment-center",
        "monthly-closing-center": "monthly-closing-center",
        "reimbursement-picker": "reimbursement-picker",
    };
    const NATIVE_KPI_ROUTES = {
        "material-request": "material-request-workbench",
        "purchase-order": "procurement-execution-workbench",
        "purchase-receipt": "material-receipt-workbench",
    };

    let scheduledFrame = 0;
    let observer = null;
    let observedItems = null;
    const kpiCacheMap = new Map();
    let workContextSidebarBound = false;
    let flyoutCloseTimer = 0;
    let activeFlyoutSection = null;

    function currentUser() {
        return window.frappe?.session?.user || "anonymous";
    }

    function storageKey() {
        return `${STORAGE_PREFIX}${currentUser()}`;
    }

    function readStorage(key) {
        try {
            return window.sessionStorage.getItem(key) || "";
        } catch (error) {
            return "";
        }
    }

    function writeStorage(key, value) {
        try {
            window.sessionStorage.setItem(key, value || "");
        } catch (error) {
            // Storage may be unavailable in restricted browser sessions.
        }
    }

    function sidebarRoot() {
        return document.querySelector(".body-sidebar");
    }

    function isSidebarExpanded() {
        const container = document.querySelector(".body-sidebar-container");
        return container ? container.classList.contains("expanded") : true;
    }

    function sections(sidebar) {
        return Array.from(sidebar?.querySelectorAll(".sidebar-items > .section-item") || []);
    }

    function sectionId(section) {
        return String(
            section?.dataset?.id ||
            section?.getAttribute("item-name") ||
            section?.getAttribute("title") ||
            section?.querySelector(":scope > .standard-sidebar-item .sidebar-item-label")?.textContent ||
            ""
        ).trim();
    }

    function normalizeHref(href) {
        return String(href || "")
            .toLowerCase()
            .replace(/^https?:\/\/[^/]+/i, "")
            .replace(/^\/desk\//, "")
            .replace(/^\/app\//, "")
            .replace(/^#/, "")
            .replace(/^\//, "")
            .replace(/[?#].*$/, "")
            .replace(/\/+$/, "");
    }

    function routeToServerHomeIfNeeded() {
        const target = String(window.frappe?.boot?.ashan_home_route || "").trim();
        if (!target || !window.frappe?.set_route) return;

        const pathname = String(window.location.pathname || "")
            .toLowerCase()
            .replace(/\/+$/, "");
        const hash = String(window.location.hash || "").toLowerCase();
        const trueRoot = ["", "/", "/desk", "/app"].includes(pathname)
            && ["", "#", "#desk", "#app"].includes(hash);
        if (!trueRoot) return;

        const current = normalizeHref((window.frappe?.get_route?.() || []).join("/"));
        if (current && !["desk", "desktop"].includes(current)) return;

        const segments = target
            .replace(/^\/desk\//i, "")
            .replace(/^\/app\//i, "")
            .replace(/^\//, "")
            .split("/")
            .filter(Boolean)
            .map((segment) => decodeURIComponent(segment));
        if (segments.length) frappe.set_route(...segments);
    }

    function routeTokens() {
        const route = window.frappe?.get_route?.() || [];
        const tokens = new Set();
        if (route.length) {
            const joined = normalizeHref(route.join("/"));
            if (joined) tokens.add(joined);
            route.forEach((part) => {
                const token = normalizeHref(part);
                if (token) {
                    tokens.add(token);
                    tokens.add(token.replace(/[\s_]+/g, "-"));
                }
            });
        }
        return Array.from(tokens).filter(Boolean);
    }

    function anchorLabel(anchor) {
        return String(
            anchor?.querySelector?.(".sidebar-item-label")?.textContent
            || anchor?.textContent
            || ""
        ).replace(/^[*•·\s]+/, "").trim();
    }

    function isPayPaymentEntryAnchor(anchor, section) {
        const rawHref = String(anchor?.getAttribute?.("href") || "");
        const href = normalizeHref(rawHref);
        if (href === "payment-entry-workbench" || href.includes("payment-entry-workbench")) {
            return true;
        }
        if (href !== "payment-entry" && !href.endsWith("/payment-entry")) {
            return false;
        }
        const label = anchorLabel(anchor);
        const secId = section ? sectionId(section) : sectionId(anchor?.closest?.(".section-item"));
        if (secId.includes("销售") || label.includes("收付款")) {
            return false;
        }
        const hasPayFilter = /payment_type\s*=\s*Pay/i.test(rawHref)
            || /"payment_type"\s*,\s*"="\s*,\s*"Pay"/i.test(rawHref)
            || /payment_type/i.test(String(anchor?.dataset?.filters || ""));
        return hasPayFilter || label === "付款凭证" || secId.includes("财税与结算");
    }

    function isSalesPaymentEntryAnchor(anchor, section) {
        const rawHref = String(anchor?.getAttribute?.("href") || "");
        const href = normalizeHref(rawHref);
        if (href !== "payment-entry" && !href.endsWith("/payment-entry")) {
            return false;
        }
        const label = anchorLabel(anchor);
        const secId = section ? sectionId(section) : sectionId(anchor?.closest?.(".section-item"));
        return secId.includes("销售") || label.includes("收付款");
    }

    function isPayPaymentRouteActive() {
        const route = window.frappe?.get_route?.() || [];
        const routeObj = route[2] && typeof route[2] === "object" ? route[2] : null;
        if (routeObj?.payment_type === "Pay") return true;
        if (window.frappe?.route_options?.payment_type === "Pay") return true;
        if (/payment_type=Pay/i.test(String(window.location?.search || ""))) return true;
        const listFilters = window.cur_list?.doctype === "Payment Entry"
            ? (window.cur_list?.filter_area?.get?.() || [])
            : [];
        return Array.isArray(listFilters) && listFilters.some(
            (flt) => Array.isArray(flt) && flt[1] === "payment_type" && flt[3] === "Pay"
        );
    }

    function resolveKpiCountForAnchor(anchor, section, kpis) {
        if (!anchor || !kpis) return 0;
        const href = normalizeHref(anchor.getAttribute("href"));
        if (!href) return 0;

        if (isSalesPaymentEntryAnchor(anchor, section)) {
            return 0;
        }
        if (isPayPaymentEntryAnchor(anchor, section)) {
            const rawPay = kpis["payment-entry-pay"] ?? kpis["payment-entry-workbench"] ?? kpis["payment-entry"] ?? 0;
            return Number(rawPay || 0);
        }

        const directKey = Object.keys(KPI_ROUTES).find((key) => href === key || href.includes(key));
        if (directKey) {
            return Number(kpis[KPI_ROUTES[directKey]] || 0);
        }

        if (Object.prototype.hasOwnProperty.call(NATIVE_KPI_ROUTES, href)) {
            return Number(kpis[NATIVE_KPI_ROUTES[href]] || 0);
        }

        if (href === "reimbursement-request") {
            const nativeRr = Boolean(window.frappe?.boot?.ashan_procurement_p2p_flags?.native_rr);
            if (nativeRr || anchorLabel(anchor) === "整算申请") {
                return Number(kpis["reimbursement-picker"] || 0);
            }
        }
        return 0;
    }

    function applyAnchorRouteOptions(anchor, section) {
        if (!window.frappe) return;
        const company = sectionCompany(section);
        if (company) {
            frappe.route_options = Object.assign({}, frappe.route_options || {}, { company });
        }
        if (isPayPaymentEntryAnchor(anchor, section)) {
            frappe.route_options = Object.assign({}, frappe.route_options || {}, { payment_type: "Pay" });
        } else if (isSalesPaymentEntryAnchor(anchor, section) && frappe.route_options?.payment_type === "Pay") {
            delete frappe.route_options.payment_type;
        }
    }

    function anchorScore(anchor, tokens, section) {
        const href = normalizeHref(anchor?.getAttribute("href"));
        if (!href) return 0;
        let score = 0;
        tokens.forEach((token) => {
            if (href === token) score = Math.max(score, 100);
            else if (href.endsWith(`/${token}`) || token.endsWith(`/${href}`)) score = Math.max(score, 80);
            else if (href.includes(token) || token.includes(href)) score = Math.max(score, 50);
        });
        if (score >= 100 && (href === "payment-entry" || href.endsWith("/payment-entry"))) {
            const payActive = isPayPaymentRouteActive();
            if (payActive && isPayPaymentEntryAnchor(anchor, section)) {
                score = 120;
            } else if (!payActive && isSalesPaymentEntryAnchor(anchor, section)) {
                score = 120;
            }
        }
        return score;
    }

    function companyMarker() {
        const company = String(window.AshanWorkContext?.getCompany?.() || "").trim();
        if (company.includes("祺富")) return "祺富";
        if (company.includes("吉众")) return "吉众";

        const routeCompany = String(window.frappe?.route_options?.company || "").trim();
        if (routeCompany.includes("祺富")) return "祺富";
        if (routeCompany.includes("吉众")) return "吉众";
        return "";
    }

    function matchingSections(sidebar) {
        const tokens = routeTokens();
        if (!tokens.length) return [];

        return sections(sidebar)
            .map((section) => {
                const score = Array.from(
                    section.querySelectorAll(":scope > .sidebar-child-item a[href]")
                ).reduce((best, anchor) => Math.max(best, anchorScore(anchor, tokens, section)), 0);
                return { section, id: sectionId(section), score };
            })
            .filter((entry) => entry.score > 0)
            .sort((a, b) => b.score - a.score);
    }

    function activeSectionId(sidebar) {
        const matches = matchingSections(sidebar);
        if (!matches.length) return "";

        const bestScore = matches[0].score;
        const best = matches.filter((entry) => entry.score === bestScore);
        if (best.length === 1) return best[0].id;

        const marker = companyMarker();
        if (marker) {
            const companyMatch = best.find((entry) => entry.id.includes(marker));
            if (companyMatch) return companyMatch.id;
        }

        const remembered = readStorage(LAST_SECTION_KEY) || readStorage(storageKey());
        const rememberedMatch = best.find((entry) => entry.id === remembered);
        return rememberedMatch?.id || best[0].id;
    }

    function updateToggleIcon(expanded) {
        const btn = document.querySelector(".ashan-sidebar-header-toggle");
        if (!btn) return;
        const iconName = expanded ? "panel-left-close" : "panel-left-open";
        btn.setAttribute("aria-label", expanded ? "收起侧边栏" : "展开侧边栏");
        btn.setAttribute("title", expanded ? "收起侧边栏 (Ctrl+/)" : "展开侧边栏 (Ctrl+/)");
        const useEl = btn.querySelector("use");
        if (useEl) {
            useEl.setAttribute("href", `#icon-${iconName}`);
        } else if (window.frappe?.utils?.icon) {
            btn.innerHTML = frappe.utils.icon(iconName, "sm", "", "", "", true);
        }
    }

    function syncHeader(sidebar) {
        if (!sidebar) return;
        const header = sidebar.querySelector(".sidebar-header");
        if (!header) return;

        const titleAttr = String(sidebar.getAttribute("data-title") || "").trim().toLowerCase();
        if (!titleAttr || BUSINESS_SIDEBAR_TITLES.has(titleAttr)) {
            const titleEl = header.querySelector(".header-title");
            const subtitleEl = header.querySelector(".header-subtitle");
            if (titleEl && titleEl.textContent.trim() !== "我的业务") {
                titleEl.textContent = "我的业务";
            }
            if (subtitleEl && subtitleEl.textContent.trim() !== "业务扩展") {
                subtitleEl.textContent = "业务扩展";
            }
        }

        let toggleBtn = header.querySelector(".ashan-sidebar-header-toggle");
        if (!toggleBtn) {
            toggleBtn = document.createElement("button");
            toggleBtn.type = "button";
            toggleBtn.className = "ashan-sidebar-header-toggle";
            if (window.frappe?.utils?.icon) {
                toggleBtn.innerHTML = frappe.utils.icon(
                    isSidebarExpanded() ? "panel-left-close" : "panel-left-open",
                    "sm", "", "", "", true
                );
            } else {
                toggleBtn.textContent = "«";
            }
            toggleBtn.addEventListener("click", (event) => {
                event.preventDefault();
                event.stopPropagation();
                if (event.stopImmediatePropagation) event.stopImmediatePropagation();
                hideFlyout();
                window.frappe?.app?.sidebar?.toggle_width?.();
                window.requestAnimationFrame(() => {
                    document.dispatchEvent(new CustomEvent("ashan-layout-resize"));
                    window.dispatchEvent(new Event("resize"));
                });
            });
            header.appendChild(toggleBtn);
        }
        sidebar.dataset.ashanHasHeaderToggle = "true";
        updateToggleIcon(isSidebarExpanded());
    }

    function setSectionOpen(sidebar, openId, persist = true) {
        const activeId = activeSectionId(sidebar);
        sections(sidebar).forEach((section) => {
            const id = sectionId(section);
            const open = Boolean(openId) && id === openId;
            section.classList.toggle("ashan-sidebar-section-expanded", open);
            section.classList.toggle("ashan-sidebar-section-active", Boolean(activeId) && id === activeId);

            const trigger = section.querySelector(":scope > .standard-sidebar-item .item-anchor");
            if (trigger) {
                trigger.setAttribute("role", "button");
                trigger.setAttribute("tabindex", "0");
                trigger.setAttribute("aria-expanded", String(open));
            }

            const child = section.querySelector(":scope > .sidebar-child-item");
            if (child) {
                child.classList.toggle("hidden", !open);
                child.setAttribute("aria-hidden", String(!open));
            }

            // Directly swap chevron-right / chevron-down icon without CSS rotation.
            const dropIcon = section.querySelector(":scope > .standard-sidebar-item .drop-icon");
            if (dropIcon) {
                dropIcon.setAttribute("data-state", open ? "opened" : "closed");
                dropIcon.querySelector("use")?.setAttribute(
                    "href",
                    open ? "#icon-chevron-down" : "#icon-chevron-right"
                );
            }

            const nativeItems = window.frappe?.app?.sidebar?.items;
            if (Array.isArray(nativeItems)) {
                const nativeItem = nativeItems.find((item) => {
                    const itemLabel = String(item?.item?.label || item?.item?.title || "").trim();
                    return itemLabel === id;
                });
                if (nativeItem) nativeItem.collapsed = !open;
            }
        });

        if (persist) {
            writeStorage(storageKey(), openId);
            if (openId) writeStorage(LAST_SECTION_KEY, openId);
        }
    }

    function syncOpenSection(sidebar) {
        const all = sections(sidebar);
        if (!all.length) return;

        const active = activeSectionId(sidebar);
        const remembered = readStorage(storageKey());
        const rememberedExists = all.some((section) => sectionId(section) === remembered);
        setSectionOpen(sidebar, active || (rememberedExists ? remembered : ""), false);
    }

    function sectionCompany(section) {
        const id = sectionId(section);
        let marker = "";
        if (id.includes("祺富")) marker = "祺富";
        if (id.includes("吉众")) marker = "吉众";
        if (!marker) return "";

        const companies = window.AshanWorkContext?.getContext?.().companies || [];
        return String(companies.find((company) => String(company).includes(marker)) || "");
    }

    function classifyItems(sidebar) {
        sections(sidebar).forEach((section) => {
            section.dataset.ashanSection = "true";
            // Section headers use the rich flyout menu in collapsed mode instead of a redundant native tooltip.
            section.removeAttribute("data-toggle");
            if (window.jQuery) {
                try { jQuery(section).tooltip("dispose"); } catch (e) {}
            }
            let seenWorkbench = false;
            let splitApplied = false;

            section.querySelectorAll(":scope > .sidebar-child-item .standard-sidebar-item").forEach((row) => {
                const anchor = row.querySelector("a[href]");
                if (!anchor) return;
                const href = normalizeHref(anchor.getAttribute("href"));
                const label = row.querySelector(".sidebar-item-label");
                const text = String(label?.textContent || "").replace(/^[*•·\s]+/, "").trim();
                if (label && label.textContent !== text) label.textContent = text;

                const isWorkbench = /workbench|picker|center|ledger|environmental-management/.test(href) ||
                    /(工作台|台账|资料库|核定中心|月结)$/.test(text);
                row.dataset.ashanNavKind = isWorkbench ? "workbench" : "record";

                if (isWorkbench) {
                    seenWorkbench = true;
                    delete row.dataset.ashanSectionSplit;
                } else if (seenWorkbench && !splitApplied) {
                    row.dataset.ashanSectionSplit = "true";
                    splitApplied = true;
                } else {
                    delete row.dataset.ashanSectionSplit;
                }
            });
        });
    }

    function highlightActiveItem(sidebar) {
        const tokens = routeTokens();
        sidebar.querySelectorAll(".sidebar-child-item a[aria-current='page']").forEach((link) => {
            link.removeAttribute("aria-current");
        });
        sidebar.querySelectorAll(".sidebar-child-item .standard-sidebar-item").forEach((row) => {
            row.classList.remove("active", "selected", "active-sidebar");
        });
        if (!tokens.length) return;

        const openId = activeSectionId(sidebar);
        const scope = sections(sidebar).find((section) => sectionId(section) === openId) || sidebar;
        let bestRow = null;
        let bestScore = 0;

        scope.querySelectorAll(".sidebar-child-item .standard-sidebar-item").forEach((row) => {
            const score = anchorScore(row.querySelector("a[href]"), tokens, scope);
            if (score > bestScore) {
                bestScore = score;
                bestRow = row;
            }
        });

        if (bestRow) {
            bestRow.classList.add("active-sidebar");
            bestRow.querySelector("a[href]")?.setAttribute("aria-current", "page");
        }
    }

    // Frappe 16.62: routes resolve to a `Sidebar` document ("shell"). Redirect business
    // shells to the unified one so the custom menu stays on screen, as it did before.
    function unifiedShellFor(name) {
        const key = String(name || "").trim();
        if (!key) return null;
        const lower = key.toLowerCase();
        if (!BUSINESS_MODULES.has(lower) && !BUSINESS_SIDEBAR_TITLES.has(lower)) return null;
        const shells = window.frappe?.boot?.module_sidebars;
        return shells && shells[UNIFIED_SHELL] ? UNIFIED_SHELL : null;
    }

    function patchShellResolver(Sidebar) {
        if (Sidebar._ashanShellPatched) return;
        const origRoute = Sidebar.prototype.shell_for_current_route;
        if (typeof origRoute === "function") {
            Sidebar.prototype.shell_for_current_route = function (route) {
                const target = origRoute.apply(this, arguments);
                return unifiedShellFor(target) || target;
            };
        }
        const origSetup = Sidebar.prototype.setup;
        if (typeof origSetup === "function") {
            Sidebar.prototype.setup = function (current_module) {
                const unified = unifiedShellFor(current_module);
                return origSetup.call(this, unified || current_module);
            };
        }
        Sidebar._ashanShellPatched = true;
    }

    function patchResolver() {
        if (!window.frappe?.ui?.Sidebar) return false;
        const Sidebar = frappe.ui.Sidebar;
        patchShellResolver(Sidebar);
        if (!Sidebar._ashanResolverPatched) {
            const original = Sidebar.prototype.resolve_sidebar;
            Sidebar.prototype.resolve_sidebar = function (doctype, module) {
                const moduleName = String(module || "").toLowerCase();
                if (!moduleName || BUSINESS_MODULES.has(moduleName)) return SIDEBAR_NAME;
                return original ? original.apply(this, arguments) : null;
            };
            Sidebar._ashanResolverPatched = true;
        }

        if (window.frappe?.ui?.SidebarHeader && !frappe.ui.SidebarHeader._ashanHeaderPatched) {
            const Header = frappe.ui.SidebarHeader;
            const origChoose = Sidebar.prototype.choose_app_name;
            Sidebar.prototype.choose_app_name = function () {
                if (origChoose) origChoose.apply(this, arguments);
                const titleLower = String(this.sidebar_title || "").trim().toLowerCase();
                if (!titleLower || BUSINESS_SIDEBAR_TITLES.has(titleLower)) {
                    this.header_subtitle = "业务扩展";
                }
            };
            const origMake = Header.prototype.make;
            Header.prototype.make = function () {
                origMake.apply(this, arguments);
                syncHeader(sidebarRoot());
            };
            Header._ashanHeaderPatched = true;
        }
        return true;
    }

    async function fetchKpis(force = false) {
        const company = String(window.AshanWorkContext?.getCompany?.() || "").trim();
        const cacheKey = company || "__ALL__";
        const entry = kpiCacheMap.get(cacheKey) || { at: 0, value: null, pending: null };
        const now = Date.now();
        if (!force && entry.value && now - entry.at < KPI_TTL_MS) {
            return entry.value;
        }
        if (entry.pending) return entry.pending;
        if (!window.frappe?.call || window.frappe?.session?.user === "Guest") return null;

        // Render stale cached counts immediately for 0ms perceived latency, then refresh silently.
        if (entry.value) {
            renderKpis(sidebarRoot(), entry.value);
        }

        entry.pending = new Promise((resolve) => {
            frappe.call({
                method: "ashan_cn_procurement.services.procurement_picker_service.get_sidebar_notification_kpis",
                args: company ? { company } : {},
                freeze: false,
                callback: (response) => {
                    entry.value = response?.message || {};
                    entry.at = Date.now();
                    entry.pending = null;
                    kpiCacheMap.set(cacheKey, entry);
                    resolve(entry.value);
                },
                error: () => {
                    entry.pending = null;
                    kpiCacheMap.set(cacheKey, entry);
                    resolve(entry.value || {});
                }
            });
        });
        kpiCacheMap.set(cacheKey, entry);
        return entry.pending;
    }

    function renderKpis(sidebar, kpis) {
        if (!sidebar || !kpis) return;

        sections(sidebar).forEach((section) => {
            let sectionTotal = 0;
            section.querySelectorAll(".sidebar-child-item a[href]").forEach((anchor) => {
                const count = resolveKpiCountForAnchor(anchor, section, kpis);
                sectionTotal += count;
                let badge = anchor.querySelector(".ashan-sidebar-count-badge");

                if (count > 0) {
                    if (!badge) {
                        badge = document.createElement("span");
                        badge.className = "ashan-sidebar-count-badge";
                        anchor.appendChild(badge);
                    }
                    badge.textContent = count > 99 ? "99+" : String(count);
                    badge.setAttribute("aria-label", `${count} 项待处理`);
                    badge.setAttribute("title", `${count} 项待处理`);
                } else {
                    badge?.remove();
                }
            });

            const trigger = section.querySelector(":scope > .standard-sidebar-item .item-anchor");
            if (!trigger) return;

            let sectionBadge = trigger.querySelector(".ashan-sidebar-section-badge");
            if (sectionTotal > 0) {
                if (!sectionBadge) {
                    sectionBadge = document.createElement("span");
                    sectionBadge.className = "ashan-sidebar-section-badge";
                    trigger.appendChild(sectionBadge);
                }
                sectionBadge.textContent = sectionTotal > 99 ? "99+" : String(sectionTotal);
                sectionBadge.setAttribute("aria-label", `${sectionTotal} 项待处理`);
                sectionBadge.setAttribute("title", `${sectionTotal} 项待处理`);
            } else {
                sectionBadge?.remove();
            }
        });
    }

    async function refreshBadges(force = false) {
        const sidebar = sidebarRoot();
        if (!sidebar) return;
        renderKpis(sidebar, await fetchKpis(force));
    }

    function shortCompanyCode(company) {
        if (!company) return "全";
        if (company.includes("祺富")) return "祺";
        if (company.includes("吉众")) return "吉";
        return company.slice(0, 1);
    }

    function shortCompanyLabel(company) {
        if (!company) return "全部";
        if (company.includes("祺富")) return "祺富";
        if (company.includes("吉众")) return "吉众";
        return company.slice(0, 4);
    }

    function renderSidebarUtilityBox(sidebar) {
        if (!sidebar) return;
        const bottom = sidebar.querySelector(".body-sidebar-bottom");
        if (!bottom) return;

        const oldBox = bottom.querySelector(".ashan-sidebar-utility-box");
        if (oldBox) oldBox.remove();

        let ctrls = bottom.querySelector(".ashan-sidebar-section-ctrls");
        if (!ctrls) {
            ctrls = document.createElement("div");
            ctrls.className = "ashan-sidebar-section-ctrls";
            const userDropdown = bottom.querySelector(".dropdown-navbar-user, .sidebar-user-button, .nav-item");
            if (userDropdown) {
                bottom.insertBefore(ctrls, userDropdown);
            } else {
                bottom.prepend(ctrls);
            }
        }

        const isAdmin = Boolean(
            (window.AshanWorkContext && typeof window.AshanWorkContext.canSetDate === "function" && window.AshanWorkContext.canSetDate())
            || (window.frappe?.session?.user === "Administrator")
            || (window.frappe?.boot && Boolean(window.frappe.boot.ashan_is_system_manager))
        );

        const todayStr = (window.AshanWorkContext && typeof window.AshanWorkContext.getWorkDate === "function" && window.AshanWorkContext.getWorkDate())
            || (window.frappe?.datetime?.get_today?.())
            || new Date().toISOString().split("T")[0];

        const currentComp = (window.AshanWorkContext && typeof window.AshanWorkContext.getCompany === "function")
            ? (window.AshanWorkContext.getCompany() || "")
            : ((window.frappe?.defaults && (window.frappe.defaults.get_user_default("Company") || window.frappe.defaults.get_default("company"))) || "");

        const authorized = window.AshanWorkContext?.getCompanies?.() ?? window.frappe?.boot?.ashan_work_context?.companies;
        const companiesList = Array.isArray(authorized) ? authorized.filter(Boolean) : [];
        const companyKey = JSON.stringify(companiesList);
        const unavailable = !companiesList.length;

        const useSegmented = companiesList.length <= 3;
        const segWrap = ctrls.querySelector("#ashan-sidebar-company-segmented");
        const compSelect = ctrls.querySelector("#ashan-sidebar-company-select");
        const dateInput = ctrls.querySelector("#ashan-sidebar-date-input");
        const collapsedCompBtn = ctrls.querySelector("#ashan-sidebar-collapsed-company-btn");
        const isRenderedAdmin = Boolean(ctrls.querySelector("#ashan-sidebar-open-typo-btn"));
        const needsRebuild = ctrls.dataset.companyKey !== companyKey || (useSegmented ? !segWrap : !compSelect) || (isAdmin !== isRenderedAdmin);

        if (needsRebuild) {
            let companyControlHtml = "";
            ctrls.dataset.companyKey = companyKey;
            if (unavailable) {
                companyControlHtml = `<span id="ashan-sidebar-company-segmented" role="status">暂无可用公司</span>`;
            } else if (useSegmented) {
                const segOptions = [
                    { value: "", label: "全部", title: "全部公司（仅用于查询汇总）" },
                    ...companiesList.map((comp) => ({
                        value: comp,
                        label: shortCompanyLabel(comp),
                        title: `切换默认公司为：${comp}`,
                    })),
                ];
                const segButtonsHtml = segOptions.map((opt) => {
                    const activeCls = opt.value === currentComp ? " is-active" : "";
                    const pressed = opt.value === currentComp ? "true" : "false";
                    return `<button type="button" class="ashan-sidebar-company-seg-btn${activeCls}" data-company="${frappe.utils.escape_html(opt.value)}" title="${frappe.utils.escape_html(opt.title)}" aria-pressed="${pressed}">${frappe.utils.escape_html(opt.label)}</button>`;
                }).join("");
                companyControlHtml = `<div class="ashan-sidebar-company-segmented" id="ashan-sidebar-company-segmented" role="group" aria-label="默认公司">${segButtonsHtml}</div>`;
            } else {
                let companyOptionsHtml = `<option value="">全部公司</option>`;
                companiesList.forEach((comp) => {
                    const isSel = (comp === currentComp) ? "selected" : "";
                    companyOptionsHtml += `<option value="${frappe.utils.escape_html(comp)}" ${isSel}>${frappe.utils.escape_html(comp)}</option>`;
                });
                companyControlHtml = `<select class="ashan-sidebar-ctrl-select" id="ashan-sidebar-company-select" title="切换当前默认工作公司">${companyOptionsHtml}</select>`;
            }

            const adminRowHtml = isAdmin ? `
                <div class="ashan-sidebar-ctrls-row">
                    <input type="date" class="ashan-sidebar-ctrl-input" id="ashan-sidebar-date-input" value="${todayStr}" title="默认业务记账日期（修改后立即生效）">
                    <button type="button" class="ashan-sidebar-typo-btn" id="ashan-sidebar-open-typo-btn" title="调整全系统字体大小与表格高度">
                        页面设置
                    </button>
                </div>
            ` : "";

            const adminCollapsedHtml = isAdmin ? `
                <button type="button" class="ashan-sidebar-collapsed-icon-btn" id="ashan-sidebar-collapsed-typo-btn" title="页面排版设置">
                    ${window.frappe?.utils?.icon ? frappe.utils.icon("sliders-horizontal", "sm") : "设"}
                </button>
            ` : "";

            ctrls.innerHTML = `
                <div class="ashan-sidebar-ctrls-expanded">
                    <div class="ashan-sidebar-ctrls-row">
                        ${companyControlHtml}
                    </div>
                    ${adminRowHtml}
                </div>
                <div class="ashan-sidebar-ctrls-collapsed">
                    <button type="button" class="ashan-sidebar-collapsed-pill" id="ashan-sidebar-collapsed-company-btn" ${unavailable ? "disabled" : ""} title="${unavailable ? "暂无可用公司" : frappe.utils.escape_html(currentComp || "全部公司")}">
                        ${unavailable ? "—" : frappe.utils.escape_html(shortCompanyCode(currentComp))}
                    </button>
                    ${adminCollapsedHtml}
                </div>
            `;

            ctrls.querySelector("#ashan-sidebar-company-segmented")?.addEventListener("click", (e) => {
                const btn = e.target instanceof Element ? e.target.closest(".ashan-sidebar-company-seg-btn") : null;
                if (!btn) return;
                const val = btn.dataset.company || "";
                ctrls.querySelectorAll(".ashan-sidebar-company-seg-btn").forEach((node) => {
                    const active = node === btn;
                    node.classList.toggle("is-active", active);
                    node.setAttribute("aria-pressed", active ? "true" : "false");
                });
                window.AshanWorkContext?.setCompany?.(val);
            });

            ctrls.querySelector("#ashan-sidebar-company-select")?.addEventListener("change", function () {
                window.AshanWorkContext?.setCompany?.(this.value);
            });

            const sidebarDateInput = ctrls.querySelector("#ashan-sidebar-date-input");
            const handleSidebarDate = function () {
                const val = (this.value || "").trim();
                if (val) {
                    window.AshanWorkContext?.setWorkDate?.(val);
                }
            };
            sidebarDateInput?.addEventListener("change", handleSidebarDate);
            sidebarDateInput?.addEventListener("input", function () {
                const val = (this.value || "").trim();
                if (val && (val.length === 10 || /^\d{8}$/.test(val))) {
                    window.AshanWorkContext?.setWorkDate?.(val);
                }
            });

            ctrls.querySelector("#ashan-sidebar-open-typo-btn")?.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                window.AshanUI?.openTypographySettingsDialog?.();
            });

            ctrls.querySelector("#ashan-sidebar-collapsed-company-btn")?.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                window.AshanWorkContext?.openContextDialog?.();
            });

            ctrls.querySelector("#ashan-sidebar-collapsed-typo-btn")?.addEventListener("click", (e) => {
                e.preventDefault();
                e.stopPropagation();
                window.AshanUI?.openTypographySettingsDialog?.();
            });
        } else {
            if (segWrap) {
                segWrap.querySelectorAll(".ashan-sidebar-company-seg-btn").forEach((btn) => {
                    const active = (btn.dataset.company || "") === currentComp;
                    btn.classList.toggle("is-active", active);
                    btn.setAttribute("aria-pressed", active ? "true" : "false");
                });
            }
            if (compSelect && compSelect.value !== currentComp) compSelect.value = currentComp;
            if (dateInput && dateInput.value !== todayStr) dateInput.value = todayStr;
            if (collapsedCompBtn && !unavailable) {
                collapsedCompBtn.textContent = shortCompanyCode(currentComp);
                collapsedCompBtn.setAttribute(
                    "title",
                    `工作环境：${currentComp || "全部公司"}（点击修改）`
                );
            }
        }
    }

    function ensureFlyout() {
        let flyout = document.getElementById("ashan-sidebar-flyout");
        if (!flyout) {
            flyout = document.createElement("div");
            flyout.id = "ashan-sidebar-flyout";
            flyout.className = "ashan-sidebar-flyout hidden";
            flyout.setAttribute("role", "menu");
            flyout.addEventListener("mouseenter", () => {
                if (flyoutCloseTimer) {
                    window.clearTimeout(flyoutCloseTimer);
                    flyoutCloseTimer = 0;
                }
            });
            flyout.addEventListener("mouseleave", () => {
                if (!flyout.contains(document.activeElement)) scheduleHideFlyout();
            });
            flyout.addEventListener("focusout", (event) => {
                if (!flyout.contains(event.relatedTarget)) scheduleHideFlyout();
            });
            flyout.addEventListener("click", (event) => {
                const link = event.target instanceof Element ? event.target.closest("a[href]") : null;
                if (!link) return;
                hideFlyout();
            });
            document.body.appendChild(flyout);
        }
        return flyout;
    }

    function hideFlyout() {
        if (flyoutCloseTimer) {
            window.clearTimeout(flyoutCloseTimer);
            flyoutCloseTimer = 0;
        }
        if (window.jQuery && activeFlyoutSection) {
            try { jQuery(activeFlyoutSection).tooltip("hide"); } catch (e) {}
        }
        activeFlyoutSection = null;
        document.querySelectorAll(".tooltip.show").forEach((tip) => tip.remove());
        const flyout = document.getElementById("ashan-sidebar-flyout");
        if (flyout) flyout.classList.add("hidden");
    }

    function scheduleHideFlyout() {
        if (flyoutCloseTimer) window.clearTimeout(flyoutCloseTimer);
        flyoutCloseTimer = window.setTimeout(() => {
            if (!document.getElementById("ashan-sidebar-flyout")?.contains(document.activeElement)) hideFlyout();
        }, 160);
    }

    function showFlyoutForSection(section) {
        if (!section || isSidebarExpanded()) return;
        activeFlyoutSection = section;
        const trigger = section.querySelector(":scope > .standard-sidebar-item .item-anchor");
        const children = Array.from(section.querySelectorAll(":scope > .sidebar-child-item .standard-sidebar-item"));
        if (!trigger || !children.length) return;

        if (flyoutCloseTimer) {
            window.clearTimeout(flyoutCloseTimer);
            flyoutCloseTimer = 0;
        }
        if (window.jQuery) {
            try { jQuery(section).tooltip("hide"); } catch (e) {}
        }
        document.querySelectorAll(".tooltip.show").forEach((tip) => tip.remove());

        const flyout = ensureFlyout();
        const title = sectionId(section);
        const sectionBadge = trigger.querySelector(".ashan-sidebar-section-badge")?.textContent?.trim() || "";

        flyout.innerHTML = "";
        const header = document.createElement("div");
        header.className = "ashan-sidebar-flyout-title";
        const titleSpan = document.createElement("span");
        titleSpan.textContent = title;
        header.appendChild(titleSpan);
        if (sectionBadge) {
            const countSpan = document.createElement("span");
            countSpan.className = "ashan-sidebar-count-badge";
            countSpan.textContent = sectionBadge;
            header.appendChild(countSpan);
        }
        flyout.appendChild(header);

        children.forEach((row) => {
            const srcAnchor = row.querySelector("a[href]");
            if (!srcAnchor) return;
            const link = document.createElement("a");
            link.className = "ashan-sidebar-flyout-link";
            if (row.classList.contains("active-sidebar")) {
                link.classList.add("active-sidebar");
                link.setAttribute("aria-current", "page");
            }
            link.href = srcAnchor.getAttribute("href") || "#";
            if (row.dataset.ashanNavKind) link.dataset.ashanNavKind = row.dataset.ashanNavKind;
            if (row.dataset.ashanSectionSplit) link.dataset.ashanSectionSplit = row.dataset.ashanSectionSplit;

            const label = document.createElement("span");
            label.textContent = row.querySelector(".sidebar-item-label")?.textContent?.trim() || "";
            link.appendChild(label);

            const badgeText = row.querySelector(".ashan-sidebar-count-badge")?.textContent?.trim();
            if (badgeText) {
                const badge = document.createElement("span");
                badge.className = "ashan-sidebar-count-badge";
                badge.textContent = badgeText;
                link.appendChild(badge);
            }

            link.addEventListener("click", () => {
                applyAnchorRouteOptions(srcAnchor, section);
            });
            flyout.appendChild(link);
        });

        flyout.classList.remove("hidden");
        const rect = trigger.getBoundingClientRect();
        const flyRect = flyout.getBoundingClientRect();
        const maxTop = Math.max(12, window.innerHeight - flyRect.height - 12);
        const top = Math.min(rect.top, maxTop);
        flyout.style.top = `${Math.max(8, top)}px`;
        flyout.style.left = `${Math.round(rect.right + 10)}px`;
    }

    function hydrate(sidebar) {
        if (!sidebar || sidebar !== sidebarRoot()) return;
        const title = String(sidebar.getAttribute("data-title") || "").trim().toLowerCase();
        if (BUSINESS_SIDEBAR_TITLES.has(title)) sidebar.dataset.ashanBusinessNav = "true";
        else delete sidebar.dataset.ashanBusinessNav;
        sidebar.dataset.ashanSidebarHydrating = "true";
        syncHeader(sidebar);
        classifyItems(sidebar);
        syncOpenSection(sidebar);
        highlightActiveItem(sidebar);
        refreshBadges(false);
        renderSidebarUtilityBox(sidebar);
        requestAnimationFrame(() => {
            if (sidebar === sidebarRoot()) delete sidebar.dataset.ashanSidebarHydrating;
        });
    }

    function schedule(sidebar = sidebarRoot()) {
        if (!sidebar) return;
        if (scheduledFrame) cancelAnimationFrame(scheduledFrame);
        scheduledFrame = requestAnimationFrame(() => {
            scheduledFrame = 0;
            hydrate(sidebar);
            observe();
        });
    }

    function toggleFromTarget(target) {
        if (!(target instanceof Element)) return false;
        if (target.closest(".sidebar-item-edit-controls")) return false;

        const trigger = target.closest(".body-sidebar .section-item > .standard-sidebar-item");
        if (!trigger) return false;

        const section = trigger.closest(".section-item");
        const sidebar = trigger.closest(".body-sidebar");
        if (!section || !sidebar || !section.parentElement?.classList.contains("sidebar-items")) return false;

        if (!isSidebarExpanded()) {
            showFlyoutForSection(section);
            return true;
        }

        const id = sectionId(section);
        const child = section.querySelector(":scope > .sidebar-child-item");
        const isActuallyOpen = child
            ? !child.classList.contains("hidden")
            : section.classList.contains("ashan-sidebar-section-expanded");
        setSectionOpen(sidebar, isActuallyOpen ? "" : id);
        return true;
    }

    function bindInteractions() {
        if (window.__ashanUnifiedSidebarBound) return;

        document.addEventListener("click", (event) => {
            if (
                event.target instanceof Element &&
                !event.target.closest("#ashan-sidebar-flyout") &&
                !event.target.closest(".body-sidebar .section-item > .standard-sidebar-item")
            ) {
                hideFlyout();
            }

            if (toggleFromTarget(event.target)) {
                event.preventDefault();
                event.stopImmediatePropagation();
                return;
            }

            const anchor = event.target instanceof Element
                ? event.target.closest(".body-sidebar .section-item > .sidebar-child-item a[href]")
                : null;
            if (!anchor) return;

            const section = anchor.closest(".section-item");
            const sidebar = anchor.closest(".body-sidebar");
            if (!section || !sidebar) return;

            const id = sectionId(section);
            setSectionOpen(sidebar, id);
            applyAnchorRouteOptions(anchor, section);
        }, true);

        document.addEventListener("mouseover", (event) => {
            if (isSidebarExpanded() || !(event.target instanceof Element)) return;
            const trigger = event.target.closest(".body-sidebar .section-item > .standard-sidebar-item");
            if (!trigger) return;
            const section = trigger.closest(".section-item");
            if (section) showFlyoutForSection(section);
        }, true);

        document.addEventListener("mouseout", (event) => {
            if (isSidebarExpanded() || !(event.target instanceof Element)) return;
            const trigger = event.target.closest(".body-sidebar .section-item > .standard-sidebar-item");
            if (!trigger) return;
            const related = event.relatedTarget instanceof Element ? event.relatedTarget : null;
            if (related && (related.closest("#ashan-sidebar-flyout") || related.closest(".body-sidebar .section-item > .standard-sidebar-item") === trigger)) {
                return;
            }
            scheduleHideFlyout();
        }, true);

        document.addEventListener("keydown", (event) => {
            if (event.key === "Escape" && activeFlyoutSection) {
                const trigger = activeFlyoutSection.querySelector(":scope > .standard-sidebar-item .item-anchor");
                const inside = event.target instanceof Element && event.target.closest("#ashan-sidebar-flyout");
                hideFlyout();
                if (inside && trigger) {
                    event.preventDefault();
                    event.stopImmediatePropagation();
                    requestAnimationFrame(() => {
                        if (trigger.isConnected) trigger.focus({ preventScroll: true });
                    });
                }
                return;
            }
            if (!["Enter", " "].includes(event.key)) return;
            if (!toggleFromTarget(event.target)) return;
            if (!isSidebarExpanded()) {
                document.querySelector("#ashan-sidebar-flyout a[href]")?.focus({ preventScroll: true });
            }
            event.preventDefault();
            event.stopImmediatePropagation();
        }, true);

        window.__ashanUnifiedSidebarBound = true;
    }

    function observe() {
        const items = sidebarRoot()?.querySelector(".sidebar-items");
        if (!items) return;
        if (observedItems === items) return;

        observer?.disconnect();
        observer = new MutationObserver((mutations) => {
            if (mutations.some((mutation) => mutation.type === "childList" && mutation.target === items)) {
                schedule(sidebarRoot());
            }
        });
        observer.observe(items, { childList: true });
        observedItems = items;
    }

    function init() {
        if (!window.frappe) {
            window.setTimeout(init, 100);
            return;
        }
        patchResolver();
        bindInteractions();
        routeToServerHomeIfNeeded();
        schedule();
        observe();

        if (frappe.router?.on && !window.__ashanUnifiedSidebarRouteBound) {
            frappe.router.on("change", () => {
                hideFlyout();
                routeToServerHomeIfNeeded();
                schedule();
            });
            window.__ashanUnifiedSidebarRouteBound = true;
        }

        if (!workContextSidebarBound) {
            document.addEventListener("ashan-work-context-changed", () => {
                const sidebar = sidebarRoot();
                if (sidebar) {
                    renderSidebarUtilityBox(sidebar);
                    refreshBadges(false);
                }
            });
            if (window.jQuery) {
                jQuery(document).on("sidebar-expand", (_event, data) => {
                    hideFlyout();
                    updateToggleIcon(Boolean(data?.sidebar_expand ?? isSidebarExpanded()));
                    const sidebar = sidebarRoot();
                    if (sidebar) renderSidebarUtilityBox(sidebar);
                    window.requestAnimationFrame(() => {
                        document.dispatchEvent(new CustomEvent("ashan-layout-resize"));
                        window.dispatchEvent(new Event("resize"));
                    });
                });
            }
            workContextSidebarBound = true;
        }

        window.AshanUI = window.AshanUI || {};
        window.AshanUI.refreshSidebarBadges = () => {
            kpiCacheMap.clear();
            return refreshBadges(true);
        };
    }

    window.AshanUI = window.AshanUI || {};
    window.AshanUI.renderSidebarUtilityBox = (sb) => renderSidebarUtilityBox(sb || sidebarRoot());

    init();
    if (window.jQuery) {
        jQuery(document).ready(init);
        jQuery(document).on("app_ready sidebar_setup", init);
    }
})();
