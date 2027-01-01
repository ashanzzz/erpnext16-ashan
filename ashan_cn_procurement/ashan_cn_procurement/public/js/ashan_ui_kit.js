// Copyright (c) 2026, Ashan CN Procurement and contributors
// AshanUI Kit - 全局企业级标准交互与样式模块库

(function () {
    "use strict";

    // 启动首帧自动读取并注入用户自定义排版尺寸 (Dynamic Typography Boot Engine)
    (function () {
        try {
            var raw = localStorage.getItem("ashan_custom_typography_settings");
            if (raw) {
                var parsed = JSON.parse(raw);
                var tokens = parsed.tokens || parsed;
                var root = document.documentElement;
                if (root && tokens) {
                    for (var k in tokens) {
                        if (tokens.hasOwnProperty(k)) {
                            root.style.setProperty("--ashan-" + k, tokens[k]);
                        }
                    }
                    if (parsed.font_family) {
                        root.style.setProperty("--ashan-font-family-ui", parsed.font_family);
                    }
                }
            }
        } catch (e) {}
    })();


    if (window.AshanUI) {
        if (typeof window.AshanUI.applyTypographyProfile !== "function") {
            window.AshanUI.applyTypographyProfile = function (profile) {
                var valid = ["stock-ledger", "comfortable"];
                var target = valid.indexOf(profile) !== -1 ? profile : "stock-ledger";
                if (typeof document !== "undefined" && document.documentElement) {
                    document.documentElement.dataset.ashanTypographyProfile = target;
                }
                return target;
            };
            window.AshanUI.getTypographyProfile = function () {
                if (typeof document !== "undefined" && document.documentElement && document.documentElement.dataset) {
                    var current = document.documentElement.dataset.ashanTypographyProfile;
                    if (current === "stock-ledger" || current === "comfortable") {
                        return current;
                    }
                }
                return "stock-ledger";
            };
        }
        var existingBootProfile = window.frappe && window.frappe.boot
            ? window.frappe.boot.ashan_typography_profile
            : "stock-ledger";
        window.AshanUI.applyTypographyProfile(existingBootProfile || "stock-ledger");
        return;
    }

    window.AshanUI = Object.assign(window.AshanUI || {}, {
        version: "1.0.0",

        /**
         * 0. 统一安全 HTML 转义 (防止 DOM 破版与 XSS)
         * @param {*} str 待转义文本
         * @returns {string} 转义后的安全字符串
         */
        escapeHtml: function (str) {
            if (str === null || str === undefined) return "";
            const s = String(str);
            if (window.frappe && frappe.utils && typeof frappe.utils.escape_html === "function") {
                return frappe.utils.escape_html(s);
            }
            return s
                .replace(/&/g, "&amp;")
                .replace(/</g, "&lt;")
                .replace(/>/g, "&gt;")
                .replace(/"/g, "&quot;")
                .replace(/'/g, "&#39;");
        },

        /**
         * 1. 统一标准金额格式化
         * @param {number|string} amount 金额数值
         * @param {boolean} withSymbol 是否带人民币符号 ¥ (默认 true)
         * @param {string} suffix 后缀单位 (例如 "元" 或 "")
         * @returns {string} 格式化后的金额字符串
         */
        formatMoney: function (amount, withSymbol = true, suffix = "") {
            const val = parseFloat(amount);
            if (isNaN(val)) return withSymbol ? "¥ 0.00" : "0.00";
            const formatted = val.toLocaleString("zh-CN", {
                minimumFractionDigits: 2,
                maximumFractionDigits: 2,
            });
            const prefix = withSymbol ? "¥ " : "";
            const sfx = suffix ? (suffix.startsWith(" ") ? suffix : ` ${suffix}`) : "";
            return `${prefix}${formatted}${sfx}`;
        },

        /**
         * 1.0b 高精度单价数值格式化 (保留微单价有效小数，至少 2 位，最多 9 位，用于输入框与数值计算)
         * @param {number|string} rate 单价数值
         * @param {number} maxDecimals 最大小数位 (默认 9，对齐 DB decimal(21,9))
         * @returns {string} 格式化后的单价字符串（不带千分位与货币符号，避免科学计数法）
         */
        formatRateValue: function (rate, maxDecimals = 9) {
            const val = parseFloat(rate);
            if (isNaN(val)) return "0.00";
            const digits = Math.max(2, Math.min(9, parseInt(maxDecimals, 10) || 9));
            let s = val.toFixed(digits);
            if (Math.abs(val) < 1e-12) {
                return "0.00";
            }
            if (s.includes(".")) {
                s = s.replace(/0+$/, "");
                const parts = s.split(".");
                const dec = (parts[1] || "").padEnd(2, "0");
                s = `${parts[0]}.${dec}`;
            }
            return s;
        },

        /**
         * 1.0c 高精度单价展示格式化 (支持 ¥ 0.002095434，不丢失低于 0.01 元的合法精度)
         * @param {number|string} rate 单价数值
         * @param {boolean} withSymbol 是否带人民币符号 ¥ (默认 true)
         * @param {number} maxDecimals 最大小数位 (默认 9)
         * @returns {string} 格式化后的单价展示文本
         */
        formatRate: function (rate, withSymbol = true, maxDecimals = 9) {
            const rawStr = AshanUI.formatRateValue(rate, maxDecimals);
            const parts = rawStr.split(".");
            const intRaw = parts[0] || "0";
            const sign = intRaw.startsWith("-") ? "-" : "";
            const intDigits = intRaw.replace(/^-/, "");
            const groupedInt = intDigits.replace(/\B(?=(\d{3})+(?!\d))/g, ",");
            const prefix = withSymbol ? "¥ " : "";
            return parts.length > 1
                ? `${prefix}${sign}${groupedInt}.${parts[1]}`
                : `${prefix}${sign}${groupedInt}`;
        },

        /**
         * 1.1 统一标准用户全名格式化 (杜绝裸露英文邮箱)
         * @param {string} email 用户邮箱或账号
         * @returns {string} 真实中文全名
         */
        formatUser: function (email) {
            if (!email) return "-";
            if (email === "Administrator" || email === "administrator") return "系统管理员";
            if (window.frappe && frappe.user_info && frappe.user_info(email) && frappe.user_info(email).fullname) {
                var fn = frappe.user_info(email).fullname;
                if (fn === "Administrator" || fn === "administrator") return "系统管理员";
                // 严防 fullname 与 email 相同导致裸露邮箱泄露
                if (fn.includes("@") && fn.includes(".")) {
                    return fn.split("@")[0];
                }
                return fn;
            }
            return String(email).split("@")[0];
        },

        /**
         * 1.1b 统一所属公司简称与徽标样式渲染
         * @param {string} company 公司全称
         * @returns {{shortName: string, fullName: string, cls: string, html: string}}
         */
        formatCompanyShort: function (company) {
            const full = String(company || "").trim();
            const shortName = full.includes("祺富")
                ? "祺富"
                : (full.includes("吉众") ? "吉众" : (full || "-"));
            const cls = full.includes("祺富")
                ? "picker-company-badge-qifu"
                : (full.includes("吉众") ? "picker-company-badge-jizhong" : "");
            const esc = window.frappe?.utils?.escape_html
                ? frappe.utils.escape_html
                : (v) => String(v || "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");
            return {
                shortName,
                fullName: full || "-",
                cls,
                html: `<span class="picker-company-badge ${cls}" title="${esc(full || "-")}">${esc(shortName)}</span>`,
            };
        },

        /**
         * 1.1.2 统一业务工作日期获取 (响应全局菜单左下角工作环境日期配置)
         * @param {string|null} fallback 可选回退日期
         * @returns {string} 标准 YYYY-MM-DD 格式日期
         */
        getWorkDate: function (fallback = null) {
            if (fallback && String(fallback).trim()) {
                const s = String(fallback).trim();
                if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
                return s.split(" ")[0];
            }
            if (window.AshanWorkContext && typeof window.AshanWorkContext.getWorkDate === "function") {
                const ctxDate = window.AshanWorkContext.getWorkDate();
                if (ctxDate) {
                    const s = String(ctxDate).trim();
                    if (/^\d{8}$/.test(s)) return `${s.slice(0, 4)}-${s.slice(4, 6)}-${s.slice(6, 8)}`;
                    return s.split(" ")[0];
                }
            }
            if (window.frappe?.datetime?.get_today) return frappe.datetime.get_today();
            if (window.frappe?.datetime?.nowdate) return frappe.datetime.nowdate();
            return new Date().toISOString().slice(0, 10);
        },

        /**
         * 1.2 动态视口高度自适应工具 (Dynamic Viewport Height Engine)
         * 供各工作台和全系统卡片通用调用，消除外层纵向滚动条
         * @param {string|HTMLElement|jQuery} scrollContainerSelector 滚动容器选择器
         * @param {number} bottomMargin 底部舒适呼吸边距 (默认 22px)
         * @param {number} minHeight 容器最低高度 (默认 280px)
         */
        adjustViewportHeight: function (scrollContainerSelector, bottomMargin = 22, minHeight = 280) {
            const el = typeof scrollContainerSelector === "string"
                ? document.querySelector(scrollContainerSelector)
                : (scrollContainerSelector.jquery ? scrollContainerSelector[0] : scrollContainerSelector);
            if (!el) return;
            const rect = el.getBoundingClientRect();
            const topOffset = rect.top;
            const availableHeight = window.innerHeight - topOffset - bottomMargin;
            const finalHeight = Math.max(minHeight, Math.floor(availableHeight));
            el.style.setProperty("height", `${finalHeight}px`, "important");
            el.style.setProperty("max-height", `${finalHeight}px`, "important");
        },

        /**
         * 2. 稳态防抖自动保存指示胶囊 (彻底消除文字抖动与布局位移)
         * @param {jQuery|HTMLElement|string} container 容器元素
         * @param {Object} options 配置项
         * @returns {Object} 控制器对象 { setSaving, setSaved, setDraft, setLocked, setError }
         */
        createSaveIndicator: function (container, options = {}) {
            const $el = $(container);
            $el.empty();

            const defaultText = options.initialText || "草稿就绪";
            const $capsule = $(`
                <div class="ashan-save-indicator state-draft" title="自动保存状态">
                    <span class="indicator-dot"></span>
                    <span class="indicator-text">${defaultText}</span>
                    <span class="indicator-time"></span>
                </div>
            `);
            $el.append($capsule);

            const $text = $capsule.find(".indicator-text");
            const $time = $capsule.find(".indicator-time");

            return {
                setSaving: function (msg = "正在保存...") {
                    $capsule.attr("class", "ashan-save-indicator state-saving");
                    $text.text(msg);
                    $time.text("");
                },
                setSaved: function (timeStr) {
                    $capsule.attr("class", "ashan-save-indicator state-saved");
                    $text.text("已自动保存");
                    if (!timeStr) {
                        const now = new Date();
                        timeStr = `${String(now.getHours()).padStart(2, "0")}:${String(now.getMinutes()).padStart(2, "0")}:${String(now.getSeconds()).padStart(2, "0")}`;
                    }
                    $time.text(timeStr);
                },
                setDraft: function (msg = "草稿录入中") {
                    $capsule.attr("class", "ashan-save-indicator state-draft");
                    $text.text(msg);
                    $time.text("");
                },
                setLocked: function (msg = "已核定锁定") {
                    $capsule.attr("class", "ashan-save-indicator state-locked");
                    $text.text(msg);
                    $time.text("");
                },
                setError: function (msg = "保存异常") {
                    $capsule.attr("class", "ashan-save-indicator state-error");
                    $text.text(msg);
                    $time.text("");
                },
            };
        },

        /**
         * 3. 统一标准年月/账期选择器组件 (Year-Month Navigator - Google/Linear Style)
         * @param {jQuery|HTMLElement|string} container 容器元素
         * @param {Object} options 配置项 { currentYear, currentMonth, period, minYear, maxYear, statusMap, beforeChange, onChange, align, enableWheel, enableHotkeys }
         * @returns {Object} 控制器对象
         */
        renderPeriodSelector: function (container, options = {}) {
            if (typeof document !== "undefined" && !document.getElementById("ashan-period-navigator-core-css")) {
                const styleEl = document.createElement("style");
                styleEl.id = "ashan-period-navigator-core-css";
                styleEl.textContent = `
                    .ashan-period-mount { display: inline-flex; align-items: center; }
                    .ashan-period-navigator {
                        position: relative;
                        display: inline-flex;
                        align-items: center;
                        background: #ffffff;
                        border: 1px solid #cbd5e1;
                        border-radius: 8px;
                        padding: 2px 4px;
                        gap: 4px;
                        box-shadow: 0 1px 2px rgba(15, 23, 42, 0.04);
                        user-select: none;
                        vertical-align: middle;
                        box-sizing: border-box;
                    }
                    .ashan-period-navigator * { box-sizing: border-box; }
                    .ashan-period-navigator .ashan-nav-btn {
                        width: 26px; height: 26px; padding: 0;
                        display: inline-flex; align-items: center; justify-content: center;
                        background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;
                        color: #475569; cursor: pointer; line-height: 1;
                    }
                    .ashan-period-navigator .ashan-nav-btn:hover { background: #f1f5f9; color: #0f172a; border-color: #cbd5e1; }
                    .ashan-period-display-wrap { position: relative; display: inline-flex; align-items: center; }
                    .ashan-period-display-btn {
                        display: inline-flex; align-items: center; gap: 6px;
                        background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 6px;
                        padding: 3px 8px; height: 26px; color: #0f172a; font-size: 12px; font-weight: 700;
                        cursor: pointer; font-family: inherit; font-variant-numeric: tabular-nums;
                    }
                    .ashan-period-display-btn:hover { background: #eff6ff; border-color: #bfdbfe; color: #1d4ed8; }
                    .ashan-period-display-btn.open { background: #dbeafe; border-color: #93c5fd; color: #1e40af; }
                    .ashan-period-navigator .ashan-nav-today-btn {
                        padding: 0 8px; height: 26px; display: inline-flex; align-items: center; justify-content: center;
                        background: #eff6ff; border: 1px solid #bfdbfe; border-radius: 6px;
                        color: #1d4ed8; font-size: 11.5px; font-weight: 700; cursor: pointer;
                    }
                    .ashan-period-navigator .ashan-nav-today-btn:hover { background: #dbeafe; border-color: #93c5fd; color: #1e40af; }
                    .ashan-period-navigator .ashan-nav-today-btn.active-current { background: #f1f5f9; border-color: #e2e8f0; color: #94a3b8; cursor: default; }
                    .ashan-period-popover {
                        position: absolute !important;
                        top: calc(100% + 6px) !important;
                        left: 0 !important;
                        z-index: 9999 !important;
                        width: 252px !important;
                        background: #ffffff !important;
                        border: 1px solid #cbd5e1 !important;
                        border-radius: 10px !important;
                        padding: 10px !important;
                        box-shadow: 0 8px 24px -4px rgba(15, 23, 42, 0.12), 0 2px 6px -1px rgba(15, 23, 42, 0.06) !important;
                        user-select: none !important;
                        font-family: inherit !important;
                        display: none;
                    }
                    .ashan-period-popover.popover-align-right { left: auto !important; right: 0 !important; }
                    .ashan-period-popover-header {
                        display: flex !important; align-items: center !important; justify-content: space-between !important;
                        padding: 2px 4px 8px 4px !important; border-bottom: 1px solid #f1f5f9 !important; margin-bottom: 8px !important;
                    }
                    .ashan-popover-year-btn {
                        width: 26px !important; height: 26px !important; padding: 0 !important;
                        display: inline-flex !important; align-items: center !important; justify-content: center !important;
                        background: #f8fafc !important; border: 1px solid #e2e8f0 !important; border-radius: 6px !important;
                        color: #475569 !important; cursor: pointer !important;
                    }
                    .ashan-popover-year-btn:hover { background: #f1f5f9 !important; color: #0f172a !important; border-color: #cbd5e1 !important; }
                    .ashan-popover-year-title { font-size: 13.5px !important; font-weight: 800 !important; color: #0f172a !important; font-variant-numeric: tabular-nums !important; }
                    .ashan-period-popover-grid {
                        display: grid !important; grid-template-columns: repeat(4, 1fr) !important; gap: 6px !important; margin-bottom: 8px !important;
                    }
                    .ashan-popover-month-btn {
                        position: relative !important; padding: 7px 4px !important;
                        display: flex !important; flex-direction: column !important; align-items: center !important; justify-content: center !important;
                        background: #f8fafc !important; border: 1px solid #e2e8f0 !important; border-radius: 6px !important;
                        font-size: 11.5px !important; font-weight: 700 !important; color: #334155 !important; cursor: pointer !important;
                        font-variant-numeric: tabular-nums !important;
                    }
                    .ashan-popover-month-btn:hover { background: #eff6ff !important; border-color: #bfdbfe !important; color: #1d4ed8 !important; }
                    .ashan-popover-month-btn.active { background: #2563eb !important; border-color: #2563eb !important; color: #ffffff !important; box-shadow: 0 1px 3px rgba(37, 99, 235, 0.25) !important; }
                    .ashan-popover-month-btn.current-sys-month:not(.active) { border-color: #93c5fd !important; color: #1d4ed8 !important; background: #eff6ff !important; }
                    .ashan-popover-month-dot { position: absolute !important; top: 3px !important; right: 3px !important; width: 6px !important; height: 6px !important; border-radius: 50% !important; }
                    .ashan-popover-month-dot.dot-done, .ashan-popover-month-dot.dot-green { background: #10b981 !important; }
                    .ashan-popover-month-dot.dot-draft, .ashan-popover-month-dot.dot-yellow { background: #f59e0b !important; }
                    .ashan-popover-month-dot.dot-error, .ashan-popover-month-dot.dot-red { background: #ef4444 !important; }
                    .ashan-period-popover-footer { display: flex !important; align-items: center !important; justify-content: space-between !important; padding-top: 6px !important; border-top: 1px solid #f1f5f9 !important; }
                    .ashan-popover-footer-btn {
                        background: transparent !important; border: none !important; padding: 3px 6px !important; border-radius: 4px !important;
                        font-size: 11px !important; font-weight: 600 !important; color: #64748b !important; cursor: pointer !important;
                    }
                    .ashan-popover-footer-btn:hover { background: #f1f5f9 !important; color: #0f172a !important; }
                    .ashan-popover-footer-btn.btn-popover-today { color: #2563eb !important; font-weight: 700 !important; }
                    .ashan-popover-footer-btn.btn-popover-today:hover { background: #eff6ff !important; color: #1d4ed8 !important; }
                    .ashan-period-display-btn.is-range-mode { background: #eff6ff; border-color: #93c5fd; color: #1e40af; }
                    .ashan-period-popover.has-range-mode { width: 298px !important; }
                    .ashan-period-range-presets {
                        display: flex !important; flex-wrap: wrap !important; gap: 4px !important;
                        padding-bottom: 8px !important; margin-bottom: 8px !important; border-bottom: 1px solid #f1f5f9 !important;
                    }
                    .ashan-period-range-preset-btn {
                        padding: 3px 8px !important; background: #f8fafc !important; border: 1px solid #e2e8f0 !important;
                        border-radius: 5px !important; font-size: 11px !important; font-weight: 600 !important;
                        color: #475569 !important; cursor: pointer !important;
                    }
                    .ashan-period-range-preset-btn:hover { background: #eff6ff !important; border-color: #bfdbfe !important; color: #1d4ed8 !important; }
                    .ashan-period-range-preset-btn.is-active { background: #2563eb !important; border-color: #2563eb !important; color: #ffffff !important; }
                    .ashan-period-range-hint {
                        margin-bottom: 7px !important; padding: 4px 8px !important; border-radius: 5px !important;
                        background: #f8fafc !important; border: 1px solid #e2e8f0 !important; font-size: 11px !important;
                        color: #475569 !important; text-align: center !important;
                    }
                    .ashan-popover-month-btn.in-range { background: #eff6ff !important; border-color: #bfdbfe !important; color: #1d4ed8 !important; }
                    .ashan-popover-month-btn.range-start, .ashan-popover-month-btn.range-end {
                        background: #2563eb !important; border-color: #2563eb !important; color: #ffffff !important;
                    }
                    .ashan-popover-month-btn.in-range-preview:not(.range-start):not(.range-end) {
                        background: #dbeafe !important; border-color: #93c5fd !important; color: #1e40af !important;
                    }
                `;
                document.head.appendChild(styleEl);
            }
            const $el = $(container);
            $el.empty();

            const now = new Date();
            const curSysYear = now.getFullYear();
            const curSysMonth = now.getMonth() + 1;
            const allowRange = Boolean(options.allowRange);

            function parseYM(str, fallbackY, fallbackM) {
                const raw = String(str || "").trim();
                if (raw.includes("-")) {
                    const parts = raw.split("-");
                    const py = parseInt(parts[0], 10);
                    const pm = parseInt(parts[1], 10);
                    if (py && pm >= 1 && pm <= 12) return { y: py, m: pm };
                }
                return { y: fallbackY, m: fallbackM };
            }

            function fmtYM(y, m) {
                return `${y}-${String(m).padStart(2, "0")}`;
            }

            function toMonthIndex(y, m) {
                return y * 12 + (m - 1);
            }

            function fromMonthIndex(idx) {
                return { y: Math.floor(idx / 12), m: (idx % 12) + 1 };
            }

            let initStart = parseYM(options.startPeriod || options.period, parseInt(options.currentYear || curSysYear, 10), parseInt(options.currentMonth || curSysMonth, 10));
            let initEnd = parseYM(options.endPeriod || options.period, initStart.y, initStart.m);
            if (options.period && typeof options.period === "string" && options.period.includes("~")) {
                const segs = options.period.split("~");
                initStart = parseYM(segs[0], curSysYear, curSysMonth);
                initEnd = parseYM(segs[1] || segs[0], initStart.y, initStart.m);
            }
            if (toMonthIndex(initEnd.y, initEnd.m) < toMonthIndex(initStart.y, initStart.m)) {
                const tmp = initStart;
                initStart = initEnd;
                initEnd = tmp;
            }

            let year = initStart.y;
            let month = initStart.m;
            let endYear = allowRange ? initEnd.y : year;
            let endMonth = allowRange ? initEnd.m : month;

            const minYear = options.minYear || 2024;
            const maxYear = options.maxYear || 2030;
            let tempYear = endYear;
            let statusMap = options.statusMap || {};
            let rangePreset = (endYear !== year || endMonth !== month) ? "custom" : "single";
            let customPickStart = null; // { y, m } during 2-click 首尾月 selection
            let customHoverYM = null;

            const popoverAlignClass = options.align === "left" ? "" : "popover-align-right";
            const rangeHeaderHtml = allowRange ? `
                <div class="ashan-period-range-presets">
                    <button type="button" class="ashan-period-range-preset-btn" data-preset="3m">近3个月</button>
                    <button type="button" class="ashan-period-range-preset-btn" data-preset="6m">近6个月</button>
                    <button type="button" class="ashan-period-range-preset-btn" data-preset="year">本年</button>
                </div>
                <div class="ashan-period-range-hint"></div>
            ` : "";

            const $picker = $(`
                <div class="ashan-period-navigator" data-year="${year}" data-month="${month}" data-end-year="${endYear}" data-end-month="${endMonth}">
                    <button type="button" class="ashan-nav-btn btn-prev" title="上一月 (Alt+←)">
                        <svg class="ashan-nav-icon" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                            <polyline points="10 12 6 8 10 4"></polyline>
                        </svg>
                    </button>
                    <div class="ashan-period-display-wrap">
                        <button type="button" class="ashan-period-display-btn" title="${allowRange ? "点击选择单月或跨月统计区间" : "点击展开年月快速选择浮层"}">
                            <span class="ashan-period-text">${year}年 ${String(month).padStart(2, "0")}月</span>
                            <svg class="ashan-chevron-down" viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                                <polyline points="4 6 8 10 12 6"></polyline>
                            </svg>
                        </button>
                        <div class="ashan-period-popover ${popoverAlignClass} ${allowRange ? "has-range-mode" : ""}">
                            ${rangeHeaderHtml}
                            <div class="ashan-period-popover-header">
                                <button type="button" class="ashan-popover-year-btn btn-popover-prev-year" title="上一年">
                                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="10 12 6 8 10 4"></polyline></svg>
                                </button>
                                <span class="ashan-popover-year-title"><span class="popover-year-val">${tempYear}</span> 年</span>
                                <button type="button" class="ashan-popover-year-btn btn-popover-next-year" title="下一年">
                                    <svg viewBox="0 0 16 16" width="12" height="12" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round"><polyline points="6 12 10 8 6 4"></polyline></svg>
                                </button>
                            </div>
                            <div class="ashan-period-popover-grid"></div>
                            <div class="ashan-period-popover-footer">
                                <button type="button" class="ashan-popover-footer-btn btn-popover-today">回到本月</button>
                                <button type="button" class="ashan-popover-footer-btn btn-popover-close">关闭 (Esc)</button>
                            </div>
                        </div>
                    </div>
                    <button type="button" class="ashan-nav-btn btn-next" title="下一月 (Alt+→)">
                        <svg class="ashan-nav-icon" viewBox="0 0 16 16" width="13" height="13" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round">
                            <polyline points="6 12 10 8 6 4"></polyline>
                        </svg>
                    </button>
                    <button type="button" class="ashan-nav-today-btn btn-today" title="快速回到当月">本月</button>
                </div>
            `);
            $el.append($picker);

            const $displayBtn = $picker.find(".ashan-period-display-btn");
            const $periodText = $picker.find(".ashan-period-text");
            const $popover = $picker.find(".ashan-period-popover");
            const $popoverYearVal = $picker.find(".popover-year-val");
            const $popoverGrid = $picker.find(".ashan-period-popover-grid");
            const $todayBtn = $picker.find(".btn-today");
            const $rangeHint = $picker.find(".ashan-period-range-hint");

            function isMultiMonth() {
                return allowRange && (year !== endYear || month !== endMonth);
            }

            function formatDisplayText() {
                if (!isMultiMonth()) {
                    return `${year}年 ${String(month).padStart(2, "0")}月`;
                }
                const sm = String(month).padStart(2, "0");
                const em = String(endMonth).padStart(2, "0");
                if (year === endYear) {
                    return `${year}年${sm}月 ~ ${em}月`;
                }
                return `${year}年${sm}月 ~ ${endYear}年${em}月`;
            }

            function updateDisplay() {
                $picker
                    .attr("data-year", year)
                    .attr("data-month", month)
                    .attr("data-end-year", endYear)
                    .attr("data-end-month", endMonth);
                $periodText.text(formatDisplayText());
                $displayBtn.toggleClass("is-range-mode", isMultiMonth());
                if (!isMultiMonth() && year === curSysYear && month === curSysMonth) {
                    $todayBtn.addClass("active-current");
                } else {
                    $todayBtn.removeClass("active-current");
                }
            }
            updateDisplay();

            function syncPresetButtons() {
                if (!allowRange) return;
                $picker.find(".ashan-period-range-preset-btn").removeClass("is-active");
                if (rangePreset && ["3m", "6m", "year"].includes(rangePreset)) {
                    $picker.find(`.ashan-period-range-preset-btn[data-preset="${rangePreset}"]`).addClass("is-active");
                }
                const txt = customPickStart
                    ? `已选首月 ${fmtYM(customPickStart.y, customPickStart.m)}，请点尾月（再点 ${String(customPickStart.m).padStart(2, "0")}月 = 单月）`
                    : "点击任意月设为首月（连点同月 = 单月，点另月 = 区间）";
                $rangeHint.text(txt).removeClass("ashan-hidden");
            }

            function renderPopoverGrid() {
                $popoverYearVal.text(tempYear);
                $popoverGrid.empty();
                syncPresetButtons();

                const sIdx = toMonthIndex(year, month);
                const eIdx = toMonthIndex(endYear, endMonth);
                const draftStartIdx = customPickStart ? toMonthIndex(customPickStart.y, customPickStart.m) : null;
                const hoverIdx = customHoverYM ? toMonthIndex(customHoverYM.y, customHoverYM.m) : null;

                for (let m = 1; m <= 12; m++) {
                    const curIdx = toMonthIndex(tempYear, m);
                    const isCurSys = (tempYear === curSysYear && m === curSysMonth);
                    const periodKey = fmtYM(tempYear, m);

                    let cls = "";
                    if (allowRange && draftStartIdx != null) {
                        if (curIdx === draftStartIdx) cls += " range-start active";
                        if (hoverIdx != null) {
                            const lo = Math.min(draftStartIdx, hoverIdx);
                            const hi = Math.max(draftStartIdx, hoverIdx);
                            if (curIdx >= lo && curIdx <= hi) cls += " in-range-preview";
                        }
                    } else if (isMultiMonth()) {
                        if (curIdx === sIdx) cls += " range-start active";
                        else if (curIdx === eIdx) cls += " range-end active";
                        else if (curIdx > sIdx && curIdx < eIdx) cls += " in-range";
                    } else if (tempYear === year && m === month) {
                        cls += " active";
                    }

                    let dotHtml = "";
                    const statusInfo = statusMap[periodKey];
                    if (statusInfo) {
                        const dotClass = typeof statusInfo === "string" ? statusInfo : (statusInfo.type || "done");
                        const dotTitle = (typeof statusInfo === "object" && statusInfo.title) ? statusInfo.title : "";
                        dotHtml = `<span class="ashan-popover-month-dot dot-${dotClass}" title="${dotTitle}"></span>`;
                    }

                    const $monthBtn = $(`
                        <button type="button" class="ashan-popover-month-btn ${cls} ${isCurSys ? "current-sys-month" : ""}" data-month="${m}">
                            <span class="month-num">${String(m).padStart(2, "0")}月</span>
                            ${dotHtml}
                        </button>
                    `);
                    $popoverGrid.append($monthBtn);
                }
            }

            function openPopover() {
                tempYear = endYear || year;
                customPickStart = null;
                customHoverYM = null;
                if (allowRange && !isMultiMonth() && rangePreset !== "custom") {
                    rangePreset = "single";
                }
                renderPopoverGrid();
                $popover.show();
                $displayBtn.addClass("open");
            }

            function closePopover() {
                customPickStart = null;
                customHoverYM = null;
                $popover.hide();
                $displayBtn.removeClass("open");
            }

            function emitChange() {
                if (typeof options.onChange === "function") {
                    const startStr = fmtYM(year, month);
                    const endStr = fmtYM(endYear, endMonth);
                    const isRange = isMultiMonth();
                    options.onChange(year, month, startStr, {
                        startMonth: startStr,
                        endMonth: endStr,
                        isRange: isRange,
                        rangeString: isRange ? `${startStr}~${endStr}` : startStr,
                    });
                }
            }

            function requestRangeChange(targetStartY, targetStartM, targetEndY, targetEndM) {
                let sY = parseInt(targetStartY, 10);
                let sM = parseInt(targetStartM, 10);
                let eY = parseInt(targetEndY != null ? targetEndY : targetStartY, 10);
                let eM = parseInt(targetEndM != null ? targetEndM : targetStartM, 10);
                if (toMonthIndex(eY, eM) < toMonthIndex(sY, sM)) {
                    [sY, eY] = [eY, sY];
                    [sM, eM] = [eM, sM];
                }
                if (sY === year && sM === month && eY === endYear && eM === endMonth) {
                    return;
                }

                function proceed() {
                    year = sY;
                    month = sM;
                    endYear = allowRange ? eY : sY;
                    endMonth = allowRange ? eM : sM;
                    if (!isMultiMonth() && rangePreset !== "custom") {
                        rangePreset = "single";
                    }
                    updateDisplay();
                    emitChange();
                }

                if (typeof options.beforeChange === "function") {
                    const res = options.beforeChange(sY, sM, eY, eM);
                    if (res && typeof res.then === "function") {
                        res.then((allow) => {
                            if (allow !== false) proceed();
                        }).catch(() => {});
                    } else if (res !== false) {
                        proceed();
                    }
                } else {
                    proceed();
                }
            }

            function requestChange(targetYear, targetMonth) {
                requestRangeChange(targetYear, targetMonth, targetYear, targetMonth);
            }

            // 上一月 / 窗口左移1个月
            $picker.find(".btn-prev").on("click", function (e) {
                e.stopPropagation();
                if (isMultiMonth()) {
                    const sPrev = fromMonthIndex(toMonthIndex(year, month) - 1);
                    const ePrev = fromMonthIndex(toMonthIndex(endYear, endMonth) - 1);
                    requestRangeChange(sPrev.y, sPrev.m, ePrev.y, ePrev.m);
                    return;
                }
                let nextY = year;
                let nextM = month - 1;
                if (nextM < 1) {
                    nextM = 12;
                    nextY -= 1;
                }
                requestChange(nextY, nextM);
            });

            // 下一月 / 窗口右移1个月
            $picker.find(".btn-next").on("click", function (e) {
                e.stopPropagation();
                if (isMultiMonth()) {
                    const sNext = fromMonthIndex(toMonthIndex(year, month) + 1);
                    const eNext = fromMonthIndex(toMonthIndex(endYear, endMonth) + 1);
                    requestRangeChange(sNext.y, sNext.m, eNext.y, eNext.m);
                    return;
                }
                let nextY = year;
                let nextM = month + 1;
                if (nextM > 12) {
                    nextM = 1;
                    nextY += 1;
                }
                requestChange(nextY, nextM);
            });

            // 回到本月
            $todayBtn.on("click", function (e) {
                e.stopPropagation();
                rangePreset = "single";
                requestChange(curSysYear, curSysMonth);
            });

            // 点击展开/收起浮层
            $displayBtn.on("click", function (e) {
                e.stopPropagation();
                if ($popover.is(":visible")) {
                    closePopover();
                } else {
                    openPopover();
                }
            });

            // 浮层内部阻止冒泡
            $popover.on("click", function (e) {
                e.stopPropagation();
            });

            // 范围预设栏点击 (Opt-in allowRange: 近3个月 / 近6个月 / 本年)
            if (allowRange) {
                $popover.find(".ashan-period-range-preset-btn").on("click", function (e) {
                    e.stopPropagation();
                    const preset = String($(this).data("preset") || "3m");
                    rangePreset = preset;
                    customPickStart = null;
                    customHoverYM = null;
                    const anchorIdx = toMonthIndex(endYear, endMonth);
                    if (preset === "3m") {
                        const s = fromMonthIndex(anchorIdx - 2);
                        closePopover();
                        requestRangeChange(s.y, s.m, endYear, endMonth);
                    } else if (preset === "6m") {
                        const s = fromMonthIndex(anchorIdx - 5);
                        closePopover();
                        requestRangeChange(s.y, s.m, endYear, endMonth);
                    } else if (preset === "year") {
                        const targetY = endYear || tempYear || curSysYear;
                        closePopover();
                        requestRangeChange(targetY, 1, targetY, 12);
                    }
                });
            }

            // 浮层年份导航
            $popover.find(".btn-popover-prev-year").on("click", function (e) {
                e.stopPropagation();
                if (tempYear > minYear) tempYear -= 1;
                renderPopoverGrid();
            });

            $popover.find(".btn-popover-next-year").on("click", function (e) {
                e.stopPropagation();
                if (tempYear < maxYear) tempYear += 1;
                renderPopoverGrid();
            });

            // 浮层月份点击（allowRange 模式下直接点首尾月：第1下首月，第2下尾月；连点同月=单月）
            $popoverGrid.on("click", ".ashan-popover-month-btn", function (e) {
                e.stopPropagation();
                const m = parseInt($(this).data("month"), 10);
                if (allowRange) {
                    if (!customPickStart) {
                        customPickStart = { y: tempYear, m: m };
                        customHoverYM = { y: tempYear, m: m };
                        rangePreset = "";
                        renderPopoverGrid();
                    } else {
                        const startPick = customPickStart;
                        rangePreset = (startPick.y === tempYear && startPick.m === m) ? "single" : "custom";
                        closePopover();
                        requestRangeChange(startPick.y, startPick.m, tempYear, m);
                    }
                    return;
                }
                rangePreset = "single";
                closePopover();
                requestChange(tempYear, m);
            });

            if (allowRange) {
                $popoverGrid.on("mouseenter", ".ashan-popover-month-btn", function () {
                    if (!customPickStart) return;
                    const m = parseInt($(this).data("month"), 10);
                    customHoverYM = { y: tempYear, m: m };
                    const startIdx = toMonthIndex(customPickStart.y, customPickStart.m);
                    const hoverIdx = toMonthIndex(tempYear, m);
                    const lo = Math.min(startIdx, hoverIdx);
                    const hi = Math.max(startIdx, hoverIdx);
                    $popoverGrid.find(".ashan-popover-month-btn").each(function () {
                        const btnM = parseInt($(this).data("month"), 10);
                        const idx = toMonthIndex(tempYear, btnM);
                        $(this).toggleClass("in-range-preview", idx >= lo && idx <= hi && idx !== startIdx);
                    });
                });
            }

            // 浮层底部按钮
            $popover.find(".btn-popover-today").on("click", function (e) {
                e.stopPropagation();
                rangePreset = "single";
                closePopover();
                requestChange(curSysYear, curSysMonth);
            });

            $popover.find(".btn-popover-close").on("click", function (e) {
                e.stopPropagation();
                closePopover();
            });

            // 点击页面空白处收起浮层
            const onDocClick = function (e) {
                if (!$(e.target).closest($picker).length) {
                    closePopover();
                }
            };
            $(document).on("click.ashanPeriodPopover", onDocClick);

            // Esc 键收起浮层
            const onDocKeydown = function (e) {
                if (e.key === "Escape" && $popover.is(":visible")) {
                    closePopover();
                }
                // Alt+Left / Alt+Right 全局快捷翻月 (当 enableHotkeys 不为 false 时)
                if (options.enableHotkeys !== false && e.altKey) {
                    if (e.key === "ArrowLeft") {
                        e.preventDefault();
                        $picker.find(".btn-prev").trigger("click");
                    } else if (e.key === "ArrowRight") {
                        e.preventDefault();
                        $picker.find(".btn-next").trigger("click");
                    }
                }
            };
            $(document).on("keydown.ashanPeriodNav", onDocKeydown);

            // 滚轮顺滑翻月 (内置 250ms 防抖)
            if (options.enableWheel !== false) {
                let wheelTimer = null;
                $picker.on("wheel", function (e) {
                    if ($popover.is(":visible")) return; // 浮层打开时不捕获
                    e.preventDefault();
                    if (wheelTimer) return;
                    wheelTimer = setTimeout(() => { wheelTimer = null; }, 220);

                    const delta = e.originalEvent.deltaY;
                    if (delta < 0) {
                        $picker.find(".btn-prev").trigger("click");
                    } else if (delta > 0) {
                        $picker.find(".btn-next").trigger("click");
                    }
                });
            }

            return {
                getYear: () => year,
                getMonth: () => month,
                getYearMonthString: () => fmtYM(year, month),
                getStartMonth: () => fmtYM(year, month),
                getEndMonth: () => fmtYM(endYear, endMonth),
                getRangeString: () => (isMultiMonth() ? `${fmtYM(year, month)}~${fmtYM(endYear, endMonth)}` : fmtYM(year, month)),
                isRangeMode: () => isMultiMonth(),
                setRange: function (startStr, endStr, triggerChange = false) {
                    const s = parseYM(startStr, curSysYear, curSysMonth);
                    const e = parseYM(endStr || startStr, s.y, s.m);
                    if (toMonthIndex(e.y, e.m) < toMonthIndex(s.y, s.m)) {
                        year = e.y; month = e.m; endYear = s.y; endMonth = s.m;
                    } else {
                        year = s.y; month = s.m; endYear = e.y; endMonth = e.m;
                    }
                    if (!allowRange) {
                        endYear = year; endMonth = month;
                    }
                    tempYear = endYear;
                    rangePreset = isMultiMonth() ? "custom" : "single";
                    updateDisplay();
                    if ($popover.is(":visible")) renderPopoverGrid();
                    if (triggerChange) emitChange();
                },
                setPeriod: function (newYear, newMonth, triggerChange = false) {
                    if (typeof newYear === "string" && newYear.includes("~")) {
                        const segs = newYear.split("~");
                        this.setRange(segs[0], segs[1] || segs[0], Boolean(newMonth === true || triggerChange));
                        return;
                    }
                    if (typeof newYear === "string" && newYear.includes("-")) {
                        const parts = newYear.split("-");
                        year = parseInt(parts[0], 10);
                        month = parseInt(parts[1], 10);
                        if (newMonth === true) triggerChange = true;
                    } else {
                        year = parseInt(newYear, 10);
                        month = parseInt(newMonth, 10);
                    }
                    endYear = year;
                    endMonth = month;
                    tempYear = year;
                    rangePreset = "single";
                    updateDisplay();
                    if ($popover.is(":visible")) {
                        renderPopoverGrid();
                    }
                    if (triggerChange) emitChange();
                },
                setStatusMap: function (newMap) {
                    statusMap = newMap || {};
                    if ($popover.is(":visible")) {
                        renderPopoverGrid();
                    }
                },
                destroy: function () {
                    $(document).off("click.ashanPeriodPopover", onDocClick);
                    $(document).off("keydown.ashanPeriodNav", onDocKeydown);
                    $picker.off("wheel");
                    $picker.remove();
                }
            };
        },

        /**
         * 4. 统一公司/实体切换胶囊栏
         * @param {jQuery|HTMLElement|string} container 容器元素
         * @param {Object} options 配置项 { tabs: [{ id, label, badge, color }], activeTab, onChange }
         */
        renderEntityTabs: function (container, options = {}) {
            const $el = $(container);
            $el.empty();

            const tabs = options.tabs || [];
            let activeTab = options.activeTab || (tabs[0] ? tabs[0].id : "");

            const $tabsWrap = $('<div class="ashan-entity-tabs"></div>');
            tabs.forEach((tab) => {
                const isActive = tab.id === activeTab;
                const badgeHtml = tab.badge ? `<span class="tab-badge">${tab.badge}</span>` : "";
                const $btn = $(`
                    <button class="ashan-entity-tab-btn ${isActive ? "active" : ""}" data-id="${tab.id}">
                        <span class="tab-label">${tab.label}</span>
                        ${badgeHtml}
                    </button>
                `);
                $tabsWrap.append($btn);
            });

            $el.append($tabsWrap);

            $tabsWrap.on("click", ".ashan-entity-tab-btn", function () {
                const id = $(this).data("id");
                $tabsWrap.find(".ashan-entity-tab-btn").removeClass("active");
                $(this).addClass("active");
                activeTab = id;
                if (typeof options.onChange === "function") {
                    options.onChange(id);
                }
            });

            return {
                getActiveTab: () => activeTab,
                setActiveTab: function (id, triggerChange = false) {
                    activeTab = id;
                    $tabsWrap.find(".ashan-entity-tab-btn").removeClass("active");
                    $tabsWrap.find(`.ashan-entity-tab-btn[data-id="${id}"]`).addClass("active");
                    if (triggerChange && typeof options.onChange === "function") {
                        options.onChange(id);
                    }
                },
            };
        },

        /**
         * 5. 统一页面级快捷键绑定支持 (Ctrl+S / Cmd+S 保存, Esc 关闭等)
         * 支持按命名空间去重与按 wrapper/route 可见性作用域隔离，防止切页残留触发
         * @param {Object} handlers { onSave, onEsc, onPrevMonth, onNextMonth }
         * @param {Object} [opts] { wrapper?: jQuery|HTMLElement|string, route?: string, namespace?: string, ns?: string }
         * @returns {{ namespace: string, unbind: Function }}
         */
        bindGlobalHotkeys: function (handlers = {}, opts = {}) {
            const safeHandlers = handlers || {};
            const safeOpts = opts || {};
            const cleanNs = String(safeOpts.namespace || safeOpts.ns || "ashanHotkeys").replace(/[^A-Za-z0-9_-]/g, "") || "ashanHotkeys";
            const eventName = `keydown.${cleanNs}`;

            const isScopeActive = () => {
                if (safeOpts.route && window.frappe && typeof frappe.get_route_str === "function") {
                    if (frappe.get_route_str() !== safeOpts.route) return false;
                }
                if (safeOpts.wrapper) {
                    const el = safeOpts.wrapper.jquery
                        ? safeOpts.wrapper[0]
                        : (typeof safeOpts.wrapper === "string" ? document.querySelector(safeOpts.wrapper) : safeOpts.wrapper);
                    if (!el || !document.body.contains(el) || el.offsetParent === null) {
                        return false;
                    }
                }
                return true;
            };

            $(document).off(eventName).on(eventName, function (e) {
                if (!isScopeActive()) return;
                // Ctrl+S / Cmd+S 保存草稿
                if ((e.ctrlKey || e.metaKey) && (e.key === "s" || e.key === "S")) {
                    e.preventDefault();
                    if (typeof safeHandlers.onSave === "function") {
                        safeHandlers.onSave(e);
                    }
                }
                // ESC 取消
                if (e.key === "Escape") {
                    if (typeof safeHandlers.onEsc === "function") {
                        safeHandlers.onEsc(e);
                    }
                }
            });

            return {
                namespace: cleanNs,
                unbind: function () {
                    AshanUI.unbindGlobalHotkeys(cleanNs);
                },
            };
        },

        /**
         * 5.0 解除页面级快捷键绑定 (供 on_page_hide 调用)
         * @param {string} [ns="ashanHotkeys"] 快捷键命名空间
         */
        unbindGlobalHotkeys: function (ns) {
            const cleanNs = String(ns || "ashanHotkeys").replace(/[^A-Za-z0-9_-]/g, "") || "ashanHotkeys";
            if (typeof $ !== "undefined") {
                $(document).off(`keydown.${cleanNs}`);
            }
        },

        /**
         * 5.1 作用域事件绑定器 (Scoped Event Listener with Auto-Cleanup on page_hide)
         * @param {jQuery|HTMLElement|string} wrapper 页面根容器 (生命周期锚点)
         * @param {jQuery|HTMLElement|Window|Document|string} target 事件监听目标 (默认 document)
         * @param {string} event 事件名
         * @param {Function} handler 回调
         * @param {string} [ns="ashanPageScope"] 命名空间
         * @returns {Function} unbind 函数
         */
        bindScopedListener: function (wrapper, target, event, handler, ns) {
            if (typeof $ === "undefined" || !event || typeof handler !== "function") {
                return function () {};
            }
            const cleanNs = String(ns || "ashanPageScope").replace(/[^A-Za-z0-9_-]/g, "") || "ashanPageScope";
            const $wrapper = wrapper ? $(wrapper) : $(document.body);
            const wrapperEl = $wrapper[0] || document.body;
            const $target = target ? $(target) : $(document);
            const namespacedEvent = String(event)
                .split(/\s+/)
                .filter(Boolean)
                .map((ev) => (ev.includes(".") ? ev : `${ev}.${cleanNs}`))
                .join(" ");

            $target.off(namespacedEvent, handler).on(namespacedEvent, handler);

            if (wrapperEl) {
                if (!wrapperEl._ashanScopedCleanups) {
                    wrapperEl._ashanScopedCleanups = [];
                }
                wrapperEl._ashanScopedCleanups.push({
                    ns: cleanNs,
                    cleanup: function () {
                        $target.off(namespacedEvent, handler);
                    },
                });
            }

            return function () {
                $target.off(namespacedEvent, handler);
            };
        },

        /**
         * 5.2 注册并跟踪需在 on_page_hide 清理的资源 (Observer / Timer / CleanupFn)
         * @param {jQuery|HTMLElement|string} wrapper 页面根容器
         * @param {ResizeObserver|MutationObserver|Function|{disconnect?:Function,destroy?:Function}} resource
         * @param {string} [ns="ashanPageScope"] 命名空间
         */
        registerScopedCleanup: function (wrapper, resource, ns) {
            const cleanNs = String(ns || "ashanPageScope").replace(/[^A-Za-z0-9_-]/g, "") || "ashanPageScope";
            const wrapperEl = wrapper && wrapper.jquery
                ? wrapper[0]
                : (typeof wrapper === "string" ? document.querySelector(wrapper) : wrapper);
            if (!wrapperEl || !resource) return;
            if (!wrapperEl._ashanScopedCleanups) {
                wrapperEl._ashanScopedCleanups = [];
            }
            wrapperEl._ashanScopedCleanups.push({
                ns: cleanNs,
                cleanup: function () {
                    if (typeof resource === "function") {
                        resource();
                    } else if (typeof resource.disconnect === "function") {
                        resource.disconnect();
                    } else if (typeof resource.destroy === "function") {
                        resource.destroy();
                    }
                },
            });
        },

        /**
         * 5.3 清理页面作用域内全部事件监听与 Observer 资源 (供 on_page_hide 调用)
         * @param {jQuery|HTMLElement|string} wrapper 页面根容器
         * @param {string} [ns] 指定命名空间；省略则清理该 wrapper 全部登记资源
         */
        cleanupScopedListeners: function (wrapper, ns) {
            const cleanNs = ns ? String(ns).replace(/[^A-Za-z0-9_-]/g, "") : "";
            const wrapperEl = wrapper && wrapper.jquery
                ? wrapper[0]
                : (typeof wrapper === "string" ? document.querySelector(wrapper) : wrapper);
            if (cleanNs) {
                AshanUI.unbindGlobalHotkeys(cleanNs);
                if (typeof $ !== "undefined") {
                    $(document).off(`.${cleanNs}`);
                    $(window).off(`.${cleanNs}`);
                }
            }
            if (!wrapperEl) return;
            if (typeof $ !== "undefined" && cleanNs) {
                $(wrapperEl).off(`.${cleanNs}`);
            }
            const list = Array.isArray(wrapperEl._ashanScopedCleanups) ? wrapperEl._ashanScopedCleanups : [];
            const remaining = [];
            list.forEach((entry) => {
                if (!cleanNs || entry.ns === cleanNs) {
                    try { entry.cleanup(); } catch (e) {}
                } else {
                    remaining.push(entry);
                }
            });
            wrapperEl._ashanScopedCleanups = remaining;
        },

        /**
         * 5.4 按钮防连击与异步操作互斥锁 (Re-entrancy Lock)
         * 自动禁用按钮、阻止并发重入，并通过 try/finally 保证异常或完成后恢复可用状态
         * @param {jQuery|HTMLElement|string|null} $btn 触发按钮
         * @param {Function} asyncFn 异步操作回调，返回 Promise / jqXHR
         * @param {Object} [opts] { errorMessage?: string, showError?: boolean, onError?: Function, rethrow?: boolean }
         * @returns {Promise<*>}
         */
        runActionWithLock: async function ($btn, asyncFn, opts = {}) {
            if (typeof asyncFn !== "function") return null;
            const $target = $btn && typeof $ !== "undefined" ? $($btn) : null;
            const el = $target && $target.length ? $target[0] : null;
            if (el && (el._ashanActionLocked || el.disabled)) {
                return null;
            }
            const prevDisabled = el ? Boolean(el.disabled) : false;
            if (el) {
                el._ashanActionLocked = true;
                $target.prop("disabled", true).attr("aria-busy", "true").addClass("is-loading");
            }
            try {
                return await Promise.resolve(asyncFn($target));
            } catch (err) {
                if (typeof opts.onError === "function") {
                    opts.onError(err);
                } else if (opts.showError !== false && window.frappe && typeof frappe.show_alert === "function") {
                    const msg = opts.errorMessage || (err && err.message) || "操作请求失败，请检查网络或稍后重试";
                    frappe.show_alert({ message: AshanUI.escapeHtml(msg), indicator: "red" });
                }
                if (opts.rethrow) {
                    throw err;
                }
                return null;
            } finally {
                if (el) {
                    el._ashanActionLocked = false;
                    $target.prop("disabled", prevDisabled).removeAttr("aria-busy").removeClass("is-loading");
                }
            }
        },

        /**
         * 5.5 台账/宽表 tfoot 合计行标准化渲染 (严格保持与 thead 列数对齐)
         * @param {Object} opts { totalCols: number, labelColspan?: number, label?: string, cells?: Array<{html?: string, text?: string, cls?: string, colspan?: number}> }
         * @returns {string}
         */
        renderLedgerFooter: function (opts = {}) {
            const totalCols = Math.max(1, Number(opts.totalCols || 1));
            const labelColspan = Math.max(1, Math.min(totalCols, Number(opts.labelColspan || 1)));
            const label = AshanUI.escapeHtml(opts.label || "合计");
            const cells = Array.isArray(opts.cells) ? opts.cells : [];
            let usedCols = labelColspan;
            const cellHtml = cells.map((c) => {
                const span = Math.max(1, Number(c && c.colspan ? c.colspan : 1));
                usedCols += span;
                const cls = c && c.cls ? ` class="${AshanUI.escapeHtml(c.cls)}"` : "";
                const spanAttr = span > 1 ? ` colspan="${span}"` : "";
                const body = c && c.html !== undefined ? String(c.html) : AshanUI.escapeHtml(c && c.text != null ? c.text : "");
                return `<td${spanAttr}${cls}>${body}</td>`;
            }).join("");
            const trailingCols = Math.max(0, totalCols - usedCols);
            const trailingHtml = trailingCols > 0 ? `<td${trailingCols > 1 ? ` colspan="${trailingCols}"` : ""}></td>` : "";
            return `<tr><td${labelColspan > 1 ? ` colspan="${labelColspan}"` : ""} class="ashan-text-right font-weight-bold">${label}</td>${cellHtml}${trailingHtml}</tr>`;
        },

        /**
         * 6. 统一大宽表表头/顶部滚动条鼠标滚轮转横向滚动能力 (Mousewheel-to-Horizontal Scroll)
         * 当用户在表头 (thead) 或顶部辅助滚动条上下拨动鼠标滚轮时，若容器存在横向溢出，自动转换为横向滚动；内容行/明细行保持默认垂直上下移动。
         * @param {jQuery|HTMLElement|string} container 滚动容器元素
         * @param {jQuery|HTMLElement|string} triggerEl 触发元素（如 thead 或顶部滚动条，默认查找 container 内 thead）
         */
        enableMousewheelHorizontalScroll: function (container, triggerEl) {
            const $container = $(container);
            const $trigger = triggerEl ? $(triggerEl) : $container.find("thead");
            const scrollEl = $container[0];
            if (!scrollEl || !$trigger.length) return;
            $trigger.each(function () {
                if (window.AshanUI && AshanUI.keyedTable && typeof AshanUI.keyedTable.bindWheelScroll === "function") {
                    AshanUI.keyedTable.bindWheelScroll(scrollEl, this);
                }
            });
        },

        /**
         * 7. 统一单据状态中文语义化徽章 (Standard Chinese Document Status Badges - 纯净严肃规范)
         * @param {string} doctype 单据类型 (e.g. "Purchase Order", "Material Request")
         * @param {string} status 原始状态字符串
         * @param {number} docstatus 文档状态代码 (0: Draft, 1: Submitted, 2: Cancelled)
         * @param {Object} r 原始行或文档对象
         * @returns {string} HTML 胶囊标签
         */
        formatDocStatus: function (doctype, status, docstatus, r) {
            status = (status || "").trim();
            if (docstatus === 0 || status === "Draft" || status === "草稿") {
                return `<span class="ashan-status-badge ashan-status-amber">待提交草稿</span>`;
            }
            if (docstatus === 2 || status === "Cancelled" || status === "已作废") {
                return `<span class="ashan-status-badge ashan-status-gray">已作废</span>`;
            }

            const STATUS_MAP = {
                // 采购订单与入库单状态 (Purchase Order / Receipt)
                "To Receive and Bill": { label: "待收货待开票", cls: "ashan-status-blue" },
                "To Receive": { label: "待收货入库", cls: "ashan-status-blue" },
                "To Bill": { label: "待开票结算", cls: "ashan-status-purple" },
                "Completed": { label: "已完成", cls: "ashan-status-green" },
                "Submitted": { label: "已生效", cls: "ashan-status-green" },
                "Closed": { label: "已关闭", cls: "ashan-status-gray" },
                "Stopped": { label: "已停止", cls: "ashan-status-red" },
                "On Hold": { label: "挂起中", cls: "ashan-status-amber" },
                "Delivered": { label: "已交付", cls: "ashan-status-green" },

                // 工作流状态 (Workflow Statuses)
                "Pending": { label: "待处理", cls: "ashan-status-amber" },
                "Ordered": { label: "已订购", cls: "ashan-status-green" },
                "Issued": { label: "已发料", cls: "ashan-status-green" },
                "Transferred": { label: "已调拨", cls: "ashan-status-blue" },
                "Approved": { label: "已核准", cls: "ashan-status-green" },
                "Rejected": { label: "已驳回", cls: "ashan-status-red" },

                // 支付/结算/开票状态 (Payment / Settlement Statuses)
                "Paid": { label: "已付款", cls: "ashan-status-green" },
                "Unpaid": { label: "待付款", cls: "ashan-status-red" },
                "未付款": { label: "待付款", cls: "ashan-status-red" },
                "已付款": { label: "已付款", cls: "ashan-status-green" },
                "已结清": { label: "已结清", cls: "ashan-status-green" },
                "Partly Paid": { label: "部分付款", cls: "ashan-status-amber" },
                "部分付款": { label: "部分付款", cls: "ashan-status-amber" },
                "Overdue": { label: "已逾期", cls: "ashan-status-red" },
                "Partly Billed": { label: "部分开票", cls: "ashan-status-purple" },
                "Partly Received": { label: "部分收货", cls: "ashan-status-blue" },
            };

            const conf = STATUS_MAP[status];
            if (conf) {
                return `<span class="ashan-status-badge ${conf.cls}">${conf.label}</span>`;
            }

            return `<span class="ashan-status-badge ashan-status-blue">${window.frappe && frappe.utils ? frappe.utils.escape_html(status || "已生效") : (status || "已生效")}</span>`;
        },

        /**
         * 8. 统一标准防误触业务弹窗工厂 (Static Backdrop Dialog Factory)
         * 默认注入 static: true, backdrop: "static", 确保点击遮罩不丢失未提交工作
         * @param {Object} opts frappe.ui.Dialog 配置选项
         * @returns {frappe.ui.Dialog}
         */
        createDialog: function (opts = {}) {
            opts.static = opts.static !== undefined ? opts.static : true;
            if (window.frappe && frappe.ui && frappe.ui.Dialog) {
                const dialog = new frappe.ui.Dialog(opts);
                // 确保底层 modal 也是 static
                if (dialog.$wrapper) {
                    dialog.$wrapper.attr("data-backdrop", "static");
                    dialog.$wrapper.attr("data-keyboard", "false");
                }
                return dialog;
            }
            return null;
        },

        /**
         * 8.1 孤立模态遮罩深度清理器 (Orphaned Modal Backdrop Cleaner)
         * 防御连续弹窗切换或关闭后，Bootstrap 残留 .modal-backdrop 导致主界面灰屏锁死
         */
        cleanOrphanedBackdrops: function () {
            setTimeout(function () {
                if (typeof $ === "undefined") return;
                var $visible = $(".modal.show:visible, .modal:visible").filter(function () {
                    return $(this).css("display") !== "none" && $(this).css("visibility") !== "hidden";
                });
                if (!$visible.length) {
                    $(".modal-backdrop").remove();
                    $("body").removeClass("modal-open").css({ overflow: "", paddingRight: "" });
                }
            }, 120);
        },

        /**
         * 9. 全局排版配置模式切换 (Global Typography Profile)
         * @param {string} profile "stock-ledger" | "comfortable"
         * @returns {string} 实际应用的 profile
         */
        applyTypographyProfile: function (profile) {
            var valid = ["stock-ledger", "comfortable"];
            var target = valid.indexOf(profile) !== -1 ? profile : "stock-ledger";
            if (typeof document !== "undefined" && document.documentElement) {
                document.documentElement.dataset.ashanTypographyProfile = target;
            }
            return target;
        },

        /**
         * 10. 读取当前全局排版配置模式
         * @returns {string} "stock-ledger" | "comfortable"
         */
        getTypographyProfile: function () {
            if (typeof document !== "undefined" && document.documentElement && document.documentElement.dataset) {
                var current = document.documentElement.dataset.ashanTypographyProfile;
                if (current === "stock-ledger" || current === "comfortable") {
                    return current;
                }
            }
            return "stock-ledger";
        },

        /**
         * 11. 全系统表格多列智能排序引擎 (Universal Client-Side Table Sorter)
         * 支持点击任意表头列快速排序 (升序 / 降序 / 恢复默认)
         * 智能识别：金额/货币、工时/天数/百分比/年龄数值、日期/账期时序、中文字符串拼音自然排序
         * @param {jQuery|HTMLElement|string} thEl 表头单元格元素
         */
        
        /**
         * 11. 动态应用自定义排版尺度与字型 (Dynamic Typography Engine)
         * @param {Object} tokens CSS变量键值对
         * @param {string} fontFamily 字体字族
         */
        applyTypographyCustom: function (tokens, fontFamily) {
            var root = document.documentElement;
            if (!root) return;
            if (tokens && typeof tokens === "object") {
                for (var k in tokens) {
                    if (tokens.hasOwnProperty(k)) {
                        root.style.setProperty("--ashan-" + k, tokens[k]);
                    }
                }
            }
            if (fontFamily) {
                root.style.setProperty("--ashan-font-family-ui", fontFamily);
            }
            try {
                localStorage.setItem("ashan_custom_typography_settings", JSON.stringify({
                    tokens: tokens,
                    font_family: fontFamily,
                    updated_at: new Date().toISOString()
                }));
            } catch (e) {}
        },

        /**
         * 12. 呼出全局排版与表格尺度调度设置弹窗
         */
        openTypographySettingsDialog: function () {
            const self = this;
            const isAdmin = Boolean(
                (window.AshanWorkContext && typeof window.AshanWorkContext.canSetTypography === "function" && window.AshanWorkContext.canSetTypography())
                || (window.frappe?.session?.user === "Administrator")
                || (window.frappe?.boot && Boolean(window.frappe.boot.ashan_is_system_manager))
            );
            if (!isAdmin) {
                frappe.msgprint(__("只有系统管理员才有权限修改全局排版设置。"));
                return;
            }

            const currentFontSize = (window.frappe?.boot?.ashan_work_context?.font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-table-cell-font-size"))
                || 13;
            const currentRowHeight = (window.frappe?.boot?.ashan_work_context?.row_height)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-table-row-height"))
                || 38;
            const currentModalFontSize = (window.frappe?.boot?.ashan_work_context?.modal_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-modal-font-size"))
                || currentFontSize;
            const currentModalRowHeight = (window.frappe?.boot?.ashan_work_context?.modal_row_height)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-modal-row-height"))
                || currentRowHeight;
            const currentButtonFontSize = (window.frappe?.boot?.ashan_work_context?.button_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-button-font-size"))
                || currentFontSize;
            const currentButtonHeight = (window.frappe?.boot?.ashan_work_context?.button_height)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-button-height"))
                || Math.max(26, currentRowHeight - 6);

            const currentSidebarHeaderFont = (window.frappe?.boot?.ashan_work_context?.sidebar_header_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-sidebar-header-font-size"))
                || 14;
            const currentSidebarToolsFont = (window.frappe?.boot?.ashan_work_context?.sidebar_tools_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-sidebar-tools-font-size"))
                || 13;
            const currentSidebarL1Font = (window.frappe?.boot?.ashan_work_context?.sidebar_l1_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-sidebar-l1-font-size"))
                || 13;
            const currentSidebarL2Font = (window.frappe?.boot?.ashan_work_context?.sidebar_l2_font_size)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-sidebar-l2-font-size"))
                || 13;
            const currentSidebarItemHeight = (window.frappe?.boot?.ashan_work_context?.sidebar_item_height)
                || parseInt(document.documentElement.style.getPropertyValue("--ashan-sidebar-item-height"))
                || 34;

            const d = new frappe.ui.Dialog({
                title: __("全局排版与尺度调度中心 (菜单各层·工作台·弹窗全自定义)"),
                fields: [
                    {
                        fieldtype: "Section Break",
                        label: __("一、左侧菜单导航设置 (各层级精准拆分)"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "sidebar_header_font_size",
                        label: __("菜单顶部标题大小 (px, 如 14、15、16)"),
                        default: currentSidebarHeaderFont,
                        description: __("控制顶部工作区标题（如“我的业务 (总控主页)”、“业务扩展”）"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "sidebar_tools_font_size",
                        label: __("搜索与通知字号 (px, 如 12、13、14)"),
                        default: currentSidebarToolsFont,
                        description: __("控制“搜索 Ctrl+K”与“通知中心”字号"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "sidebar_l1_font_size",
                        label: __("一级菜单大小 (px, 如 13、14、15、16)"),
                        default: currentSidebarL1Font,
                        description: __("控制“采购与报销”、“仓库与库存”、“祺富人事薪酬”等一级分类标题大小"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "sidebar_l2_font_size",
                        label: __("二级菜单大小 (px, 如 13、14、15、16)"),
                        default: currentSidebarL2Font,
                        description: __("控制“物料申请”、“采购执行”、“收货入库”等具体业务子菜单大小"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "sidebar_item_height",
                        label: __("菜单条目每项高度 (px, 如 32、34、36、38)"),
                        default: currentSidebarItemHeight,
                        description: __("控制侧边栏各菜单项垂直行高，随字号自适应消除挤压"),
                    },
                    {
                        fieldtype: "Section Break",
                        label: __("二、工作台大宽表设置 (主界面)"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "font_size",
                        label: __("工作台字体大小 (px, 如 13、14、15、16、17)"),
                        default: currentFontSize,
                        description: __("控制主页面大宽表正文字号"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "row_height",
                        label: __("工作台表格高度 (px, 如 36、38、40、42、45)"),
                        default: currentRowHeight,
                        description: __("控制主页面大宽表每行高度"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "button_font_size",
                        label: __("工作台操作按钮大小 (px, 如 12、13、14、15)"),
                        default: currentButtonFontSize,
                        description: __("控制导出Excel、单证预览、保存草稿、完成结算、添加调整、新建单据等所有操作按钮字号"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "button_height",
                        label: __("工作台操作按钮高度 (px, 如 28、30、32、34、36)"),
                        default: currentButtonHeight,
                        description: __("控制工作台操作按钮、筛选输入控件及视图切换按钮的统一高度"),
                    },
                    {
                        fieldtype: "Section Break",
                        label: __("三、弹出单据页面设置 (弹窗)"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "modal_font_size",
                        label: __("弹窗字体大小 (px, 如 13、14、15、16、17)"),
                        default: currentModalFontSize,
                        description: __("控制采购订单明细、采购入库单等所有弹出单据的字体大小"),
                    },
                    {
                        fieldtype: "Int",
                        fieldname: "modal_row_height",
                        label: __("弹窗表格高度 (px, 如 36、38、40、42、45)"),
                        default: currentModalRowHeight,
                        description: __("控制所有弹出单据明细表格行高及输入框高度"),
                    }
                ],
                primary_action_label: __("保存并全系统生效 (修改所有人页面)"),
                primary_action: () => {
                    const vals = d.get_values();
                    if (!vals) return;
                    const fs = parseInt(vals.font_size) || 13;
                    const rh = parseInt(vals.row_height) || 38;
                    const mfs = parseInt(vals.modal_font_size) || fs;
                    const mrh = parseInt(vals.modal_row_height) || rh;
                    const shfs = parseInt(vals.sidebar_header_font_size) || 14;
                    const stfs = parseInt(vals.sidebar_tools_font_size) || 13;
                    const sl1 = parseInt(vals.sidebar_l1_font_size) || 13;
                    const sl2 = parseInt(vals.sidebar_l2_font_size) || 13;
                    const sih = parseInt(vals.sidebar_item_height) || 34;
                    const hh = rh + 2;
                    const bfs = parseInt(vals.button_font_size) || fs;
                    const bh = parseInt(vals.button_height) || Math.max(26, rh - 6);

                    frappe.call({
                        method: "ashan_cn_procurement.services.work_context_service.save_work_context",
                        type: "POST",
                        args: {
                            font_size: fs,
                            row_height: rh,
                            modal_font_size: mfs,
                            modal_row_height: mrh,
                            sidebar_header_font_size: shfs,
                            sidebar_tools_font_size: stfs,
                            sidebar_l1_font_size: sl1,
                            sidebar_l2_font_size: sl2,
                            sidebar_item_height: sih,
                            button_font_size: bfs,
                            button_height: bh,
                        },
                        freeze: true,
                        freeze_message: __("正在保存全局排版设置并同步给全系统所有用户..."),
                        callback(response) {
                            if (window.frappe?.boot?.ashan_work_context) {
                                window.frappe.boot.ashan_work_context.font_size = fs;
                                window.frappe.boot.ashan_work_context.row_height = rh;
                                window.frappe.boot.ashan_work_context.modal_font_size = mfs;
                                window.frappe.boot.ashan_work_context.modal_row_height = mrh;
                                window.frappe.boot.ashan_work_context.sidebar_header_font_size = shfs;
                                window.frappe.boot.ashan_work_context.sidebar_tools_font_size = stfs;
                                window.frappe.boot.ashan_work_context.sidebar_l1_font_size = sl1;
                                window.frappe.boot.ashan_work_context.sidebar_l2_font_size = sl2;
                                window.frappe.boot.ashan_work_context.sidebar_item_height = sih;
                                window.frappe.boot.ashan_work_context.button_font_size = bfs;
                                window.frappe.boot.ashan_work_context.button_height = bh;
                            }
                            self.applyTypographyCustom({
                                "table-cell-font-size": fs + "px",
                                "table-header-font-size": fs + "px",
                                "table-row-height": rh + "px",
                                "table-header-height": hh + "px",
                                "modal-font-size": mfs + "px",
                                "modal-row-height": mrh + "px",
                                "sidebar-header-font-size": shfs + "px",
                                "sidebar-tools-font-size": stfs + "px",
                                "sidebar-l1-font-size": sl1 + "px",
                                "sidebar-l2-font-size": sl2 + "px",
                                "sidebar-item-height": sih + "px",
                                "button-font-size": bfs + "px",
                                "button-height": bh + "px",
                                "control-font-size": bfs + "px",
                                "control-height": bh + "px",
                            });
                            d.hide();
                            frappe.show_alert({
                                message: __(`全局排版已生效：一级菜单 ${sl1}px、二级菜单 ${sl2}px、顶部 ${shfs}px、工作台 ${fs}px/高度 ${rh}px、按钮 ${bfs}px/高度 ${bh}px、弹窗 ${mfs}px/高度 ${mrh}px，全员页面同步更新。`),
                                indicator: "green",
                            }, 5);
                        }
                    });
                }
            });

            d.set_secondary_action_label(__("恢复官方默认基准"));
            d.set_secondary_action(() => {
                d.set_value("font_size", 13);
                d.set_value("row_height", 38);
                d.set_value("modal_font_size", 13);
                d.set_value("modal_row_height", 38);
                d.set_value("sidebar_header_font_size", 14);
                d.set_value("sidebar_tools_font_size", 13);
                d.set_value("sidebar_l1_font_size", 13);
                d.set_value("sidebar_l2_font_size", 13);
                d.set_value("sidebar_item_height", 34);
                d.set_value("button_font_size", 13);
                d.set_value("button_height", 32);

                document.documentElement.style.setProperty("--ashan-table-cell-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-table-header-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-font-size-table-body", "13px");
                document.documentElement.style.setProperty("--ashan-font-size-table-header", "13px");
                document.documentElement.style.setProperty("--ashan-table-row-height", "38px");
                document.documentElement.style.setProperty("--ashan-table-header-height", "40px");
                document.documentElement.style.setProperty("--ashan-modal-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-modal-row-height", "38px");
                document.documentElement.style.setProperty("--ashan-sidebar-header-font-size", "14px");
                document.documentElement.style.setProperty("--ashan-sidebar-tools-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-sidebar-l1-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-sidebar-l2-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-sidebar-item-height", "34px");
                document.documentElement.style.setProperty("--ashan-button-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-button-height", "32px");
                document.documentElement.style.setProperty("--ashan-control-font-size", "13px");
                document.documentElement.style.setProperty("--ashan-control-height", "32px");
            });

            // 监听各级输入实时变化预览
            d.fields_dict.sidebar_header_font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-sidebar-header-font-size", num + "px");
                }
            });

            d.fields_dict.sidebar_tools_font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-sidebar-tools-font-size", num + "px");
                }
            });

            d.fields_dict.sidebar_l1_font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-sidebar-l1-font-size", num + "px");
                }
            });

            d.fields_dict.sidebar_l2_font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-sidebar-l2-font-size", num + "px");
                }
            });

            d.fields_dict.sidebar_item_height.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-sidebar-item-height", num + "px");
                }
            });

            d.fields_dict.font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-table-cell-font-size", num + "px");
                    document.documentElement.style.setProperty("--ashan-table-header-font-size", num + "px");
                    document.documentElement.style.setProperty("--ashan-font-size-table-body", num + "px");
                    document.documentElement.style.setProperty("--ashan-font-size-table-header", num + "px");
                }
            });

            d.fields_dict.row_height.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-table-row-height", num + "px");
                    document.documentElement.style.setProperty("--ashan-table-header-height", (num + 2) + "px");
                }
            });

            d.fields_dict.modal_font_size.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-modal-font-size", num + "px");
                }
            });

            d.fields_dict.modal_row_height.$input.on("input change", function () {
                const num = parseInt($(this).val());
                if (!isNaN(num) && num > 0) {
                    document.documentElement.style.setProperty("--ashan-modal-row-height", num + "px");
                }
            });

            d.show();
        },

        _resolveVisualColIndex: function ($th, table) {
            const th = $th && $th[0];
            if (!th || !table || !table.tHead) return $th.index();
            const rows = Array.from(table.tHead.rows || []);
            if (rows.length <= 1) return th.cellIndex;
            const occupied = [];
            for (let r = 0; r < rows.length; r += 1) {
                occupied[r] = occupied[r] || [];
                let c = 0;
                const cells = Array.from(rows[r].cells || []);
                for (let k = 0; k < cells.length; k += 1) {
                    const cell = cells[k];
                    while (occupied[r][c]) c += 1;
                    const rs = Math.max(1, cell.rowSpan || 1);
                    const cs = Math.max(1, cell.colSpan || 1);
                    if (cell === th) return c;
                    for (let rr = 0; rr < rs; rr += 1) {
                        occupied[r + rr] = occupied[r + rr] || [];
                        for (let cc = 0; cc < cs; cc += 1) {
                            occupied[r + rr][c + cc] = true;
                        }
                    }
                    c += cs;
                }
            }
            return th.cellIndex;
        },

        _findSequenceColIndex: function (table) {
            if (!table || !table.tHead || !table.tHead.rows.length) return -1;
            const lastRow = table.tHead.rows[table.tHead.rows.length - 1];
            const cells = Array.from(lastRow.cells || []);
            for (let i = 0; i < cells.length; i += 1) {
                const cell = cells[i];
                const txt = (cell.textContent || "").replace(/[▲▼↕\s]/g, "");
                const cls = String(cell.className || "");
                if (txt === "#" || txt === "序号" || /\b(col-w-seq|picker-col-sticky-1|si-v-seq|si-i-seq|qifu-col-sticky-1|jz-col-seq)\b/.test(cls)) {
                    return this._resolveVisualColIndex($(cell), table);
                }
            }
            return -1;
        },

        _collectSortSegments: function (tbody) {
            const trs = Array.from(tbody.children || []).filter((el) => el.tagName === "TR");
            if (!trs.length) return [];
            if (trs.length === 1 && trs[0].querySelector("td[colspan]")) return [];

            const extraSet = new Set();
            if (tbody._ashanRowMap instanceof Map) {
                tbody._ashanRowMap.forEach((rec) => {
                    (rec.extraNodes || []).forEach((ex) => {
                        if (ex && ex.tagName === "TR") extraSet.add(ex);
                    });
                });
            }

            const hasGroupHeaders = trs.some((tr) => tr.classList.contains("sl-group-header-row"));
            const segments = [];
            let currentSegment = { headerTr: null, units: [] };
            let nextOrig = tbody._ashanOrigCounter || 0;

            trs.forEach((tr) => {
                if (hasGroupHeaders && tr.classList.contains("sl-group-header-row")) {
                    if (currentSegment.headerTr || currentSegment.units.length) {
                        segments.push(currentSegment);
                    }
                    currentSegment = { headerTr: tr, units: [] };
                    return;
                }
                const isSubRow = extraSet.has(tr)
                    || (tr.id && tr.id.startsWith("sub-row-"))
                    || tr.hasAttribute("data-parent-key")
                    || tr.classList.contains("ashan-sub-row")
                    || tr.classList.contains("picker-sub-row");
                if (isSubRow && currentSegment.units.length) {
                    currentSegment.units[currentSegment.units.length - 1].extraTrs.push(tr);
                    return;
                }
                if (typeof tr._ashanOrigIdx !== "number") {
                    tr._ashanOrigIdx = nextOrig;
                    nextOrig += 1;
                }
                currentSegment.units.push({
                    mainTr: tr,
                    extraTrs: [],
                    origIdx: tr._ashanOrigIdx,
                });
            });
            if (currentSegment.headerTr || currentSegment.units.length) {
                segments.push(currentSegment);
            }
            tbody._ashanOrigCounter = nextOrig;
            return segments;
        },

        _parseSortValue: function (str) {
            if (str == null) return { type: "empty", val: "" };
            const s = String(str).replace(/\s+/g, " ").trim();
            if (!s || s === "-" || s === "--" || s === "/" || s === "未填" || s === "无" || s === "无发票" || s === "无票" || s === "暂无") {
                return { type: "empty", val: "" };
            }
            if (/^\d{4}[-/]\d{2}([-/]\d{2})?(\s+\d{2}:\d{2}(:\d{2})?)?$/.test(s)) {
                return { type: "date", val: s };
            }
            const stripped = s.replace(/[¥$€,]/g, "").trim();
            const numTarget = stripped.includes("/") ? stripped.split("/")[0].trim() : stripped;
            if (/^[-+]?\d+(?:\.\d+)?(?:\s*(?:%|元|万元|Nos|PCS|Kg|kg|g|吨|t|升|L|mL|米|m|cm|mm|天|个|件|套|张|笔|项|次|小时|h|hrs?|岁|公里|km|㎡|平方米|月|年|份))?$/i.test(numTarget)) {
                const n = parseFloat(numTarget);
                if (!isNaN(n)) return { type: "num", val: n };
            }
            return { type: "str", val: s };
        },

        _applyUnitsOrderAndSeq: function (table, tbody, segments, seqIdx) {
            const frag = document.createDocumentFragment();
            let seqNo = 1;
            segments.forEach((seg) => {
                if (seg.headerTr) frag.appendChild(seg.headerTr);
                seg.units.forEach((unit) => {
                    if (seqIdx >= 0) {
                        const seqCell = unit.mainTr.children[seqIdx];
                        if (seqCell && !seqCell.querySelector("input, button") && /^\d+$/.test((seqCell.textContent || "").trim())) {
                            seqCell.textContent = String(seqNo);
                        }
                        seqNo += 1;
                    }
                    frag.appendChild(unit.mainTr);
                    unit.extraTrs.forEach((ex) => frag.appendChild(ex));
                });
            });
            tbody.appendChild(frag);
            if (window.AshanUI && AshanUI.keyedTable && typeof AshanUI.keyedTable.syncStickyOffsets === "function") {
                AshanUI.keyedTable.syncStickyOffsets(table);
            }
        },

        _executeTableSort: function (table, colIndex, dir) {
            const tbody = table && table.tBodies && table.tBodies[0];
            if (!tbody) return false;
            const segments = this._collectSortSegments(tbody);
            if (!segments.length) return false;
            const seqIdx = this._findSequenceColIndex(table);

            const self = this;
            segments.forEach((seg) => {
                if (dir === "none") {
                    seg.units.sort((a, b) => a.origIdx - b.origIdx);
                    return;
                }
                seg.units.sort((a, b) => {
                    const cellA = a.mainTr.children[colIndex] ? a.mainTr.children[colIndex].textContent : "";
                    const cellB = b.mainTr.children[colIndex] ? b.mainTr.children[colIndex].textContent : "";
                    const va = self._parseSortValue(cellA);
                    const vb = self._parseSortValue(cellB);
                    if (va.type === "empty" && vb.type === "empty") return a.origIdx - b.origIdx;
                    if (va.type === "empty") return 1;
                    if (vb.type === "empty") return -1;

                    let cmp = 0;
                    if (va.type === "num" && vb.type === "num") {
                        cmp = va.val - vb.val;
                    } else if (va.type === "date" && vb.type === "date") {
                        cmp = va.val.localeCompare(vb.val);
                    } else {
                        cmp = String(va.val).localeCompare(String(vb.val), "zh-CN", { numeric: true, sensitivity: "base" });
                    }
                    if (cmp === 0) return a.origIdx - b.origIdx;
                    return dir === "asc" ? cmp : -cmp;
                });
            });

            this._applyUnitsOrderAndSeq(table, tbody, segments, seqIdx);
            return true;
        },

        sortCurrentTable: function ($th) {
            $th = $($th);
            const $table = $th.closest("table");
            if (!$table.length) return;
            const table = $table[0];
            const $tbody = $table.children("tbody");
            if (!$tbody.length) return;

            const thEl = $th[0];
            const text = $th.text().replace(/[▲▼↕]/g, "").trim();
            if ($th.find('input[type="checkbox"]').length || (thEl && thEl.colSpan > 1) || text === "操作" ||
                $table.hasClass("jz-raw-matrix-table") || $table.attr("data-custom-sort") ||
                $th.hasClass("col-w-check") || $th.hasClass("col-w-action") ||
                $th.hasClass("picker-col-checkbox-th") || $th.hasClass("si-i-check") ||
                $th.hasClass("si-checkbox-cell") || $th.hasClass("si-action-col") ||
                $th.hasClass("jz-col-check") || $th.hasClass("jz-col-action") ||
                $th.hasClass("qifu-col-action")) {
                return;
            }

            const isSeqCol = text === "#" || text === "序号" ||
                /\b(col-w-seq|picker-col-sticky-1|si-v-seq|si-i-seq|qifu-col-sticky-1|jz-col-seq)\b/.test(thEl ? thEl.className : "");

            // 清理所有表头排序状态
            const clearAllHeaders = () => {
                $table.find("thead th").removeAttr("data-sort-dir").removeAttr("aria-sort")
                    .removeClass("ashan-sort-asc ashan-sort-desc")
                    .find(".ashan-sort-indicator").remove();
            };

            if (isSeqCol) {
                clearAllHeaders();
                table._ashanSortState = null;
                this._executeTableSort(table, 0, "none");
                $table.trigger("ashan-table-sorted", { colIndex: 0, direction: "none" });
                return;
            }

            const colIndex = this._resolveVisualColIndex($th, table);
            const currentDir = $th.attr("data-sort-dir") || "none";
            const newDir = currentDir === "none" ? "asc" : (currentDir === "asc" ? "desc" : "none");

            clearAllHeaders();

            if (newDir === "none") {
                table._ashanSortState = null;
                this._executeTableSort(table, colIndex, "none");
                $table.trigger("ashan-table-sorted", { colIndex: colIndex, direction: "none" });
                return;
            }

            $th.attr("data-sort-dir", newDir)
                .attr("aria-sort", newDir === "asc" ? "ascending" : "descending")
                .addClass(newDir === "asc" ? "ashan-sort-asc" : "ashan-sort-desc");

            let $indicator = $th.find(".ashan-sort-indicator");
            if (!$indicator.length) {
                $indicator = $('<span class="ashan-sort-indicator" aria-hidden="true"></span>');
                $th.append($indicator);
            }
            $indicator.text(newDir === "asc" ? "▲" : "▼");

            table._ashanSortState = {
                colIndex,
                dir: newDir,
                headerText: text,
            };

            this._executeTableSort(table, colIndex, newDir);
            $table.trigger("ashan-table-sorted", { colIndex: colIndex, direction: newDir });
        }
    });

    function initTypographyProfile() {
        if (!window.AshanUI || typeof window.AshanUI.applyTypographyProfile !== "function") return;
        var bootProfile = (typeof window !== "undefined" && window.frappe && window.frappe.boot && window.frappe.boot.ashan_typography_profile) || "stock-ledger";
        window.AshanUI.applyTypographyProfile(bootProfile);
    }

    initTypographyProfile();

    if (typeof window.frappe !== "undefined" && typeof window.frappe.ready === "function") {
        window.frappe.ready(initTypographyProfile);
    } else if (typeof document !== "undefined" && typeof document.addEventListener === "function") {
        document.addEventListener("DOMContentLoaded", initTypographyProfile);
    }

    // 全局自建单据与工作台表格表头点击排序事件委托（单一入口，覆盖全系统自建表格）
    if (typeof document !== "undefined") {
        const ASHAN_TABLE_HEAD_SELECTOR = [
            ".ashan-domain-workbench table thead th",
            ".ashan-table thead th",
            ".ashan-data-table thead th",
            ".picker-data-table thead th",
            ".si-data-table thead th",
            ".contract-main-table thead th",
            ".qifu-table thead th",
            ".jz-table thead th",
            ".stock-ledger-table thead th",
            ".sl-table thead th",
            ".tax-table thead th",
            ".mcc-table thead th",
            ".oil-data-table thead th",
            ".toll-excel-table thead th",
            ".lease-table thead th",
            ".prop-table thead th",
            ".meal-table thead th",
            ".env-table thead th",
            ".sec-table thead th",
            ".emp-data-table thead th",
            ".picker-doc-modal-table thead th",
            ".picker-modal-detail-table thead th",
            ".picker-modal-item-table thead th",
        ].join(", ");

        $(document).off("click.ashanTableSort").on(
            "click.ashanTableSort",
            ASHAN_TABLE_HEAD_SELECTOR,
            function (e) {
                if ($(e.target).is("input, button, a, select, textarea, label")) return;
                if ($(this).closest(".frappe-control, .form-grid, .datatable").length) return;
                if (window.AshanUI && typeof window.AshanUI.sortCurrentTable === "function") {
                    window.AshanUI.sortCurrentTable(this);
                }
            }
        );

        // 全局表格标题行 (thead) 与顶部辅助滚动条鼠标滚轮转左右横向滚动单一兜底委托
        $(document).off("wheel.ashanHeaderScroll").on(
            "wheel.ashanHeaderScroll",
            "table thead, .qifu-top-scrollbar-wrapper, .picker-top-scrollbar",
            function (e) {
                const raw = e.originalEvent || e;
                if (raw._ashanWheelHandled) return;
                if (e.isDefaultPrevented && e.isDefaultPrevented()) return;
                if (raw.defaultPrevented) return;
                const dy = raw.deltaY;
                const dx = raw.deltaX;
                if (Math.abs(dy) > Math.abs(dx) && dy !== 0) {
                    let $container = $(this).closest(".ashan-table-wrapper, .si-table-wrapper, .picker-main-table-scroll, .contract-table-wrap, .sl-table-scroll-container, .tax-table-container, .mcc-table-wrapper, .oil-data-table-wrapper, .toll-table-wrapper, .sec-table-wrapper, .env-table-container, .meal-table-wrap, .emp-table-wrapper, .jz-table-box, .qifu-table-box, .ashan-table-box, .stock-ledger-table-box, .picker-modal-item-table-wrap, .picker-doc-table-box, .table-responsive, [class*='table-box'], [class*='table-container'], [class*='table-wrap']");
                    if (!$container.length && $(this).hasClass("qifu-top-scrollbar-wrapper")) {
                        $container = $(this).closest(".qifu-tab-content").find(".qifu-table-box");
                    }
                    if (!$container.length) {
                        $container = $(this).parent();
                    }
                    const el = $container[0];
                    if (el && el.scrollWidth > el.clientWidth) {
                        raw._ashanWheelHandled = true;
                        el.scrollLeft += dy;
                        e.preventDefault();
                    }
                }
            }
        );
    }
})();

    function applyBootTypography() {
        try {
            var fs = window.frappe?.boot?.ashan_work_context?.font_size;
            var rh = window.frappe?.boot?.ashan_work_context?.row_height;
            var mfs = window.frappe?.boot?.ashan_work_context?.modal_font_size || fs;
            var mrh = window.frappe?.boot?.ashan_work_context?.modal_row_height || rh;
            var shfs = window.frappe?.boot?.ashan_work_context?.sidebar_header_font_size || 14;
            var stfs = window.frappe?.boot?.ashan_work_context?.sidebar_tools_font_size || 13;
            var sl1 = window.frappe?.boot?.ashan_work_context?.sidebar_l1_font_size || 13;
            var sl2 = window.frappe?.boot?.ashan_work_context?.sidebar_l2_font_size || 13;
            var sih = window.frappe?.boot?.ashan_work_context?.sidebar_item_height || 34;
            var bfs = window.frappe?.boot?.ashan_work_context?.button_font_size || fs;
            var bh = window.frappe?.boot?.ashan_work_context?.button_height || (rh ? (rh - 6) : 32);
            var root = document.documentElement;
            if (root) {
                if (fs) {
                    root.style.setProperty("--ashan-table-cell-font-size", fs + "px");
                    root.style.setProperty("--ashan-table-header-font-size", fs + "px");
                    root.style.setProperty("--ashan-font-size-table-body", fs + "px");
                    root.style.setProperty("--ashan-font-size-table-header", fs + "px");
                }
                if (rh) {
                    root.style.setProperty("--ashan-table-row-height", rh + "px");
                    root.style.setProperty("--ashan-table-header-height", (rh + 2) + "px");
                }
                if (mfs) {
                    root.style.setProperty("--ashan-modal-font-size", mfs + "px");
                }
                if (mrh) {
                    root.style.setProperty("--ashan-modal-row-height", mrh + "px");
                }
                if (shfs) {
                    root.style.setProperty("--ashan-sidebar-header-font-size", shfs + "px");
                }
                if (stfs) {
                    root.style.setProperty("--ashan-sidebar-tools-font-size", stfs + "px");
                }
                if (sl1) {
                    root.style.setProperty("--ashan-sidebar-l1-font-size", sl1 + "px");
                }
                if (sl2) {
                    root.style.setProperty("--ashan-sidebar-l2-font-size", sl2 + "px");
                }
                if (sih) {
                    root.style.setProperty("--ashan-sidebar-item-height", sih + "px");
                }
                if (bfs) {
                    root.style.setProperty("--ashan-button-font-size", bfs + "px");
                    root.style.setProperty("--ashan-control-font-size", bfs + "px");
                    root.style.setProperty("--ashan-font-size-control", bfs + "px");
                }
                if (bh) {
                    root.style.setProperty("--ashan-button-height", bh + "px");
                    root.style.setProperty("--ashan-control-height", bh + "px");
                }
            }
        } catch (e) {}
    }
    if (typeof window !== "undefined") {
        if (window.frappe) applyBootTypography();
        document.addEventListener("ashan-work-context-changed", applyBootTypography);
    }


// =========================================================================
// Ashan Table Layout Engine (表格列布局与自适应引擎)
// =========================================================================
/*
 * Ashan Table Layout Engine
 * User-facing column layout controls for custom ERPNext/Frappe Desk tables.
 * Keeps business rendering untouched and applies a reversible presentation layer.
 */
(function () {
    "use strict";

    const ENGINE_VERSION = "1.3.0";
    const STORAGE_PREFIX = "ashan_table_layout_v3";
    const SUPPORTED_TABLES = [
        { route: "material-request-workbench", selector: "#picker-data-table", label: "物料申请" },
        { route: "procurement-execution-workbench", selector: "#picker-data-table", label: "采购执行" },
        { route: "material-receipt-workbench", selector: "#picker-data-table", label: "收货入库" },
        { route: "contract-workbench", selector: "#contract-data-table", label: "采购合同" },
        { route: "monthly-settlement-picker", selector: "#monthly-data-table", label: "月结补录" },
        { route: "wire-transfer-picker", selector: "#wire-data-table", label: "自办电汇" },
        { route: "reimbursement-picker", selector: "#reim-data-table", label: "整算申请" },
    ];

    function routeString() {
        try {
            if (window.frappe && frappe.get_route) return (frappe.get_route() || []).join("/");
        } catch (_) {}
        return String(window.location.pathname || "").replace(/^\/desk\/?/, "");
    }

    function currentUser() {
        return (window.frappe && frappe.session && frappe.session.user) || "Guest";
    }

    function escapeHtml(value) {
        if (window.frappe && frappe.utils && frappe.utils.escape_html) {
            return frappe.utils.escape_html(String(value == null ? "" : value));
        }
        const node = document.createElement("div");
        node.textContent = String(value == null ? "" : value);
        return node.innerHTML;
    }

    function normalizeLabel(value) {
        return String(value || "")
            .replace(/\s+/g, " ")
            .replace(/[▲▼↕]/g, "")
            .trim() || "未命名列";
    }

    function slug(value) {
        return normalizeLabel(value)
            .toLowerCase()
            .replace(/[^\p{L}\p{N}]+/gu, "-")
            .replace(/^-+|-+$/g, "") || "column";
    }

    function headerCells(table) {
        const row = table.tHead && table.tHead.rows && table.tHead.rows[0];
        return row ? Array.from(row.cells) : [];
    }

    function getViewModeLabel(table) {
        const page = table.closest(".picker-page-container, .stock-issue-workbench-page, .contract-workbench-container, .desk-page, .page-container") || document;
        const activeViewBtn = page.querySelector(".picker-view-btn.active, .si-view-switch-btn.active, .ashan-view-btn.active");
        if (activeViewBtn) {
            return activeViewBtn.innerText.trim();
        }
        const thTexts = Array.from(table.querySelectorAll("th")).map((t) => t.innerText.trim());
        if (thTexts.includes("物料名称") || thTexts.includes("物料代码") || thTexts.includes("规格型号") || thTexts.includes("规格") || thTexts.includes("开票数量")) {
            return "明细视图";
        }
        return "单号视图";
    }

    const SEMANTIC_COLUMN_WIDTHS = {
        "picker-col-company": 72,
        "col-w-company": 205,
        "col-w-company-badge": 78,
        "col-w-company-short": 78,
        "col-w-docname": 135,
        "picker-col-docname": 135,
        "col-w-date": 108,
        "picker-col-date": 108,
        "col-w-period": 108,
        "col-w-biz-mode": 120,
        "col-w-tax-rate": 84,
        "col-w-status": 108,
        "picker-col-status": 88,
        "col-w-bill-no": 200,
        "col-w-invoice-no": 200,
        "picker-col-bill-no": 180,
        "col-w-supplier": 205,
        "picker-col-supplier": 205,
        "col-w-code": 120,
        "col-w-item-code": 120,
        "picker-col-item-code": 125,
        "col-w-name": 210,
        "col-w-item-name": 210,
        "col-w-spec": 170,
        "picker-col-spec": 165,
        "col-w-uom": 76,
        "picker-col-uom": 64,
        "col-w-tax-inv-type": 104,
        "col-w-pdf-link": 76,
        "col-w-dept": 105,
        "picker-col-dept": 110,
        "col-w-bank": 165,
        "picker-col-warehouse": 145,
        "col-w-item-count": 78,
        "picker-col-item-count": 78,
        "col-w-qty": 96,
        "picker-col-qty-val": 92,
        "col-w-rate": 118,
        "picker-col-rate": 100,
        "col-w-tax-amount": 118,
        "col-w-money": 118,
        "col-w-amount": 128,
        "col-w-total": 136,
        "picker-col-money": 118,
        "col-w-linked-doc": 155,
        "picker-col-linked-doc": 155,
        "col-w-details": 260,
        "col-w-remarks": 220,
        "picker-col-remarks": 220,
        "col-w-user": 92,
        "picker-col-user": 92,
        "col-w-action": 118,
        "picker-col-action": 118,
    };

    function inferColumns(table) {
        const seen = new Map();
        return headerCells(table).map((th, index) => {
            const raw = th.innerText || th.textContent || "";
            const cls = String(th.className || "");
            const tokens = cls.split(/\s+/).filter(Boolean);
            const isCheckbox = Boolean(th.querySelector('input[type="checkbox"]'))
                || tokens.includes("col-w-check")
                || tokens.includes("picker-col-checkbox-th")
                || /\bcheckbox\b/.test(cls);
            let label = normalizeLabel(raw);
            if (isCheckbox && (label === "未命名列" || !raw.trim())) {
                label = "选择";
            } else if (label === "未命名列") {
                const titleAttr = th.getAttribute("title") || th.getAttribute("aria-label");
                label = titleAttr ? normalizeLabel(titleAttr) : `列 ${index + 1}`;
            }
            const base = th.dataset.layoutKey || th.dataset.colKey || (isCheckbox ? "checkbox" : slug(label));
            const count = (seen.get(base) || 0) + 1;
            seen.set(base, count);
            const key = count === 1 ? base : `${base}-${count}`;
            const isElastic = /\b(picker-col-doc-details|picker-col-remarks|col-w-(?:fluid|expand|fill))\b/.test(cls);

            // Semantic col-w-* / picker-col-* width classes (excluding picker-col-sticky-*, col-w-seq, col-w-check)
            // take precedence over picker-col-sticky-1 / picker-col-sticky-2.
            let fixedPx = null;
            let hasSemanticWidthClass = false;
            for (let i = 0; i < tokens.length; i += 1) {
                const tok = tokens[i];
                if (/^picker-col-sticky-/.test(tok) || tok === "col-w-seq" || tok === "col-w-check") continue;
                if (Object.prototype.hasOwnProperty.call(SEMANTIC_COLUMN_WIDTHS, tok)) {
                    fixedPx = SEMANTIC_COLUMN_WIDTHS[tok];
                    hasSemanticWidthClass = true;
                    break;
                }
            }
            if (!hasSemanticWidthClass) {
                hasSemanticWidthClass = isElastic || tokens.some((tok) => (
                    !/^picker-col-sticky-/.test(tok)
                    && tok !== "col-w-seq"
                    && tok !== "col-w-check"
                    && tok !== "picker-col-checkbox-th"
                    && tok !== "picker-col-company-sticky"
                    && (/^col-w-/.test(tok) || /^picker-col-/.test(tok))
                ));
            }
            if (fixedPx === null && hasSemanticWidthClass && !isElastic
                && window.AshanUI && AshanUI.keyedTable && typeof AshanUI.keyedTable.resolveCanonicalColSpec === "function") {
                const spec = AshanUI.keyedTable.resolveCanonicalColSpec(th);
                if (spec && !spec.elastic && Number.isFinite(spec.px)) {
                    fixedPx = spec.px;
                }
            }

            const isSequence = !hasSemanticWidthClass && (
                label === "#"
                || label === "序号"
                || tokens.includes("col-w-seq")
                || tokens.includes("picker-col-sticky-1")
            );
            const isPureCheckbox = isCheckbox && !hasSemanticWidthClass;
            const isPureSticky = (tokens.includes("picker-col-sticky-1") || tokens.includes("picker-col-sticky-2"))
                && !hasSemanticWidthClass;
            const isFixedSticky = isSequence || isPureCheckbox || isPureSticky;
            const stickyPx = (isPureCheckbox || (tokens.includes("picker-col-sticky-2") && !isSequence)) ? 40 : 44;

            if (isFixedSticky) {
                return {
                    key: isSequence ? "seq" : (isPureCheckbox ? "checkbox" : key),
                    label: isSequence ? "#" : (isPureCheckbox ? "选择" : label),
                    index,
                    visible: true,
                    isFixedSticky: true,
                    fixedPx: stickyPx,
                    width: stickyPx,
                    lockedVisible: true,
                };
            }

            const isCompany = /公司/.test(label) || /picker-col-company|col-w-company/.test(cls);
            const isDocname = /单号|编号/.test(label) || /picker-col-docname|col-w-docname/.test(cls);
            const isDate = /日期/.test(label) || /picker-col-date|col-w-date/.test(cls);
            const isStatus = /状态|类型/.test(label) || /picker-col-status|col-w-status/.test(cls);
            const isCount = /项数|张数/.test(label) || /item-count/.test(cls);
            const isAction = /操作|动作/.test(label) || /picker-col-user|action/.test(cls);
            const isAmount = /金额|总额|税额|价格|单价|含税|未付|已付|合计/.test(label) || /money|rate|amount|total/.test(cls);
            const isFluid = /明细|备注/.test(label) || /col-w-fluid|doc-details|remarks/.test(cls);
            const isLongText = /规格|名称|供应商|关联|仓库|部门/.test(label) || /spec|name|supplier|linked|warehouse|dept/.test(cls);

            let width = 8;
            if (isCompany) width = 5.2;
            else if (isCount) width = 5.5;
            else if (isStatus) width = 6.5;
            else if (isDate) width = 7.5;
            else if (isDocname) width = 10.5;
            else if (isAction) width = 7.5;
            else if (isAmount) width = 8.5;
            else if (isFluid) width = 25;
            else if (isLongText) width = 14;

            return {
                key,
                label,
                index,
                visible: true,
                isFixedSticky: false,
                isElastic: isElastic,
                fixedPx: fixedPx,
                width,
                lockedVisible: false,
            };
        });
    }

    function signature(columns) {
        return columns.map((c) => `${c.key}:${c.label}`).join("|");
    }

    function storageKey(route, tableId, sig) {
        return [STORAGE_PREFIX, currentUser(), route, tableId || "table", slug(sig)].join(":");
    }

    function readLayout(key, defaults) {
        try {
            const parsed = JSON.parse(window.localStorage.getItem(key) || "null");
            if (!parsed || parsed.version !== ENGINE_VERSION || !Array.isArray(parsed.columns)) return null;
            const saved = new Map(parsed.columns.map((c) => [c.key, c]));
            return {
                version: ENGINE_VERSION,
                density: parsed.density === "compact" ? "compact" : "standard",
                wrap: parsed.wrap !== false,
                columns: defaults.map((column) => {
                    const item = saved.get(column.key) || {};
                    const isFixed = Boolean(column.isFixedSticky);
                    const fixedFallback = column.fixedPx || (column.key === "checkbox" ? 40 : 44);
                    const restoredWidth = (!item.isFixedSticky && Number.isFinite(Number(item.width)))
                        ? Math.max(2, Math.min(60, Number(item.width)))
                        : column.width;
                    return {
                        ...column,
                        isFixedSticky: isFixed,
                        fixedPx: isFixed ? fixedFallback : column.fixedPx,
                        visible: (column.lockedVisible || isFixed) ? true : item.visible !== false,
                        width: isFixed ? fixedFallback : restoredWidth,
                    };
                }),
            };
        } catch (_) {
            return null;
        }
    }

    function saveLayout(key, layout) {
        window.localStorage.setItem(key, JSON.stringify({
            version: ENGINE_VERSION,
            density: layout.density,
            wrap: layout.wrap,
            columns: layout.columns.map(({ key, visible, width, isFixedSticky, fixedPx }) => ({ key, visible, width, isFixedSticky, fixedPx })),
        }));
    }

    function defaultLayout(columns) {
        const next = columns.map((column) => ({ ...column }));
        const flexibleCols = next.filter((c) => !c.isFixedSticky);
        const total = flexibleCols.reduce((sum, column) => sum + Number(column.width || 0), 0);
        if (total > 0 && total < 100) {
            const factor = 100 / total;
            flexibleCols.forEach((column) => { column.width = Math.round(column.width * factor * 2) / 2; });
            const normalized = flexibleCols.reduce((sum, column) => sum + Number(column.width || 0), 0);
            if (flexibleCols.length && normalized !== 100) flexibleCols[flexibleCols.length - 1].width += (100 - normalized);
        }
        return {
            version: ENGINE_VERSION,
            density: "standard",
            wrap: true,
            columns: next,
        };
    }

    function visibleTotal(layout) {
        return layout.columns
            .filter((c) => c.visible && !c.isFixedSticky)
            .reduce((sum, c) => sum + Number(c.width || 0), 0);
    }

    function setCellVisibility(table, index, visible) {
        const rows = [];
        if (table.tHead) rows.push(...Array.from(table.tHead.rows));
        if (table.tBodies) Array.from(table.tBodies).forEach((body) => rows.push(...Array.from(body.rows)));
        if (table.tFoot) rows.push(...Array.from(table.tFoot.rows));
        rows.forEach((row) => {
            const cells = Array.from(row.cells || []);
            // Aggregated footer/empty rows with colspan intentionally remain untouched.
            if (cells.length !== headerCells(table).length) return;
            const cell = cells[index];
            if (!cell) return;
            cell.classList.toggle("ashan-layout-hidden-col", !visible);
            cell.setAttribute("aria-hidden", visible ? "false" : "true");
        });
    }

    function ensureColgroup(table, count) {
        table.querySelectorAll(":scope > colgroup:not(.ashan-layout-colgroup)").forEach((el) => el.remove());
        let group = table.querySelector(":scope > colgroup.ashan-layout-colgroup");
        if (!group) {
            group = document.createElement("colgroup");
            group.className = "ashan-layout-colgroup";
            table.insertBefore(group, table.firstChild);
        }
        while (group.children.length < count) group.appendChild(document.createElement("col"));
        while (group.children.length > count) group.lastElementChild.remove();
        return group;
    }

    function applyLayout(instance, skipCanonicalFallback) {
        const table = instance.table;
        if (!table || !document.documentElement.contains(table)) return false;
        const current = inferColumns(table);
        if (!current.length) return false;

        // If the view mode changed, use a different layout scope automatically.
        const sig = signature(current);
        if (sig !== instance.signature) {
            instance.signature = sig;
            instance.defaults = current;
            instance.key = storageKey(instance.route, table.id, sig);
            instance.layout = readLayout(instance.key, current) || defaultLayout(current);
        }

        // Only apply custom layout management if the user has customized columns (saved in localStorage).
        // Otherwise, let syncCanonicalColgroup handle canonical sizing cleanly in one single pass.
        const isCustomized = Boolean(window.localStorage.getItem(instance.key));
        if (!isCustomized) {
            table.classList.remove("ashan-layout-managed", "ashan-layout-density-compact", "ashan-layout-nowrap");
            table.style.removeProperty("--ashan-layout-total");
            const cg = table.querySelector(":scope > colgroup.ashan-layout-colgroup");
            if (cg) cg.remove();
            table.querySelectorAll(".ashan-layout-hidden-col").forEach((cell) => {
                cell.classList.remove("ashan-layout-hidden-col");
                cell.removeAttribute("aria-hidden");
            });
            if (!skipCanonicalFallback && window.AshanUI && AshanUI.keyedTable && typeof AshanUI.keyedTable.syncCanonicalColgroup === "function") {
                AshanUI.keyedTable.syncCanonicalColgroup(table, true);
            }
            instance.refreshBar();
            return false;
        }

        const layout = instance.layout;
        const group = ensureColgroup(table, current.length);
        const byKey = new Map(layout.columns.map((c) => [c.key, c]));
        const flexibleLayout = layout.columns.filter((c) => {
            const cur = current.find((x) => x.key === c.key);
            return (!cur || !cur.isFixedSticky) && !c.isFixedSticky && (c.visible !== false);
        });
        const flexTotal = flexibleLayout.reduce((sum, c) => sum + Number(c.width || 0), 0) || 100;
        const total = Math.max(100, visibleTotal(layout));
        table.style.setProperty("--ashan-layout-total", `${total}%`);
        table.classList.remove("ashan-canonical-table-fit");
        table.style.removeProperty("width");
        table.style.removeProperty("min-width");
        table.classList.add("ashan-layout-managed");
        table.classList.toggle("ashan-layout-density-compact", layout.density === "compact");
        table.classList.toggle("ashan-layout-nowrap", layout.wrap === false);

        current.forEach((currentColumn, index) => {
            const configured = byKey.get(currentColumn.key) || currentColumn;
            const isFixed = currentColumn.isFixedSticky || configured.isFixedSticky;
            const fixedPx = currentColumn.fixedPx || configured.fixedPx;
            const isElastic = currentColumn.isElastic || configured.isElastic;
            const visible = (currentColumn.lockedVisible || configured.lockedVisible || isFixed) ? true : configured.visible !== false;
            const col = group.children[index];
            if (isFixed) {
                const px = currentColumn.fixedPx || configured.fixedPx || 44;
                col.style.width = `${px}px`;
                col.style.minWidth = `${px}px`;
                col.style.maxWidth = `${px}px`;
            } else if (isElastic) {
                col.style.width = "";
                col.style.minWidth = "180px";
                col.style.maxWidth = "";
            } else if (fixedPx) {
                col.style.width = `${fixedPx}px`;
                col.style.minWidth = `${fixedPx}px`;
                col.style.maxWidth = `${fixedPx}px`;
            } else {
                const effective = flexTotal > 0 ? (Number(configured.width || currentColumn.width) / flexTotal) * 100 : 0;
                col.style.width = `${effective}%`;
                col.style.minWidth = "";
                col.style.maxWidth = "";
            }
            col.classList.toggle("ashan-layout-hidden-col", !visible);
            setCellVisibility(table, index, visible);
        });

        if (window.AshanUI && AshanUI.keyedTable && typeof AshanUI.keyedTable.syncStickyOffsets === "function") {
            AshanUI.keyedTable.syncStickyOffsets(table);
        }
        instance.refreshBar();
        return true;
    }

    function findActionBar(table) {
        const card = table.closest(".ashan-table-card, .picker-table-wrapper, .contract-table-wrap") || table.parentElement;
        if (card) {
            let prev = card.previousElementSibling;
            while (prev) {
                if (prev.matches && (prev.matches(".picker-action-bar, .contract-action-bar, .ashan-action-bar"))) {
                    return prev;
                }
                if (prev.querySelector && prev.querySelector(".picker-action-bar, .contract-action-bar")) {
                    return prev.querySelector(".picker-action-bar, .contract-action-bar");
                }
                prev = prev.previousElementSibling;
            }
        }
        const page = table.closest(".picker-page-container, .stock-issue-workbench-page, .contract-workbench-container, .desk-page, .page-container") || document;
        return page.querySelector(".picker-action-bar, .contract-action-bar, .picker-filter-bar");
    }

    function renderDialogHtml(instance) {
        const current = inferColumns(instance.table);
        const visible = instance.layout.columns.filter((c) => c.visible);
        const hidden = instance.layout.columns.filter((c) => !c.visible);
        const rows = visible.map((c) => {
            const cur = current.find((x) => x.key === c.key);
            const isFixed = c.isFixedSticky || (cur && cur.isFixedSticky) || (c.lockedVisible && (c.label === "选择" || c.label === "#" || c.label === "序号"));
            const widthField = isFixed
                ? `<span class="ashan-layout-fixed-tag">44px (固定)</span>`
                : `
                <label class="ashan-layout-width-field">
                    <input class="form-control input-xs ashan-layout-width-input" type="number" min="2" max="60" step="0.5" value="${Number(c.width)}" data-key="${escapeHtml(c.key)}" aria-label="${escapeHtml(c.label)}列宽百分比">
                    <span>%</span>
                </label>
                `;
            return `
            <div class="ashan-layout-column-row" data-key="${escapeHtml(c.key)}">
                <div class="ashan-layout-column-name">
                    <span class="ashan-layout-column-dot" aria-hidden="true"></span>
                    <span title="${escapeHtml(c.label)}">${escapeHtml(c.label)}</span>
                </div>
                ${widthField}
                <button type="button" class="btn btn-default btn-xs ashan-layout-remove" data-key="${escapeHtml(c.key)}" ${isFixed ? "disabled" : ""} aria-label="隐藏${escapeHtml(c.label)}">移除</button>
            </div>
            `;
        }).join("");
        const hiddenRows = hidden.map((c) => `
            <button type="button" class="ashan-layout-add-column" data-key="${escapeHtml(c.key)}">
                <span>${escapeHtml(c.label)}</span><span>+ 添加</span>
            </button>
        `).join("") || `<div class="ashan-layout-empty">没有隐藏列</div>`;
        const total = visibleTotal(instance.layout);
        const viewLabel = getViewModeLabel(instance.table);
        return `
            <div class="ashan-layout-editor" data-layout-key="${escapeHtml(instance.key)}">
                <div class="ashan-layout-editor-note">
                    <div>
                        <strong>按百分比设置列宽</strong>
                        <span>当前修改列数据：<strong>${escapeHtml(instance.label)} · ${escapeHtml(viewLabel)}</strong> ｜ 100% 正好铺满可视区，超过 100% 自动横向滚动。</span>
                    </div>
                    <span class="ashan-layout-total ${total < 100 ? "is-warning" : ""}">当前 ${total.toFixed(1).replace(/\.0$/, "")}%</span>
                </div>
                <div class="ashan-layout-options">
                    <label><span>行密度</span><select class="form-control input-sm ashan-layout-density"><option value="standard" ${instance.layout.density !== "compact" ? "selected" : ""}>标准</option><option value="compact" ${instance.layout.density === "compact" ? "selected" : ""}>紧凑</option></select></label>
                    <label class="ashan-layout-checkbox"><input type="checkbox" class="ashan-layout-wrap" ${instance.layout.wrap !== false ? "checked" : ""}><span>长文本自动换行</span></label>
                </div>
                <div class="ashan-layout-editor-grid">
                    <section>
                        <div class="ashan-layout-section-title"><strong>当前显示列</strong><span>${visible.length} 列</span></div>
                        <div class="ashan-layout-visible-list">${rows}</div>
                    </section>
                    <section>
                        <div class="ashan-layout-section-title"><strong>可添加列</strong><span>${hidden.length} 列</span></div>
                        <div class="ashan-layout-hidden-list">${hiddenRows}</div>
                    </section>
                </div>
            </div>
        `;
    }

    function openDialog(instance) {
        if (!window.frappe || !frappe.ui || !frappe.ui.Dialog) return;
        const dialog = new frappe.ui.Dialog({
            title: `${instance.label} · 表格列设置`,
            size: "large",
            fields: [{ fieldtype: "HTML", fieldname: "layout_editor" }],
            primary_action_label: "保存布局",
            primary_action() {
                const root = dialog.$wrapper[0].querySelector(".ashan-layout-editor");
                if (!root) return;
                const widths = new Map();
                root.querySelectorAll(".ashan-layout-width-input").forEach((input) => {
                    widths.set(input.dataset.key, Math.max(2, Math.min(60, Number(input.value) || 2)));
                });
                instance.layout.columns.forEach((column) => {
                    if (widths.has(column.key)) column.width = widths.get(column.key);
                });
                instance.layout.density = root.querySelector(".ashan-layout-density").value === "compact" ? "compact" : "standard";
                instance.layout.wrap = root.querySelector(".ashan-layout-wrap").checked;
                const total = visibleTotal(instance.layout);
                if (total < 100) {
                    frappe.msgprint({
                        title: "列宽合计至少需要 100%",
                        indicator: "orange",
                        message: `当前可见列合计为 ${total.toFixed(1)}%。请增加部分列宽，或重新添加隐藏列。`,
                    });
                    return;
                }
                saveLayout(instance.key, instance.layout);
                applyLayout(instance);
                dialog.hide();
                frappe.show_alert({ message: "表格布局已保存到当前用户浏览器", indicator: "green" });
            },
            secondary_action_label: "恢复默认",
            secondary_action() {
                window.localStorage.removeItem(instance.key);
                instance.layout = defaultLayout(instance.defaults);
                applyLayout(instance);
                dialog.hide();
                frappe.show_alert({ message: "已恢复默认列布局", indicator: "blue" });
            },
        });

        function rerender() {
            dialog.fields_dict.layout_editor.$wrapper.html(renderDialogHtml(instance));
            bindDialogEvents();
        }

        function bindDialogEvents() {
            const root = dialog.$wrapper[0].querySelector(".ashan-layout-editor");
            if (!root) return;
            root.querySelectorAll(".ashan-layout-remove").forEach((button) => {
                button.addEventListener("click", () => {
                    const column = instance.layout.columns.find((c) => c.key === button.dataset.key);
                    if (!column || column.lockedVisible) return;
                    const visibleCount = instance.layout.columns.filter((c) => c.visible).length;
                    if (visibleCount <= 2) {
                        frappe.show_alert({ message: "至少保留 2 列", indicator: "orange" });
                        return;
                    }
                    // capture width edits before rebuilding the editor
                    root.querySelectorAll(".ashan-layout-width-input").forEach((input) => {
                        const item = instance.layout.columns.find((c) => c.key === input.dataset.key);
                        if (item) item.width = Math.max(2, Math.min(60, Number(input.value) || item.width));
                    });
                    column.visible = false;
                    rerender();
                });
            });
            root.querySelectorAll(".ashan-layout-add-column").forEach((button) => {
                button.addEventListener("click", () => {
                    const column = instance.layout.columns.find((c) => c.key === button.dataset.key);
                    if (!column) return;
                    column.visible = true;
                    rerender();
                });
            });
            root.querySelectorAll(".ashan-layout-width-input").forEach((input) => {
                input.addEventListener("input", () => {
                    let total = 0;
                    root.querySelectorAll(".ashan-layout-width-input").forEach((el) => { total += Number(el.value) || 0; });
                    const badge = root.querySelector(".ashan-layout-total");
                    if (badge) {
                        badge.textContent = `当前 ${total.toFixed(1).replace(/\.0$/, "")}%`;
                        badge.classList.toggle("is-warning", total < 100);
                    }
                });
            });
        }

        rerender();
        dialog.show();
    }

    function ensureInstance(config, table) {
        if (!table) return null;
        if (table._ashanTableLayoutInstance) return table._ashanTableLayoutInstance;
        const cols = inferColumns(table);
        if (!cols.length) return null;
        const route = config.route;
        const sig = signature(cols);
        const instance = {
            config,
            route,
            label: config.label,
            table,
            defaults: cols,
            signature: sig,
            key: storageKey(route, table.id, sig),
            layout: null,
            bar: null,
            refreshBar() {
                const card = this.table.closest(".ashan-table-card, .picker-table-wrapper, .contract-table-wrap");
                if (card) {
                    const oldBars = card.querySelectorAll(".ashan-table-layout-bar");
                    oldBars.forEach((b) => b.remove());
                }

                // 彻底删除任何解释性废话胶囊 ("这种解释性的东西删掉，永远不要")
                document.querySelectorAll(".ashan-layout-summary-pill, .ashan-table-layout-summary").forEach((b) => b.remove());

                const actionBar = findActionBar(this.table);
                if (actionBar) {
                    const btnHost = actionBar.querySelector(".picker-btn-group, .contract-btn-group, .contract-ml-auto, .si-btn-group") || actionBar;
                    let triggerBtn = actionBar.querySelector(".ashan-table-layout-trigger");
                    if (!triggerBtn || !document.contains(triggerBtn)) {
                        triggerBtn = document.createElement("button");
                        triggerBtn.type = "button";
                        triggerBtn.className = "picker-btn-secondary ashan-table-layout-trigger";
                        triggerBtn.title = "设置表格列宽与显隐";
                        triggerBtn.innerHTML = `<span class="ashan-table-layout-icon" aria-hidden="true">☷</span> <span>列设置</span>`;
                        triggerBtn.addEventListener("click", () => openDialog(this));
                        btnHost.appendChild(triggerBtn);
                    }
                    this.triggerBtn = triggerBtn;
                    this.bar = actionBar;
                }
            },
        };
        instance.layout = readLayout(instance.key, cols) || defaultLayout(cols);
        const card = table.closest(".ashan-table-card, .picker-table-wrapper, .contract-table-wrap");
        if (card) {
            const oldBars = card.querySelectorAll(".ashan-table-layout-bar");
            oldBars.forEach((b) => b.remove());
        }
        table.dataset.ashanLayoutEngineMounted = "1";
        table._ashanTableLayoutInstance = instance;
        return instance;
    }

    function findSupportedConfig(table) {
        if (!table) return null;
        const route = routeString();
        for (let i = 0; i < SUPPORTED_TABLES.length; i += 1) {
            const config = SUPPORTED_TABLES[i];
            if (route.includes(config.route) && table.matches && table.matches(config.selector)) {
                return config;
            }
        }
        return null;
    }

    function syncTableSync(table, skipCanonicalFallback) {
        const config = findSupportedConfig(table);
        if (!config) return false;
        const instance = ensureInstance(config, table);
        if (!instance) return false;
        return applyLayout(instance, skipCanonicalFallback);
    }

    function mount(config, table) {
        if (!table || table.dataset.ashanLayoutEngineMounted === "1") return null;
        const instance = ensureInstance(config, table);
        if (!instance) return null;
        applyLayout(instance);
        return instance;
    }

    function scan() {
        const route = routeString();
        SUPPORTED_TABLES.forEach((config) => {
            if (!route.includes(config.route)) return;
            document.querySelectorAll(config.selector).forEach((table) => mount(config, table));
        });
    }

    let scanQueued = false;
    function scheduleScan() {
        if (scanQueued) return;
        scanQueued = true;
        window.queueMicrotask(() => {
            scanQueued = false;
            scan();
        });
    }

    window.AshanUI._syncTableCustomLayout = (table) => syncTableSync(table, true);

    function start() {
        scan();
        const root = document.querySelector(".desk-container") || document.body;
        if (root) {
            const observer = new MutationObserver(scheduleScan);
            observer.observe(root, { childList: true, subtree: true });
        }
        if (window.frappe && frappe.router && frappe.router.on) {
            frappe.router.on("change", scheduleScan);
        }
        window.addEventListener("hashchange", scheduleScan);

        // 全局防御：1) 原生观察 body > .modal 与 .modal-backdrop 激活序列（不依赖 Bootstrap/jQuery 版本事件），
        //              当抽屉(#ashan-ws-drawer)打开或嵌套多层弹窗时，按开启先后顺序动态分配递增 z-index（1068, 1072, ...），
        //              确保报销人管理、快捷新增、frappe.confirm、frappe.msgprint、新建物料/供应商等永远置于抽屉与父弹窗之上；
        //           2) 任意模态弹窗关闭后清理残留 .modal-backdrop 遮罩
        let modalActivationSeq = 0;
        let reconcilingModals = false;
        const observedModals = new WeakSet();

        const reconcileModalLayers = () => {
            if (reconcilingModals || !document.body) return;
            reconcilingModals = true;
            try {
                const bodyModals = Array.from(document.querySelectorAll("body > .modal"));
                const openModals = [];
                bodyModals.forEach((el) => {
                    const cs = window.getComputedStyle(el);
                    const isVisible = el.classList.contains("show") || el.classList.contains("in") || cs.display !== "none";
                    if (isVisible) {
                        if (!el.hasAttribute("data-ashan-modal-seq")) {
                            el.setAttribute("data-ashan-modal-seq", String(++modalActivationSeq));
                            if (document.querySelector(".ashan-print-preview-overlay")) {
                                el.setAttribute("data-ashan-above-print", "1");
                            }
                        }
                        openModals.push(el);
                    } else if (el.hasAttribute("data-ashan-modal-seq")) {
                        el.removeAttribute("data-ashan-modal-seq");
                        el.removeAttribute("data-ashan-above-print");
                        el.style.removeProperty("z-index");
                    }
                });

                openModals.sort((a, b) => {
                    const sa = parseInt(a.getAttribute("data-ashan-modal-seq") || "0", 10) || 0;
                    const sb = parseInt(b.getAttribute("data-ashan-modal-seq") || "0", 10) || 0;
                    return sa - sb;
                });

                const drawerOpen = Boolean(document.querySelector("#ashan-ws-drawer.is-open"));
                const hasAboveClass = openModals.some((el) => el.classList.contains("ashan-modal-above-drawer"));
                const hasAbovePrint = openModals.some((el) => el.hasAttribute("data-ashan-above-print"));
                const backdrops = Array.from(document.querySelectorAll("body > .modal-backdrop"));
                const shouldElevate = drawerOpen || hasAboveClass || hasAbovePrint || openModals.length > 1;

                if (shouldElevate && openModals.length > 0) {
                    const baseZ = (drawerOpen || hasAboveClass) ? 1068 : 1052;
                    openModals.forEach((el, idx) => {
                        const targetZ = el.hasAttribute("data-ashan-above-print")
                            ? String(1102 + idx * 4)
                            : String(baseZ + idx * 4);
                        if (el.style.getPropertyValue("z-index") !== targetZ || el.style.getPropertyPriority("z-index") !== "important") {
                            el.style.setProperty("z-index", targetZ, "important");
                        }
                    });
                    backdrops.forEach((bd, idx) => {
                        const modalEl = openModals[Math.min(idx, openModals.length - 1)];
                        const modalZNum = parseInt(modalEl.style.getPropertyValue("z-index") || "1050", 10) || 1050;
                        const bdZ = String(modalZNum - 1);
                        if (bd.style.getPropertyValue("z-index") !== bdZ || bd.style.getPropertyPriority("z-index") !== "important") {
                            bd.style.setProperty("z-index", bdZ, "important");
                        }
                    });
                } else if (!drawerOpen) {
                    openModals.forEach((el) => {
                        if (!el.classList.contains("ashan-modal-above-drawer") && el.style.getPropertyValue("z-index")) {
                            el.style.removeProperty("z-index");
                        }
                    });
                }
            } finally {
                reconcilingModals = false;
            }
        };

        const observeModalEl = (el) => {
            if (!el || observedModals.has(el)) return;
            observedModals.add(el);
            const attrObs = new MutationObserver(() => {
                if (!reconcilingModals) reconcileModalLayers();
            });
            attrObs.observe(el, { attributes: true, attributeFilter: ["class", "style"] });
        };

        if (document.body) {
            document.querySelectorAll("body > .modal").forEach(observeModalEl);
            const bodyModalObserver = new MutationObserver((mutations) => {
                let touched = false;
                mutations.forEach((m) => {
                    m.addedNodes.forEach((node) => {
                        if (node && node.nodeType === 1 && (node.classList.contains("modal") || node.classList.contains("modal-backdrop"))) {
                            if (node.classList.contains("modal")) observeModalEl(node);
                            touched = true;
                        }
                    });
                    m.removedNodes.forEach((node) => {
                        if (node && node.nodeType === 1 && (node.classList.contains("modal") || node.classList.contains("modal-backdrop"))) {
                            touched = true;
                        }
                    });
                });
                if (touched) reconcileModalLayers();
            });
            bodyModalObserver.observe(document.body, { childList: true });
            document.addEventListener("show.bs.modal", () => window.setTimeout(reconcileModalLayers, 0), true);
            document.addEventListener("shown.bs.modal", reconcileModalLayers, true);
            document.addEventListener("hidden.bs.modal", () => {
                reconcileModalLayers();
                if (window.AshanUI && typeof window.AshanUI.cleanOrphanedBackdrops === "function") {
                    window.AshanUI.cleanOrphanedBackdrops();
                }
            }, true);
        }
        window.AshanUI._reconcileModalLayers = reconcileModalLayers;
    }

    window.AshanUI.TableLayoutEngine = {
        version: ENGINE_VERSION,
        scan,
        open(table) {
            const element = typeof table === "string" ? document.querySelector(table) : table;
            if (element && element._ashanTableLayoutInstance) openDialog(element._ashanTableLayoutInstance);
        },
        reset(table) {
            const element = typeof table === "string" ? document.querySelector(table) : table;
            const instance = element && element._ashanTableLayoutInstance;
            if (!instance) return;
            window.localStorage.removeItem(instance.key);
            instance.layout = defaultLayout(instance.defaults);
            applyLayout(instance);
        },
    };

    window.AshanUI.TableColumns = {
        async setColumn(tableOrSelector, colIndex, options) {
            const table = typeof tableOrSelector === "string" ? document.querySelector(tableOrSelector) : tableOrSelector;
            if (!table) return null;
            const opts = options || {};
            const headerRow = table.tHead && table.tHead.rows && table.tHead.rows[0];
            const cell = headerRow && headerRow.cells && headerRow.cells[colIndex];
            if (cell && opts.title !== undefined) {
                cell.textContent = opts.title;
            }
            let colgroup = table.querySelector("colgroup");
            if (!colgroup && headerRow) {
                colgroup = document.createElement("colgroup");
                for (let i = 0; i < headerRow.cells.length; i++) {
                    colgroup.appendChild(document.createElement("col"));
                }
                table.insertBefore(colgroup, table.firstChild);
            }
            if (colgroup && opts.width !== undefined) {
                const cols = colgroup.querySelectorAll("col");
                if (cols[colIndex]) {
                    const w = typeof opts.width === "number" ? `${opts.width}%` : String(opts.width);
                    cols[colIndex].style.width = w;
                    if (cell) cell.style.width = w;
                }
            }
            if (table._ashanTableLayoutInstance) {
                const inst = table._ashanTableLayoutInstance;
                if (inst.layout && inst.layout.columns && inst.layout.columns[colIndex]) {
                    if (opts.title) inst.layout.columns[colIndex].title = opts.title;
                    if (opts.width !== undefined) inst.layout.columns[colIndex].width = parseFloat(opts.width);
                    if (opts.hidden !== undefined) inst.layout.columns[colIndex].visible = !opts.hidden;
                }
                applyLayout(inst);
            }
            return { table, colIndex, options: opts };
        },

        async setColumns(tableOrSelector, columnsMap) {
            if (Array.isArray(columnsMap)) {
                for (let i = 0; i < columnsMap.length; i++) {
                    if (columnsMap[i]) await this.setColumn(tableOrSelector, i, columnsMap[i]);
                }
            } else if (columnsMap && typeof columnsMap === "object") {
                for (const [idx, cfg] of Object.entries(columnsMap)) {
                    await this.setColumn(tableOrSelector, parseInt(idx, 10), cfg);
                }
            }
        },

        getColumn(tableOrSelector, colIndex) {
            const table = typeof tableOrSelector === "string" ? document.querySelector(tableOrSelector) : tableOrSelector;
            if (!table) return null;
            const headerRow = table.tHead && table.tHead.rows && table.tHead.rows[0];
            const cell = headerRow && headerRow.cells && headerRow.cells[colIndex];
            return {
                title: cell ? cell.textContent.trim() : "",
                width: cell ? cell.style.width : "",
            };
        }
    };

    // =========================================================================
    // Ashan Ergonomic Industrial & Financial Design Standard Engine
    // 全局企业级 2x3 法定要素卡片、13列物理物料表与操作履历标准工厂
    // =========================================================================

    AshanUI.getNextMonthSameDay = function (fromDate) {
        if (typeof frappe !== "undefined" && frappe.datetime && frappe.datetime.add_months) {
            const base = fromDate ? String(fromDate).split(" ")[0] : frappe.datetime.nowdate();
            return frappe.datetime.add_months(base, 1);
        }
        const d = fromDate ? new Date(fromDate) : new Date();
        d.setMonth(d.getMonth() + 1);
        return d.toISOString().split("T")[0];
    };

    AshanUI.buildContextCard = function (opts) {
        opts = opts || {};
        const company = opts.company || "";
        const companyId = opts.companyFieldId || "field-context-company";
        const companyHtml = opts.companyControlHtml || `<input type="text" class="ashan-doc-input ashan-doc-input-readonly" id="${companyId}" value="${frappe.utils.escape_html(company)}" readonly tabindex="-1">`;
        
        const docname = opts.docname || "";
        const docnameLabel = opts.docnameLabel || "单据编号";
        const docnameId = opts.docnameFieldId || "field-context-docname";

        const statusText = opts.statusText || (opts.isDraft ? "草稿" : "已提交");
        const statusCls = opts.statusCls || (opts.isDraft ? "is-draft" : "is-submitted");
        const statusId = opts.statusFieldId || "field-context-docstatus";

        const partnerLabel = opts.partnerLabel || "业务单位";
        const partnerWrapId = opts.partnerWrapId || "field-context-partner-wrap";
        const partnerHtml = opts.partnerControlHtml || `<div class="ashan-link-control-wrap" id="${partnerWrapId}"></div>`;

        const dateLabel = opts.dateLabel || "单据日期";
        const dateVal = (opts.dateVal || (typeof frappe !== "undefined" && frappe.datetime ? frappe.datetime.get_today() : "")).split(" ")[0];
        const dateId = opts.dateFieldId || "field-context-date";

        const scheduleDateLabel = opts.scheduleDateLabel || "期望日期";
        const scheduleDateVal = opts.scheduleDateVal ? String(opts.scheduleDateVal).split(" ")[0] : AshanUI.getNextMonthSameDay();
        const scheduleDateId = opts.scheduleDateFieldId || "field-context-schedule-date";
        const isScheduleReq = opts.isScheduleRequired !== false;

        return `
            <div class="ashan-doc-context-card">
                <div class="ashan-doc-form-grid">
                    <!-- 1. 所属公司 * (Position 1 铁律) -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label"><strong>所属公司</strong> <span class="ashan-req">*</span></label>
                        ${companyHtml}
                    </div>

                    <!-- 2. 单据编号 -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label">${docnameLabel}</label>
                        <input type="text" class="ashan-doc-input ashan-doc-input-readonly" id="${docnameId}" value="${frappe.utils.escape_html(docname)}" readonly tabindex="-1">
                    </div>

                    <!-- 3. 单据状态 -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label">单据状态</label>
                        <div class="ashan-status-display ${statusCls}" id="${statusId}">${statusText}</div>
                    </div>

                    <!-- 4. 业务往来单位 * -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label"><strong>${partnerLabel}</strong> <span class="ashan-req">*</span></label>
                        ${partnerHtml}
                    </div>

                    <!-- 5. 单据日期 -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label">${dateLabel}</label>
                        <input type="date" class="ashan-doc-input ashan-doc-input-readonly" id="${dateId}" value="${dateVal}" readonly tabindex="-1">
                    </div>

                    <!-- 6. 期望日期 * (Position 6 默认下月当天，加粗红星) -->
                    <div class="ashan-doc-form-group">
                        <label class="ashan-doc-label"><strong>${scheduleDateLabel}</strong> ${isScheduleReq ? '<span class="ashan-req">*</span>' : ''}</label>
                        <input type="date" class="ashan-doc-input" id="${scheduleDateId}" value="${scheduleDateVal}">
                    </div>
                </div>
            </div>
        `;
    };

    AshanUI.buildTableToolbar = function (opts) {
        opts = opts || {};
        const addBtnId = opts.addRowBtnId || "ashan-btn-add-table-row";
        const addBtnLabel = opts.addRowLabel || "+ 添加物料行";
        const taxRates = opts.taxRates || [13, 9, 6, 0];
        const taxBtnClass = opts.taxPresetClass || "ashan-btn-tax-tag";

        const tagsHtml = taxRates.map((tx) => `<button type="button" class="${taxBtnClass}" data-tax="${tx}">${tx}%</button>`).join("");

        return `
            <div class="ashan-modal-table-toolbar">
                <button type="button" class="ashan-btn-quick-create" id="${addBtnId}">${addBtnLabel}</button>
                <div class="ashan-modal-tax-preset-group">
                    <span class="ashan-tax-preset-lbl">统一税率:</span>
                    ${tagsHtml}
                </div>
            </div>
        `;
    };

    AshanUI.calcRowReciprocal = function (row, fieldChanged) {
        let qty = flt(row.qty) || 0.0;
        let rate = flt(row.rate) || 0.0;
        let amount = flt(row.amount) || 0.0;
        let tax_rate = flt(row.tax_rate) || 0.0;
        let tax_amount = flt(row.tax_amount) || 0.0;
        let total_amount = flt(row.total_amount) || 0.0;

        if (fieldChanged === "qty" || fieldChanged === "rate") {
            amount = Math.round(qty * rate * 100) / 100;
            tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
            total_amount = Math.round((amount + tax_amount) * 100) / 100;
        } else if (fieldChanged === "tax_rate") {
            tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
            total_amount = Math.round((amount + tax_amount) * 100) / 100;
        } else if (fieldChanged === "amount") {
            if (qty > 0) rate = Math.round((amount / qty) * 10000) / 10000;
            tax_amount = Math.round(amount * (tax_rate / 100.0) * 100) / 100;
            total_amount = Math.round((amount + tax_amount) * 100) / 100;
        } else if (fieldChanged === "tax_amount") {
            total_amount = Math.round((amount + tax_amount) * 100) / 100;
            if (amount > 0) tax_rate = Math.round((tax_amount / amount) * 10000) / 100;
        } else if (fieldChanged === "total_amount") {
            amount = Math.round((total_amount / (1 + tax_rate / 100.0)) * 100) / 100;
            tax_amount = Math.round((total_amount - amount) * 100) / 100;
            if (qty > 0) rate = Math.round((amount / qty) * 10000) / 10000;
        }

        row.qty = qty;
        row.rate = rate;
        row.amount = amount;
        row.tax_rate = tax_rate;
        row.tax_amount = tax_amount;
        row.total_amount = total_amount;
        return row;
    };

    AshanUI.buildAuditCapsule = function (opts) {
        opts = opts || {};
        const creation = opts.creation || "-";
        const creator = opts.creator || opts.owner || "-";
        const modified = opts.modified || "-";
        const modifier = opts.modifier || opts.modified_by || "-";
        const capsuleId = opts.capsuleId || "ashan-meta-audit-capsule-btn";

        return `
            <div class="ashan-meta-audit-capsule" id="${capsuleId}" title="点击查看单据完整操作流转与修改履历">
                <span class="ashan-audit-capsule-icon"></span>
                <span>创建: ${frappe.utils.escape_html(creation)} (${frappe.utils.escape_html(creator)})</span>
                <span class="ashan-audit-sep">·</span>
                <span>修改: ${frappe.utils.escape_html(modified)} (${frappe.utils.escape_html(modifier)})</span>
                <span class="ashan-audit-capsule-hint">履历 ❯</span>
            </div>
        `;
    };

    const BILLING_VOUCHER_ROUTE_MAP = {
        "Reimbursement Request": "reimbursement-request",
        "Purchase Invoice": "purchase-invoice",
        "Payment Entry": "payment-entry",
        "Journal Entry": "journal-entry",
        "Sales Invoice": "sales-invoice",
    };

    AshanUI.openBillingVoucher = function (voucherType, voucherNo) {
        if (!voucherNo || voucherNo === "-") return;
        const slug = BILLING_VOUCHER_ROUTE_MAP[voucherType];
        if (slug) {
            frappe.set_route(slug, voucherNo);
        } else if (voucherType && voucherType !== "Hardware Summary" && voucherType !== "GL Entry") {
            frappe.set_route("Form", voucherType, voucherNo);
        } else if (String(voucherNo).startsWith("PI-")) {
            frappe.set_route("purchase-invoice", voucherNo);
        } else if (String(voucherNo).startsWith("BX-")) {
            frappe.set_route("reimbursement-request", voucherNo);
        }
    };

    /**
     * Global AshanUI Floating Hover Tooltip & Compact Ellipsis Cell Helpers.
     * Supports both explicit [data-tooltip] cells and automatic overflow detection on table cells.
     * Low-overhead 3rd-gen Intel compliant (zero animations, zero backdrop blur, delegated events).
     */
    /**
     * Canonical Help Badge (?) & Compact Option Pill Factories.
     * Icon source: lightweight inline SVG (zero font/emoji dependency, 3rd-gen Intel compliant).
     */
    AshanUI.HELP_ICON_SVG =
        '<svg class="ashan-help-badge-icon" viewBox="0 0 16 16" width="11" height="11" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">' +
        '<path d="M6.05 5.95a2.15 2.15 0 0 1 4.17.72c0 1.43-2.15 1.88-2.15 3.18"/>' +
        '<circle cx="8" cy="12.5" r="0.7" fill="currentColor" stroke="none"/>' +
        '</svg>';

    AshanUI.buildTooltipAttrs = function (fullText, label, forceShow) {
        const text = fullText == null ? "" : String(fullText).trim();
        if (!text || text === "-" || text === "/") return "";
        const esc = frappe.utils.escape_html;
        let attrs = ` data-tooltip="${esc(text)}"`;
        if (label) attrs += ` data-tooltip-label="${esc(label)}"`;
        if (forceShow) attrs += ` data-tooltip-force="1"`;
        return attrs;
    };

    AshanUI.buildHelpBadge = function (tooltipText, label, opts) {
        opts = opts || {};
        const text = tooltipText == null ? "" : String(tooltipText).trim();
        if (!text) return "";
        const esc = frappe.utils.escape_html;
        const forceShow = opts.forceShow !== false;
        const attrs = AshanUI.buildTooltipAttrs(text, label || "说明", forceShow);
        const cls = ["ashan-help-badge", opts.extraClass || ""].filter(Boolean).join(" ");
        const ariaLabel = label ? `${label}：${text}` : text;
        return `<span class="${esc(cls)}" tabindex="0" role="button" aria-label="${esc(ariaLabel)}"${attrs}>${AshanUI.HELP_ICON_SVG}</span>`;
    };

    AshanUI.buildOptionPill = function (opts) {
        opts = opts || {};
        const esc = frappe.utils.escape_html;
        const checked = Boolean(opts.checked);
        const disabled = Boolean(opts.disabled);
        const cls = [
            "ashan-option-pill",
            checked ? "is-checked" : "",
            disabled ? "is-disabled" : "",
            opts.wrapClass || "",
        ].filter(Boolean).join(" ");
        const wrapIdAttr = opts.wrapId ? ` id="${esc(opts.wrapId)}"` : "";
        const inputIdAttr = opts.inputId ? ` id="${esc(opts.inputId)}"` : "";
        const inputClassAttr = opts.inputClass ? ` class="${esc(opts.inputClass)}"` : "";
        const helpHtml = opts.tooltip
            ? AshanUI.buildHelpBadge(opts.tooltip, opts.tooltipLabel || opts.label || "说明")
            : "";
        const hintHtml = opts.hint
            ? `<span class="ashan-option-pill-hint">${esc(opts.hint)}</span>`
            : "";
        return `
            <label class="${esc(cls)}"${wrapIdAttr}>
                <input type="checkbox"${inputIdAttr}${inputClassAttr} ${checked ? "checked" : ""} ${disabled ? "disabled" : ""} />
                <span class="ashan-option-pill-text">${esc(opts.label || "")}</span>
                ${helpHtml}
                ${hintHtml}
            </label>
        `;
    };

    AshanUI.formatCompactSummary = function (input, opts) {
        opts = opts || {};
        const esc = frappe.utils.escape_html;
        const emptyText = opts.emptyText !== undefined ? opts.emptyText : "-";
        const unit = opts.unit || "项";
        const label = opts.label || "";
        const delimiter = opts.delimiter || /\|\||[、,]/;
        const normalizeToken = typeof opts.normalizeToken === "function" ? opts.normalizeToken : (v) => String(v || "").trim();
        const emptyValueTokens = new Set(opts.emptyValueTokens || ["0", "无发票", "无票", "-"]);

        let rawList = [];
        if (Array.isArray(input)) {
            rawList = input.map((v) => String(v == null ? "" : v).trim()).filter(Boolean);
        } else if (input != null && String(input).trim()) {
            rawList = String(input).split(delimiter).map((v) => v.trim()).filter(Boolean);
        }

        const deduped = [];
        const seen = new Set();
        rawList.forEach((raw) => {
            const norm = normalizeToken(raw);
            if (!norm || seen.has(norm)) return;
            seen.add(norm);
            deduped.push(norm);
        });

        // If all values represent no-invoice/empty placeholders, keep a single muted token
        const meaningful = deduped.filter((x) => !emptyValueTokens.has(x));
        if (!meaningful.length) {
            const fallback = deduped.find((x) => x === "无发票" || x === "无票" || x === "0");
            if (fallback && opts.noInvoiceText) {
                return {
                    count: 0,
                    primary: opts.noInvoiceText,
                    tooltipText: "",
                    tooltipLabel: label,
                    forceTooltip: false,
                    attrs: "",
                    html: `<span class="ashan-cell-no-inv">${esc(opts.noInvoiceText)}</span>`,
                };
            }
            return {
                count: 0,
                primary: emptyText,
                tooltipText: "",
                tooltipLabel: label,
                forceTooltip: false,
                attrs: "",
                html: `<span class="ashan-cell-muted">${esc(emptyText)}</span>`,
            };
        }

        const primary = meaningful[0];
        const count = meaningful.length;
        const tooltipLines = Array.isArray(opts.tooltipLines) && opts.tooltipLines.length
            ? opts.tooltipLines
            : meaningful.map((item, i) => (count > 1 ? `${i + 1}. ${item}` : item));
        const tooltipText = tooltipLines.join("\n");
        const tooltipLabel = count > 1 && label ? `${label} (共 ${count} ${unit})` : label;
        const forceTooltip = count > 1 || Boolean(opts.forceTooltip);
        const attrs = AshanUI.buildTooltipAttrs(tooltipText, tooltipLabel, forceTooltip);

        const primaryCls = ["ashan-compact-cell-primary", opts.mono ? "font-mono" : ""].filter(Boolean).join(" ");
        const primaryHtml = `<span class="${primaryCls}">${esc(primary)}</span>`;
        const hintHtml = count > 1 ? `<span class="ashan-cell-count-hint">等${count}${esc(unit)}</span>` : "";

        return {
            count,
            primary,
            tooltipText,
            tooltipLabel,
            forceTooltip,
            attrs,
            html: count > 1
                ? `<span class="ashan-compact-cell-inline">${primaryHtml}${hintHtml}</span>`
                : primaryHtml,
        };
    };

    /**
     * 统一规范化单据明细单元格 (单行单条靠 CSS 末端省略；多条统一展示“主项 等N项”，悬浮显示完整明细列表).
     */
    AshanUI.formatDocDetailsCell = function (docDetails, docDetailsFull, itemCount, label) {
        const esc = frappe.utils.escape_html;
        const lbl = label || "单据明细";
        const fullRaw = (docDetailsFull || "").trim();
        const summaryRaw = (docDetails || "").trim();
        if (!fullRaw && (!summaryRaw || summaryRaw === "-")) {
            return { attrs: "", html: `<span class="ashan-cell-muted">-</span>` };
        }

        // Parse itemized full lines if provided, or split legacy summary
        let lines = [];
        if (fullRaw) {
            lines = fullRaw.split(/\n/).map((s) => s.trim()).filter(Boolean);
        } else {
            const countMatch = summaryRaw.match(/\s+等(?:共\s*)?(\d+)\s*项$/);
            const cleaned = summaryRaw.replace(/\s+等(?:共\s*)?\d+\s*项$/, "").trim();
            const parsedParts = cleaned ? cleaned.split("、").map((s) => s.trim()).filter(Boolean) : [];
            if (countMatch && (!itemCount || Number(itemCount) < Number(countMatch[1]))) {
                itemCount = Number(countMatch[1]);
            }
            lines = parsedParts;
        }

        const totalCount = Math.max(Number(itemCount) || 0, lines.length);
        const primaryRaw = (lines[0] || summaryRaw || "-").replace(/^\d+\.\s*/, "");
        if (totalCount <= 1 && lines.length <= 1) {
            const attrs = AshanUI.buildTooltipAttrs(primaryRaw, lbl, false);
            return {
                attrs,
                html: esc(primaryRaw),
            };
        }

        const displayLines = fullRaw
            ? lines
            : lines.map((it, idx) => (/^\d+\.\s/.test(it) || /^……/.test(it) ? it : `${idx + 1}. ${it}`));
        const tooltipText = displayLines.join("\n");
        const tooltipLabel = `${lbl} (共 ${totalCount} 项)`;
        const attrs = AshanUI.buildTooltipAttrs(tooltipText, tooltipLabel, true);
        return {
            attrs,
            html: `<span class="ashan-compact-cell-inline"><span class="ashan-compact-cell-primary">${esc(primaryRaw)}</span><span class="ashan-cell-count-hint">等${totalCount}项</span></span>`,
        };
    };

    AshanUI.bindHoverTooltip = function ($container, opts) {
        opts = opts || {};
        if (!$container || !$container.length) return;
        const selector = opts.selector || "tbody td, [data-tooltip]:not(td *)";
        const onlyWhenTruncated = opts.onlyWhenTruncated !== false;
        const autoFromText = opts.autoFromText !== false;
        const scrollSelector = opts.scrollSelector || ".ashan-table-wrapper, .picker-main-table-scroll, .si-table-wrapper, .ashan-billing-table-scroll, .contract-table-wrap, .reim-inv-table-wrap, .picker-doc-table-box, .ashan-po-table-wrap, .ashan-ws-drawer-body, .reim-v2-table-container, .table-responsive";
        const skipAutoSelector = ".picker-col-sticky-1, .picker-col-sticky-2, .col-w-seq, .col-w-check, .col-w-action, .picker-col-action, .contract-col-action, .ashan-empty-cell, .picker-empty-box, .picker-empty-state, .ashan-money-cell, .picker-money-cell, .picker-qty-cell";

        function ensureTooltipEl() {
            let el = document.getElementById("ashan-global-hover-tooltip");
            if (!el) {
                el = document.createElement("div");
                el.id = "ashan-global-hover-tooltip";
                el.className = "ashan-hover-tooltip";
                el.setAttribute("role", "tooltip");
                document.body.appendChild(el);
            }
            return el;
        }

        function hideTooltip() {
            const el = document.getElementById("ashan-global-hover-tooltip");
            if (el) {
                el.classList.remove("is-visible");
            }
        }

        function isNodeTruncated(node) {
            if (!node) return false;
            if (node.scrollWidth > node.clientWidth + 1) return true;
            const nested = node.querySelectorAll(".ashan-compact-cell-primary, span, div");
            for (let i = 0; i < nested.length; i += 1) {
                const ch = nested[i];
                if (ch && ch.scrollWidth > ch.clientWidth + 1) return true;
            }
            return false;
        }

        function resolveHeaderLabel(node, sourceNode) {
            const explicit = ((sourceNode && sourceNode.getAttribute("data-tooltip-label")) || node.getAttribute("data-tooltip-label") || "").trim();
            if (explicit) return explicit;
            if (node.tagName !== "TD") return "";
            const table = node.closest("table");
            if (!table || !table.tHead || !table.tHead.rows || !table.tHead.rows.length) return "";
            const headRow = table.tHead.rows[table.tHead.rows.length - 1];
            const th = headRow && headRow.cells ? headRow.cells[node.cellIndex] : null;
            if (!th) return "";
            const titleEl = th.querySelector(".picker-th-title, .ashan-th-title");
            const raw = (titleEl ? titleEl.textContent : th.textContent) || "";
            return raw.replace(/[▲▼↕]/g, "").replace(/\s+/g, " ").trim();
        }

        function resolveTooltipPayload(node) {
            const innerTipNode = node.tagName === "TD" ? node.querySelector("[data-tooltip]") : null;
            const sourceNode = (node.getAttribute("data-tooltip") || node.getAttribute("data-full-text")) ? node : innerTipNode;
            const explicitText = sourceNode
                ? (sourceNode.getAttribute("data-tooltip") || sourceNode.getAttribute("data-full-text") || "").trim()
                : "";
            if (explicitText) {
                if (explicitText === "-" || explicitText === "/") return null;
                const forceShow = sourceNode.getAttribute("data-tooltip-force") === "1";
                if (onlyWhenTruncated && !forceShow && !isNodeTruncated(node) && !isNodeTruncated(sourceNode)) {
                    return null;
                }
                return {
                    text: explicitText,
                    label: resolveHeaderLabel(node, sourceNode),
                };
            }
            if (!autoFromText || node.tagName !== "TD") return null;
            if (node.matches(skipAutoSelector) || node.querySelector("input, select, textarea")) {
                return null;
            }
            if (!isNodeTruncated(node)) return null;
            const cleanText = (node.textContent || "").replace(/\s+/g, " ").trim();
            if (!cleanText || cleanText === "-" || cleanText === "/") return null;
            return {
                text: cleanText,
                label: resolveHeaderLabel(node, null),
            };
        }

        function positionTooltip(tipEl, targetEl) {
            const rect = targetEl.getBoundingClientRect();
            const vw = window.innerWidth || document.documentElement.clientWidth || 1280;
            const vh = window.innerHeight || document.documentElement.clientHeight || 720;
            const tipW = tipEl.offsetWidth || 260;
            const tipH = tipEl.offsetHeight || 80;
            const gap = 8;

            let left = rect.left;
            if (left + tipW > vw - 12) {
                left = vw - tipW - 12;
            }
            if (left < 12) left = 12;

            let top = rect.bottom + gap;
            if (top + tipH > vh - 12) {
                const aboveTop = rect.top - tipH - gap;
                top = aboveTop >= 12 ? aboveTop : Math.max(12, vh - tipH - 12);
            }
            if (top < 12) top = 12;

            tipEl.style.left = `${Math.round(left)}px`;
            tipEl.style.top = `${Math.round(top)}px`;
        }

        function showTooltipForNode(targetNode) {
            const payload = resolveTooltipPayload(targetNode);
            if (!payload || !payload.text) {
                hideTooltip();
                return;
            }
            // Suppress native browser title tooltip so it never overlaps AshanUI tooltip
            if (targetNode.hasAttribute("title") && !targetNode.hasAttribute("data-ashan-suppressed-title")) {
                targetNode.setAttribute("data-ashan-suppressed-title", targetNode.getAttribute("title") || "");
                targetNode.removeAttribute("title");
            }
            const esc = frappe.utils.escape_html;
            const tipEl = ensureTooltipEl();
            const lines = payload.text.split("\n").map((s) => s.trimEnd()).filter(Boolean);
            const hasMoreLine = lines.length > 1 && /^……/.test(lines[lines.length - 1]);
            const footLine = hasMoreLine ? lines.pop() : "";
            const isMultiCol = lines.length >= 13;

            tipEl.classList.toggle("is-multicol", isMultiCol);
            const labelHtml = payload.label ? `<div class="ashan-hover-tooltip-label">${esc(payload.label)}</div>` : "";
            const bodyHtml = isMultiCol
                ? `<div class="ashan-hover-tooltip-body ashan-hover-tooltip-grid">${lines.map((ln) => `<div class="ashan-hover-tooltip-grid-item">${esc(ln)}</div>`).join("")}</div>`
                : `<div class="ashan-hover-tooltip-body">${esc(lines.join("\n"))}</div>`;
            const footHtml = footLine ? `<div class="ashan-hover-tooltip-foot">${esc(footLine)}</div>` : "";

            tipEl.innerHTML = `${labelHtml}${bodyHtml}${footHtml}`;
            tipEl.classList.add("is-visible");
            positionTooltip(tipEl, targetNode);
        }

        $container.off(".ashanTooltip");
        $container.on("mouseenter.ashanTooltip focusin.ashanTooltip", selector, function () {
            showTooltipForNode(this);
        });

        // Standardize help-badge click/keyboard preview & prevent accidental <label> checkbox toggles
        $container.on("click.ashanTooltip", ".ashan-help-badge", function (e) {
            e.preventDefault();
            e.stopPropagation();
            showTooltipForNode(this);
        });
        $container.on("keydown.ashanTooltip", ".ashan-help-badge", function (e) {
            if (e.key === "Enter" || e.key === " ") {
                e.preventDefault();
                e.stopPropagation();
                showTooltipForNode(this);
            }
        });

        $container.on("mouseleave.ashanTooltip focusout.ashanTooltip", selector, hideTooltip);
        $container.on("mousedown.ashanTooltip", function (e) {
            if ($(e.target).closest(".ashan-help-badge").length) return;
            hideTooltip();
        });

        const $scrollTargets = $container.is(scrollSelector)
            ? $container
            : $container.find(scrollSelector);
        $scrollTargets.off(".ashanTooltipScroll").on("scroll.ashanTooltipScroll", hideTooltip);

        if (!AshanUI._hoverTooltipGlobalBound) {
            AshanUI._hoverTooltipGlobalBound = true;
            window.addEventListener("scroll", hideTooltip, true);
            document.addEventListener("keydown", (e) => {
                if (e.key === "Escape") hideTooltip();
            });
        }
    };

    AshanUI.toggleBillFoldingWithRemark = function (opts) {
        opts = opts || {};
        const rrName = String(opts.rrName || "").trim();
        const nextVal = Number(opts.nextVal || 0) ? 1 : 0;
        if (!rrName) return;

        frappe.call({
            method: "frappe.client.set_value",
            type: "POST",
            args: {
                doctype: "Reimbursement Request",
                name: rrName,
                fieldname: {
                    custom_collapse_in_bill: nextVal,
                },
            },
            callback: function (r) {
                if (!r.exc) {
                    if (typeof opts.onSuccess === "function") {
                        opts.onSuccess({
                            collapse_in_bill: nextVal,
                            fold_remark: "",
                        });
                    }
                } else if (typeof opts.onCancel === "function") {
                    opts.onCancel();
                }
            },
            error: function () {
                if (typeof opts.onCancel === "function") opts.onCancel();
            },
        });
    };

    AshanUI.showBillingDetailModal = function (r, opts) {
        opts = opts || {};
        const row = r || {};
        const esc = frappe.utils.escape_html;
        const titleName = row.item_name_full || row.item_name || row.summary || row.item || row.name || "单据明细";
        const pDate = row.posting_date || row.date || "-";
        const spec = row.specification_full || row.specification || "-";
        const vType = row.voucher_type || "";
        const vTypeLabel = row.voucher_type_label || vType || "-";
        const settlementNo = row.settlement_no || (vType === "Reimbursement Request" ? (row.voucher_no || "-") : "-");
        const settlementType = row.settlement_type || "-";
        const pvList = Array.isArray(row.payment_vouchers) && row.payment_vouchers.length
            ? row.payment_vouchers
            : (row.payment_voucher_no && row.payment_voucher_no !== "-"
                ? [{ voucher_type: row.payment_voucher_type || vType, voucher_no: row.payment_voucher_no }]
                : (vType !== "Reimbursement Request" && vType !== "Hardware Summary" && (row.voucher_no || row.reimbursement_no)
                    ? [{ voucher_type: vType, voucher_no: row.voucher_no || row.reimbursement_no }]
                    : []));
        const pvFallback = row.payment_voucher_no_full || row.payment_voucher_no || "-";
        const counterparty = row.counterparty || "-";
        const invNo = row.invoice_no || "-";
        const creator = row.creator || "-";
        const remark = row.remark_full || row.remark || row.note || row.usage || "-";
        const incomeVal = row.income != null ? row.income : row.debit;
        const expenseVal = row.expense != null ? row.expense : (row.credit != null ? row.credit : row.total_amount);
        const isExpense = !(incomeVal != null && Number(incomeVal) > 0);
        const amtHtml = !isExpense
            ? `<span class="ashan-billing-income-val">${AshanUI.formatMoney(incomeVal)} (收入)</span>`
            : `<span class="text-danger font-weight-bold">${AshanUI.formatMoney(expenseVal || 0)} (支出)</span>`;
        const cpUnreg = isExpense && counterparty !== "-" && row.is_registered_supplier === false;
        const cpCls = cpUnreg ? "ashan-billing-counterparty-unregistered" : "";
        const cpNote = cpUnreg ? ` <span class="text-muted">(非供应商名录)</span>` : "";

        const hasSettlementJump = Boolean(settlementNo && settlementNo !== "-");
        const firstPv = pvList[0] || null;
        const canJump = Boolean(hasSettlementJump || (firstPv && firstPv.voucher_no && firstPv.voucher_no !== "-"));
        const dialogCfg = {
            title: `单据明细穿透 · ${titleName}`,
            size: "large",
            static: true,
            fields: [
                { fieldtype: "HTML", fieldname: "detail_html" },
            ],
            secondary_action_label: "关闭",
            secondary_action: function () {
                d.hide();
            },
        };
        if (canJump) {
            dialogCfg.primary_action_label = hasSettlementJump ? "前往查看整算单" : "前往查看系统原始单据";
            dialogCfg.primary_action = function () {
                if (hasSettlementJump) {
                    AshanUI.openBillingVoucher("Reimbursement Request", settlementNo);
                } else if (firstPv) {
                    AshanUI.openBillingVoucher(firstPv.voucher_type || vType, firstPv.voucher_no);
                }
                d.hide();
            };
        }
        const d = new frappe.ui.Dialog(dialogCfg);

        const extraItems = [];
        if (opts.accountLabel) {
            extraItems.push(`<div class="ashan-detail-item"><strong>归属账簿：</strong> ${esc(opts.accountLabel)}</div>`);
        }
        if (opts.showCategory && row.category) {
            extraItems.push(`<div class="ashan-detail-item"><strong>费用科目：</strong> ${esc(row.category)}</div>`);
        }

        const formatQtyText = function (rawQty) {
            if (rawQty == null || rawQty === "") return "";
            const num = Number(rawQty);
            if (!Number.isFinite(num) || num <= 0) return "";
            return Math.abs(num - Math.round(num)) < 1e-6 ? String(Math.round(num)) : num.toFixed(2);
        };
        const isRowFolded = Boolean(row.is_bill_folded);
        const qtyDisplay = isRowFolded ? "" : formatQtyText(row.qty);
        const uomDisplay = isRowFolded ? "" : String(row.uom || "").trim();
        const rateDisplay = (isRowFolded || row.unit_price == null || row.unit_price === "")
            ? ""
            : AshanUI.formatRate(row.unit_price);

        const foldedItems = Array.isArray(row.folded_items) ? row.folded_items : [];
        let foldedSectionHtml = "";
        if (row.is_bill_folded && foldedItems.length) {
            const subRowsHtml = foldedItems.map((it, idx) => {
                const subPvNo = it.payment_voucher_no || "-";
                const subPvType = it.payment_voucher_type || "";
                const subPvHtml = subPvNo && subPvNo !== "-"
                    ? `<button type="button" class="ashan-billing-voucher-link ashan-billing-detail-jump" data-vtype="${esc(subPvType)}" data-vno="${esc(subPvNo)}" title="点击直达付款凭证">${esc(subPvNo)}</button>`
                    : "-";
                const subQty = formatQtyText(it.qty);
                const subUom = String(it.uom || "").trim();
                const subRate = (it.unit_price == null || it.unit_price === "") ? "" : AshanUI.formatRate(it.unit_price);
                return `
                <tr>
                    <td class="ashan-billing-col-center">${idx + 1}</td>
                    <td>${esc(it.item_name || "-")}</td>
                    <td>${esc(it.specification || "-")}</td>
                    <td class="ashan-billing-col-right">${esc(subQty)}</td>
                    <td class="ashan-billing-col-center">${esc(subUom)}</td>
                    <td class="ashan-billing-col-right ashan-money-cell">${esc(subRate)}</td>
                    <td>${esc(it.counterparty || "-")}</td>
                    <td>${esc(it.invoice_no || "-")}</td>
                    <td class="ashan-billing-col-center">${subPvHtml}</td>
                    <td class="ashan-billing-col-right ashan-money-cell">${AshanUI.formatMoney(it.amount || 0)}</td>
                    <td>${esc(it.remark || "-")}</td>
                </tr>
            `;
            }).join("");
            foldedSectionHtml = `
                <div class="ashan-billing-folded-subtable-wrap">
                    <table class="ashan-billing-folded-subtable">
                        <thead>
                            <tr>
                                <th class="ashan-billing-col-center">#</th>
                                <th>原明细项目</th>
                                <th>规格</th>
                                <th class="ashan-billing-col-right">数量</th>
                                <th class="ashan-billing-col-center">单位</th>
                                <th class="ashan-billing-col-right">单价</th>
                                <th>对方公司</th>
                                <th>发票号</th>
                                <th class="ashan-billing-col-center">付款凭证号</th>
                                <th class="ashan-billing-col-right">金额</th>
                                <th>原备注</th>
                            </tr>
                        </thead>
                        <tbody>${subRowsHtml}</tbody>
                    </table>
                </div>
            `;
        }

        const isModalFolded = Boolean(row.is_bill_folded);
        const modalFoldCount = Number(row.folded_item_count || foldedItems.length || 0);
        const canToggleFold = Boolean(
            opts.canToggleBillFolding
            && row.folded_rr_name
            && typeof opts.onToggleBillFolding === "function"
            && (isModalFolded || modalFoldCount > 1)
        );
        const foldBarHtml = canToggleFold ? `
            <div class="ashan-billing-fold-modal-bar">
                <span>${row.is_bill_folded
                    ? `当前整算单已启用<strong>账单折叠</strong>（合并了 ${Number(row.folded_item_count || foldedItems.length || 0)} 条明细，账单项目列展示整算单标题）`
                    : "当前整算单按明细逐行展示，可在账单中折叠为单行整算标题"}</span>
                <div class="ashan-billing-fold-modal-actions">
                    <button type="button" class="btn btn-default btn-xs" id="ashan-billing-modal-fold-btn">
                        ${row.is_bill_folded ? "展开为明细行" : "折叠该整算单明细"}
                    </button>
                </div>
            </div>
        ` : "";

        const settlementNoHtml = hasSettlementJump
            ? `<button type="button" class="ashan-billing-voucher-link ashan-billing-detail-jump" data-vtype="Reimbursement Request" data-vno="${esc(settlementNo)}" title="点击直达整算单">${esc(settlementNo)}</button>`
            : "-";
        const pvLinksHtml = pvList.length
            ? `<span class="ashan-billing-voucher-links">${pvList.map((pv) => `<button type="button" class="ashan-billing-voucher-link ashan-billing-detail-jump" data-vtype="${esc(pv.voucher_type || vType)}" data-vno="${esc(pv.voucher_no)}" title="点击直达付款凭证">${esc(pv.voucher_no)}</button>`).join("")}</span>`
            : esc(pvFallback || "-");

        const detailHtml = `
            <div class="ashan-billing-detail-grid">
                <div class="ashan-detail-item"><strong>记账日期：</strong> ${esc(pDate)}</div>
                <div class="ashan-detail-item"><strong>项目名称：</strong> ${esc(titleName)}</div>
                <div class="ashan-detail-item"><strong>规格型号：</strong> ${esc(spec)}</div>
                <div class="ashan-detail-item"><strong>数量 / 单位：</strong> ${esc(qtyDisplay ? `${qtyDisplay}${uomDisplay ? " " + uomDisplay : ""}` : "-")}</div>
                <div class="ashan-detail-item"><strong>单价：</strong> ${esc(rateDisplay || "-")}</div>
                <div class="ashan-detail-item"><strong>发生金额：</strong> ${amtHtml}</div>
                <div class="ashan-detail-item"><strong>动态结余：</strong> <span class="font-weight-bold">${AshanUI.formatMoney(row.balance || 0)}</span></div>
                <div class="ashan-detail-item"><strong>凭证类型：</strong> ${esc(vTypeLabel)}</div>
                <div class="ashan-detail-item"><strong>整算单号：</strong> ${settlementNoHtml}</div>
                <div class="ashan-detail-item"><strong>整算类型：</strong> ${esc(settlementType)}</div>
                <div class="ashan-detail-item"><strong>付款凭证号：</strong> ${pvLinksHtml}</div>
                <div class="ashan-detail-item"><strong>对方公司：</strong> <span class="${cpCls}">${esc(counterparty)}</span>${cpNote}</div>
                <div class="ashan-detail-item"><strong>发票号码：</strong> ${esc(invNo)}</div>
                <div class="ashan-detail-item"><strong>制单经办：</strong> ${esc(creator)}</div>
                ${extraItems.join("")}
                <div class="ashan-detail-item ashan-col-full"><strong>业务备注：</strong> ${esc(remark)}</div>
            </div>
            ${foldBarHtml}
            ${foldedSectionHtml}
        `;
        d.fields_dict.detail_html.$wrapper.html(detailHtml);
        d.fields_dict.detail_html.$wrapper.find(".ashan-billing-detail-jump").on("click", function () {
            const targetType = $(this).attr("data-vtype") || "";
            const targetNo = $(this).attr("data-vno") || "";
            if (targetNo && targetNo !== "-") {
                AshanUI.openBillingVoucher(targetType, targetNo);
                d.hide();
            }
        });
        if (canToggleFold) {
            d.fields_dict.detail_html.$wrapper.find("#ashan-billing-modal-fold-btn").on("click", function () {
                const $btn = $(this);
                $btn.prop("disabled", true);
                opts.onToggleBillFolding(
                    row.folded_rr_name,
                    row.is_bill_folded ? 0 : 1,
                    function () { d.hide(); },
                    "",
                    function () { $btn.prop("disabled", false); }
                );
            });
        }
        d.show();
    };

    AshanUI.renderBillingLedgerTable = function ($mount, opts) {
        opts = opts || {};
        const rows = opts.rows || [];
        const periodMonth = opts.periodMonth || "";
        const openingBalance = Number(opts.openingBalance || 0);
        const totalIncome = Number(opts.totalIncome || 0);
        const totalExpense = Number(opts.totalExpense || 0);
        const closingBalance = Number(opts.closingBalance != null ? opts.closingBalance : openingBalance + totalIncome - totalExpense);
        const showOpeningRow = opts.showOpeningRow !== false;
        const showBalance = opts.showBalance !== false;
        const recentlyExpandedRrName = String(opts.recentlyExpandedRrName || "").trim();
        const footerLabel = opts.footerLabel || `本期发生与期末结余（共 ${rows.length} 笔）：`;
        const emptyText = opts.emptyText || `当前账期 ${periodMonth} 暂无账单流水记录`;
        const excludedUnlinked = Array.isArray(opts.excludedUnlinkedExpenses) ? opts.excludedUnlinkedExpenses : [];
        const esc = frappe.utils.escape_html;

        let guardBannerHtml = "";
        if (excludedUnlinked.length > 0) {
            const blockedTotal = excludedUnlinked.reduce((acc, item) => acc + Number(item.amount || 0), 0);
            const previewItems = excludedUnlinked.slice(0, 5).map((item) => {
                return `${esc(item.account_name || "-")} ${esc(item.posting_date || "-")} ${esc(item.voucher_no || "-")} (${AshanUI.formatMoney(item.amount || 0)})`;
            }).join("；");
            const moreSuffix = excludedUnlinked.length > 5 ? ` 等共 ${excludedUnlinked.length} 笔` : "";
            guardBannerHtml = `
                <div class="ashan-billing-guard-banner">
                    <div>
                        <span class="ashan-billing-guard-banner-title">⛔ 已拦截 ${excludedUnlinked.length} 笔无整算单支出（合计 ${AshanUI.formatMoney(blockedTotal)}），未计入当前账单明细：</span>
                        <span class="ashan-billing-guard-banner-items">${previewItems}${esc(moreSuffix)}</span>
                    </div>
                </div>
            `;
        }

        const formatQtyText = function (rawQty) {
            if (rawQty == null || rawQty === "") return "";
            const num = Number(rawQty);
            if (!Number.isFinite(num) || num <= 0) return "";
            return Math.abs(num - Math.round(num)) < 1e-6 ? String(Math.round(num)) : num.toFixed(2);
        };

        let html = `
            ${guardBannerHtml}
            <div class="ashan-billing-table-scroll">
                <table class="ashan-billing-table">
                    <colgroup>
                        <col class="ashan-billing-col-seq">
                        <col class="ashan-billing-col-date">
                        <col class="ashan-billing-col-item">
                        <col class="ashan-billing-col-spec">
                        <col class="ashan-billing-col-qty">
                        <col class="ashan-billing-col-uom">
                        <col class="ashan-billing-col-rate">
                        <col class="ashan-billing-col-money">
                        <col class="ashan-billing-col-money">
                        <col class="ashan-billing-col-balance">
                        <col class="ashan-billing-col-remark">
                        <col class="ashan-billing-col-vtype">
                        <col class="ashan-billing-col-sno">
                        <col class="ashan-billing-col-stype">
                        <col class="ashan-billing-col-pvno">
                        <col class="ashan-billing-col-counterparty">
                        <col class="ashan-billing-col-inv">
                        <col class="ashan-billing-col-creator">
                    </colgroup>
                    <thead>
                        <tr>
                            <th class="ashan-billing-col-center ashan-billing-col-seq">序号</th>
                            <th class="ashan-billing-col-center ashan-billing-col-date">记账日期</th>
                            <th class="ashan-billing-col-left ashan-billing-col-item">项目</th>
                            <th class="ashan-billing-col-left ashan-billing-col-spec">规格</th>
                            <th class="ashan-billing-col-right ashan-billing-col-qty">数量</th>
                            <th class="ashan-billing-col-center ashan-billing-col-uom">单位</th>
                            <th class="ashan-billing-col-right ashan-billing-col-rate">单价</th>
                            <th class="ashan-billing-col-right ashan-billing-col-money">收入</th>
                            <th class="ashan-billing-col-right ashan-billing-col-money">支出</th>
                            <th class="ashan-billing-col-right ashan-billing-col-balance">结余</th>
                            <th class="ashan-billing-col-left ashan-billing-col-remark">备注</th>
                            <th class="ashan-billing-col-center ashan-billing-col-vtype">凭证类型</th>
                            <th class="ashan-billing-col-center ashan-billing-col-sno">整算单号</th>
                            <th class="ashan-billing-col-center ashan-billing-col-stype">整算类型</th>
                            <th class="ashan-billing-col-center ashan-billing-col-pvno">付款凭证号</th>
                            <th class="ashan-billing-col-left ashan-billing-col-counterparty">对方公司</th>
                            <th class="ashan-billing-col-center ashan-billing-col-inv">发票号</th>
                            <th class="ashan-billing-col-center ashan-billing-col-creator">制单人</th>
                        </tr>
                    </thead>
                    <tbody>`;

        const openingDate = opts.openingDate || (periodMonth ? `${String(periodMonth).slice(0, 7)}-01` : "");
        if (showOpeningRow) {
            html += `
                        <tr class="ashan-billing-opening-row">
                            <td class="ashan-billing-col-center">0</td>
                            <td class="ashan-billing-col-center">${esc(openingDate)}</td>
                            <td class="ashan-billing-col-left"><strong>上期结转 (期初余额)</strong></td>
                            <td class="ashan-billing-col-left">-</td>
                            <td class="ashan-billing-col-right"></td>
                            <td class="ashan-billing-col-center"></td>
                            <td class="ashan-billing-col-right"></td>
                            <td class="ashan-billing-col-right">-</td>
                            <td class="ashan-billing-col-right">-</td>
                            <td class="ashan-billing-col-right ashan-money-cell font-weight-bold ${openingBalance < 0 ? "text-danger" : ""}">${AshanUI.formatMoney(openingBalance)}</td>
                            <td class="ashan-billing-col-left">-</td>
                            <td class="ashan-billing-col-center">期初结转</td>
                            <td class="ashan-billing-col-center">-</td>
                            <td class="ashan-billing-col-center">-</td>
                            <td class="ashan-billing-col-center">-</td>
                            <td class="ashan-billing-col-left">-</td>
                            <td class="ashan-billing-col-center">-</td>
                            <td class="ashan-billing-col-center">系统结转</td>
                        </tr>`;
        }

        if (rows.length === 0) {
            html += `<tr><td colspan="18" class="text-center text-muted p-4">${esc(emptyText)}</td></tr>`;
        } else {
            rows.forEach((r, idx) => {
                const seq = r.seq != null ? r.seq : idx + 1;
                const pDate = r.posting_date || r.date || "";
                const itemName = r.item_name || r.summary || r.item || "-";
                const itemFull = r.item_name_full || itemName;
                const spec = r.specification || "-";
                const specFull = r.specification_full || spec;
                const isFolded = Boolean(r.is_bill_folded);
                const qtyCell = isFolded ? "" : formatQtyText(r.qty);
                const uomCell = isFolded ? "" : String(r.uom || "").trim();
                const rateCell = (isFolded || r.unit_price == null || r.unit_price === "" || Number(r.unit_price) <= 0)
                    ? ""
                    : AshanUI.formatRate(r.unit_price);
                const incomeNum = r.income != null ? r.income : r.debit;
                const expenseNum = r.expense != null ? r.expense : r.credit;
                const isExpense = !(incomeNum != null && Number(incomeNum) > 0);
                const incomeCell = !isExpense
                    ? AshanUI.formatMoney(incomeNum)
                    : "-";
                const expenseCell = expenseNum != null && Number(expenseNum) > 0
                    ? AshanUI.formatMoney(expenseNum)
                    : "-";
                const balNum = r.balance != null ? Number(r.balance) : null;
                const balCell = showBalance && balNum != null ? AshanUI.formatMoney(balNum) : "-";
                const balNegCls = showBalance && balNum != null && balNum < 0 ? "text-danger" : "";
                const remark = r.remark || r.note || r.usage || "-";
                const remarkFull = r.remark_full || remark;
                const vTypeLabel = r.voucher_type_label || r.voucher_type || "-";
                const settlementNo = r.settlement_no || (r.voucher_type === "Reimbursement Request" ? (r.voucher_no || "-") : "-");
                const settlementType = r.settlement_type || "-";
                const pvList = Array.isArray(r.payment_vouchers) ? r.payment_vouchers : [];
                const pvNo = r.payment_voucher_no || (r.voucher_type !== "Reimbursement Request" && r.voucher_type !== "Hardware Summary" ? (r.voucher_no || "-") : "-");
                const pvFull = r.payment_voucher_no_full || pvNo;
                const firstPv = pvList[0] || null;
                const pvTargetNo = (firstPv && firstPv.voucher_no) || (pvNo && pvNo !== "-" ? pvNo : "");
                const pvTargetType = (firstPv && firstPv.voucher_type) || r.payment_voucher_type || r.voucher_type || "";
                const counterparty = r.counterparty || "-";
                const cpUnreg = isExpense && counterparty !== "-" && r.is_registered_supplier === false;
                const cpCls = cpUnreg ? "ashan-billing-counterparty-unregistered" : "";
                const invNo = r.invoice_no || "-";
                const creator = r.creator || "-";

                const sNoHtml = settlementNo && settlementNo !== "-"
                    ? `<button type="button" class="ashan-billing-voucher-link" data-vtype="Reimbursement Request" data-vno="${esc(settlementNo)}" title="点击直达整算单">${esc(settlementNo)}</button>`
                    : "-";
                const pvNoHtml = pvNo && pvNo !== "-" && pvTargetNo
                    ? `<button type="button" class="ashan-billing-voucher-link" data-vtype="${esc(pvTargetType)}" data-vno="${esc(pvTargetNo)}" title="点击直达付款凭证">${esc(pvNo)}</button>`
                    : esc(pvNo || "-");
                const pvForce = pvFull && pvFull !== pvNo ? ' data-tooltip-force="1"' : "";
                const invHtml = invNo === "无票"
                    ? `<span class="ashan-billing-no-inv-text">无票</span>`
                    : esc(invNo);
                const isJustExpanded = Boolean(
                    recentlyExpandedRrName
                    && !isFolded
                    && r.folded_rr_name === recentlyExpandedRrName
                );
                const prevRow = idx > 0 ? rows[idx - 1] : null;
                const isFirstJustExpanded = Boolean(
                    isJustExpanded
                    && !(prevRow && !prevRow.is_bill_folded && prevRow.folded_rr_name === recentlyExpandedRrName)
                );
                const rowClasses = ["ashan-billing-row-clickable"];
                if (r.is_highlight || itemName === "五金一批") {
                    rowClasses.push("ashan-billing-row-highlight");
                }
                if (isJustExpanded) {
                    rowClasses.push("ashan-billing-row-just-expanded");
                }
                const rowCls = rowClasses.join(" ");

                const foldedCount = Number(r.folded_item_count || (Array.isArray(r.folded_items) ? r.folded_items.length : 0) || 0);
                const itemTooltip = isFolded
                    ? `${itemFull}（已折叠，共 ${foldedCount} 项明细）`
                    : itemFull;
                const itemForce = (itemFull !== itemName || isFolded) ? ' data-tooltip-force="1"' : "";
                const specForce = specFull !== spec ? ' data-tooltip-force="1"' : "";
                const canToggleInline = Boolean(
                    r.folded_rr_name
                    && opts.canToggleBillFolding
                    && typeof opts.onToggleBillFolding === "function"
                    && (isFolded || foldedCount > 1)
                );
                const toggleBtnText = isFolded ? "展开" : "折叠";
                const toggleBtnTitle = isFolded ? "展开为原始明细行" : "折叠该整算单明细";
                const expandedBadgeHtml = isFirstJustExpanded
                    ? `<span class="ashan-billing-expanded-badge" title="刚刚从折叠行展开">刚展开</span>`
                    : "";
                const itemCellHtml = (canToggleInline || expandedBadgeHtml)
                    ? `<div class="ashan-billing-item-wrap"><strong class="ashan-billing-item-title">${esc(itemName)}</strong>${expandedBadgeHtml}${canToggleInline ? `<button type="button" class="ashan-billing-fold-toggle-btn" data-idx="${idx}" data-next="${isFolded ? 0 : 1}" title="${toggleBtnTitle}">${toggleBtnText}</button>` : ""}</div>`
                    : `<strong>${esc(itemName)}</strong>`;

                html += `
                    <tr class="${rowCls}" data-idx="${idx}">
                        <td class="ashan-billing-col-center">${seq}</td>
                        <td class="ashan-billing-col-center">${esc(pDate)}</td>
                        <td class="ashan-billing-col-left" data-tooltip="${esc(itemTooltip)}" data-tooltip-label="项目"${itemForce}>${itemCellHtml}</td>
                        <td class="ashan-billing-col-left" data-tooltip="${esc(specFull)}" data-tooltip-label="规格"${specForce}>${esc(spec)}</td>
                        <td class="ashan-billing-col-right">${esc(qtyCell)}</td>
                        <td class="ashan-billing-col-center">${esc(uomCell)}</td>
                        <td class="ashan-billing-col-right ashan-money-cell">${esc(rateCell)}</td>
                        <td class="ashan-billing-col-right ashan-money-cell ${incomeCell !== "-" ? "ashan-billing-income-val" : ""}">${incomeCell}</td>
                        <td class="ashan-billing-col-right ashan-money-cell ${expenseCell !== "-" ? "ashan-billing-expense-val" : ""}">${expenseCell}</td>
                        <td class="ashan-billing-col-right ashan-money-cell font-weight-bold ${balNegCls}">${balCell}</td>
                        <td class="ashan-billing-col-left" data-tooltip="${esc(remarkFull)}" data-tooltip-label="备注">${esc(remark)}</td>
                        <td class="ashan-billing-col-center">${esc(vTypeLabel)}</td>
                        <td class="ashan-billing-col-center" data-tooltip="${esc(settlementNo)}" data-tooltip-label="整算单号">${sNoHtml}</td>
                        <td class="ashan-billing-col-center">${esc(settlementType)}</td>
                        <td class="ashan-billing-col-center" data-tooltip="${esc(pvFull)}" data-tooltip-label="付款凭证号"${pvForce}>${pvNoHtml}</td>
                        <td class="ashan-billing-col-left ${cpCls}" data-tooltip="${esc(counterparty)}" data-tooltip-label="对方公司">${esc(counterparty)}</td>
                        <td class="ashan-billing-col-center" data-tooltip="${esc(invNo)}" data-tooltip-label="发票号">${invHtml}</td>
                        <td class="ashan-billing-col-center">${esc(creator)}</td>
                    </tr>
                `;
            });
        }

        const footerClosingCell = showBalance ? AshanUI.formatMoney(closingBalance) : "-";
        const footerClosingCls = showBalance ? (closingBalance < 0 ? "text-danger" : "ashan-billing-closing-val") : "";

        html += `
                    </tbody>
                    <tfoot>
                        <tr>
                            <td colspan="7" class="ashan-billing-col-right">${esc(footerLabel)}</td>
                            <td class="ashan-billing-col-right ashan-money-cell ashan-billing-income-val">${totalIncome > 0 ? AshanUI.formatMoney(totalIncome) : "-"}</td>
                            <td class="ashan-billing-col-right ashan-money-cell">${AshanUI.formatMoney(totalExpense)}</td>
                            <td class="ashan-billing-col-right ashan-money-cell ${footerClosingCls}">${footerClosingCell}</td>
                            <td colspan="8"></td>
                        </tr>
                    </tfoot>
                </table>
            </div>
        `;

        $mount.html(html);
        AshanUI.bindHoverTooltip($mount);

        $mount.find(".ashan-billing-fold-toggle-btn").on("click", function (e) {
            e.stopPropagation();
            const $btn = $(this);
            const idx = Number($btn.data("idx"));
            const nextVal = Number($btn.data("next"));
            const row = rows[idx];
            if (row && row.folded_rr_name && typeof opts.onToggleBillFolding === "function") {
                $btn.prop("disabled", true);
                opts.onToggleBillFolding(
                    row.folded_rr_name,
                    nextVal ? 1 : 0,
                    function () { $btn.prop("disabled", false); },
                    row.fold_remark || "",
                    function () { $btn.prop("disabled", false); }
                );
            }
        });

        $mount.find(".ashan-billing-voucher-link").on("click", function (e) {
            e.stopPropagation();
            const $link = $(this);
            const targetType = $link.attr("data-vtype") || "";
            const targetNo = $link.attr("data-vno") || "";
            if (targetNo && targetNo !== "-") {
                AshanUI.openBillingVoucher(targetType, targetNo);
            }
        });

        $mount.find(".ashan-billing-row-clickable").on("click", function () {
            const idx = Number($(this).data("idx"));
            const row = rows[idx];
            if (row && typeof opts.onRowClick === "function") {
                opts.onRowClick(row);
            }
        });
    };

    /* =========================================================================
       Shared Modal: 账单资金互转 / 外部收入录单（祺富与吉众双工作台共用）
       ========================================================================= */
    AshanUI.showBillingTransferIncomeModal = function (opts) {
        opts = opts || {};
        const companyLabel = opts.companyLabel || "账单";
        const accounts = Array.isArray(opts.accounts) ? opts.accounts : [];
        const incomeContraAccounts = Array.isArray(opts.incomeContraAccounts) ? opts.incomeContraAccounts : [];
        const endpoint = String(opts.endpoint || "").trim();
        if (!endpoint) {
            frappe.msgprint("未配置记账提交接口。");
            return;
        }
        if (!accounts.length) {
            frappe.msgprint("未找到当前公司启用的现金或银行账户，请先在科目表中配置。");
            return;
        }

        const esc = frappe.utils.escape_html;
        const accountOptions = accounts.map(a => ({
            label: `${a.account_name}（${a.account_type === "Bank" ? "银行" : "现金"}）`,
            value: a.account,
        }));
        const contraMap = {};
        const contraOptions = incomeContraAccounts.map(c => {
            contraMap[c.account] = c;
            return { label: c.account_name || c.account, value: c.account };
        });

        const preferredAcc = opts.activeAccount && accounts.some(a => a.account === opts.activeAccount)
            ? opts.activeAccount
            : accountOptions[0].value;
        const altAccObj = accountOptions.find(a => a.value !== preferredAcc) || accountOptions[0];
        const defaultContra = contraOptions.length ? contraOptions[0].value : "";
        const defaultDate = (window.AshanUI && typeof window.AshanUI.getWorkDate === "function")
            ? window.AshanUI.getWorkDate()
            : ((window.AshanWorkContext && typeof window.AshanWorkContext.getWorkDate === "function" && window.AshanWorkContext.getWorkDate()) || frappe.datetime.now_date());

        let currentMode = "internal_transfer";

        const d = new frappe.ui.Dialog({
            title: `${companyLabel} · 资金互转 / 收入`,
            static: true,
            secondary_action_label: "取消",
            secondary_action: function () {
                d.hide();
            },
            fields: [
                { fieldtype: "HTML", fieldname: "mode_switch_html" },
                { label: "记账日期", fieldname: "posting_date", fieldtype: "Date", default: defaultDate, reqd: 1 },
                { label: "转出账户", fieldname: "paid_from_account", fieldtype: "Select", options: accountOptions, default: preferredAcc, reqd: 1 },
                { label: "转入账户", fieldname: "paid_to_account", fieldtype: "Select", options: accountOptions, default: altAccObj.value, reqd: 1 },
                { label: "收款账户", fieldname: "income_to_account", fieldtype: "Select", options: accountOptions, default: preferredAcc },
                { label: "收入来源科目", fieldname: "contra_account", fieldtype: "Select", options: contraOptions, default: defaultContra },
                { label: "客户名称", fieldname: "party", fieldtype: "Link", options: "Customer" },
                { label: "项目名称", fieldname: "item_name", fieldtype: "Data", reqd: 1, description: "纯金额凭证（不录数量、规格、单价，不生成整算单）" },
                { label: "金额 (元)", fieldname: "amount", fieldtype: "Currency", reqd: 1 },
                { label: "业务备注", fieldname: "remarks", fieldtype: "Small Text" },
            ],
            primary_action_label: "提交并过账生效",
            primary_action: function (values) {
                const itemName = String(values.item_name || "").trim();
                const amt = Number(values.amount || 0);
                if (!itemName) {
                    frappe.msgprint("请填写项目名称。");
                    return;
                }
                if (!Number.isFinite(amt) || amt <= 0) {
                    frappe.msgprint("金额必须大于 0。");
                    return;
                }

                const args = {
                    entry_mode: currentMode,
                    posting_date: values.posting_date,
                    item_name: itemName,
                    amount: amt,
                    remarks: values.remarks || "",
                };

                if (currentMode === "internal_transfer") {
                    if (!values.paid_from_account || !values.paid_to_account) {
                        frappe.msgprint("请选择转出账户和转入账户。");
                        return;
                    }
                    if (values.paid_from_account === values.paid_to_account) {
                        frappe.msgprint("转出账户与转入账户不能相同。");
                        return;
                    }
                    args.paid_from_account = values.paid_from_account;
                    args.paid_to_account = values.paid_to_account;
                } else {
                    if (!values.income_to_account || !values.contra_account) {
                        frappe.msgprint("请选择收款账户与收入来源科目。");
                        return;
                    }
                    const contraMeta = contraMap[values.contra_account] || {};
                    if (contraMeta.account_type === "Receivable" && !String(values.party || "").trim()) {
                        frappe.msgprint("所选收入来源科目为应收账款，请选择客户名称。");
                        return;
                    }
                    args.paid_to_account = values.income_to_account;
                    args.contra_account = values.contra_account;
                    args.party = values.party || "";
                }

                frappe.call({
                    method: endpoint,
                    args: args,
                    freeze: true,
                    freeze_message: "正在过账会计总账...",
                    callback: function (r) {
                        if (r.message && r.message.status === "ok") {
                            frappe.show_alert({ message: r.message.message, indicator: "green" });
                            d.hide();
                            if (typeof opts.onSuccess === "function") {
                                opts.onSuccess(r.message, currentMode);
                            }
                        }
                    },
                });
            },
        });

        function applyModeState() {
            const isTransfer = currentMode === "internal_transfer";
            if (!isTransfer) {
                d.set_df_property("income_to_account", "options", accountOptions);
                d.set_df_property("contra_account", "options", contraOptions);
                if (!d.get_value("income_to_account") && preferredAcc) {
                    d.set_value("income_to_account", preferredAcc);
                }
                if (!d.get_value("contra_account") && defaultContra) {
                    d.set_value("contra_account", defaultContra);
                }
            }
            const contraVal = d.get_value("contra_account") || defaultContra;
            const contraMeta = contraMap[contraVal] || {};
            const needCustomer = !isTransfer && contraMeta.account_type === "Receivable";

            d.set_df_property("paid_from_account", "hidden", isTransfer ? 0 : 1);
            d.set_df_property("paid_from_account", "reqd", isTransfer ? 1 : 0);
            d.set_df_property("paid_to_account", "hidden", isTransfer ? 0 : 1);
            d.set_df_property("paid_to_account", "reqd", isTransfer ? 1 : 0);

            d.set_df_property("income_to_account", "hidden", isTransfer ? 1 : 0);
            d.set_df_property("income_to_account", "reqd", isTransfer ? 0 : 1);
            d.set_df_property("contra_account", "hidden", isTransfer ? 1 : 0);
            d.set_df_property("contra_account", "reqd", isTransfer ? 0 : 1);
            d.set_df_property("party", "hidden", needCustomer ? 0 : 1);
            d.set_df_property("party", "reqd", needCustomer ? 1 : 0);
            if (!needCustomer && d.get_value("party")) {
                d.set_value("party", "");
            }

            const hintText = isTransfer
                ? "同公司银行/现金账簿间内部调拨（转出记支出、转入记收入）"
                : "外部款项入账（借记银行/现金收款账户，贷记真实收入/应收/借款科目）";
            const $wrap = d.fields_dict.mode_switch_html.$wrapper;
            $wrap.find(".ashan-segment-btn").each(function () {
                const $btn = $(this);
                $btn.toggleClass("active", $btn.data("mode") === currentMode);
            });
            $wrap.find(".ashan-billing-transfer-mode-hint").text(hintText);
        }

        const switchHtml = `
            <div class="ashan-billing-transfer-switch-bar">
                <div class="ashan-segmented-control" role="tablist" aria-label="录单模式切换">
                    <button type="button" class="ashan-segment-btn active" data-mode="internal_transfer">内部互转</button>
                    <button type="button" class="ashan-segment-btn" data-mode="external_income">外部收入</button>
                </div>
                <span class="ashan-billing-transfer-mode-hint">${esc("同公司银行/现金账簿间内部调拨（转出记支出、转入记收入）")}</span>
            </div>
        `;
        d.fields_dict.mode_switch_html.$wrapper.html(switchHtml);
        d.fields_dict.mode_switch_html.$wrapper.on("click", ".ashan-segment-btn", function () {
            const nextMode = $(this).data("mode");
            if (nextMode && nextMode !== currentMode) {
                currentMode = nextMode;
                applyModeState();
            }
        });
        if (d.fields_dict.contra_account && d.fields_dict.contra_account.$input) {
            d.fields_dict.contra_account.$input.on("change", function () {
                applyModeState();
            });
        }

        d.show();
        applyModeState();
    };

    /* =========================================================================
       AshanUI Singleton Wide Right Slide-Over Workspace Drawer (Issue #35)
       ========================================================================= */
    AshanUI.workspaceDrawer = (function () {
        let dom = null;
        let currentOpts = {};
        let currentSeq = 0;
        let escBound = false;

        function ensureDom() {
            if (dom && document.body.contains(dom.$drawer[0])) {
                return dom;
            }
            $("#ashan-ws-drawer-backdrop, #ashan-ws-drawer").remove();

            const $backdrop = $('<div class="ashan-ws-drawer-backdrop" id="ashan-ws-drawer-backdrop"></div>');
            const $drawer = $(`
                <aside class="ashan-ws-drawer" id="ashan-ws-drawer" role="dialog" aria-modal="true" aria-labelledby="ashan-ws-drawer-title">
                    <div class="ashan-ws-drawer-header">
                        <div class="ashan-ws-drawer-header-left">
                            <h3 class="ashan-ws-drawer-title" id="ashan-ws-drawer-title">单据工作区</h3>
                            <span class="ashan-ws-drawer-badges" id="ashan-ws-drawer-badges"></span>
                            <span class="ashan-ws-drawer-subtitle" id="ashan-ws-drawer-subtitle"></span>
                        </div>
                        <div class="ashan-ws-drawer-header-right">
                            <div class="ashan-ws-drawer-header-actions" id="ashan-ws-drawer-header-actions"></div>
                            <button type="button" class="ashan-ws-drawer-close-btn" id="ashan-ws-drawer-close-btn" title="关闭面板 (Esc)">✕</button>
                        </div>
                    </div>
                    <div class="ashan-ws-drawer-body" id="ashan-ws-drawer-body"></div>
                    <div class="ashan-ws-drawer-footer ashan-hidden" id="ashan-ws-drawer-footer">
                        <div class="ashan-ws-drawer-footer-left" id="ashan-ws-drawer-footer-left"></div>
                        <div class="ashan-ws-drawer-footer-right" id="ashan-ws-drawer-footer-right"></div>
                    </div>
                </aside>
            `);

            $("body").append($backdrop).append($drawer);

            $backdrop.on("click", function () {
                if (currentOpts && currentOpts.static) return;
                AshanUI.workspaceDrawer.close();
            });
            $drawer.on("click", "#ashan-ws-drawer-close-btn", function () {
                AshanUI.workspaceDrawer.close();
            });

            if (!escBound) {
                escBound = true;
                $(document).on("keydown.ashanWsDrawer", function (e) {
                    if (e.key !== "Escape" || !AshanUI.workspaceDrawer.isOpen()) return;
                    if ($("#ashan-reim-print-preview-overlay, #ashan-schema-print-preview-overlay").length) return;
                    if (document.querySelector(".modal.in, .modal.show")) return;
                    if (document.querySelector(".ashan-suggest-dropdown.is-open, .picker-suggest-dropdown.is-open")) return;
                    const $audit = dom && dom.$drawer ? dom.$drawer.find("#picker-audit-drawer.is-open") : $();
                    if ($audit.length) {
                        AshanUI.workspaceDrawer.closeAudit();
                        return;
                    }
                    if (currentOpts && currentOpts.disableEsc) return;
                    AshanUI.workspaceDrawer.close();
                });
            }

            dom = {
                $backdrop,
                $drawer,
                $title: $drawer.find("#ashan-ws-drawer-title"),
                $badges: $drawer.find("#ashan-ws-drawer-badges"),
                $subtitle: $drawer.find("#ashan-ws-drawer-subtitle"),
                $headerActions: $drawer.find("#ashan-ws-drawer-header-actions"),
                $closeBtn: $drawer.find("#ashan-ws-drawer-close-btn"),
                $body: $drawer.find("#ashan-ws-drawer-body"),
                $footer: $drawer.find("#ashan-ws-drawer-footer"),
                $footerLeft: $drawer.find("#ashan-ws-drawer-footer-left"),
                $footerRight: $drawer.find("#ashan-ws-drawer-footer-right"),
            };
            AshanUI.bindHoverTooltip(dom.$drawer);
            return dom;
        }

        function buildSkeletonHtml(hint) {
            const label = frappe.utils.escape_html(hint || "正在加载单据数据...");
            return `
                <div class="ashan-ws-skeleton">
                    <div class="ashan-ws-skeleton-card">
                        <div class="ashan-ws-skeleton-line-lg"></div>
                        <div class="ashan-ws-skeleton-grid">
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                        </div>
                    </div>
                    <div class="ashan-ws-skeleton-table">
                        <div class="ashan-ws-skeleton-row ashan-ws-skeleton-row-head">
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                        </div>
                        <div class="ashan-ws-skeleton-row">
                            <div class="ashan-ws-skeleton-line-sm"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line-sm"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                        </div>
                        <div class="ashan-ws-skeleton-row">
                            <div class="ashan-ws-skeleton-line-sm"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line-sm"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                            <div class="ashan-ws-skeleton-line"></div>
                        </div>
                    </div>
                    <div class="ashan-ws-skeleton-hint">${label}</div>
                </div>
            `;
        }

        function applyContent(d, opts, isPartial) {
            if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "title")) {
                d.$title.text(opts.title || "单据工作区");
            }
            if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "badgesHtml")) {
                d.$badges.html(opts.badgesHtml || "");
            }
            if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "subtitle")) {
                d.$subtitle.text(opts.subtitle || "");
            }
            if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "headerActionsHtml")) {
                d.$headerActions.html(opts.headerActionsHtml || "");
            }
            if (Object.prototype.hasOwnProperty.call(opts, "size") || !isPartial) {
                d.$drawer.removeClass("ashan-ws-drawer-medium ashan-ws-drawer-xl");
                if (opts.size === "medium") d.$drawer.addClass("ashan-ws-drawer-medium");
                else if (opts.size === "xl") d.$drawer.addClass("ashan-ws-drawer-xl");
            }

            if (opts.loading) {
                d.$body.html(buildSkeletonHtml(opts.loadingHint));
            } else if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "bodyHtml")) {
                d.$body.empty();
                if (opts.bodyHtml instanceof HTMLElement || (window.jQuery && opts.bodyHtml instanceof window.jQuery)) {
                    d.$body.append(opts.bodyHtml);
                } else if (opts.bodyHtml) {
                    d.$body.html(opts.bodyHtml);
                }
            }

            if (!isPartial || Object.prototype.hasOwnProperty.call(opts, "footerLeftHtml") || Object.prototype.hasOwnProperty.call(opts, "footerRightHtml") || Object.prototype.hasOwnProperty.call(opts, "hideFooter")) {
                const fl = opts.footerLeftHtml || "";
                const fr = opts.footerRightHtml || "";
                d.$footerLeft.html(fl);
                d.$footerRight.html(fr);
                if (opts.hideFooter || (!fl && !fr)) {
                    d.$footer.addClass("ashan-hidden");
                } else {
                    d.$footer.removeClass("ashan-hidden");
                }
            }
        }

        function clearAuditDom(d) {
            if (!d) return;
            d.$drawer.children("#picker-audit-drawer-overlay, #picker-audit-drawer").remove();
        }

        return {
            nextSeq() {
                currentSeq += 1;
                return currentSeq;
            },
            isCurrentSeq(seq) {
                return seq === currentSeq;
            },
            getSeq() {
                return currentSeq;
            },
            buildSkeletonHtml,
            open(opts) {
                const d = ensureDom();
                const seq = this.nextSeq();
                currentOpts = opts || {};
                d.$drawer.off(".wsContent");
                clearAuditDom(d);
                applyContent(d, currentOpts, false);
                d.$body.scrollTop(0);
                d.$backdrop.addClass("is-open");
                d.$drawer.addClass("is-open");
                if (typeof window.AshanUI._reconcileModalLayers === "function") {
                    window.AshanUI._reconcileModalLayers();
                }
                return { $drawer: d.$drawer, $body: d.$body, $footer: d.$footer, seq };
            },
            update(opts) {
                const d = ensureDom();
                const seq = (opts && opts.bumpSeq) ? this.nextSeq() : currentSeq;
                currentOpts = Object.assign({}, currentOpts, opts || {});
                d.$drawer.off(".wsContent");
                clearAuditDom(d);
                applyContent(d, opts || {}, true);
                if (!opts || opts.resetScroll !== false) {
                    d.$body.scrollTop(0);
                }
                d.$backdrop.addClass("is-open");
                d.$drawer.addClass("is-open");
                if (typeof window.AshanUI._reconcileModalLayers === "function") {
                    window.AshanUI._reconcileModalLayers();
                }
                return { $drawer: d.$drawer, $body: d.$body, $footer: d.$footer, seq };
            },
            mountAuditDrawer($overlay, $auditDrawer) {
                const d = ensureDom();
                clearAuditDom(d);
                if ($overlay && $overlay.length) d.$drawer.append($overlay);
                if ($auditDrawer && $auditDrawer.length) d.$drawer.append($auditDrawer);
            },
            openAudit() {
                const d = ensureDom();
                d.$drawer.find("#picker-audit-drawer-overlay").addClass("is-active");
                d.$drawer.find("#picker-audit-drawer").addClass("is-open");
            },
            closeAudit() {
                const d = ensureDom();
                d.$drawer.find("#picker-audit-drawer-overlay").removeClass("is-active");
                d.$drawer.find("#picker-audit-drawer").removeClass("is-open");
            },
            async loadAuditTimeline(doctype, name, $scope) {
                const d = ensureDom();
                const $target = $scope && $scope.length ? $scope : d.$drawer;
                const $stream = $target.find("#picker-audit-timeline-stream");
                const $count = $target.find("#picker-audit-drawer-count");
                if (!$stream.length) return;
                $stream.html('<div class="picker-audit-loading-hint">正在读取单据审计流转日志...</div>');
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.get_document_audit_timeline",
                        args: { doctype: doctype, name: name },
                    });
                    const events = (r && r.message && r.message.timeline) || [];
                    $count.text(`${events.length} 条`);
                    if (!events.length) {
                        $stream.html('<div class="picker-audit-empty-hint">暂无该单据的操作履历</div>');
                        return;
                    }
                    const typeBadgeMap = {
                        create: { label: "创建草稿", badgeCls: "badge-act-create", dotCls: "node-dot-create" },
                        submit: { label: "审核生效", badgeCls: "badge-act-submit", dotCls: "node-dot-submit" },
                        edit: { label: "单据修改", badgeCls: "badge-act-edit", dotCls: "node-dot-edit" },
                        cancel: { label: "冲销撤单", badgeCls: "badge-act-cancel", dotCls: "node-dot-cancel" },
                        comment: { label: "操作备注", badgeCls: "badge-act-comment", dotCls: "node-dot-comment" },
                    };
                    const streamHtml = events.map((ev) => {
                        const conf = typeBadgeMap[ev.node_type] || {
                            label: ev.action || "系统操作",
                            badgeCls: "badge-act-comment",
                            dotCls: "node-dot-comment",
                        };
                        return `
                            <div class="picker-audit-timeline-item">
                                <div class="picker-audit-timeline-node-dot ${conf.dotCls}"></div>
                                <div class="picker-audit-timeline-time-row">
                                    <span class="picker-audit-action-badge ${conf.badgeCls}">${frappe.utils.escape_html(conf.label)}</span>
                                    <span class="picker-audit-timeline-time">${frappe.utils.escape_html(ev.timestamp || "-")}</span>
                                </div>
                                <div class="picker-audit-timeline-user">${frappe.utils.escape_html(ev.user_fullname || ev.user || "-")}</div>
                                ${ev.summary ? `<div class="picker-audit-timeline-summary">${frappe.utils.escape_html(ev.summary)}</div>` : ""}
                            </div>
                        `;
                    }).join("");
                    $stream.html(streamHtml);
                } catch (e) {
                    $stream.html('<div class="picker-audit-empty-hint text-danger">读取履历失败</div>');
                    console.error("loadAuditTimeline error:", e);
                }
            },
            close() {
                if (!dom) return;
                currentSeq += 1;
                const onCloseCb = currentOpts && typeof currentOpts.onClose === "function" ? currentOpts.onClose : null;
                currentOpts = {};
                dom.$drawer.off(".wsContent");
                dom.$drawer.removeClass("ashan-dialog-abgs picker-create-mr-modal picker-doc-detail-modal");
                clearAuditDom(dom);
                dom.$backdrop.removeClass("is-open");
                dom.$drawer.removeClass("is-open");
                if (onCloseCb) {
                    try {
                        onCloseCb();
                    } catch (err) {
                        console.error("workspaceDrawer onClose error:", err);
                    }
                }
            },
            isOpen() {
                return Boolean(dom && dom.$drawer && dom.$drawer.hasClass("is-open"));
            },
            getDrawerEl() {
                return ensureDom().$drawer;
            },
            getBodyEl() {
                return ensureDom().$body;
            },
            getFooterEl() {
                return ensureDom().$footer;
            },
            createDialogAdapter(opts) {
                opts = opts || {};
                const wsApi = this;
                const d = ensureDom();
                const fields = Array.isArray(opts.fields) ? opts.fields : [];
                let currentTitle = opts.title || "单据工作区";
                let primaryLabel = opts.primary_action_label || "";
                let primaryHandler = typeof opts.primary_action === "function" ? opts.primary_action : null;
                let secondaryLabel = opts.secondary_action_label || "";
                let secondaryHandler = typeof opts.secondary_action === "function" ? opts.secondary_action : null;
                let isShown = false;

                const fieldsDict = {};
                const nativeCtrls = {};
                const $container = $('<div class="ashan-ws-adapter-body"></div>');
                let $currentGrid = null;

                fields.forEach((f) => {
                    const ft = f.fieldtype || "Data";
                    if (ft === "Section Break") {
                        $currentGrid = null;
                        if (f.label) {
                            $container.append(`<div class="ashan-ws-section-title">${frappe.utils.escape_html(f.label)}</div>`);
                        }
                        return;
                    }
                    if (ft === "HTML") {
                        $currentGrid = null;
                        const $fieldWrap = $('<div class="ashan-ws-adapter-field"></div>');
                        if (f.fieldname) $fieldWrap.attr("data-fieldname", f.fieldname);
                        if (f.options) {
                            $fieldWrap.html(f.options);
                        }
                        $container.append($fieldWrap);
                        if (f.fieldname) {
                            fieldsDict[f.fieldname] = {
                                df: f,
                                $wrapper: $fieldWrap,
                            };
                        }
                        return;
                    }

                    if (!$currentGrid) {
                        $currentGrid = $('<div class="ashan-ws-fields-grid"></div>');
                        $container.append($currentGrid);
                    }
                    const $cell = $('<div class="ashan-ws-field-cell"></div>');
                    $currentGrid.append($cell);
                    let ctrl = null;
                    try {
                        if (window.frappe && frappe.ui && frappe.ui.form && typeof frappe.ui.form.make_control === "function") {
                            ctrl = frappe.ui.form.make_control({
                                df: Object.assign({}, f),
                                parent: $cell[0],
                                render_input: true,
                            });
                            ctrl.refresh();
                            if (f.default !== undefined && f.default !== null && f.default !== "") {
                                ctrl.set_value(f.default);
                            }
                        }
                    } catch (e) {
                        console.warn("AshanUI workspaceDrawer control init fallback:", f.fieldname, e);
                    }
                    if (!ctrl) {
                        const safeVal = frappe.utils.escape_html(f.default != null ? String(f.default) : "");
                        $cell.html(`
                            <label class="control-label">${frappe.utils.escape_html(f.label || f.fieldname || "")}</label>
                            <input type="text" class="form-control input-sm" value="${safeVal}" ${f.read_only ? "readonly" : ""} />
                        `);
                        ctrl = {
                            df: f,
                            $wrapper: $cell,
                            $input: $cell.find("input"),
                            get_value: () => $cell.find("input").val(),
                            set_value: (v) => $cell.find("input").val(v != null ? v : ""),
                            refresh: () => {},
                        };
                    }
                    if (f.fieldname) {
                        fieldsDict[f.fieldname] = ctrl;
                        nativeCtrls[f.fieldname] = ctrl;
                    }
                });

                const collectValues = () => {
                    const out = {};
                    Object.keys(nativeCtrls).forEach((fn) => {
                        const c = nativeCtrls[fn];
                        out[fn] = typeof c.get_value === "function" ? c.get_value() : "";
                    });
                    return out;
                };

                const renderDefaultFooter = () => {
                    if (!isShown) return;
                    d.$footerLeft.empty();
                    if (typeof opts.onBack === "function") {
                        const $backBtn = $(`<button type="button" class="btn btn-default btn-sm ashan-ws-back-btn">${frappe.utils.escape_html(opts.backLabel || "← 返回详情")}</button>`);
                        $backBtn.on("click", () => opts.onBack());
                        d.$footerLeft.append($backBtn);
                    }
                    d.$footerRight.empty();
                    if (secondaryLabel) {
                        const $secBtn = $(`<button type="button" class="btn btn-default btn-sm ashan-ws-secondary-btn">${frappe.utils.escape_html(secondaryLabel)}</button>`);
                        $secBtn.on("click", () => {
                            if (secondaryHandler) secondaryHandler();
                            else wsApi.close();
                        });
                        d.$footerRight.append($secBtn);
                    }
                    if (primaryLabel) {
                        const $priBtn = $(`<button type="button" class="btn btn-primary btn-sm ashan-ws-primary-btn">${frappe.utils.escape_html(primaryLabel)}</button>`);
                        $priBtn.on("click", () => {
                            if (primaryHandler) primaryHandler(collectValues());
                        });
                        d.$footerRight.append($priBtn);
                    }
                    if (d.$footerLeft.children().length || d.$footerRight.children().length || opts.hasCustomFooter) {
                        d.$footer.removeClass("ashan-hidden");
                    } else {
                        d.$footer.addClass("ashan-hidden");
                    }
                };

                const adapter = {
                    $wrapper: d.$drawer,
                    footer: d.$footerRight,
                    footerLeft: d.$footerLeft,
                    fields_dict: fieldsDict,
                    get_field(fieldname) {
                        return fieldsDict[fieldname] || null;
                    },
                    get_values() {
                        return collectValues();
                    },
                    get_value(fieldname) {
                        const c = nativeCtrls[fieldname];
                        return c && typeof c.get_value === "function" ? c.get_value() : undefined;
                    },
                    set_value(fieldname, val) {
                        const c = nativeCtrls[fieldname];
                        if (c && typeof c.set_value === "function") {
                            return c.set_value(val);
                        }
                    },
                    set_title(title) {
                        currentTitle = title || "";
                        if (isShown) d.$title.text(currentTitle);
                    },
                    set_primary_action(label, handler) {
                        primaryLabel = label || "";
                        if (typeof handler === "function") primaryHandler = handler;
                        renderDefaultFooter();
                    },
                    set_secondary_action_label(label) {
                        secondaryLabel = label || "";
                        renderDefaultFooter();
                    },
                    set_secondary_action(handler) {
                        if (typeof handler === "function") secondaryHandler = handler;
                        renderDefaultFooter();
                    },
                    get_primary_btn() {
                        return d.$footerRight.find(".ashan-ws-primary-btn");
                    },
                    show() {
                        isShown = true;
                        const payload = {
                            title: currentTitle,
                            badgesHtml: opts.badgesHtml || "",
                            subtitle: opts.subtitle || "",
                            headerActionsHtml: opts.headerActionsHtml || "",
                            loading: false,
                            bodyHtml: $container,
                            static: opts.static !== undefined ? Boolean(opts.static) : true,
                            size: opts.size === "large" ? "wide" : (opts.size === "medium" ? "medium" : "xl"),
                            hideFooter: opts.hideFooter === true,
                            bumpSeq: true,
                            onClose: () => {
                                isShown = false;
                                d.$drawer.removeClass("ashan-dialog-abgs picker-create-mr-modal picker-doc-detail-modal");
                                if (typeof opts.onHide === "function") opts.onHide();
                            },
                        };
                        if (wsApi.isOpen()) {
                            wsApi.update(payload);
                        } else {
                            wsApi.open(payload);
                        }
                        renderDefaultFooter();
                        return adapter;
                    },
                    hide() {
                        if (isShown || wsApi.isOpen()) {
                            isShown = false;
                            wsApi.close();
                        }
                    },
                };
                return adapter;
            },
        };
    })();

    const DOC_TYPE_LABELS = {
        "Material Request": "采购申请单",
        "Purchase Order": "采购订单",
        "Purchase Receipt": "采购入库单",
        "Tax Invoice": "税局发票",
        "Purchase Invoice": "采购发票",
        "Reimbursement Request": "整算单",
        "Payment Entry": "付款凭证",
        "Stock Entry": "领料出库单",
        "Journal Entry": "日记账凭证",
    };

    function defaultDocStatusHtml(doctype, status, docstatus) {
        const ds = Number(docstatus || 0);
        if (ds === 0) return '<span class="ashan-status-badge ashan-status-yellow">草稿</span>';
        if (ds === 2) return '<span class="ashan-status-badge ashan-status-gray">已作废</span>';
        const st = String(status || "").trim();
        if (doctype === "Payment Entry" || doctype === "Journal Entry" || doctype === "Stock Entry") {
            return '<span class="ashan-status-badge ashan-status-green">已过账</span>';
        }
        const labelMap = {
            Submitted: "已提交",
            Paid: "已结清",
            Unpaid: "待付款",
            "Partly Paid": "部分付款",
            Completed: "已完成",
            "To Bill": "待开票",
            "To Receive": "待入库",
            "To Receive and Bill": "待入库开票",
            Ordered: "已下单",
            Pending: "待处理",
            Closed: "已关闭",
        };
        const zh = labelMap[st] || st || "已提交";
        const badgeCls = ["待付款", "部分付款"].includes(zh) ? "ashan-status-yellow" : "ashan-status-green";
        return `<span class="ashan-status-badge ${badgeCls}">${frappe.utils.escape_html(zh)}</span>`;
    }

    AshanUI.buildFlowTraceabilityHtml = function (flowTrace, fallbackUpstream, fallbackDownstream, opts) {
        opts = opts || {};
        const esc = frappe.utils.escape_html;
        const moneyFn = typeof opts.formatMoney === "function" ? opts.formatMoney : AshanUI.formatMoney;
        const nodes = (flowTrace && Array.isArray(flowTrace.nodes) && flowTrace.nodes.length)
            ? flowTrace.nodes
            : []
                .concat((fallbackUpstream || []).map((n) => Object.assign({ is_current: false }, n)))
                .concat((fallbackDownstream || []).map((n) => Object.assign({ is_current: false }, n)));

        if (!nodes.length) {
            return `
                <div class="picker-doc-flow-card">
                    <div class="picker-doc-flow-title picker-flow-empty-hint">当前单据无关联上下游单据（独立单据）</div>
                </div>
            `;
        }

        const originLabel = (flowTrace && flowTrace.origin_label) || "";
        const pay = (flowTrace && flowTrace.payment_summary) || {};
        let payHtml = "";
        if (pay.applicable) {
            const totalAmt = moneyFn(pay.total_amount || 0);
            const paidAmt = moneyFn(pay.paid_amount || 0);
            const outAmt = moneyFn(pay.outstanding_amount || 0);
            const cls = Number(pay.outstanding_amount || 0) <= 0.01 && (Number(pay.paid_amount || 0) > 0 || Number(pay.payment_count || 0) > 0)
                ? "is-settled"
                : (Number(pay.outstanding_amount || 0) > 0.01 ? "is-unpaid" : "");
            const acctText = (pay.accounts_used && pay.accounts_used.length)
                ? ` · 账单: ${esc(pay.accounts_used.join("、"))}`
                : "";
            payHtml = `
                <span class="ashan-flow-pay-summary ${cls}">
                    <span>付款状态: <strong>${esc(pay.payment_status_label || "-")}</strong></span>
                    <span>｜ 总额 ${totalAmt}</span>
                    <span>｜ 已付 ${paidAmt}</span>
                    <span>｜ 距离结清差 ${outAmt}${acctText}</span>
                </span>
            `;
        }

        const nodeRowsHtml = nodes.map((node) => {
            const dt = node.doctype || "";
            const dtLabel = node.doctype_label || DOC_TYPE_LABELS[dt] || dt;
            const statusText = node.status_label || node.status || (Number(node.docstatus) === 0 ? "草稿" : "已提交");
            const ds = Number(node.docstatus || 0);
            let badgeCls = "ashan-status-blue";
            let dotCls = "is-submitted";
            if (dt === "Tax Invoice") {
                if (statusText === "已录入") {
                    badgeCls = "ashan-status-green";
                    dotCls = "is-settled";
                } else if (statusText === "已对冲") {
                    badgeCls = "ashan-status-purple";
                    dotCls = "is-submitted";
                } else if (statusText === "已废弃" || statusText === "废弃冲突") {
                    badgeCls = "ashan-status-gray";
                    dotCls = "";
                } else {
                    badgeCls = "ashan-status-yellow";
                    dotCls = "is-draft";
                }
            } else if (ds === 0) {
                badgeCls = "ashan-status-yellow";
                dotCls = "is-draft";
            } else if (ds === 2) {
                badgeCls = "ashan-status-gray";
                dotCls = "";
            } else if (["已结清", "已过账", "已完成", "Paid"].includes(statusText)) {
                badgeCls = "ashan-status-green";
                dotCls = "is-settled";
            } else if (["部分付款", "待付款", "Unpaid", "Partly Paid"].includes(statusText)) {
                badgeCls = "ashan-status-yellow";
                dotCls = "is-draft";
            }
            if (node.is_current) {
                dotCls = "is-current";
            }

            const bizDate = node.posting_date || node.date || "-";
            const createTime = node.creation || "-";
            const ownerName = node.owner_fullname || node.owner || "-";
            const hintParts = [];
            if (node.biz_mode) hintParts.push(node.biz_mode);
            if (node.role_hint && node.role_hint !== node.biz_mode) hintParts.push(node.role_hint);
            const hintText = hintParts.join(" · ");

            const amtVal = Number(node.amount != null ? node.amount : (node.grand_total || 0));
            const outVal = Number(node.outstanding_amount || 0);
            const amtHtml = amtVal > 0 ? moneyFn(amtVal) : "-";
            const outHtml = (["Purchase Invoice", "Reimbursement Request"].includes(dt) && ds === 1 && outVal > 0.01)
                ? `<span class="ashan-flow-step-outstanding">(待付 ${moneyFn(outVal)})</span>`
                : "";

            const stepCls = node.is_current
                ? "ashan-flow-step is-current"
                : "ashan-flow-step is-clickable picker-doc-modal-link";
            const linkAttrs = node.is_current
                ? ""
                : `data-doctype="${esc(dt)}" data-name="${esc(node.name || "")}" title="点击就地穿透查看 ${esc(dtLabel)} ${esc(node.name || "")}"`;

            return `
                <div class="${stepCls}" ${linkAttrs}>
                    <span class="ashan-flow-step-dot ${dotCls}"></span>
                    <div class="ashan-flow-step-top">
                        <div class="ashan-flow-step-left">
                            <span class="ashan-flow-step-type">${esc(dtLabel)}:</span>
                            <span class="ashan-flow-step-name">${esc(node.name || "-")}</span>
                            <span class="ashan-status-badge ${badgeCls}">${esc(statusText)}</span>
                            ${node.is_current ? '<span class="ashan-flow-current-tag">当前查看</span>' : ""}
                        </div>
                        <div class="ashan-flow-step-dates">
                            业务日期 ${esc(bizDate)} · 创建 ${esc(createTime)}
                        </div>
                    </div>
                    <div class="ashan-flow-step-bottom">
                        <div class="ashan-flow-step-meta">
                            <span>制单: <strong>${esc(ownerName)}</strong></span>
                            ${hintText ? `<span>说明: ${esc(hintText)}</span>` : ""}
                        </div>
                        <div class="ashan-flow-step-amounts">
                            <span>${amtHtml}</span>
                            ${outHtml}
                        </div>
                    </div>
                </div>
            `;
        }).join("");

        const rrBundleRows = (flowTrace && flowTrace.compact_multi_invoice && Array.isArray(flowTrace.rr_bundle_rows))
            ? flowTrace.rr_bundle_rows
            : [];
        const rrBundleHtml = rrBundleRows.length ? `
            <div class="ashan-flow-bundle-wrap">
                <div class="ashan-flow-bundle-head">
                    <span>关联发票与付款明细 (${rrBundleRows.length} 张)</span>
                </div>
                <div class="ashan-table-wrapper ashan-flow-bundle-table-wrap">
                    <table class="ashan-data-table ashan-flow-bundle-table">
                        <thead>
                            <tr>
                                <th class="ashan-cell-center col-w-seq">#</th>
                                <th>税局发票</th>
                                <th>销售方 / 明细</th>
                                <th>采购发票</th>
                                <th>付款凭证</th>
                                <th class="ashan-cell-center">状态</th>
                                <th class="ashan-th-right">金额</th>
                            </tr>
                        </thead>
                        <tbody>
                            ${rrBundleRows.map((row, idx) => {
                                const tiLink = row.tax_invoice_no
                                    ? `<button type="button" class="ashan-link-drill picker-doc-modal-link" data-doctype="Tax Invoice" data-name="${esc(row.tax_invoice_no)}">${esc(row.tax_invoice_no)}</button>`
                                    : '<span class="ashan-text-muted">未关联</span>';
                                const piLink = row.pi_name
                                    ? `<button type="button" class="ashan-link-drill picker-doc-modal-link" data-doctype="Purchase Invoice" data-name="${esc(row.pi_name)}">${esc(row.pi_name)}</button>`
                                    : "-";
                                const peLinks = (row.payment_entries && row.payment_entries.length)
                                    ? row.payment_entries.map((pe) => `<button type="button" class="ashan-link-drill picker-doc-modal-link" data-doctype="Payment Entry" data-name="${esc(pe.name)}">${esc(pe.name)}</button>`).join("、")
                                    : '<span class="ashan-text-muted">-</span>';
                                const sellerMeta = [row.seller_name, row.display_summary].filter(Boolean).join(" · ") || (row.role_hint || "-");
                                const stCls = row.pi_status_label === "已结清" ? "ashan-status-green" : "ashan-status-yellow";
                                return `
                                    <tr>
                                        <td class="ashan-cell-center">${idx + 1}</td>
                                        <td class="info-mono">${tiLink}</td>
                                        <td>${esc(sellerMeta)}</td>
                                        <td class="info-mono">${piLink}</td>
                                        <td class="info-mono">${peLinks}</td>
                                        <td class="ashan-cell-center"><span class="ashan-status-badge ${stCls}">${esc(row.pi_status_label || "-")}</span></td>
                                        <td class="ashan-money-cell">${moneyFn(row.amount)}</td>
                                    </tr>
                                `;
                            }).join("")}
                        </tbody>
                    </table>
                </div>
            </div>
        ` : "";

        const siblingBundles = (flowTrace && Array.isArray(flowTrace.sibling_bundles)) ? flowTrace.sibling_bundles : [];
        const siblingBundlesHtml = siblingBundles.map((bundle) => {
            const sibRows = (bundle.items || []).map((it, idx) => {
                const tiLink = it.tax_invoice_no
                    ? `<button type="button" class="ashan-link-drill picker-doc-modal-link" data-doctype="Tax Invoice" data-name="${esc(it.tax_invoice_no)}">${esc(it.tax_invoice_no)}</button>`
                    : `<span class="ashan-text-muted">${esc(it.bill_no || "-")}</span>`;
                const sellerDesc = [it.seller_name, it.display_summary].filter(Boolean).join(" · ") || (it.supplier || "-");
                const stCls = it.status_label === "已结清" ? "ashan-status-green" : (it.docstatus === 0 ? "ashan-status-yellow" : "ashan-status-blue");
                return `
                    <tr>
                        <td class="ashan-cell-center">${idx + 1}</td>
                        <td class="info-mono">
                            <button type="button" class="ashan-link-drill picker-doc-modal-link" data-doctype="Purchase Invoice" data-name="${esc(it.name)}">${esc(it.name)}</button>
                        </td>
                        <td class="info-mono">${tiLink}</td>
                        <td>${esc(sellerDesc)}</td>
                        <td class="ashan-cell-center"><span class="ashan-status-badge ${stCls}">${esc(it.status_label || "-")}</span></td>
                        <td class="ashan-money-cell">${moneyFn(it.amount)}</td>
                    </tr>
                `;
            }).join("");
            return `
                <div class="ashan-flow-siblings-wrap">
                    <button type="button" class="ashan-flow-cancelled-toggle ashan-flow-siblings-toggle" data-label="同报销单 ${esc(bundle.rr_name)} 关联的其他发票 (${bundle.sibling_count} 张 · ${esc(moneyFn(bundle.sibling_total_amount))})">
                        同报销单 ${esc(bundle.rr_name)} 关联的其他发票 (${bundle.sibling_count} 张 · ${moneyFn(bundle.sibling_total_amount)}) · 展开
                    </button>
                    <div class="ashan-flow-siblings-list ashan-hidden">
                        <div class="ashan-table-wrapper ashan-flow-bundle-table-wrap">
                            <table class="ashan-data-table ashan-flow-bundle-table">
                                <thead>
                                    <tr>
                                        <th class="ashan-cell-center col-w-seq">#</th>
                                        <th>采购发票</th>
                                        <th>税局发票</th>
                                        <th>销售方 / 明细</th>
                                        <th class="ashan-cell-center">状态</th>
                                        <th class="ashan-th-right">金额</th>
                                    </tr>
                                </thead>
                                <tbody>${sibRows}</tbody>
                            </table>
                        </div>
                    </div>
                </div>
            `;
        }).join("");

        const cancelledNodes = (flowTrace && Array.isArray(flowTrace.cancelled_history)) ? flowTrace.cancelled_history : [];
        const cancelledHtml = cancelledNodes.length ? `
            <div class="ashan-flow-cancelled-wrap">
                <button type="button" class="ashan-flow-cancelled-toggle" data-count="${cancelledNodes.length}">
                    已冲销/修订历史凭证 (${cancelledNodes.length} 笔) · 展开
                </button>
                <div class="ashan-flow-cancelled-list ashan-hidden">
                    ${cancelledNodes.map((cn) => {
                        const dt = cn.doctype || "";
                        const dtLabel = cn.doctype_label || DOC_TYPE_LABELS[dt] || dt;
                        const amtVal = Number(cn.amount != null ? cn.amount : (cn.grand_total || 0));
                        const repTag = cn.replaced_by
                            ? `<span class="ashan-flow-replaced-tag">已修订为 ${esc(cn.replaced_by)}</span>`
                            : "";
                        return `
                            <div class="ashan-flow-step is-cancelled is-clickable picker-doc-modal-link" data-doctype="${esc(dt)}" data-name="${esc(cn.name || "")}" title="查看已作废原单底稿">
                                <div class="ashan-flow-step-top">
                                    <div class="ashan-flow-step-left">
                                        <span class="ashan-flow-step-type">${esc(dtLabel)}:</span>
                                        <span class="ashan-flow-step-name is-cancelled">${esc(cn.name || "-")}</span>
                                        <span class="ashan-status-badge ashan-status-gray">已作废冲销</span>
                                        ${repTag}
                                    </div>
                                    <div class="ashan-flow-step-dates">
                                        业务日期 ${esc(cn.posting_date || "-")} · 创建 ${esc(cn.creation || "-")}
                                    </div>
                                </div>
                                <div class="ashan-flow-step-bottom">
                                    <div class="ashan-flow-step-meta">
                                        <span>制单: <strong>${esc(cn.owner_fullname || cn.owner || "-")}</strong></span>
                                        ${cn.role_hint ? `<span>说明: ${esc(cn.role_hint)}</span>` : ""}
                                    </div>
                                    <div class="ashan-flow-step-amounts">
                                        <span>${amtVal > 0 ? moneyFn(amtVal) : "-"}</span>
                                    </div>
                                </div>
                            </div>
                        `;
                    }).join("")}
                </div>
            </div>
        ` : "";

        return `
            <div class="picker-doc-flow-card">
                <div class="picker-doc-flow-title">
                    <span>上下游业务全链路追溯</span>
                    <div class="ashan-flow-header-meta">
                        ${originLabel ? `<span class="ashan-flow-origin-pill">原始来源: ${esc(originLabel)}</span>` : ""}
                        ${payHtml}
                    </div>
                </div>
                <div class="ashan-flow-timeline">
                    ${nodeRowsHtml}
                </div>
                ${rrBundleHtml}
                ${siblingBundlesHtml}
                ${cancelledHtml}
            </div>
        `;
    };

    AshanUI.bindFlowTraceEvents = function ($scope) {
        if (!$scope || !$scope.length) return;
        $scope.on("click.wsContent", ".ashan-flow-cancelled-toggle:not(.ashan-flow-siblings-toggle)", function () {
            const $btn = $(this);
            const count = $btn.attr("data-count") || "0";
            const $list = $btn.closest(".ashan-flow-cancelled-wrap").find(".ashan-flow-cancelled-list");
            const isHidden = $list.hasClass("ashan-hidden");
            if (isHidden) {
                $list.removeClass("ashan-hidden");
                $btn.text(`收起已冲销/修订历史凭证 (${count} 笔)`);
            } else {
                $list.addClass("ashan-hidden");
                $btn.text(`已冲销/修订历史凭证 (${count} 笔) · 展开`);
            }
        });
        $scope.on("click.wsContent", ".ashan-flow-siblings-toggle", function () {
            const $btn = $(this);
            const baseLabel = $btn.attr("data-label") || "关联的其他发票";
            const $list = $btn.closest(".ashan-flow-siblings-wrap").find(".ashan-flow-siblings-list");
            const isHidden = $list.hasClass("ashan-hidden");
            if (isHidden) {
                $list.removeClass("ashan-hidden");
                $btn.text(`${baseLabel} · 收起`);
            } else {
                $list.addClass("ashan-hidden");
                $btn.text(`${baseLabel} · 展开`);
            }
        });
    };

    AshanUI.buildPdfViewUrl = function (rawUrl, viewFragment) {
        const cleanUrl = String(rawUrl || "").trim();
        if (!cleanUrl) return "";
        const base = cleanUrl.split("#")[0];
        const frag = String(viewFragment || "view=FitH&navpanes=0&toolbar=1").replace(/^#/, "");
        return `${base}#${frag}`;
    };

    AshanUI.openPdfPreviewDialog = function (rawUrl, titleText) {
        const cleanUrl = String(rawUrl || "").trim();
        if (!cleanUrl) return;
        let currentFrag = "view=FitH&navpanes=0&toolbar=1";
        const dlg = new frappe.ui.Dialog({
            title: titleText || __("原始发票 PDF 放大浏览"),
            size: "extra-large",
            static: false,
        });
        if (dlg.$wrapper) {
            dlg.$wrapper.addClass("ashan-pdf-fullscreen-modal");
            dlg.$wrapper.find(".modal-dialog").addClass("ashan-pdf-fullscreen-dialog");
        }
        const renderBar = () => `
            <div class="ashan-pdf-fullscreen-wrap">
                <div class="ashan-pdf-fullscreen-toolbar">
                    <span class="ashan-text-muted">显示比例：</span>
                    <div class="ashan-tax-pdf-zoom-group">
                        <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn active" data-frag="view=FitH&navpanes=0&toolbar=1">适应宽度</button>
                        <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=100&navpanes=0&toolbar=1">100%</button>
                        <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=125&navpanes=0&toolbar=1">125%</button>
                        <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=150&navpanes=0&toolbar=1">150%</button>
                    </div>
                    <a href="${frappe.utils.escape_html(cleanUrl)}" target="_blank" rel="noopener" class="btn btn-xs btn-default ashan-ml-auto">新窗口打开原文件</a>
                </div>
                <iframe class="ashan-pdf-fullscreen-frame" src="${frappe.utils.escape_html(AshanUI.buildPdfViewUrl(cleanUrl, currentFrag))}" title="${frappe.utils.escape_html(titleText || "PDF预览")}"></iframe>
            </div>
        `;
        dlg.$body.html(renderBar());
        dlg.$body.on("click", ".ashan-tax-pdf-zoom-btn", function () {
            const frag = $(this).attr("data-frag") || "view=FitH&navpanes=0&toolbar=1";
            currentFrag = frag;
            dlg.$body.find(".ashan-tax-pdf-zoom-btn").removeClass("active");
            $(this).addClass("active");
            const $frame = dlg.$body.find(".ashan-pdf-fullscreen-frame");
            const nextUrl = AshanUI.buildPdfViewUrl(cleanUrl, frag);
            $frame.attr("src", "about:blank");
            setTimeout(() => $frame.attr("src", nextUrl), 30);
        });
        dlg.show();
    };

    AshanUI.buildTaxInvoiceDetailBodyHtml = function (d, opts) {
        opts = opts || {};
        const esc = frappe.utils.escape_html;
        const moneyFn = typeof opts.formatMoney === "function" ? opts.formatMoney : AshanUI.formatMoney;
        const warnHtml = d.parse_warning
            ? `<div class="ashan-dialog-note ashan-dialog-note--warn ashan-mb-3">${esc(d.parse_warning)}</div>`
            : "";

        const itemsHtml = (d.items || []).map((it, i) => {
            const isVv = it.line_type === "车船税";
            const isToll = it.line_type === "通行费";
            const rowCls = isVv ? "row-vv-tax" : (isToll ? "row-toll" : "");
            const tollDatePart = (it.pass_start_date || it.pass_end_date)
                ? ` (${esc(it.pass_start_date || "")}~${esc(it.pass_end_date || "")})`
                : "";
            const tollExtra = (isToll && it.plate_number)
                ? ` <span class="ashan-tax-toll-extra">${esc(it.plate_number)}${tollDatePart}</span>`
                : "";
            return `
                <tr class="${rowCls}">
                    <td class="ashan-cell-center">${i + 1}</td>
                    <td>${esc(it.line_type || "商品")}${tollExtra}</td>
                    <td>${esc(it.item_name || "-")}</td>
                    <td>${esc(it.specification || "-")}</td>
                    <td class="ashan-cell-center">${esc(it.uom || "-")}</td>
                    <td class="ashan-money-cell">${it.qty != null ? flt(it.qty) : "-"}</td>
                    <td class="ashan-money-cell">${flt(it.unit_price) ? AshanUI.formatRate(it.unit_price) : "-"}</td>
                    <td class="ashan-money-cell">${moneyFn(it.amount_without_tax)}</td>
                    <td class="ashan-cell-center">${esc(it.tax_rate_label || (it.tax_rate ? `${it.tax_rate}%` : "-"))}</td>
                    <td class="ashan-money-cell">${moneyFn(it.tax_amount)}</td>
                    <td class="ashan-money-cell ashan-fw-700">${moneyFn(it.line_total)}</td>
                </tr>
            `;
        }).join("") || '<tr><td colspan="11" class="ashan-empty-cell">暂无逐行明细</td></tr>';

        const flowSectionHtml = opts.includeFlowTrace === false
            ? ""
            : AshanUI.buildFlowTraceabilityHtml(d.flow_trace, d.linked_upstream, d.linked_downstream, { formatMoney: moneyFn });

        const expandPdf = Boolean(opts.expandPdf);
        const defaultFrag = "view=FitH&navpanes=0&toolbar=1";
        // Do not render PDF inside a hidden (0px) iframe on drawer open; Chromium PDFium computes a tiny
        // Fit-Page zoom if loaded at 0x0 width. Defer setting src until expanded cleanly at full width.
        const initialPdfSrc = expandPdf ? AshanUI.buildPdfViewUrl(d.invoice_pdf, defaultFrag) : "";
        const pdfEmbedHtml = d.invoice_pdf
            ? `
                <div class="ashan-ws-section ashan-tax-pdf-section${expandPdf ? "" : " is-collapsed"}" id="tax-drawer-pdf-box" data-pdf-url="${esc(d.invoice_pdf)}" data-pdf-title="${esc(`原始发票 PDF · ${d.invoice_no || d.name || ""}`)}" data-pdf-frag="${defaultFrag}">
                    <div class="ashan-tax-section-head">
                        <span>原始发票 PDF 凭证</span>
                        <div class="ashan-flex-row">
                            <div class="ashan-tax-pdf-zoom-group">
                                <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn active" data-frag="view=FitH&navpanes=0&toolbar=1">适应宽度</button>
                                <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=100&navpanes=0&toolbar=1">100%</button>
                                <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=125&navpanes=0&toolbar=1">125%</button>
                                <button type="button" class="btn btn-xs btn-default ashan-tax-pdf-zoom-btn" data-frag="zoom=150&navpanes=0&toolbar=1">150%</button>
                            </div>
                            <button type="button" class="btn btn-xs btn-default tax-drawer-fullscreen-pdf">放大浏览</button>
                            <a href="${esc(d.invoice_pdf)}" target="_blank" rel="noopener" class="btn btn-xs btn-default">新窗口打开</a>
                            <button type="button" class="btn btn-xs btn-default tax-drawer-toggle-pdf">${expandPdf ? "收起预览" : "展开预览"}</button>
                        </div>
                    </div>
                    <iframe class="ashan-pdf-preview-frame tax-drawer-pdf-frame${expandPdf ? "" : " ashan-hidden"}" ${initialPdfSrc ? `src="${esc(initialPdfSrc)}"` : ""} title="原始发票PDF"></iframe>
                </div>
            `
            : "";

        return `
            ${warnHtml}
            <div class="ashan-tax-drawer-grid">
                <div class="ashan-ws-section">
                    <div class="ashan-tax-section-title">票面与交易方信息</div>
                    <div class="ashan-tax-info-grid">
                        <span class="k">发票号码</span><span class="v info-mono">${esc(d.invoice_no || d.name)}</span>
                        <span class="k">开票日期</span><span class="v">${esc(d.issue_date || "-")}</span>
                        <span class="k">发票类型</span><span class="v">${esc(d.invoice_type || "-")}</span>
                        <span class="k">销售方</span><span class="v">${esc(d.seller_name || "-")} <span class="ashan-text-muted">(${esc(d.seller_tax_id || "无税号")})</span></span>
                        <span class="k">购买方</span><span class="v">${esc(d.buyer_name || "-")} <span class="ashan-text-muted">(${esc(d.buyer_tax_id || "无税号")})</span></span>
                        <span class="k">归属账套</span><span class="v">${esc(d.company || "未识别")}</span>
                        <span class="k">开票人</span><span class="v">${esc(d.drawer || "-")}</span>
                        ${d.remark ? `<span class="k">备注</span><span class="v ashan-tax-remark-box">${esc(d.remark)}</span>` : ""}
                    </div>
                </div>
                <div class="ashan-ws-section">
                    <div class="ashan-tax-section-title">金额构成与入账校验</div>
                    <div class="ashan-tax-info-grid">
                        <span class="k">不含税金额</span><span class="v ashan-money-cell">${moneyFn(d.amount_without_tax)}</span>
                        <span class="k">增值税额</span><span class="v ashan-money-cell">${moneyFn(d.tax_amount)}</span>
                        <span class="k">价税合计</span><span class="v ashan-money-cell ashan-fw-700">${moneyFn(d.invoice_grand_total)}</span>
                        ${flt(d.remark_total) > 0 ? `<span class="k">备注核定合计</span><span class="v ashan-money-cell">${moneyFn(d.remark_total)}</span>` : ""}
                        <span class="k">实际应付合计</span><span class="v ashan-money-cell ashan-fw-700">${moneyFn(d.payable_total)}</span>
                        <span class="k">ERP 关联状态</span><span class="v">${d.matched_purchase_invoice ? esc(`${d.matched_purchase_invoice} (${d.match_status || "已匹配"})`) : "待录入"}</span>
                        ${d.offset_invoice ? `<span class="k">对冲发票</span><span class="v">${esc(d.offset_invoice)} ${esc(d.offset_note || "")}</span>` : ""}
                        ${d.abandoned_reason ? `<span class="k">废弃说明</span><span class="v">${esc(d.abandoned_reason)} ${esc(d.abandoned_note || "")}</span>` : ""}
                    </div>
                </div>
            </div>
            <div class="ashan-ws-section">
                <div class="ashan-tax-section-title">逐行明细 (${(d.items || []).length} 项)</div>
                <div class="ashan-table-wrapper">
                    <table class="ashan-data-table ashan-tax-items-table">
                        <thead>
                            <tr>
                                <th class="ashan-cell-center">#</th>
                                <th>类型</th>
                                <th>项目名称</th>
                                <th>规格型号</th>
                                <th class="ashan-cell-center">单位</th>
                                <th class="ashan-th-right">数量</th>
                                <th class="ashan-th-right">单价</th>
                                <th class="ashan-th-right">不含税金额</th>
                                <th class="ashan-cell-center">税率</th>
                                <th class="ashan-th-right">税额</th>
                                <th class="ashan-th-right">本行合计</th>
                            </tr>
                        </thead>
                        <tbody>${itemsHtml}</tbody>
                    </table>
                </div>
            </div>
            ${flowSectionHtml}
            ${pdfEmbedHtml}
        `;
    };

    AshanUI.bindTaxInvoicePdfToggle = function ($drawer) {
        if (!$drawer || !$drawer.length) return;
        const applyPdfSrc = ($box, frag) => {
            const pdfUrl = $box.attr("data-pdf-url") || "";
            if (!pdfUrl) return;
            const $frame = $box.find(".tax-drawer-pdf-frame");
            const nextFrag = frag || $box.attr("data-pdf-frag") || "view=FitH&navpanes=0&toolbar=1";
            $box.attr("data-pdf-frag", nextFrag);
            const targetSrc = AshanUI.buildPdfViewUrl(pdfUrl, nextFrag);
            if ($frame.attr("src") !== targetSrc) {
                $frame.attr("src", "about:blank");
                setTimeout(() => $frame.attr("src", targetSrc), 25);
            }
        };

        $drawer.on("click.wsContent", ".tax-drawer-toggle-pdf", function () {
            const $box = $drawer.find("#tax-drawer-pdf-box");
            const $frame = $box.find(".tax-drawer-pdf-frame");
            const hidden = $frame.hasClass("ashan-hidden");
            $frame.toggleClass("ashan-hidden", !hidden);
            $box.toggleClass("is-collapsed", !hidden);
            $(this).text(hidden ? "收起预览" : "展开预览");
            if (hidden) {
                applyPdfSrc($box, $box.attr("data-pdf-frag"));
                if ($box.length && $box[0].scrollIntoView) {
                    $box[0].scrollIntoView({ behavior: "auto", block: "start" });
                }
            }
        });

        $drawer.on("click.wsContent", ".ashan-tax-pdf-zoom-btn", function () {
            const $box = $drawer.find("#tax-drawer-pdf-box");
            const $frame = $box.find(".tax-drawer-pdf-frame");
            const frag = $(this).attr("data-frag") || "view=FitH&navpanes=0&toolbar=1";
            $box.find(".ashan-tax-pdf-zoom-btn").removeClass("active");
            $(this).addClass("active");
            if ($frame.hasClass("ashan-hidden")) {
                $frame.removeClass("ashan-hidden");
                $box.removeClass("is-collapsed");
                $box.find(".tax-drawer-toggle-pdf").text("收起预览");
            }
            applyPdfSrc($box, frag);
        });

        $drawer.on("click.wsContent", ".tax-drawer-fullscreen-pdf", function () {
            const $box = $drawer.find("#tax-drawer-pdf-box");
            const pdfUrl = $box.attr("data-pdf-url") || "";
            const titleText = $box.attr("data-pdf-title") || "";
            if (pdfUrl) {
                AshanUI.openPdfPreviewDialog(pdfUrl, titleText);
            }
        });
    };

    AshanUI.openAmendPaymentEntryModal = async function (doc, opts) {
        opts = opts || {};
        if (!doc || doc.doctype !== "Payment Entry") return;
        const company = doc.company || "";
        let accounts = [];
        if (company) {
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.reimbursement.api.get_quick_pay_accounts",
                    args: { company: company },
                });
                accounts = (res && res.message && res.message.accounts) || [];
            } catch (err) {
                console.error("Failed to load accounts for payment amendment:", err);
            }
        }
        const accountOptions = accounts.length
            ? accounts.map((a) => ({ label: a.account_name || a.label || a.paid_from_account, value: a.paid_from_account }))
            : [{ label: doc.paid_from_name || doc.paid_from || "默认账户", value: doc.paid_from || "" }];

        const defaultAcc = (accounts.find((a) => a.paid_from_account === doc.paid_from) || {}).paid_from_account
            || accountOptions[0].value;

        const actionLabel = Number(doc.docstatus) === 2 ? __("确认修订并过账") : __("确认作废原单并修订过账");
        const d = AshanUI.workspaceDrawer.createDialogAdapter({
            title: __("修改付款凭证 · {0}", [doc.name]),
            size: "medium",
            static: true,
            onBack: typeof opts.onBack === "function" ? opts.onBack : undefined,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "amend_notice_html",
                    options: `<div class="ashan-pe-remarks-note">合规审计提示：已过账凭证将自动作废冲销 <strong>${frappe.utils.escape_html(doc.name)}</strong> 的总账分录，并按以下修改内容生成带修订编号的新过账凭证（保留完整修改轨迹）。</div>`,
                },
                {
                    fieldname: "posting_date",
                    label: __("付款/出账日期"),
                    fieldtype: "Date",
                    default: AshanUI.getWorkDate(doc.date),
                    reqd: 1,
                },
                {
                    fieldname: "paid_from_account",
                    label: __("出账账单科目"),
                    fieldtype: "Select",
                    options: accountOptions,
                    default: defaultAcc,
                    reqd: 1,
                },
                {
                    fieldname: "paid_amount",
                    label: __("本次实付金额 (¥)"),
                    fieldtype: "Currency",
                    default: flt(doc.paid_amount || doc.grand_total),
                    reqd: 1,
                },
                {
                    fieldname: "reference_no",
                    label: __("参考单号 / 交易流水号"),
                    fieldtype: "Data",
                    default: doc.reference_no || "",
                },
                {
                    fieldname: "remarks",
                    label: __("付款备注"),
                    fieldtype: "Small Text",
                    default: doc.remarks || "",
                },
            ],
            primary_action_label: actionLabel,
            secondary_action_label: __("取消"),
            secondary_action: () => d.hide(),
            primary_action: async (values) => {
                if (!values.posting_date) {
                    frappe.msgprint(__("请填写付款日期！"));
                    return;
                }
                if (!values.paid_from_account) {
                    frappe.msgprint(__("请选择出账账单科目！"));
                    return;
                }
                const amt = flt(values.paid_amount);
                if (!amt || amt <= 0) {
                    frappe.msgprint(__("实付金额必须大于 0！"));
                    return;
                }
                const selectedOpt = accountOptions.find((o) => o.value === values.paid_from_account);
                const $btn = d.get_primary_btn();
                $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.procurement_picker_service.make_wire_transfer_payment_from_invoices",
                        args: {
                            company: company,
                            amend_from_pe: doc.name,
                            paid_from_account: values.paid_from_account,
                            mode_of_payment: selectedOpt ? selectedOpt.label : "",
                            posting_date: values.posting_date,
                            paid_amount: amt,
                            reference_no: values.reference_no || "",
                            remarks: values.remarks || "",
                        },
                    });
                    if (r.message && r.message.success) {
                        frappe.show_alert({
                            message: r.message.message || __("付款凭证修订成功！"),
                            indicator: "green",
                        }, 5);
                        if (typeof opts.onSuccess === "function") {
                            opts.onSuccess(r.message.payment_entry_name, r.message);
                        } else {
                            d.hide();
                        }
                    }
                } catch (err) {
                    console.error("Failed to amend Payment Entry:", err);
                    frappe.msgprint(err.message || __("修订付款凭证失败"));
                } finally {
                    $btn.prop("disabled", false);
                }
            },
        });
        d.show();
    };

    AshanUI.buildEmbeddedAuditDrawerHtml = function (opts) {
        opts = opts || {};
        const name = opts.name || "-";
        const creation = opts.creation || "-";
        const owner = opts.owner || "-";
        const modified = opts.modified || "-";
        const modifier = opts.modifier || "-";
        const statusHtml = opts.statusHtml || "";
        return `
            <div class="picker-audit-drawer-overlay" id="picker-audit-drawer-overlay"></div>
            <div class="picker-audit-drawer" id="picker-audit-drawer">
                <div class="picker-audit-drawer-header">
                    <div class="picker-audit-drawer-title-box">
                        <span class="picker-audit-drawer-title">操作履历与审计时间轴</span>
                        <span class="picker-audit-drawer-count" id="picker-audit-drawer-count">0 条</span>
                    </div>
                    <button type="button" class="picker-audit-drawer-close" id="picker-audit-drawer-close-btn" title="关闭履历面板">✕</button>
                </div>
                <div class="picker-audit-drawer-body">
                    <div class="picker-audit-meta-summary-card">
                        <div class="picker-audit-meta-row">
                            <span class="picker-audit-meta-lbl">单据编号</span>
                            <span class="picker-audit-meta-val">${frappe.utils.escape_html(name)}</span>
                        </div>
                        <div class="picker-audit-meta-row">
                            <span class="picker-audit-meta-lbl">制单创建</span>
                            <span class="picker-audit-meta-val">${frappe.utils.escape_html(creation)} (${frappe.utils.escape_html(owner)})</span>
                        </div>
                        <div class="picker-audit-meta-row">
                            <span class="picker-audit-meta-lbl">最后维护</span>
                            <span class="picker-audit-meta-val">${frappe.utils.escape_html(modified)} (${frappe.utils.escape_html(modifier)})</span>
                        </div>
                        <div class="picker-audit-meta-row">
                            <span class="picker-audit-meta-lbl">当前状态</span>
                            <span class="picker-audit-meta-val">${statusHtml}</span>
                        </div>
                    </div>
                    <div class="picker-audit-timeline-stream" id="picker-audit-timeline-stream">
                        <div class="picker-audit-loading-hint">正在读取单据审计流转日志...</div>
                    </div>
                </div>
            </div>
        `;
    };

    AshanUI.openDocumentWorkspaceDrawer = async function (opts) {
        opts = opts || {};
        const doctype = opts.doctype;
        const name = opts.name;
        if (!doctype || !name) return;

        const navStack = Array.isArray(opts.navStack) ? opts.navStack : [];
        const dtLabel = DOC_TYPE_LABELS[doctype] || doctype;
        const moneyFn = typeof opts.formatMoney === "function" ? opts.formatMoney : AshanUI.formatMoney;
        const formatStatus = typeof opts.formatDocStatus === "function" ? opts.formatDocStatus : defaultDocStatusHtml;
        const ws = AshanUI.workspaceDrawer;

        const openState = ws.isOpen()
            ? ws.update({
                title: `${dtLabel}: ${name}`,
                badgesHtml: "",
                subtitle: "正在读取单据详情...",
                headerActionsHtml: "",
                loading: true,
                loadingHint: `正在加载 ${dtLabel} ${name} 的明细与链路...`,
                static: false,
                hideFooter: true,
                size: opts.size || "xl",
                bumpSeq: true,
            })
            : ws.open({
                title: `${dtLabel}: ${name}`,
                subtitle: "正在读取单据详情...",
                loading: true,
                loadingHint: `正在加载 ${dtLabel} ${name} 的明细与链路...`,
                static: false,
                hideFooter: true,
                size: opts.size || "xl",
                onClose: opts.onClose,
            });
        const reqSeq = ws.getSeq();

        try {
            let doc;
            if (typeof opts.fetchDoc === "function") {
                doc = await opts.fetchDoc(doctype, name);
            } else {
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.procurement_picker_service.get_document_details",
                    args: { doctype: doctype, name: name },
                });
                doc = r && r.message;
            }
            if (!ws.isCurrentSeq(reqSeq) || !doc) return;

            const isDraft = Number(doc.docstatus) === 0;
            const canEditDoc = typeof opts.canEdit === "function" ? Boolean(opts.canEdit(doc)) : Boolean(doc.can_quick_edit);
            const canDeleteDoc = Boolean(doc.can_delete);
            const editLabel = isDraft ? "编辑草稿" : "修改单据";
            const docDtLabel = DOC_TYPE_LABELS[doc.doctype] || doc.doctype;

            let sumQty = 0;
            let sumAmount = 0;
            let sumTaxAmount = 0;
            let sumTotalAmount = 0;
            let itemsTbodyHtml = "";

            (doc.items || []).forEach((it, idx) => {
                const q = flt(it.qty);
                const amt = flt(it.amount);
                const tAmt = flt(it.tax_amount);
                const tot = flt(it.total_amount) || (amt + tAmt);
                sumQty += q;
                sumAmount += amt;
                sumTaxAmount += tAmt;
                sumTotalAmount += tot;
                itemsTbodyHtml += `
                    <tr>
                        <td class="picker-cell-center">${it.idx || (idx + 1)}</td>
                        <td><strong>${frappe.utils.escape_html(it.item_code || "-")}</strong></td>
                        <td>${frappe.utils.escape_html(it.item_name || "-")}</td>
                        <td>${frappe.utils.escape_html(it.spec || "-")}</td>
                        <td class="picker-cell-center">${frappe.utils.escape_html(it.uom || "-")}</td>
                        <td class="picker-qty-cell"><strong>${q.toFixed(2)}</strong></td>
                        <td class="picker-money-cell">${AshanUI.formatRate(it.rate)}</td>
                        <td class="picker-money-cell">${moneyFn(amt)}</td>
                        <td class="picker-cell-right">${it.tax_rate ? (it.tax_rate + "%") : "-"}</td>
                        <td class="picker-money-cell">${moneyFn(tAmt)}</td>
                        <td class="picker-money-cell"><strong>${moneyFn(tot)}</strong></td>
                        <td>${frappe.utils.escape_html(it.description || "-")}</td>
                    </tr>
                `;
            });
            if (!itemsTbodyHtml) {
                itemsTbodyHtml = '<tr><td colspan="12" class="picker-doc-empty-state">无明细数据</td></tr>';
            }

            const tfootHtml = (doc.items && doc.items.length) ? `
                <tfoot>
                    <tr>
                        <td colspan="5" class="picker-cell-right">合计汇总:</td>
                        <td class="picker-qty-cell">${sumQty.toFixed(2)}</td>
                        <td></td>
                        <td class="picker-money-cell">${moneyFn(sumAmount)}</td>
                        <td></td>
                        <td class="picker-money-cell">${moneyFn(sumTaxAmount)}</td>
                        <td class="picker-money-cell picker-total-highlight">${moneyFn(sumTotalAmount || doc.grand_total)}</td>
                        <td></td>
                    </tr>
                </tfoot>
            ` : "";

            const flowSectionHtml = AshanUI.buildFlowTraceabilityHtml(
                doc.flow_trace,
                doc.linked_upstream,
                doc.linked_downstream,
                { formatMoney: moneyFn }
            );

            const compBadgeCls = (doc.company || "").includes("祺富") ? "picker-company-badge-qifu" : "picker-company-badge-jizhong";
            const mainStatusBadge = formatStatus(doc.doctype, doc.status, doc.docstatus, doc);

            let navBannerHtml = "";
            if (navStack.length > 0) {
                const crumbsHtml = navStack.map((item, idx) => {
                    const isRoot = idx === 0;
                    return `
                        ${idx > 0 ? '<span class="ashan-nav-breadcrumb-sep">❯</span>' : ""}
                        <span class="ashan-nav-breadcrumb-item ${isRoot ? "is-root" : ""} picker-nav-crumb-jump" data-idx="${idx}" title="点击跳回此单据：${frappe.utils.escape_html(item.label || item.doctype)} ${frappe.utils.escape_html(item.name)}">
                            ${isRoot ? "起点: " : ""}${frappe.utils.escape_html(item.label || item.doctype)} ${frappe.utils.escape_html(item.name)}
                        </span>
                    `;
                }).join("") + `
                    <span class="ashan-nav-breadcrumb-sep">❯</span>
                    <span class="ashan-nav-breadcrumb-current" title="当前正在查看的单据">当前: ${frappe.utils.escape_html(docDtLabel)} ${frappe.utils.escape_html(doc.name)}</span>
                `;
                const prevItem = navStack[navStack.length - 1];
                navBannerHtml = `
                    <div class="ashan-doc-nav-banner">
                        <div class="ashan-nav-breadcrumb">
                            <span class="ashan-nav-breadcrumb-prefix">足迹:</span>
                            ${crumbsHtml}
                        </div>
                        <button type="button" class="ashan-nav-back-btn" id="picker-nav-back-btn" title="返回上一级单据：${frappe.utils.escape_html(prevItem.label || prevItem.doctype)} ${frappe.utils.escape_html(prevItem.name)}">
                            ↩ 返回上一单 (${frappe.utils.escape_html(prevItem.label || prevItem.doctype)} ${frappe.utils.escape_html(prevItem.name)})
                        </button>
                    </div>
                `;
            }

            const extraHeaderHtml = typeof opts.extraHeaderActionsHtml === "function" ? (opts.extraHeaderActionsHtml(doc) || "") : "";
            const primaryActionsHtml = typeof opts.primaryActionsHtml === "function" ? (opts.primaryActionsHtml(doc) || "") : "";
            const showCopySupplier = doc.doctype === "Purchase Order" && typeof opts.onCopySupplierText === "function";

            const isPaymentEntry = doc.doctype === "Payment Entry";
            const isTaxInvoice = doc.doctype === "Tax Invoice";
            let metaGridHtml = "";
            let tableBoxHtml = "";
            let taxBodyHtml = "";

            if (isTaxInvoice) {
                taxBodyHtml = AshanUI.buildTaxInvoiceDetailBodyHtml(doc, {
                    formatMoney: moneyFn,
                    expandPdf: Boolean(opts.expandPdf),
                    includeFlowTrace: false,
                });
            } else if (isPaymentEntry) {
                const peRefs = Array.isArray(doc.pe_references) ? doc.pe_references : [];
                let peSumAlloc = 0;
                const peRowsHtml = peRefs.map((ref, idx) => {
                    const alloc = flt(ref.allocated_amount);
                    peSumAlloc += alloc;
                    const refLabel = ref.reference_doctype_label || DOC_TYPE_LABELS[ref.reference_doctype] || ref.reference_doctype || "-";
                    const refLink = ref.reference_name
                        ? `<span class="picker-doc-modal-link ashan-flow-step-name" data-doctype="${frappe.utils.escape_html(ref.reference_doctype)}" data-name="${frappe.utils.escape_html(ref.reference_name)}" title="点击查看关联单据">${frappe.utils.escape_html(ref.reference_name)}</span>`
                        : "-";
                    return `
                        <tr>
                            <td class="picker-cell-center">${ref.idx || (idx + 1)}</td>
                            <td>${frappe.utils.escape_html(refLabel)}</td>
                            <td>${refLink}${ref.bill_no ? ` <span class="text-muted text-xs">(票号 ${frappe.utils.escape_html(ref.bill_no)})</span>` : ""}</td>
                            <td class="picker-money-cell">${moneyFn(ref.total_amount)}</td>
                            <td class="picker-money-cell">${moneyFn(ref.outstanding_amount)}</td>
                            <td class="picker-money-cell"><strong>${moneyFn(alloc)}</strong></td>
                        </tr>
                    `;
                }).join("") || '<tr><td colspan="6" class="picker-doc-empty-state">无关联核销明细</td></tr>';

                const peTfootHtml = peRefs.length ? `
                    <tfoot>
                        <tr>
                            <td colspan="5" class="picker-cell-right">核销合计:</td>
                            <td class="picker-money-cell picker-total-highlight">${moneyFn(peSumAlloc || doc.paid_amount || doc.grand_total)}</td>
                        </tr>
                    </tfoot>
                ` : "";

                metaGridHtml = `
                    <div class="picker-doc-meta-grid">
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">付款日期</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.date || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">收款方</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.supplier || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">出账账单科目</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.paid_from_name || doc.paid_from || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">结算方式</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.mode_of_payment || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">参考单号</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.reference_no || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">实付总额</span>
                            <span class="picker-doc-meta-val picker-meta-val-highlight">${moneyFn(doc.paid_amount || doc.grand_total)}</span>
                        </div>
                    </div>
                    ${doc.remarks ? `<div class="ashan-pe-remarks-note"><strong>付款备注：</strong>${frappe.utils.escape_html(doc.remarks)}</div>` : ""}
                `;

                tableBoxHtml = `
                    <div class="picker-doc-table-box">
                        <table class="picker-doc-modal-table">
                            <thead>
                                <tr>
                                    <th class="picker-cell-col-idx">#</th>
                                    <th>核销单据类型</th>
                                    <th>关联单据编号</th>
                                    <th class="picker-cell-right">单据总额</th>
                                    <th class="picker-cell-right">核销前待付</th>
                                    <th class="picker-cell-right">本次核销金额</th>
                                </tr>
                            </thead>
                            <tbody>${peRowsHtml}</tbody>
                            ${peTfootHtml}
                        </table>
                    </div>
                `;
            } else {
                metaGridHtml = `
                    <div class="picker-doc-meta-grid">
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">单据日期</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.date || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">${doc.supplier ? "供应商" : "需求部门"}</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(doc.supplier || doc.department || "-")}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">物料总数量</span>
                            <span class="picker-doc-meta-val">${frappe.utils.escape_html(String(doc.total_qty != null ? doc.total_qty : "-"))}</span>
                        </div>
                        <div class="picker-doc-meta-item">
                            <span class="picker-doc-meta-label">单据总金额</span>
                            <span class="picker-doc-meta-val picker-meta-val-highlight">${moneyFn(doc.grand_total)}</span>
                        </div>
                    </div>
                `;
                tableBoxHtml = `
                    <div class="picker-doc-table-box">
                        <table class="picker-doc-modal-table">
                            <thead>
                                <tr>
                                    <th class="picker-cell-col-idx">#</th>
                                    <th>物料代码</th>
                                    <th>物料名称</th>
                                    <th>规格</th>
                                    <th>单位</th>
                                    <th class="picker-cell-right">数量</th>
                                    <th class="picker-cell-right">单价</th>
                                    <th class="picker-cell-right">金额</th>
                                    <th class="picker-cell-right">税率</th>
                                    <th class="picker-cell-right">税额</th>
                                    <th class="picker-cell-right">价税合计</th>
                                    <th>备注</th>
                                </tr>
                            </thead>
                            <tbody>${itemsTbodyHtml}</tbody>
                            ${tfootHtml}
                        </table>
                    </div>
                `;
            }

            const bodyHtml = isTaxInvoice ? `
                <div class="picker-doc-modal-container">
                    ${navBannerHtml}
                    ${taxBodyHtml}
                    ${flowSectionHtml}
                    <div class="picker-modal-footer-bar">
                        <div></div>
                        <div class="picker-modal-actions-right">
                            <button type="button" class="picker-btn-action-view" id="picker-modal-audit-btn" title="查看单据完整操作流转与修改履历">
                                操作履历
                            </button>
                            <button type="button" class="picker-btn-action-view" id="picker-modal-close-btn">
                                关闭
                            </button>
                        </div>
                    </div>
                </div>
            ` : `
                <div class="picker-doc-modal-container">
                    ${navBannerHtml}
                    <div class="picker-doc-meta-card">
                        <div class="picker-doc-meta-header">
                            <div class="picker-doc-title-box">
                                ${showCopySupplier ? `
                                    <button type="button" class="ashan-btn-modal-action-inline" id="picker-modal-copy-supplier-text-btn-top" title="复制文本给供应商">
                                        复制文本给供应商
                                    </button>
                                ` : ""}
                                ${canEditDoc && typeof opts.onEdit === "function" ? `
                                    <button type="button" class="ashan-btn-modal-action-inline" id="picker-modal-edit-btn-top" title="${editLabel}">
                                        ${editLabel}
                                    </button>
                                ` : ""}
                                ${extraHeaderHtml}
                            </div>
                            <div>
                                <div class="picker-meta-audit-capsule" id="picker-meta-audit-capsule-btn" title="点击查看单据完整操作流转与修改履历">
                                    <span class="picker-audit-capsule-icon"></span>
                                    <span>创建: ${frappe.utils.escape_html(doc.creation || doc.date || "-")} (${frappe.utils.escape_html(doc.owner_fullname || doc.owner || "-")})</span>
                                    <span class="picker-audit-sep">·</span>
                                    <span>修改: ${frappe.utils.escape_html(doc.modified || doc.date || "-")} (${frappe.utils.escape_html(doc.modified_by_fullname || doc.modified_by || "-")})</span>
                                    <span class="picker-audit-capsule-hint">履历 ❯</span>
                                </div>
                            </div>
                        </div>
                        ${metaGridHtml}
                    </div>

                    ${tableBoxHtml}

                    ${flowSectionHtml}

                    <div class="picker-modal-footer-bar">
                        <div>
                            ${isPaymentEntry && doc.can_cancel_pe ? `
                                <button type="button" class="picker-btn-danger-del" id="picker-modal-cancel-pe-btn" title="作废此付款凭证并红字冲销分录（保留审计底稿）">
                                    作废凭证
                                </button>
                            ` : ""}
                            ${canDeleteDoc && typeof opts.onDelete === "function" ? `
                                <button type="button" class="picker-btn-danger-del" id="picker-modal-del-btn" title="${isDraft ? "彻底删除草稿" : "连带撤单并删除单据"}">
                                    ${isDraft ? "删除草稿" : "删除单据"}
                                </button>
                            ` : ""}
                        </div>
                        <div class="picker-modal-actions-right">
                            ${primaryActionsHtml}
                            ${showCopySupplier ? `
                                <button type="button" class="picker-btn-action-view" id="picker-modal-copy-supplier-text-btn" title="复制格式化文本直接发给供应商">
                                    复制文本给供应商
                                </button>
                            ` : ""}
                            ${isPaymentEntry && doc.can_amend_pe ? `
                                <button type="button" class="picker-btn-primary" id="picker-modal-amend-pe-btn" title="修改付款日期、出账账单或金额（作废原单并生成修订单）">
                                    ${Number(doc.docstatus) === 2 ? "修订重开" : "修改凭证"}
                                </button>
                            ` : ""}
                            ${canEditDoc && typeof opts.onEdit === "function" ? `
                                <button type="button" class="picker-btn-primary" id="picker-modal-edit-btn">
                                    ${editLabel}
                                </button>
                            ` : ""}
                            <button type="button" class="picker-btn-action-view" id="picker-modal-audit-btn" title="查看单据完整操作流转与修改履历">
                                操作履历
                            </button>
                            <button type="button" class="picker-btn-action-view" id="picker-modal-print-btn">
                                打印单据
                            </button>
                            <button type="button" class="picker-btn-action-view" id="picker-modal-close-btn">
                                关闭
                            </button>
                        </div>
                    </div>
                </div>
            `;

            const auditHtml = AshanUI.buildEmbeddedAuditDrawerHtml({
                name: doc.name,
                creation: doc.creation || "-",
                owner: doc.owner_fullname || doc.owner || "-",
                modified: doc.modified || "-",
                modifier: doc.modified_by_fullname || doc.modified_by || "-",
                statusHtml: mainStatusBadge,
            });
            const $auditNodes = $(auditHtml);

            const badgeExtraHtml = (doc.doctype === "Reimbursement Request")
                ? AshanUI.formatPrintCountBadge(doc.print_count, doc.docstatus)
                : "";

            const { $drawer } = ws.update({
                title: `${docDtLabel} ${doc.name}`,
                badgesHtml: `<span class="picker-company-badge ${compBadgeCls}">${frappe.utils.escape_html(doc.company || "-")}</span>${mainStatusBadge}${badgeExtraHtml}`,
                subtitle: isTaxInvoice
                    ? `${doc.seller_name || "-"} · ${doc.issue_date || "-"} · ${moneyFn(doc.payable_total)}`
                    : (doc.supplier ? `供应商: ${doc.supplier}` : (doc.department ? `部门: ${doc.department}` : "")),
                loading: false,
                bodyHtml: bodyHtml,
                static: false,
                hideFooter: true,
                size: opts.size || "xl",
                bumpSeq: true,
            });
            ws.mountAuditDrawer($auditNodes.filter("#picker-audit-drawer-overlay"), $auditNodes.filter("#picker-audit-drawer"));
            AshanUI.bindFlowTraceEvents($drawer);
            if (isTaxInvoice) {
                AshanUI.bindTaxInvoicePdfToggle($drawer);
            }

            const drawerApi = {
                close: () => ws.close(),
                refresh: () => AshanUI.openDocumentWorkspaceDrawer(opts),
                getDrawerEl: () => $drawer,
            };

            $drawer.on("click.wsContent", "#picker-modal-close-btn", function () {
                ws.close();
            });

            if (canEditDoc && typeof opts.onEdit === "function") {
                $drawer.on("click.wsContent", "#picker-modal-edit-btn, #picker-modal-edit-btn-top", function () {
                    opts.onEdit(doc, drawerApi);
                });
            }

            if (canDeleteDoc && typeof opts.onDelete === "function") {
                $drawer.on("click.wsContent", "#picker-modal-del-btn", function () {
                    opts.onDelete(doc, drawerApi);
                });
            }

            if (showCopySupplier) {
                $drawer.on("click.wsContent", "#picker-modal-copy-supplier-text-btn, #picker-modal-copy-supplier-text-btn-top", function () {
                    opts.onCopySupplierText(doc);
                });
            }

            const navigateTo = (targetDt, targetName, nextStack) => {
                if (typeof opts.onNavigate === "function") {
                    opts.onNavigate(targetDt, targetName, nextStack);
                } else {
                    AshanUI.openDocumentWorkspaceDrawer(Object.assign({}, opts, {
                        doctype: targetDt,
                        name: targetName,
                        navStack: nextStack,
                    }));
                }
            };

            $drawer.on("click.wsContent", "#picker-nav-back-btn", function () {
                if (!navStack.length) return;
                const prev = navStack[navStack.length - 1];
                navigateTo(prev.doctype, prev.name, navStack.slice(0, -1));
            });

            $drawer.on("click.wsContent", ".picker-nav-crumb-jump", function () {
                const targetIdx = parseInt($(this).attr("data-idx"), 10);
                if (isNaN(targetIdx) || targetIdx < 0 || targetIdx >= navStack.length) return;
                const target = navStack[targetIdx];
                navigateTo(target.doctype, target.name, navStack.slice(0, targetIdx));
            });

            $drawer.on("click.wsContent", ".picker-doc-modal-link", function () {
                const dt = $(this).attr("data-doctype");
                const nm = $(this).attr("data-name");
                if (!dt || !nm) return;
                const existingIdx = navStack.findIndex((it) => it.doctype === dt && it.name === nm);
                const nextStack = existingIdx !== -1
                    ? navStack.slice(0, existingIdx)
                    : [...navStack, {
                        doctype: doc.doctype,
                        name: doc.name,
                        label: docDtLabel,
                        status: doc.status,
                        docstatus: doc.docstatus,
                    }];
                navigateTo(dt, nm, nextStack);
            });

            $drawer.on("click.wsContent", "#picker-modal-print-btn", function () {
                if (doc.doctype === "Reimbursement Request") {
                    AshanUI.openReimbursementPrintPreview(doc.name, {
                        onPrinted: () => {
                            if (typeof opts.onAfterMutate === "function") {
                                opts.onAfterMutate({ printed: true, name: doc.name });
                            }
                            drawerApi.refresh();
                        },
                    });
                    return;
                }
                if (typeof opts.onPrint === "function") {
                    opts.onPrint(doc);
                    return;
                }
                const printUrl = `/printview?doctype=${encodeURIComponent(doc.doctype)}&name=${encodeURIComponent(doc.name)}&format=Standard&trigger_print=1`;
                window.open(printUrl, "_blank");
            });

            $drawer.on("click.wsContent", "#picker-meta-audit-capsule-btn, #picker-modal-audit-btn", function () {
                ws.openAudit();
                ws.loadAuditTimeline(doc.doctype, doc.name, $drawer);
            });

            $drawer.on("click.wsContent", "#picker-audit-drawer-close-btn, #picker-audit-drawer-overlay", function () {
                ws.closeAudit();
            });

            if (isPaymentEntry && doc.can_cancel_pe) {
                $drawer.on("click.wsContent", "#picker-modal-cancel-pe-btn", function () {
                    frappe.confirm(
                        __("确定要作废付款凭证 <strong>{0}</strong> 吗？<br><span class=\"text-muted text-xs\">系统将红字冲销总账分录、恢复关联发票及报销整算单的待付余额，并保留作废底稿。</span>", [frappe.utils.escape_html(doc.name)]),
                        async () => {
                            try {
                                frappe.dom.freeze(__("正在作废冲销付款凭证..."));
                                const r = await frappe.call({
                                    method: "ashan_cn_procurement.services.procurement_picker_service.delete_procurement_document",
                                    args: { doctype: "Payment Entry", name: doc.name, cancel_only: 1 },
                                });
                                frappe.dom.unfreeze();
                                if (r.message && r.message.success) {
                                    frappe.show_alert({ message: r.message.message || __("凭证已作废冲销"), indicator: "green" }, 5);
                                    if (typeof opts.onAfterMutate === "function") opts.onAfterMutate(r.message);
                                    drawerApi.refresh();
                                }
                            } catch (err) {
                                frappe.dom.unfreeze();
                                frappe.msgprint((err && err.message) || __("作废付款凭证失败"));
                            }
                        }
                    );
                });
            }

            if (isPaymentEntry && doc.can_amend_pe) {
                $drawer.on("click.wsContent", "#picker-modal-amend-pe-btn", function () {
                    AshanUI.openAmendPaymentEntryModal(doc, {
                        onBack: () => drawerApi.refresh(),
                        onSuccess: (newPeName, resMsg) => {
                            if (typeof opts.onAfterMutate === "function") opts.onAfterMutate(resMsg);
                            AshanUI.openDocumentWorkspaceDrawer(Object.assign({}, opts, {
                                doctype: "Payment Entry",
                                name: newPeName,
                                navStack: navStack,
                            }));
                        },
                    });
                });
            }

            if (typeof opts.onBindCustomEvents === "function") {
                opts.onBindCustomEvents($drawer, doc, drawerApi);
            }
            if (typeof opts.onDocLoaded === "function") {
                opts.onDocLoaded(doc, drawerApi);
            }
            return openState;
        } catch (e) {
            if (!ws.isCurrentSeq(reqSeq)) return;
            const errMsg = frappe.utils.escape_html((e && e.message) || "加载单据详情失败");
            const { $drawer } = ws.update({
                title: `${dtLabel} ${name}`,
                subtitle: "加载失败",
                loading: false,
                bodyHtml: `
                    <div class="ashan-ws-error-box">
                        <span>单据加载失败：${errMsg}</span>
                        <button type="button" class="btn btn-xs btn-default" id="ashan-ws-retry-load-btn">重试</button>
                    </div>
                `,
                hideFooter: true,
            });
            $drawer.on("click.wsContent", "#ashan-ws-retry-load-btn", function () {
                AshanUI.openDocumentWorkspaceDrawer(opts);
            });
        }
    };

    /* =========================================================================
       AshanUI Keyed Incremental Table Diff Engine & Profile Runtime (Issue #36)
       低能耗 3代 Intel 零冗余重绘：Keyed DOM 差分复用 + rAF 节流高度计算
       ========================================================================= */
    AshanUI.keyedTable = (function () {
        const parserTbody = typeof document !== "undefined" ? document.createElement("tbody") : null;

        function resolveEl(target) {
            if (!target) return null;
            if (typeof target === "string") return document.querySelector(target);
            if (target instanceof HTMLElement) return target;
            if (target.jquery && target.length) return target[0];
            if (target[0] instanceof HTMLElement) return target[0];
            return null;
        }

        function resolveAll(target) {
            if (!target) return [];
            if (typeof target === "string") return Array.from(document.querySelectorAll(target));
            if (target instanceof HTMLElement) return [target];
            if (target.jquery) return Array.from(target);
            return Array.isArray(target) ? target.filter(Boolean) : [];
        }

        function parseHtmlNodes(html) {
            if (!parserTbody || !html) return [];
            parserTbody.innerHTML = html;
            return Array.from(parserTbody.children);
        }

        const CANONICAL_CLASS_WIDTHS = [
            ["col-w-seq", 44],
            ["col-w-check", 40],
            ["picker-col-company", 72],
            ["col-w-company", 205],
            ["col-w-company-badge", 78],
            ["col-w-company-short", 78],
            ["col-w-docname", 135],
            ["picker-col-docname", 135],
            ["col-w-date", 108],
            ["picker-col-date", 108],
            ["col-w-period", 108],
            ["col-w-biz-mode", 120],
            ["col-w-tax-rate", 84],
            ["col-w-status", 108],
            ["picker-col-status", 88],
            ["col-w-bill-no", 200],
            ["col-w-invoice-no", 200],
            ["picker-col-bill-no", 180],
            ["col-w-supplier", 205],
            ["picker-col-supplier", 205],
            ["col-w-code", 120],
            ["col-w-item-code", 120],
            ["picker-col-item-code", 125],
            ["col-w-name", 210],
            ["col-w-item-name", 210],
            ["col-w-spec", 170],
            ["picker-col-spec", 165],
            ["col-w-uom", 76],
            ["picker-col-uom", 64],
            ["col-w-tax-inv-type", 104],
            ["col-w-pdf-link", 76],
            ["col-w-dept", 105],
            ["picker-col-dept", 110],
            ["col-w-bank", 165],
            ["picker-col-warehouse", 145],
            ["col-w-item-count", 78],
            ["picker-col-item-count", 78],
            ["col-w-qty", 96],
            ["picker-col-qty-val", 92],
            ["col-w-rate", 118],
            ["picker-col-rate", 100],
            ["col-w-tax-amount", 118],
            ["col-w-money", 118],
            ["col-w-amount", 128],
            ["col-w-total", 136],
            ["picker-col-money", 118],
            ["col-w-linked-doc", 155],
            ["picker-col-linked-doc", 155],
            ["col-w-details", 260],
            ["col-w-remarks", 220],
            ["picker-col-remarks", 220],
            ["col-w-user", 92],
            ["picker-col-user", 92],
            ["col-w-action", 118],
            ["picker-col-action", 118],
        ];

        const STICKY_FALLBACK_WIDTHS = [
            ["picker-col-sticky-1", 44],
            ["picker-col-sticky-2", 40],
        ];

        function resolveCanonicalColSpec(th) {
            const cls = String((th && th.className) || "");
            const tokens = cls.split(/\s+/).filter(Boolean);
            const isFluid = /\bcol-w-(fluid|expand|fill)\b/.test(cls);
            if (isFluid) {
                const isName = /\bpicker-col-name\b/.test(cls);
                return { elastic: true, minPx: isName ? 210 : 250 };
            }
            for (let i = 0; i < CANONICAL_CLASS_WIDTHS.length; i += 1) {
                const [name, px] = CANONICAL_CLASS_WIDTHS[i];
                if (/^picker-col-sticky-/.test(name)) continue;
                if (tokens.includes(name)) {
                    return { elastic: false, px };
                }
            }
            for (let i = 0; i < STICKY_FALLBACK_WIDTHS.length; i += 1) {
                const [name, px] = STICKY_FALLBACK_WIDTHS[i];
                if (tokens.includes(name)) {
                    return { elastic: false, px };
                }
            }
            const label = String((th && (th.innerText || th.textContent)) || "").trim();
            if (/推进进度/.test(label)) return { elastic: false, px: 160 };
            if (/全流程足迹/.test(label)) return { elastic: true, minPx: 260 };
            return { elastic: false, px: 120 };
        }

        function syncCanonicalColgroup(tableTarget, skipCustomSync) {
            const table = resolveEl(tableTarget);
            if (!table) return;
            if (!skipCustomSync && typeof window.AshanUI._syncTableCustomLayout === "function") {
                const handledCustom = window.AshanUI._syncTableCustomLayout(table);
                if (handledCustom) return;
            }
            const staleCanonical = table.querySelector(":scope > colgroup.ashan-canonical-colgroup");
            if (table.classList.contains("ashan-layout-managed")) {
                if (staleCanonical) staleCanonical.remove();
                table.classList.remove("ashan-canonical-table-fit");
                table.style.removeProperty("width");
                table.style.removeProperty("min-width");
                return;
            }
            // Enforce single <colgroup>: remove any extra inline or stale layout colgroup before managing canonical colgroup
            table.querySelectorAll(":scope > colgroup:not(.ashan-canonical-colgroup)").forEach((el) => el.remove());
            const headRow = table.tHead && table.tHead.rows && table.tHead.rows[0];
            if (!headRow || !headRow.cells || !headRow.cells.length) return;

            const specs = Array.from(headRow.cells).map(resolveCanonicalColSpec);
            const totalMinPx = specs.reduce((sum, s) => sum + (s.elastic ? s.minPx : s.px), 0);
            const hasElastic = specs.some((s) => s.elastic);
            const scrollEl = table.closest(".ashan-table-wrapper, .picker-main-table-scroll, .si-table-wrapper");
            const containerWidth = scrollEl ? scrollEl.clientWidth : (table.parentElement ? table.parentElement.clientWidth : 0);

            let group = staleCanonical;
            if (!group) {
                group = document.createElement("colgroup");
                group.className = "ashan-canonical-colgroup";
                table.insertBefore(group, table.firstChild);
            }
            while (group.children.length < specs.length) group.appendChild(document.createElement("col"));
            while (group.children.length > specs.length) group.lastElementChild.remove();

            // Pre-layout / hidden container guard: when clientWidth is 0, avoid locking stale widths and defer reflow
            if (containerWidth <= 0) {
                table.dataset.ashanPendingColgroup = "1";
                specs.forEach((spec, idx) => {
                    const col = group.children[idx];
                    if (!col) return;
                    if (spec.elastic) {
                        col.style.width = "";
                        col.style.minWidth = `${spec.minPx}px`;
                        col.style.maxWidth = "";
                    } else {
                        col.style.width = `${spec.px}px`;
                        col.style.minWidth = `${spec.px}px`;
                        col.style.maxWidth = `${spec.px}px`;
                    }
                });
                syncStickyOffsets(table);
                return;
            }
            delete table.dataset.ashanPendingColgroup;

            const fitViewport = Boolean(hasElastic && totalMinPx <= containerWidth);
            table.classList.toggle("ashan-canonical-table-fit", fitViewport);
            if (fitViewport) {
                table.style.setProperty("width", "100%", "important");
                table.style.setProperty("min-width", `${totalMinPx}px`, "important");
            } else {
                table.style.setProperty("width", `${totalMinPx}px`, "important");
                table.style.setProperty("min-width", `${totalMinPx}px`, "important");
            }

            specs.forEach((spec, idx) => {
                const col = group.children[idx];
                if (!col) return;
                if (spec.elastic) {
                    if (fitViewport) {
                        col.style.width = "";
                        col.style.minWidth = `${spec.minPx}px`;
                        col.style.maxWidth = "";
                    } else {
                        col.style.width = `${spec.minPx}px`;
                        col.style.minWidth = `${spec.minPx}px`;
                        col.style.maxWidth = "";
                    }
                } else {
                    col.style.width = `${spec.px}px`;
                    col.style.minWidth = `${spec.px}px`;
                    col.style.maxWidth = `${spec.px}px`;
                }
            });
            syncStickyOffsets(table);
        }

        const STICKY_COL_RE = /\b(picker-col-sticky-[12]|picker-col-company-sticky|contract-col-sticky-[12]|si-v-(?:seq|code)|si-i-(?:check|seq|code)|si-col-sticky-[12]|sl-sticky-col-[123]|mcc-col-sticky-[12])\b/;

        function syncStickyOffsets(tableTarget) {
            const table = resolveEl(tableTarget);
            if (!table || !table.tHead || !table.tHead.rows || table.tHead.rows.length !== 1) return;
            const headCells = Array.from(table.tHead.rows[0].cells || []);
            if (!headCells.length) return;

            const stickyIndices = [];
            headCells.forEach((th, idx) => {
                const cls = String(th.className || "");
                if (cls.includes("picker-col-sticky-3")) return;
                if (th.classList.contains("ashan-layout-hidden-col")) return;
                if (STICKY_COL_RE.test(cls)) {
                    stickyIndices.push(idx);
                }
            });
            if (!stickyIndices.length) return;

            let leftPx = 0;
            let hasMeasuredZero = false;
            const colLefts = new Map();
            stickyIndices.forEach((idx) => {
                const th = headCells[idx];
                const rect = th.getBoundingClientRect();
                const measured = rect.width > 0 ? Math.round(rect.width) : (th.offsetWidth || 0);
                let w = measured;
                if (w <= 0) {
                    hasMeasuredZero = true;
                    const fallbackSpec = resolveCanonicalColSpec(th);
                    w = fallbackSpec && !fallbackSpec.elastic ? fallbackSpec.px : 0;
                }
                colLefts.set(idx, leftPx);
                if (measured > 0 || w > 0) {
                    th.style.left = `${leftPx}px`;
                }
                th.setAttribute("data-ashan-sticky-col", "1");
                leftPx += w;
            });
            if (hasMeasuredZero) {
                table.dataset.ashanPendingSticky = "1";
            } else {
                delete table.dataset.ashanPendingSticky;
            }

            const colCount = headCells.length;
            const applyRowSticky = (rows) => {
                for (let r = 0; r < rows.length; r += 1) {
                    const cells = rows[r].cells;
                    if (!cells || cells.length !== colCount) continue;
                    colLefts.forEach((px, idx) => {
                        const cell = cells[idx];
                        if (cell) {
                            cell.style.left = `${px}px`;
                            cell.setAttribute("data-ashan-sticky-col", "1");
                        }
                    });
                }
            };
            if (table.tBodies) {
                Array.from(table.tBodies).forEach((tb) => applyRowSticky(tb.rows || []));
            }
            if (table.tFoot) {
                applyRowSticky(table.tFoot.rows || []);
            }
        }

        function resetSort(tableTarget) {
            const table = resolveEl(tableTarget);
            if (!table) return;
            table._ashanSortState = null;
            if (table.tHead) {
                table.tHead.querySelectorAll("th").forEach((th) => {
                    th.removeAttribute("data-sort-dir");
                    th.removeAttribute("aria-sort");
                    th.classList.remove("ashan-sort-asc", "ashan-sort-desc");
                    th.querySelectorAll(".ashan-sort-indicator").forEach((el) => el.remove());
                });
            }
        }

        function applySortState(tableTarget) {
            const table = resolveEl(tableTarget);
            if (!table || !table._ashanSortState) return false;
            const state = table._ashanSortState;
            if (!state || (state.dir !== "asc" && state.dir !== "desc")) return false;
            if (typeof AshanUI._executeTableSort === "function") {
                return AshanUI._executeTableSort(table, state.colIndex, state.dir);
            }
            return false;
        }

        function syncHeader(theadTarget, headerKey, headerHtml) {
            const els = resolveAll(theadTarget);
            if (!els.length) return false;
            let changed = false;
            els.forEach((el) => {
                const table = el.closest("table");
                if (el._ashanHeaderKey === headerKey && el.children.length > 0) {
                    if (table) {
                        syncCanonicalColgroup(table);
                        syncStickyOffsets(table);
                    }
                    return;
                }
                el.innerHTML = headerHtml || "";
                el._ashanHeaderKey = headerKey;
                if (table) {
                    resetSort(table);
                    syncCanonicalColgroup(table);
                    syncStickyOffsets(table);
                }
                changed = true;
            });
            return changed;
        }

        function syncFooter(tfootTarget, footerKey, footerHtml) {
            const els = resolveAll(tfootTarget);
            if (!els.length) return false;
            let changed = false;
            const normKey = footerHtml ? String(footerKey) : "__EMPTY__";
            els.forEach((el) => {
                if (el._ashanFooterKey === normKey && (!footerHtml || el.children.length > 0)) {
                    return;
                }
                el.innerHTML = footerHtml || "";
                el._ashanFooterKey = normKey;
                const table = el.closest("table");
                if (table) syncStickyOffsets(table);
                changed = true;
            });
            return changed;
        }

        function reconcileBody(tbodyTarget, rows, opts) {
            const tbody = resolveEl(tbodyTarget);
            if (!tbody) return { mutated: false, reused: 0, patched: 0, inserted: 0, removed: 0 };

            opts = opts || {};
            const table = tbody.closest("table");
            const scrollEl = resolveEl(opts.scrollEl);
            const savedScrollLeft = scrollEl ? scrollEl.scrollLeft : 0;
            const savedScrollTop = scrollEl ? scrollEl.scrollTop : 0;

            if (opts.resetSort && table) {
                resetSort(table);
            }

            const list = Array.isArray(rows) ? rows : [];
            if (list.length === 0) {
                const emptyHtml = opts.emptyHtml || "";
                const emptyKey = opts.emptyKey || emptyHtml || "__EMPTY__";
                if (tbody._ashanEmptyKey === emptyKey && tbody.children.length > 0) {
                    return { mutated: false, reused: 0, patched: 0, inserted: 0, removed: 0 };
                }
                tbody._ashanRowMap = null;
                tbody.innerHTML = emptyHtml;
                tbody._ashanEmptyKey = emptyKey;
                return { mutated: true, reused: 0, patched: 0, inserted: 1, removed: 0 };
            }

            tbody._ashanEmptyKey = null;
            let existingMap = tbody._ashanRowMap;
            if (!(existingMap instanceof Map)) {
                existingMap = new Map();
                tbody.innerHTML = "";
            }

            const seenKeys = new Set();
            const desired = list.map((row, idx) => {
                let rawKey = opts.getKey ? String(opts.getKey(row, idx)) : String(idx);
                if (seenKeys.has(rawKey)) {
                    rawKey = `${rawKey}__dup_${idx}`;
                }
                seenKeys.add(rawKey);
                const rowHtml = (opts.buildRowHtml(row, idx) || "").trim();
                const extraHtml = typeof opts.buildExtraHtml === "function" ? (opts.buildExtraHtml(row, idx) || "").trim() : "";
                const fp = extraHtml ? `${rowHtml}\n${extraHtml}` : rowHtml;
                return { key: rawKey, rowHtml, extraHtml, fp, origIdx: idx };
            });

            let reused = 0;
            let patched = 0;
            let inserted = 0;
            let removed = 0;

            // Remove stale rows whose keys are no longer present
            Array.from(existingMap.keys()).forEach((oldKey) => {
                if (!seenKeys.has(oldKey)) {
                    const rec = existingMap.get(oldKey);
                    if (rec) {
                        if (rec.tr && rec.tr.parentNode === tbody) tbody.removeChild(rec.tr);
                        (rec.extraNodes || []).forEach((ex) => {
                            if (ex && ex.parentNode === tbody) tbody.removeChild(ex);
                        });
                    }
                    existingMap.delete(oldKey);
                    removed += 1;
                }
            });

            let cursor = tbody.firstElementChild;
            for (let i = 0; i < desired.length; i += 1) {
                const item = desired[i];
                const rec = existingMap.get(item.key);

                if (rec && rec.fp === item.fp && rec.tr && rec.tr.parentNode === tbody) {
                    rec.tr._ashanOrigIdx = item.origIdx;
                    if (rec.tr !== cursor) {
                        tbody.insertBefore(rec.tr, cursor);
                    } else {
                        cursor = cursor.nextElementSibling;
                    }
                    const extras = rec.extraNodes || [];
                    for (let j = 0; j < extras.length; j += 1) {
                        const ex = extras[j];
                        if (ex !== cursor) {
                            tbody.insertBefore(ex, cursor);
                        } else {
                            cursor = cursor.nextElementSibling;
                        }
                    }
                    reused += 1;
                } else {
                    const parsedNodes = parseHtmlNodes(item.extraHtml ? `${item.rowHtml}${item.extraHtml}` : item.rowHtml);
                    const newTr = parsedNodes[0] || null;
                    const newExtras = parsedNodes.slice(1);

                    if (rec) {
                        const anchor = (rec.tr && rec.tr.parentNode === tbody) ? rec.tr : cursor;
                        parsedNodes.forEach((node) => {
                            tbody.insertBefore(node, anchor);
                        });
                        if (rec.tr && rec.tr.parentNode === tbody) tbody.removeChild(rec.tr);
                        (rec.extraNodes || []).forEach((ex) => {
                            if (ex && ex.parentNode === tbody) tbody.removeChild(ex);
                        });
                        if (anchor === cursor) {
                            cursor = parsedNodes.length
                                ? parsedNodes[parsedNodes.length - 1].nextElementSibling
                                : cursor;
                        }
                        patched += 1;
                    } else {
                        parsedNodes.forEach((node) => {
                            tbody.insertBefore(node, cursor);
                        });
                        inserted += 1;
                    }
                    if (newTr) {
                        newTr._ashanRowKey = item.key;
                        newTr._ashanOrigIdx = item.origIdx;
                        existingMap.set(item.key, { tr: newTr, extraNodes: newExtras, fp: item.fp });
                    }
                }
            }

            tbody._ashanRowMap = existingMap;
            tbody._ashanOrigCounter = desired.length;

            if (table && table._ashanSortState && !opts.resetSort) {
                applySortState(table);
            }
            if (table) {
                syncStickyOffsets(table);
            }

            if (scrollEl) {
                if (scrollEl.scrollLeft !== savedScrollLeft) scrollEl.scrollLeft = savedScrollLeft;
                if (scrollEl.scrollTop !== savedScrollTop) scrollEl.scrollTop = savedScrollTop;
            }

            return {
                mutated: (removed + patched + inserted) > 0,
                reused,
                patched,
                inserted,
                removed,
            };
        }

        function bindWheelScroll(scrollTarget, theadTarget) {
            const scrollEl = resolveEl(scrollTarget);
            const theadEl = resolveEl(theadTarget);
            if (!scrollEl || !theadEl) return;
            if (theadEl._ashanWheelScrollEl === scrollEl) return;
            if (theadEl._ashanWheelHandler) {
                theadEl.removeEventListener("wheel", theadEl._ashanWheelHandler);
            }
            const onWheel = (e) => {
                if (e._ashanWheelHandled || e.defaultPrevented) return;
                if (scrollEl.scrollWidth > scrollEl.clientWidth && Math.abs(e.deltaY) > Math.abs(e.deltaX) && e.deltaY !== 0) {
                    e._ashanWheelHandled = true;
                    e.preventDefault();
                    scrollEl.scrollLeft += e.deltaY;
                }
            };
            theadEl._ashanWheelHandler = onWheel;
            theadEl._ashanWheelScrollEl = scrollEl;
            theadEl._ashanWheelBound = true;
            theadEl.addEventListener("wheel", onWheel, { passive: false });
        }

        function ensureContainerResizeObserver(scrollEl, bottomMargin, minHeight, useImportant) {
            if (!scrollEl || scrollEl._ashanResizeObserver || typeof window.ResizeObserver !== "function") return;
            const ro = new window.ResizeObserver(() => {
                const rect = scrollEl.getBoundingClientRect();
                if (rect.width <= 0) return;
                scheduleViewportHeight(scrollEl, bottomMargin, minHeight, useImportant);
            });
            ro.observe(scrollEl);
            if (scrollEl.parentElement) {
                ro.observe(scrollEl.parentElement);
            }
            scrollEl._ashanResizeObserver = ro;
        }

        function scheduleViewportHeight(scrollTarget, bottomMargin = 24, minHeight = 360, useImportant = false) {
            const scrollEl = resolveEl(scrollTarget);
            if (!scrollEl) return;
            ensureContainerResizeObserver(scrollEl, bottomMargin, minHeight, useImportant);
            const tableEl = scrollEl.querySelector("table.picker-data-table, table.ashan-data-table, table.contract-main-table, table.si-data-table, table");
            if (scrollEl._ashanHeightRaf) {
                cancelAnimationFrame(scrollEl._ashanHeightRaf);
            }
            scrollEl._ashanHeightRaf = requestAnimationFrame(() => {
                scrollEl._ashanHeightRaf = 0;
                const rect = scrollEl.getBoundingClientRect();
                // Hidden / unmounted container guard: avoid poisoning _ashanLastHeight when width is 0
                if (rect.width <= 0 && scrollEl.offsetParent === null) {
                    scrollEl._ashanLastHeight = null;
                    return;
                }
                const finalHeight = Math.max(minHeight, Math.floor(window.innerHeight - rect.top - bottomMargin));
                if (scrollEl._ashanLastHeight !== finalHeight) {
                    scrollEl._ashanLastHeight = finalHeight;
                    if (useImportant) {
                        scrollEl.style.setProperty("height", `${finalHeight}px`, "important");
                        scrollEl.style.setProperty("max-height", `${finalHeight}px`, "important");
                    } else {
                        scrollEl.style.height = `${finalHeight}px`;
                    }
                }
                if (tableEl) {
                    syncCanonicalColgroup(tableEl);
                    syncStickyOffsets(tableEl);
                }
            });
        }

        return {
            syncHeader,
            syncFooter,
            syncCanonicalColgroup,
            syncStickyOffsets,
            resolveCanonicalColSpec,
            resetSort,
            applySortState,
            reconcileBody,
            bindWheelScroll,
            scheduleViewportHeight,
        };
    })();

    /**
     * Declarative Table & Profile Runtime for采购/月结/电汇/报销 Workbenches (Issue #36).
     * Unifies header caching, keyed row reconciliation, footer diffing, wheel scroll,
     * requestAnimationFrame viewport sizing, and company context switching.
     */
    AshanUI.createTableProfileRuntime = function (profile) {
        profile = profile || {};
        const kt = AshanUI.keyedTable;

        return {
            render(rows, renderOpts) {
                renderOpts = renderOpts || {};
                const sel = typeof profile.getSelectors === "function" ? profile.getSelectors() : (profile.selectors || {});
                const headerSpec = typeof profile.getHeaderSpec === "function" ? profile.getHeaderSpec() : null;
                if (headerSpec && sel.thead) {
                    kt.syncHeader(sel.thead, headerSpec.key, headerSpec.html);
                }

                const list = Array.isArray(rows) ? rows : [];
                let diffStats = { mutated: false, reused: 0, patched: 0, inserted: 0, removed: 0 };
                if (sel.tbody) {
                    const emptySpec = list.length === 0 && typeof profile.getEmptySpec === "function"
                        ? profile.getEmptySpec()
                        : { key: "__EMPTY__", html: "" };
                    diffStats = kt.reconcileBody(sel.tbody, list, {
                        scrollEl: sel.scrollEl,
                        getKey: profile.getRowKey,
                        buildRowHtml: profile.buildRowHtml,
                        buildExtraHtml: profile.buildExtraHtml,
                        emptyKey: emptySpec.key,
                        emptyHtml: emptySpec.html,
                        resetSort: Boolean(renderOpts.resetSort),
                    });
                }

                if (sel.tfoot && typeof profile.getFooterSpec === "function") {
                    const footerSpec = profile.getFooterSpec(list);
                    kt.syncFooter(sel.tfoot, footerSpec ? footerSpec.key : "__EMPTY__", footerSpec ? footerSpec.html : "");
                }

                if (sel.scrollEl && sel.thead) {
                    kt.bindWheelScroll(sel.scrollEl, sel.thead);
                }
                if (profile.hoverTooltip !== false) {
                    const scrollNode = typeof sel.scrollEl === "string"
                        ? (typeof document !== "undefined" && typeof document.querySelector === "function"
                            ? document.querySelector(sel.scrollEl)
                            : null)
                        : (sel.scrollEl && sel.scrollEl.jquery ? sel.scrollEl[0] || null : sel.scrollEl);
                    const tbodyNode = typeof sel.tbody === "string"
                        ? (typeof document !== "undefined" && typeof document.querySelector === "function"
                            ? document.querySelector(sel.tbody)
                            : null)
                        : (sel.tbody && sel.tbody.jquery ? sel.tbody[0] || null : sel.tbody);
                    const tooltipRoot = scrollNode || (tbodyNode && tbodyNode.closest ? tbodyNode.closest("table") : null);
                    if (tooltipRoot && typeof tooltipRoot === "object" && !tooltipRoot._ashanHoverTooltipBound) {
                        tooltipRoot._ashanHoverTooltipBound = true;
                        AshanUI.bindHoverTooltip($(tooltipRoot), profile.tooltipOptions);
                    }
                }
                this.adjustHeight();

                if (typeof profile.onAfterRender === "function") {
                    profile.onAfterRender(diffStats, list);
                }
                return diffStats;
            },

            adjustHeight() {
                const sel = typeof profile.getSelectors === "function" ? profile.getSelectors() : (profile.selectors || {});
                if (!sel.scrollEl) return;
                kt.scheduleViewportHeight(
                    sel.scrollEl,
                    profile.bottomMargin !== undefined ? profile.bottomMargin : 24,
                    profile.minHeight !== undefined ? profile.minHeight : 360,
                    Boolean(profile.useImportantHeight)
                );
            },

            bindWheel() {
                const sel = typeof profile.getSelectors === "function" ? profile.getSelectors() : (profile.selectors || {});
                if (sel.scrollEl && sel.thead) {
                    kt.bindWheelScroll(sel.scrollEl, sel.thead);
                }
            },

            bindResize() {
                if (this._resizeBound) return;
                this._resizeBound = true;
                this._onResizeHandler = () => this.adjustHeight();
                this._onSidebarExpandHandler = () => window.requestAnimationFrame(this._onResizeHandler);
                window.addEventListener("resize", this._onResizeHandler);
                document.addEventListener("ashan-layout-resize", this._onResizeHandler);
                if (window.jQuery) {
                    jQuery(document).on("sidebar-expand", this._onSidebarExpandHandler);
                }
            },

            bindCompanySync(opts) {
                opts = opts || {};
                const ns = opts.namespace || profile.name || "workbench";
                this._companySyncOpts = opts;
                this._companySyncNs = ns;
                if (opts.selectEl) {
                    this._companySelectEl = opts.selectEl;
                    jQuery(opts.selectEl).off(`change.${ns}Comp`).on(`change.${ns}Comp`, function () {
                        const val = jQuery(this).val();
                        if (typeof opts.onSelectCompany === "function") {
                            opts.onSelectCompany(val);
                        }
                    });
                }
                if (!this._ctxBound) {
                    this._ctxBound = true;
                    this._onWorkContextChangedHandler = (event) => {
                        const activeOpts = this._companySyncOpts || opts;
                        const selectedCompany = event.detail && event.detail.company ? event.detail.company : "All";
                        const workDate = event.detail && event.detail.work_date ? event.detail.work_date : "";
                        if (typeof activeOpts.onContextChange === "function") {
                            activeOpts.onContextChange(selectedCompany, event.detail);
                        }
                        if (typeof activeOpts.onWorkDateChange === "function" && workDate) {
                            activeOpts.onWorkDateChange(workDate, event.detail);
                        }
                    };
                    document.addEventListener("ashan-work-context-changed", this._onWorkContextChangedHandler);
                }
            },

            destroy() {
                if (this._onResizeHandler) {
                    const win = typeof window !== "undefined" ? window : null;
                    if (win && typeof win.removeEventListener === "function") {
                        win.removeEventListener("resize", this._onResizeHandler);
                    }
                    if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
                        document.removeEventListener("ashan-layout-resize", this._onResizeHandler);
                    }
                    this._onResizeHandler = null;
                }
                if (this._onSidebarExpandHandler && typeof window !== "undefined" && window.jQuery) {
                    jQuery(document).off("sidebar-expand", this._onSidebarExpandHandler);
                    this._onSidebarExpandHandler = null;
                }
                if (this._onWorkContextChangedHandler) {
                    if (typeof document !== "undefined" && typeof document.removeEventListener === "function") {
                        document.removeEventListener("ashan-work-context-changed", this._onWorkContextChangedHandler);
                    }
                    this._onWorkContextChangedHandler = null;
                }
                if (this._companySelectEl && this._companySyncNs && typeof window !== "undefined" && window.jQuery) {
                    jQuery(this._companySelectEl).off(`change.${this._companySyncNs}Comp`);
                }
                this._companySelectEl = null;
                this._companySyncNs = null;
                this._companySyncOpts = null;

                const sel = typeof profile.getSelectors === "function" ? profile.getSelectors() : (profile.selectors || {});
                let scrollEl = null;
                if (sel && sel.scrollEl) {
                    if (typeof sel.scrollEl === "string") {
                        scrollEl = (typeof document !== "undefined" && typeof document.querySelector === "function")
                            ? document.querySelector(sel.scrollEl)
                            : null;
                    } else if (sel.scrollEl.jquery) {
                        scrollEl = sel.scrollEl[0] || null;
                    } else {
                        scrollEl = sel.scrollEl;
                    }
                }
                if (scrollEl) {
                    if (scrollEl._ashanHeightRaf && typeof cancelAnimationFrame === "function") {
                        cancelAnimationFrame(scrollEl._ashanHeightRaf);
                        scrollEl._ashanHeightRaf = 0;
                    }
                    if (scrollEl._ashanResizeObserver && typeof scrollEl._ashanResizeObserver.disconnect === "function") {
                        scrollEl._ashanResizeObserver.disconnect();
                        scrollEl._ashanResizeObserver = null;
                    }
                }

                this._resizeBound = false;
                this._ctxBound = false;
            },
        };
    };

    AshanUI.showInvoiceQuotaOccupancyModal = function (snapshot, options = {}) {
        const snap = snapshot || {};
        const esc = (v) => frappe.utils.escape_html(v == null ? "" : String(v));
        const occupancies = Array.isArray(snap.occupancies) ? snap.occupancies : [];
        const isOver = Boolean(snap.is_overclaimed);
        const billLabel = snap.bill_no || snap.pi_name || "-";
        const piName = snap.pi_name || "";

        const rowsHtml = occupancies.length ? occupancies.map((occ, idx) => {
            const st = occ.status_label || "-";
            const stCls = st === "草稿"
                ? "ashan-status-amber"
                : (st === "已结清" ? "ashan-status-green" : "ashan-status-blue");
            const bizCls = occ.biz_mode_label === "电汇" ? "ashan-status-purple" : "ashan-status-blue";
            return `
                <tr>
                    <td class="ashan-cell-center">${idx + 1}</td>
                    <td><span class="ashan-link-drill ashan-quota-doc-link" data-doctype="Reimbursement Request" data-name="${esc(occ.rr_name)}">${esc(occ.rr_name)}</span></td>
                    <td class="ashan-cell-center"><span class="ashan-status-badge ${bizCls}">${esc(occ.biz_mode_label || "报销")}</span></td>
                    <td class="ashan-cell-center"><span class="ashan-status-badge ${stCls}">${esc(st)}</span></td>
                    <td>${esc(occ.owner_fullname || occ.owner || "-")}</td>
                    <td class="ashan-cell-center">${esc(occ.posting_date || "-")}</td>
                    <td>${esc(occ.title || "-")}</td>
                    <td class="ashan-money-cell ashan-fw-700">${AshanUI.formatMoney(occ.occupied_amount || 0)}</td>
                </tr>
            `;
        }).join("") : `<tr><td colspan="8" class="ashan-empty-cell">暂无有效整算单占用记录</td></tr>`;

        const bannerHtml = options.error_message
            ? `<div class="ashan-dialog-note ${isOver ? "ashan-dialog-note--warn" : "ashan-dialog-note--info"}">${esc(options.error_message)}</div>`
            : (isOver
                ? `<div class="ashan-dialog-note ashan-dialog-note--warn">该发票当前累计占用已超出发票总额（超额 ${AshanUI.formatMoney(snap.overclaimed_amount || 0)}），请核对下方单据并作废多余重复单据后再继续操作。</div>`
                : `<div class="ashan-dialog-note ashan-dialog-note--info">同一发票支持拆分多张报销/电汇单，但累计占用不得超过发票可报销总额。点击下方单号可直接穿透查看详情。</div>`);

        const bodyHtml = `
            ${bannerHtml}
            <div class="ashan-quota-summary-grid">
                <div class="ashan-quota-summary-cell">
                    <div class="ashan-quota-summary-label">发票号码 / 采购发票</div>
                    <div class="ashan-quota-summary-val">
                        ${esc(billLabel)}
                        ${piName ? ` (<span class="ashan-link-drill ashan-quota-doc-link" data-doctype="Purchase Invoice" data-name="${esc(piName)}">${esc(piName)}</span>)` : ""}
                    </div>
                </div>
                <div class="ashan-quota-summary-cell">
                    <div class="ashan-quota-summary-label">发票总额</div>
                    <div class="ashan-quota-summary-val">${AshanUI.formatMoney(snap.grand_total || 0)}</div>
                </div>
                <div class="ashan-quota-summary-cell">
                    <div class="ashan-quota-summary-label">已占用额度 (${occupancies.length} 笔)</div>
                    <div class="ashan-quota-summary-val ${isOver ? "ashan-text-red" : "ashan-text-blue"}">${AshanUI.formatMoney(snap.occupied_amount || 0)}</div>
                </div>
                <div class="ashan-quota-summary-cell">
                    <div class="ashan-quota-summary-label">剩余可用额度</div>
                    <div class="ashan-quota-summary-val ${flt(snap.available_amount) > 0 ? "ashan-text-green" : "ashan-text-red"}">${AshanUI.formatMoney(snap.available_amount || 0)}</div>
                </div>
            </div>
            <div class="ashan-table-scroll-box">
                <table class="table table-bordered ashan-modal-table">
                    <thead>
                        <tr>
                            <th class="ashan-cell-center">#</th>
                            <th>整算单号</th>
                            <th class="ashan-cell-center">类型</th>
                            <th class="ashan-cell-center">状态</th>
                            <th>经办人</th>
                            <th class="ashan-cell-center">单据日期</th>
                            <th>事由 / 标题</th>
                            <th class="ashan-cell-right">占用金额</th>
                        </tr>
                    </thead>
                    <tbody>${rowsHtml}</tbody>
                </table>
            </div>
        `;

        const dlg = new frappe.ui.Dialog({
            title: __("发票额度占用明细 · {0}", [billLabel]),
            size: "large",
            static: true,
            fields: [{ fieldtype: "HTML", fieldname: "quota_html", options: bodyHtml }],
            primary_action_label: __("关闭"),
            primary_action: () => dlg.hide(),
        });
        dlg.$wrapper.addClass("ashan-modal-above-drawer");
        dlg.show();
        dlg.$wrapper.on("click", ".ashan-quota-doc-link", function () {
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (!dt || !nm) return;
            dlg.hide();
            if (typeof options.onOpenDoc === "function") {
                options.onOpenDoc(dt, nm);
            } else if (typeof AshanUI.openDocumentWorkspaceDrawer === "function") {
                AshanUI.openDocumentWorkspaceDrawer({ doctype: dt, name: nm });
            } else {
                frappe.set_route("Form", dt, nm);
            }
        });
    };

    AshanUI.amountToChineseUpper = function (amount) {
        const text = String(amount ?? "").trim() || "0";
        if (!/^[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?$/.test(text)) {
            throw new RangeError("打印金额格式无效");
        }
        const [whole, fraction = ""] = text.replace(/^[+-]|,/g, "").split(".");
        const cents = BigInt(whole) * 100n + BigInt(fraction.padEnd(2, "0").slice(0, 2))
            + (Number(fraction[2] || 0) >= 5 ? 1n : 0n);
        if (!cents) return "零元整";
        if (cents >= 10n ** 18n) throw new RangeError("打印金额超出大写金额范围");
        const digits = "零壹贰叁肆伍陆柒捌玖";
        const units = ["", "万", "亿", "万亿"];
        const groups = (cents / 100n).toString().match(/.{1,4}(?=(?:.{4})*$)/g);
        let yuan = "";
        let skipped = false;
        groups.forEach((group, i) => {
            if (!Number(group)) {
                skipped = true;
                return;
            }
            if (yuan && (skipped || group[0] === "0")) yuan += "零";
            skipped = false;
            let part = "";
            for (const [j, n] of [...group].entries()) {
                if (n !== "0") part += digits[n] + ["", "拾", "佰", "仟"][group.length - j - 1];
                else if (part && !part.endsWith("零")) part += "零";
            }
            yuan += part.replace(/零$/, "") + units[groups.length - i - 1];
        });
        const jiao = Number(cents / 10n % 10n);
        const fen = Number(cents % 10n);
        let suffix = jiao ? digits[jiao] + "角" : "";
        if (fen) suffix += (!jiao && yuan ? "零" : "") + digits[fen] + "分";
        return (text.startsWith("-") ? "负" : "") + (yuan ? yuan + "元" : "") + (suffix || "整");
    };

    AshanUI.formatPrintCountBadge = function (printCount, docstatus) {
        const count = Math.max(0, parseInt(printCount || 0, 10) || 0);
        const ds = Number(docstatus);
        if (ds === 0) {
            return `<span class="ashan-print-count-pill" title="草稿单据仅支持预览打印，不计入正式打印次数">草稿未计次</span>`;
        }
        if (ds === 2) {
            return `<span class="ashan-print-count-pill" title="作废底稿打印不计入正式打印次数">已打印 ${count} 次</span>`;
        }
        if (count <= 0) {
            return `<span class="ashan-print-count-pill" title="尚未执行正式打印">未打印</span>`;
        }
        const cls = count > 1 ? "is-reprint" : "is-printed";
        const text = count > 1 ? `已打印 ${count} 次（含补打）` : `已打印 1 次`;
        return `<span class="ashan-print-count-pill ${cls}" title="${frappe.utils.escape_html(text)}">${frappe.utils.escape_html(text)}</span>`;
    };

    function _buildReimbursementPrintCss() {
        return `
            @page { size: A4 landscape; margin: 6mm 8mm; }
            * { box-sizing: border-box; }
            body {
                margin: 0;
                padding: 0;
                background: #ffffff;
                color: #000000;
                font-family: "SimSun", "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif;
                font-size: 13px;
                line-height: 1.25;
                -webkit-print-color-adjust: exact;
                print-color-adjust: exact;
            }
            .ashan-reim-voucher-sheet {
                position: relative;
                width: 100%;
                max-width: 1120px;
                background: #ffffff;
                color: #000000;
                font-family: "SimSun", "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif;
                font-variant-emoji: text;
                font-size: 13px;
                line-height: 1.25;
            }
            @media print {
                .ashan-reim-voucher-sheet {
                    border: none;
                    padding: 0;
                    margin: 0;
                    max-width: none;
                    width: 100%;
                }
            }
            .ashan-voucher-watermark {
                position: fixed;
                top: 42%;
                left: 50%;
                transform: translate(-50%, -50%) rotate(-20deg);
                font-size: 52px;
                font-weight: 800;
                letter-spacing: 8px;
                color: rgba(0, 0, 0, 0.10);
                border: 4px solid rgba(0, 0, 0, 0.12);
                padding: 10px 26px;
                pointer-events: none;
                white-space: nowrap;
                z-index: 2;
            }
            .ashan-voucher-watermark.is-cancelled {
                color: rgba(0, 0, 0, 0.14);
                border-color: rgba(0, 0, 0, 0.16);
            }
            .ashan-voucher-print-tag {
                display: inline-block;
                padding: 0 5px;
                border: 1px solid #000000;
                border-radius: 0;
                font-size: 12px;
                font-weight: 700;
                color: #000000;
                background: #ffffff;
                white-space: nowrap;
            }
            .ashan-voucher-print-tag.is-reprint { border-color: #000000; color: #000000; }
            .ashan-fit-cell { overflow: hidden; white-space: nowrap; }
            .ashan-fit-txt { display: inline-block; white-space: inherit; vertical-align: middle; }
            .ashan-fit-multiline { max-height: 30px; overflow: hidden; line-height: 1.18; word-break: break-word; }
            .ashan-fit-multiline.is-tall { max-height: 50px; }
            .ashan-voucher-num { text-align: right; font-variant-numeric: tabular-nums; white-space: nowrap; }
            .ashan-voucher-center { text-align: center; white-space: nowrap; }
            .ashan-voucher-footer-meta {
                display: grid;
                grid-template-columns: 1fr auto 1fr;
                align-items: center;
                gap: 8px;
                margin-top: 8px;
                font-size: 12.5px;
                color: #000000;
            }
            .ashan-voucher-footer-left { text-align: left; white-space: nowrap; }
            .ashan-voucher-footer-center { text-align: center; white-space: nowrap; }
            .ashan-voucher-footer-right { text-align: right; white-space: nowrap; }
            .ashan-col-w2 { width: 2%; }
            .ashan-col-w2p25 { width: 2.25%; }
            .ashan-col-w2p75 { width: 2.75%; }
            .ashan-col-w3 { width: 3%; }
            .ashan-col-w3p5 { width: 3.5%; }
            .ashan-col-w4 { width: 4%; }
            .ashan-col-w4p25 { width: 4.25%; }
            .ashan-col-w4p5 { width: 4.5%; }
            .ashan-col-w5 { width: 5%; }
            .ashan-col-w5p5 { width: 5.5%; }
            .ashan-col-w5p75 { width: 5.75%; }
            .ashan-col-w6 { width: 6%; }
            .ashan-col-w6p75 { width: 6.75%; }
            .ashan-col-w7 { width: 7%; }
            .ashan-col-w7p5 { width: 7.5%; }
            .ashan-col-w8 { width: 8%; }
            .ashan-col-w8p5 { width: 8.5%; }
            .ashan-col-w9 { width: 9%; }
            .ashan-col-w10 { width: 10%; }
            .ashan-col-w10p25 { width: 10.25%; }
            .ashan-col-w10p5 { width: 10.5%; }
            .ashan-col-w11 { width: 11%; }
            .ashan-col-w11p5 { width: 11.5%; }
            .ashan-col-w12 { width: 12%; }
            .ashan-col-w14 { width: 14%; }
            .ashan-col-w15 { width: 15%; }
            .ashan-col-w16p5 { width: 16.5%; }
            .ashan-col-w17 { width: 17%; }
            .ashan-col-w18 { width: 18%; }
            .ashan-col-w20 { width: 20%; }
            .ashan-col-w20p5 { width: 20.5%; }
            .ashan-col-w22 { width: 22%; }
            .ashan-col-w24 { width: 24%; }
            .ashan-excel-sheet-table, .ashan-excel-detail-table, .ashan-ringi-cashier-bar {
                width: 100%; border-collapse: collapse; table-layout: fixed; border: 2px solid #000000; margin: 0;
            }
            .ashan-excel-detail-table { border-top: none; }
            .ashan-excel-detail-table.is-standalone { border-top: 2px solid #000000; margin-bottom: 8px; }
            .ashan-ringi-cashier-bar { border-top: none; page-break-inside: avoid; }
            .ashan-excel-sheet-table th, .ashan-excel-sheet-table td,
            .ashan-excel-detail-table th, .ashan-excel-detail-table td,
            .ashan-ringi-cashier-bar th, .ashan-ringi-cashier-bar td {
                border: 1px solid #000000; padding: 0 5px; vertical-align: middle; color: #000000;
                font-family: inherit; font-size: 13px; box-sizing: border-box; overflow: hidden;
            }
            tr.ashan-xl-h26 { height: 26px; }
            .ashan-xl-h26 th:not([rowspan]), .ashan-xl-h26 td:not([rowspan]) { height: 26px; }
            tr.ashan-xl-h24 { height: 24px; }
            .ashan-xl-h24 th:not([rowspan]), .ashan-xl-h24 td:not([rowspan]) { height: 24px; }
            tr.ashan-xl-h30 { height: 30px; }
            .ashan-xl-h30 th:not([rowspan]), .ashan-xl-h30 td:not([rowspan]) { height: 30px; }
            tr.ashan-xl-h34 { height: 34px; }
            .ashan-xl-h34 th:not([rowspan]), .ashan-xl-h34 td:not([rowspan]) { height: 34px; }
            tr.ashan-xl-h28 { height: 28px; }
            .ashan-xl-h28 th:not([rowspan]), .ashan-xl-h28 td:not([rowspan]) { height: 28px; }
            .ashan-ringi-label { background: #f8fafc; font-weight: 700; font-size: 13px; text-align: center; white-space: nowrap; color: #000000; }
            .ashan-ringi-val { font-size: 13px; font-weight: 400; color: #000000; }
            .ashan-ringi-title-cell { padding: 3px 8px !important; text-align: left; }
            .ashan-ringi-title-top { display: flex; justify-content: space-between; align-items: center; gap: 8px; font-size: 12.5px; line-height: 1.15; color: #000000; }
            .ashan-ringi-company { font-size: 13px; font-weight: 700; color: #000000; line-height: 1.2; }
            .ashan-ringi-main-title { font-size: 20px; font-weight: 700; letter-spacing: 2px; color: #000000; line-height: 1.3; margin-top: 2px; }
            .ashan-ringi-vertical {
                writing-mode: vertical-lr; text-orientation: upright; text-align: center; vertical-align: middle;
                letter-spacing: 3px; font-weight: 700; font-size: 13px; background: #f8fafc; padding: 2px 0 !important; white-space: nowrap; color: #000000;
            }
            .ashan-ringi-sign-head { background: #f8fafc; font-weight: 700; font-size: 13px; text-align: center; white-space: nowrap; color: #000000; }
            .ashan-ringi-sign-box { text-align: center; vertical-align: middle; color: #000000; }
            .ashan-ringi-sign-date { text-align: center; vertical-align: middle; font-size: 12px; color: #000000; white-space: nowrap; }
            .ashan-ringi-thick-bottom { border-bottom: 2px solid #000000 !important; }
            .ashan-ringi-paycell { text-align: center; font-size: 13px; font-weight: 400; color: #000000; white-space: nowrap; padding: 0 2px !important; }
            .ashan-ringi-paycell.is-checked { font-weight: 700; color: #000000; background: #f1f5f9; }
            .ashan-ringi-amount-upper { font-size: 13.5px; font-weight: 700; color: #000000; }
            .ashan-ringi-amount-num { font-size: 14px; font-weight: 700; font-variant-numeric: tabular-nums; color: #000000; }
            .ashan-ringi-subject-val { font-size: 14px; font-weight: 700; padding: 0 8px !important; color: #000000; }
            .ashan-ringi-detail-head th {
                background: #f8fafc; font-weight: 700; font-size: 13px; text-align: center; height: 30px; color: #000000;
                border-top: none !important; border-bottom: 1.5px solid #000000 !important; white-space: nowrap;
            }
            .ashan-ringi-main-title-center { font-size: 22px; font-weight: 700; letter-spacing: 14px; text-indent: 14px; color: #000000; text-align: center; line-height: 1.25; }
            .ashan-ringi-payline { text-align: center; font-size: 13px; font-weight: 400; color: #000000; white-space: nowrap; letter-spacing: 0.5px; }
            .ashan-ringi-payopt-gap { display: inline-block; width: 48px; }
            .ashan-ringi-cashier-inline th { background: #f8fafc; font-weight: 700; text-align: center; height: 34px; }
            .ashan-ringi-cashier-inline td { height: 34px; }
            .ashan-excel-detail-table.is-standalone .ashan-ringi-detail-head th { border-top: 2px solid #000000 !important; }
            .ashan-ringi-detail-row td { height: 28px; font-size: 13px; color: #000000; border-bottom: 1px dotted #64748b !important; }
            .ashan-ringi-detail-row.is-last td { border-bottom: 1.5px solid #000000 !important; }
            .ashan-voucher-total-row td {
                height: 30px; background: #f8fafc; font-weight: 700; font-size: 13px; color: #000000; border-bottom: 2px solid #000000 !important;
            }
            .ashan-ringi-cashier-bar th { background: #f8fafc; font-weight: 700; text-align: center; height: 34px; border-top: none !important; color: #000000; }
            .ashan-ringi-cashier-bar td { height: 34px; border-top: none !important; color: #000000; }
            .ashan-ringi-cashier-sign { text-align: right; vertical-align: bottom !important; padding-bottom: 4px !important; color: #000000; }
            .ashan-voucher-section-title { font-size: 13.5px; font-weight: 700; color: #000000; margin: 8px 0 4px; padding-left: 6px; border-left: 3px solid #000000; }
            .ashan-voucher-settlement-table { width: 100%; border-collapse: collapse; margin-bottom: 8px; font-size: 13px; table-layout: fixed; border: 1.5px solid #000000; color: #000000; }
            .ashan-voucher-settlement-table th, .ashan-voucher-settlement-table td { border: 1px solid #000000; padding: 4px 6px; height: 28px; vertical-align: middle; color: #000000; }
            .ashan-voucher-settlement-table th { background: #f8fafc; font-weight: 700; text-align: center; }
            .ashan-exec-hero { display: flex; justify-content: space-between; align-items: stretch; gap: 14px; border-bottom: 2px solid #000000; padding-bottom: 8px; margin-bottom: 8px; color: #000000; }
            .ashan-exec-hero-left { display: flex; flex-direction: column; justify-content: space-between; gap: 4px; }
            .ashan-exec-company { font-size: 13.5px; font-weight: 700; color: #000000; }
            .ashan-exec-title-row { display: flex; align-items: center; flex-wrap: wrap; gap: 10px; }
            .ashan-exec-title { margin: 0; font-size: 20px; font-weight: 700; letter-spacing: 1px; color: #000000; }
            .ashan-exec-meta-line { font-size: 13px; display: flex; align-items: center; flex-wrap: wrap; gap: 8px 12px; color: #000000; }
            .ashan-exec-amount-box { border: 2px solid #000000; background: #f8fafc; padding: 6px 14px; min-width: 280px; display: flex; flex-direction: column; justify-content: center; align-items: flex-end; gap: 2px; color: #000000; }
            .ashan-exec-amount-label { font-size: 12.5px; font-weight: 700; color: #000000; }
            .ashan-exec-amount-num { font-size: 19px; font-weight: 700; font-variant-numeric: tabular-nums; color: #000000; }
            .ashan-exec-amount-upper { font-size: 13.5px; font-weight: 700; color: #000000; }
            .ashan-exec-summary-grid { display: grid; grid-template-columns: 1.5fr 1fr 1fr; gap: 6px 12px; border: 1.5px solid #000000; padding: 7px 10px; margin-bottom: 8px; color: #000000; }
            .ashan-exec-kv { display: flex; flex-direction: column; gap: 2px; }
            .ashan-exec-kv.is-full { grid-column: 1 / -1; }
            .ashan-exec-k { font-size: 12.5px; font-weight: 700; color: #000000; }
            .ashan-exec-v { font-size: 13.5px; font-weight: 700; color: #000000; }
            .ashan-exec-sign-grid { display: grid; grid-template-columns: repeat(4, 1fr); gap: 8px; margin-top: 8px; page-break-inside: avoid; color: #000000; }
            .ashan-exec-sign-card { border: 1.5px solid #000000; padding: 5px 8px; min-height: 64px; display: flex; flex-direction: column; justify-content: space-between; }
            .ashan-exec-sign-title { font-size: 12.5px; font-weight: 700; color: #000000; }
            .ashan-exec-sign-val { font-size: 13px; border-bottom: 1px solid #000000; min-height: 20px; color: #000000; }
            .ashan-exec-paymode-tbl { border: 1.5px solid #000000; border-collapse: collapse; height: 28px; }
            .ashan-exec-paymode-tbl th, .ashan-exec-paymode-tbl td { border: 1px solid #000000; color: #000000; padding: 0 10px !important; font-size: 13px; height: 28px; white-space: nowrap; }
        `;
    }

    /**
     * Excel "缩小字体填充" (Shrink-to-Fit) 运行时自适应引擎：
     * 严禁长文本折行撑高固定行高，确保单行单元格等比缩字/缩宽、多行限高格自动降字号贴合。
     */
    function _applyExcelShrinkToFit(rootEl) {
        if (!rootEl || typeof rootEl.querySelectorAll !== "function") return;
        const singleCells = rootEl.querySelectorAll(".ashan-fit-cell");
        singleCells.forEach((cell) => {
            const txt = cell.querySelector(".ashan-fit-txt");
            if (!txt) return;
            txt.style.fontSize = "";
            txt.style.transform = "";
            txt.style.transformOrigin = "";
            const cs = window.getComputedStyle(cell);
            const padL = parseFloat(cs.paddingLeft) || 0;
            const padR = parseFloat(cs.paddingRight) || 0;
            const availW = cell.clientWidth - padL - padR;
            if (availW <= 4) return;
            const basePx = parseFloat(window.getComputedStyle(txt).fontSize) || 13;
            let textW = txt.scrollWidth;
            if (textW > availW) {
                const targetPx = Math.max(6.0, Math.floor((basePx * availW / textW) * 10) / 10);
                txt.style.fontSize = `${targetPx}px`;
                textW = txt.scrollWidth;
                if (textW > availW) {
                    const ratio = Math.max(0.5, availW / textW);
                    txt.style.transformOrigin = "left center";
                    txt.style.transform = `scaleX(${ratio.toFixed(4)})`;
                }
            }
        });

        const multiBoxes = rootEl.querySelectorAll(".ashan-fit-multiline");
        multiBoxes.forEach((box) => {
            box.style.fontSize = "";
            const maxH = box.clientHeight || (box.classList.contains("is-tall") ? 50 : 30);
            if (maxH <= 4) return;
            let sz = parseFloat(window.getComputedStyle(box).fontSize) || 13;
            while (box.scrollHeight > maxH + 1 && sz > 8.5) {
                sz = Math.round((sz - 0.5) * 10) / 10;
                box.style.fontSize = `${sz}px`;
            }
        });
    }

    function _extractVoucherContext(data, printMeta = {}) {
        const esc = frappe.utils.escape_html;
        const fmtNum = (val) => AshanUI.formatMoney(val, false);
        const fitSpan = (htmlText, alignCls = "") => `<span class="ashan-fit-txt ${alignCls}">${htmlText}</span>`;
        const docstatus = Number(data.docstatus || 0);
        const totalAmt = flt(data.total_amount || 0, 2);
        const paidAmt = flt(data.paid_amount || 0, 2);
        const outAmt = flt(data.outstanding_amount || 0, 2);
        const statusText = docstatus === 0
            ? "草稿"
            : (docstatus === 2 ? "已作废" : (outAmt <= 0.0001 ? "已结清" : "待结款"));

        const rawBiz = String(data.custom_biz_mode || "").trim();
        const titleStr = String(data.title || "").trim();
        const isWire = rawBiz.includes("电汇") || (!rawBiz && titleStr.includes("电汇"));
        const isCash = !isWire && (rawBiz === "现金" || rawBiz === "现金支付" || rawBiz === "现金直付");
        const isReimburse = !isWire && !isCash;
        const expModeText = data.expense_mode_label || (isWire ? "电汇" : (isCash ? "现金" : "报销"));

        const companyShort = (data.company_abbr || "").trim()
            || (AshanUI.formatCompanyShort ? AshanUI.formatCompanyShort(data.company).shortName : "")
            || data.company
            || "-";
        const ownerDisplay = data.owner_fullname || data.owner || "-";
        const payeeDisplay = isReimburse ? String(data.reimbursement_payee || "").trim() : "";
        const row4Summary = isReimburse
            ? `公司：${companyShort}　　姓名：${payeeDisplay || ownerDisplay}`
            : `公司：${companyShort}　　经办：${ownerDisplay}`;

        const dateParts = String(data.posting_date || "").split("-");
        const y = dateParts[0] || "____";
        const m = dateParts[1] || "__";
        const d = dateParts[2] || "__";

        const currentCount = Math.max(0, parseInt(printMeta.print_count ?? data.print_count ?? 0, 10) || 0);
        const justPrinted = Boolean(printMeta.justPrinted);
        let printCountFooterText = "";
        if (docstatus === 0) {
            printCountFooterText = "草稿预览（不计正式次数）";
        } else if (docstatus === 2) {
            printCountFooterText = "已作废底稿（不计正式次数）";
        } else {
            const displayCount = justPrinted ? Math.max(1, currentCount) : (currentCount + 1);
            printCountFooterText = displayCount > 1 ? `第 ${displayCount} 次打印（补打）` : `第 1 次打印`;
        }

        const watermarkHtml = docstatus === 0
            ? `<div class="ashan-voucher-watermark">草稿 · 仅供核对</div>`
            : (docstatus === 2 ? `<div class="ashan-voucher-watermark is-cancelled">已作废</div>` : "");

        const trace = data.flow_trace || {};
        const upstreamList = Array.isArray(data.linked_upstream) ? data.linked_upstream : [];
        const downstreamList = Array.isArray(data.linked_downstream) ? data.linked_downstream : [];
        const allFlowNodes = []
            .concat(upstreamList)
            .concat(Array.isArray(trace.nodes) ? trace.nodes : [])
            .concat(downstreamList);
        const piNames = Array.from(new Set(
            allFlowNodes
                .filter((node) => node && node.doctype === "Purchase Invoice" && node.name)
                .map((node) => node.name)
                .concat((data.invoices || []).map((inv) => inv.source_pi).filter(Boolean))
        ));
        const peList = downstreamList.filter((node) => node && node.doctype === "Payment Entry");
        const paySummaryAccounts = (trace.payment_summary && Array.isArray(trace.payment_summary.accounts_used))
            ? trace.payment_summary.accounts_used
            : [];
        const peAccounts = Array.from(new Set(
            paySummaryAccounts.concat(peList.map((pe) => pe.account_name).filter(Boolean))
        ));
        const paymentAccounts = peAccounts.length ? peAccounts.join("、") : "";

        const payeeSet = [];
        (data.invoices || []).forEach((inv) => {
            const label = inv.supplier === "其他供应商" && inv.tax_seller_name
                ? `${inv.supplier}（${inv.tax_seller_name}）`
                : (inv.supplier || "");
            if (label && !payeeSet.includes(label)) payeeSet.push(label);
        });
        const payeesSummary = payeeSet.length ? payeeSet.join("、") : "-";

        const flatItems = [];
        let sumNet = 0;
        let sumTax = 0;
        let sumGross = 0;
        (data.invoices || []).forEach((inv) => {
            const invNoDisplay = inv.invoice_no || "无发票";
            const invTypeDisplay = inv.invoice_type || "-";
            (inv.items || []).forEach((it) => {
                const net = flt(it.amount || 0, 2);
                const tax = flt(it.tax_amount || 0, 2);
                const gross = flt(it.line_total || (net + tax), 2);
                sumNet = flt(sumNet + net, 2);
                sumTax = flt(sumTax + tax, 2);
                sumGross = flt(sumGross + gross, 2);
                flatItems.push({
                    item_name: it.item_name || "-",
                    spec: it.spec || "",
                    qty: flt(it.qty || 0),
                    rate: flt(it.rate || 0),
                    uom: it.uom || "个",
                    net,
                    tax,
                    gross,
                    remarks: it.remarks || "",
                    invoice_no: invNoDisplay,
                    invoice_type: invTypeDisplay,
                });
            });
        });

        const minDetailRows26 = Math.max(flatItems.length, 8);
        const buildExcelDetailRows26 = () => {
            const rowsOut = [];
            for (let i = 0; i < minDetailRows26; i += 1) {
                const it = flatItems[i];
                const isLast = i === minDetailRows26 - 1;
                const rowCls = `ashan-ringi-detail-row ashan-xl-h26 ${isLast ? "is-last" : ""}`;
                if (it) {
                    const specDisplay = it.spec && it.spec !== "-" ? esc(it.spec) : "";
                    const remDisplay = it.remarks && it.remarks !== "-" ? esc(it.remarks) : "";
                    rowsOut.push(`
                        <tr class="${rowCls}">
                            <td class="ashan-fit-cell">${fitSpan(esc(it.item_name))}</td>
                            <td colspan="2" class="ashan-fit-cell">${fitSpan(specDisplay)}</td>
                            <td class="ashan-voucher-num ashan-fit-cell">${fitSpan(it.qty.toFixed(2))}</td>
                            <td class="ashan-voucher-num ashan-fit-cell">${fitSpan(esc(fmtNum(it.rate)))}</td>
                            <td class="ashan-voucher-center ashan-fit-cell">${fitSpan(esc(it.uom))}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${fitSpan(esc(fmtNum(it.net)))}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${fitSpan(esc(fmtNum(it.tax)))}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${fitSpan(esc(fmtNum(it.gross)))}</td>
                            <td colspan="7" class="ashan-fit-cell">${fitSpan(remDisplay)}</td>
                            <td colspan="5" class="ashan-voucher-center ashan-fit-cell">${fitSpan(esc(it.invoice_no))}</td>
                            <td class="ashan-voucher-center ashan-fit-cell">${fitSpan(esc(it.invoice_type))}</td>
                        </tr>
                    `);
                } else {
                    rowsOut.push(`
                        <tr class="${rowCls}">
                            <td></td><td colspan="2"></td><td></td><td></td><td></td>
                            <td colspan="2"></td><td colspan="2"></td><td colspan="2"></td>
                            <td colspan="7"></td><td colspan="5"></td><td></td>
                        </tr>
                    `);
                }
            }
            return rowsOut.join("");
        };

        const printedAtDisplay = esc(
            printMeta.printed_at
            || (justPrinted ? frappe.datetime.now_datetime().slice(0, 16) : (data.last_printed_at || frappe.datetime.now_datetime().slice(0, 16)))
        );

        const footerHtml = `
            <div class="ashan-voucher-footer-meta">
                <span class="ashan-voucher-footer-left">单号：${esc(data.rr_name || "-")}</span>
                <span class="ashan-voucher-footer-center">第 1 页 / 共 1 页</span>
                <span class="ashan-voucher-footer-right">打印时间：${printedAtDisplay} ｜ ${esc(printCountFooterText)}</span>
            </div>
        `;

        // 26-column (A..Z) unified single-table colgroup matching reverse-engineered user Excel grid (sum = 100.00%)
        const unifiedColgroup26Html = `
            <colgroup>
                <col class="ashan-col-w3p5"><col class="ashan-col-w10p5"><col class="ashan-col-w5"><col class="ashan-col-w3"><col class="ashan-col-w5p5"><col class="ashan-col-w7p5">
                <col class="ashan-col-w4">
                <col class="ashan-col-w3p5"><col class="ashan-col-w3p5"><col class="ashan-col-w2p75"><col class="ashan-col-w2p75">
                <col class="ashan-col-w4p25"><col class="ashan-col-w4p25">
                <col class="ashan-col-w3p5"><col class="ashan-col-w2"><col class="ashan-col-w2"><col class="ashan-col-w2"><col class="ashan-col-w2p25"><col class="ashan-col-w2p25"><col class="ashan-col-w2">
                <col class="ashan-col-w5"><col class="ashan-col-w2"><col class="ashan-col-w2"><col class="ashan-col-w2"><col class="ashan-col-w5p5">
                <col class="ashan-col-w7p5">
            </colgroup>
        `;

        const payIsReimburseForSheet = isReimburse;
        const payIsCashForSheet = isCash;
        const payIsWireForSheet = isWire;

        return {
            esc,
            fmtNum,
            fitSpan,
            data,
            docstatus,
            totalAmt,
            paidAmt,
            outAmt,
            upperAmount: AshanUI.amountToChineseUpper(totalAmt),
            statusText,
            isCash,
            isReimburse,
            isWire,
            payIsReimburseForSheet,
            payIsCashForSheet,
            payIsWireForSheet,
            expModeText,
            companyShort,
            ownerDisplay,
            payeeDisplay,
            row4Summary,
            y,
            m,
            d,
            watermarkHtml,
            paymentAccounts,
            payeesSummary,
            invCount: (data.invoices || []).length,
            itemCount: flatItems.length,
            minDetailRows26,
            sumNet,
            sumTax,
            sumGross,
            buildExcelDetailRows26,
            footerHtml,
            unifiedColgroup26Html,
        };
    }

    AshanUI.mountExcelPrintCss = function (cssText) {
        if (!cssText) return;
        let styleEl = document.getElementById("ashan-excel-print-dynamic-css");
        if (!styleEl) {
            styleEl = document.createElement("style");
            styleEl.id = "ashan-excel-print-dynamic-css";
            document.head.appendChild(styleEl);
        }
        if (styleEl.textContent !== cssText) {
            styleEl.textContent = cssText;
        }
    };

    AshanUI.applyExcelShrinkToFit = _applyExcelShrinkToFit;

    AshanUI.printExcelPayload = function (excelPrint, docTitle = "打印凭证") {
        if (!excelPrint || !excelPrint.html) return;
        const iframe = document.createElement("iframe");
        iframe.className = "ashan-print-staging-frame";
        document.body.appendChild(iframe);
        const doc = iframe.contentWindow.document;
        doc.open();
        doc.write(
            `<!DOCTYPE html><html><head><meta charset="utf-8"><title>${frappe.utils.escape_html(docTitle)}</title>`
            + `<style>${_buildReimbursementPrintCss()}\n${excelPrint.css || ""}</style></head><body>${excelPrint.html}</body></html>`
        );
        doc.close();
        _applyExcelShrinkToFit(doc.body);
        setTimeout(() => {
            try {
                _applyExcelShrinkToFit(doc.body);
                iframe.contentWindow.focus();
                iframe.contentWindow.print();
            } finally {
                setTimeout(() => {
                    if (iframe.parentNode) iframe.parentNode.removeChild(iframe);
                }, 3000);
            }
        }, 250);
    };

    AshanUI.buildReimbursementVoucherHtml = function (data, printMeta = {}) {
        if (data && data.excel_print && data.excel_print.html) {
            AshanUI.mountExcelPrintCss(data.excel_print.css || "");
            return data.excel_print.html;
        }
        const ctx = _extractVoucherContext(data, printMeta);
        const esc = ctx.esc;

        // Fallback: classic_ringi_full (全黑宋体 · 26列(A..Z)一体化格栅 · 上下左右居中 · 全格Shrink-to-Fit)
        return `
            <div class="ashan-reim-voucher-sheet is-ringi-full">
                ${ctx.watermarkHtml}
                <table class="ashan-excel-sheet-table">
                    ${ctx.unifiedColgroup26Html}
                    <tbody>
                        <!-- Area 1: Rows 1-4 (A..F = 35% | G = 发议部门 | H..Z = 6 signers) -->
                        <tr class="ashan-xl-h24">
                            <td colspan="6" rowspan="2" class="ashan-ringi-main-title-center">整算单</td>
                            <td rowspan="4" class="ashan-ringi-vertical ashan-ringi-thick-bottom">发议部门</td>
                            <th colspan="4" class="ashan-ringi-sign-head">担当</th>
                            <th colspan="2" class="ashan-ringi-sign-head">主任</th>
                            <th colspan="4" class="ashan-ringi-sign-head">代理</th>
                            <th colspan="4" class="ashan-ringi-sign-head">科 长</th>
                            <th colspan="4" class="ashan-ringi-sign-head">副经理</th>
                            <th class="ashan-ringi-sign-head">部署长</th>
                        </tr>
                        <tr class="ashan-xl-h34">
                            <td colspan="4" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="2" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="4" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="4" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="4" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td rowspan="2" class="ashan-ringi-sign-box"></td>
                        </tr>
                        <tr class="ashan-xl-h24">
                            <th colspan="2" class="ashan-ringi-label">发议日期</th>
                            <td colspan="4" class="ashan-ringi-val ashan-fit-cell">${ctx.fitSpan(`${esc(ctx.y)} 年 ${esc(ctx.m)} 月 ${esc(ctx.d)} 日`)}</td>
                        </tr>
                        <tr class="ashan-xl-h24">
                            <th colspan="2" class="ashan-ringi-label ashan-ringi-thick-bottom">报 销 人</th>
                            <td colspan="4" class="ashan-ringi-val ashan-fit-cell ashan-ringi-thick-bottom">${ctx.fitSpan(esc(ctx.row4Summary))}</td>
                            <td colspan="4" class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                            <td colspan="2" class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                            <td colspan="4" class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                            <td colspan="4" class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                            <td colspan="4" class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                            <td class="ashan-ringi-sign-date ashan-ringi-thick-bottom">月　日</td>
                        </tr>

                        <!-- Area 2: Rows 5-9 (A = 摘要 | B..M = Summary | N = 决裁 | O..Z = 3 signers) -->
                        <tr class="ashan-xl-h24">
                            <td rowspan="5" class="ashan-ringi-vertical ashan-ringi-thick-bottom">摘要</td>
                            <th rowspan="2" class="ashan-ringi-label">金 额</th>
                            <th class="ashan-ringi-label">大 写</th>
                            <td colspan="10" class="ashan-ringi-amount-upper ashan-fit-cell">${ctx.fitSpan(esc(ctx.upperAmount))}</td>
                            <td rowspan="4" class="ashan-ringi-vertical">决裁</td>
                            <th colspan="5" class="ashan-ringi-sign-head">经 理</th>
                            <th colspan="5" class="ashan-ringi-sign-head">部 长</th>
                            <th colspan="2" class="ashan-ringi-sign-head">总经理</th>
                        </tr>
                        <tr class="ashan-xl-h28">
                            <th class="ashan-ringi-label">小 写</th>
                            <td colspan="10" class="ashan-ringi-amount-num ashan-fit-cell">${ctx.fitSpan(esc(ctx.fmtNum(ctx.totalAmt)))}</td>
                            <td colspan="5" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="5" rowspan="2" class="ashan-ringi-sign-box"></td>
                            <td colspan="2" rowspan="2" class="ashan-ringi-sign-box"></td>
                        </tr>
                        <tr class="ashan-xl-h30">
                            <th class="ashan-ringi-label">供应商</th>
                            <td colspan="11" class="ashan-ringi-val ashan-fit-cell">${ctx.fitSpan(esc(ctx.payeesSummary))}</td>
                        </tr>
                        <tr class="ashan-xl-h26">
                            <th class="ashan-ringi-label">支给区分</th>
                            <td colspan="11" class="ashan-ringi-payline ashan-fit-cell">${ctx.fitSpan(`<span>${ctx.payIsReimburseForSheet ? "☑" : "□"} 报销</span><span class="ashan-ringi-payopt-gap"></span><span>${ctx.payIsCashForSheet ? "☑" : "□"} 现金</span><span class="ashan-ringi-payopt-gap"></span><span>${ctx.payIsWireForSheet ? "☑" : "□"} 电汇</span>`)}</td>
                            <td colspan="5" class="ashan-ringi-sign-date">月　　日</td>
                            <td colspan="5" class="ashan-ringi-sign-date">月　　日</td>
                            <td colspan="2" class="ashan-ringi-sign-date">月　　日</td>
                        </tr>
                        <tr class="ashan-xl-h30">
                            <th class="ashan-ringi-label ashan-ringi-thick-bottom">整算标题</th>
                            <td colspan="24" class="ashan-ringi-subject-val ashan-fit-cell ashan-ringi-thick-bottom">${ctx.fitSpan(esc(data.title || "整算申请"))}</td>
                        </tr>

                        <!-- Area 3: Unified Detail Grid (A = 明细 | B..Z = 11 Data Columns) -->
                        <tr class="ashan-ringi-detail-head ashan-xl-h30">
                            <td rowspan="${1 + ctx.minDetailRows26 + 1}" class="ashan-ringi-vertical ashan-ringi-thick-bottom">明细</td>
                            <th>物料名称</th>
                            <th colspan="2">规格型号</th>
                            <th>数量</th>
                            <th>单价</th>
                            <th>单位</th>
                            <th colspan="2">金额</th>
                            <th colspan="2">税额</th>
                            <th colspan="2">合计金额</th>
                            <th colspan="7">备注</th>
                            <th colspan="5">发票号</th>
                            <th>发票类型</th>
                        </tr>
                        ${ctx.buildExcelDetailRows26()}
                        <tr class="ashan-voucher-total-row ashan-xl-h28">
                            <td colspan="6" class="ashan-voucher-num ashan-fit-cell">${ctx.fitSpan(`合计（共 ${ctx.invCount} 张发票 / ${ctx.itemCount} 条明细）`)}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${ctx.fitSpan(esc(ctx.fmtNum(ctx.sumNet)))}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${ctx.fitSpan(esc(ctx.fmtNum(ctx.sumTax)))}</td>
                            <td colspan="2" class="ashan-voucher-num ashan-fit-cell">${ctx.fitSpan(esc(ctx.fmtNum(ctx.sumGross || ctx.totalAmt)))}</td>
                            <td colspan="13"></td>
                        </tr>

                        <!-- Area 4: Cashier Row aligned to same 26 columns -->
                        <tr class="ashan-ringi-cashier-inline ashan-xl-h34">
                            <th colspan="2">出纳确认</th>
                            <th colspan="4">报销人</th>
                            <td colspan="10" class="ashan-ringi-cashier-sign"></td>
                            <th colspan="4">领款日期</th>
                            <td colspan="6" class="ashan-voucher-center ashan-fit-cell">${ctx.fitSpan("　　年　　月　　日")}</td>
                        </tr>
                    </tbody>
                </table>

                ${ctx.footerHtml}
            </div>
        `;
    };

    function _collectUniqueBundleInvoices(data) {
        const out = [];
        const seen = new Set();
        (data && Array.isArray(data.invoices) ? data.invoices : []).forEach((inv) => {
            if (!inv || inv.is_no_invoice || inv.invoice_type === "无发票") return;
            if (!inv.has_pdf || !inv.tax_invoice_pdf) return;
            const key = `${inv.tax_invoice_no || inv.invoice_no || ""}|||${inv.tax_invoice_pdf}`;
            if (seen.has(key)) return;
            seen.add(key);
            const subtotal = (inv.items || []).reduce((acc, it) => acc + flt(it.line_total || 0), 0);
            const seller = (inv.supplier === "其他供应商" && inv.tax_seller_name)
                ? `${inv.supplier}（${inv.tax_seller_name}）`
                : (inv.tax_seller_name || inv.supplier || "-");
            out.push({
                invoice_no: inv.invoice_no || "-",
                invoice_type: inv.invoice_type || "-",
                seller,
                amount: subtotal > 0 ? subtotal : flt(inv.tax_invoice_total || 0),
                tax_invoice_pdf: inv.tax_invoice_pdf,
            });
        });
        return out;
    }

    function _buildCombinedInvoicesChecklistHtml(data, bundle, opts = {}) {
        const esc = frappe.utils.escape_html;
        const invoicesOnly = Boolean(opts.invoicesOnly);
        const pdfItems = _collectUniqueBundleInvoices(data);
        const noInvCnt = Number((bundle && bundle.no_invoice_count) || 0);
        const noInvNote = noInvCnt > 0
            ? `<span class="ashan-print-bundle-sub">${invoicesOnly ? "不含报销整算单封面；" : ""}另有 ${noInvCnt} 项无发票明细不附发票原件</span>`
            : `<span class="ashan-print-bundle-sub">${invoicesOnly ? "将按以下顺序合成单一发票 PDF（不含报销整算单封面）" : "将按以下顺序拼接在整算单之后"}</span>`;
        const headTitle = invoicesOnly
            ? `整算内税局发票原件集合（共 ${pdfItems.length} 张 PDF）`
            : `附带税局发票原件（共 ${pdfItems.length} 张 PDF）`;
        const rowsHtml = pdfItems.map((it, idx) => `
            <tr>
                <td class="ashan-cell-center">${idx + 1}</td>
                <td class="info-mono">${esc(it.invoice_no)}</td>
                <td class="ashan-cell-center">${esc(it.invoice_type)}</td>
                <td>${esc(it.seller)}</td>
                <td class="ashan-money-cell">${AshanUI.formatMoney(it.amount)}</td>
                <td class="ashan-cell-center"><span class="ashan-print-bundle-status-ok">原票已齐备</span></td>
                <td class="ashan-cell-center">
                    <button type="button" class="ashan-btn ashan-btn-secondary ashan-print-bundle-btn-xs ashan-print-bundle-view-pdf" data-pdf="${esc(it.tax_invoice_pdf)}" data-inv="${esc(it.invoice_no)}">预览原票</button>
                </td>
            </tr>
        `).join("") || '<tr><td colspan="7" class="ashan-empty-cell">无可附加的发票 PDF 原件</td></tr>';

        return `
            <div class="ashan-print-bundle-panel" id="ashan-print-bundle-panel">
                <div class="ashan-print-bundle-head">
                    <span>${esc(headTitle)}</span>
                    ${noInvNote}
                </div>
                <table class="ashan-print-bundle-table">
                    <thead>
                        <tr>
                            <th class="ashan-cell-center col-w-seq">#</th>
                            <th>发票号码</th>
                            <th class="ashan-cell-center">发票类型</th>
                            <th>往来主体 / 销方</th>
                            <th class="ashan-th-right">金额</th>
                            <th class="ashan-cell-center">原件状态</th>
                            <th class="ashan-cell-center">操作</th>
                        </tr>
                    </thead>
                    <tbody>${rowsHtml}</tbody>
                </table>
            </div>
        `;
    }

    async function _captureVoucherSheetsAsPngDataUrls(data, printMeta = {}) {
        const host = document.createElement("div");
        host.className = "ashan-print-capture-host";
        host.setAttribute("aria-hidden", "true");
        const styleEl = document.createElement("style");
        const excelCss = (data && data.excel_print && data.excel_print.css) ? String(data.excel_print.css) : "";
        const baseCss = _buildReimbursementPrintCss();
        styleEl.textContent = `${baseCss}\n${excelCss}`;
        const wrap = document.createElement("div");
        wrap.innerHTML = AshanUI.buildReimbursementVoucherHtml(data, printMeta);
        host.appendChild(styleEl);
        host.appendChild(wrap);
        document.body.appendChild(host);

        try {
            _applyExcelShrinkToFit(wrap);
            const sheets = Array.from(wrap.querySelectorAll(".ashan-reim-voucher-sheet"));
            if (!sheets.length) {
                throw new Error("未渲染出可导出的整算单页面");
            }
            const combinedCss = [
                "* { box-sizing: border-box; }",
                "body { margin: 0; padding: 0; background: #ffffff; color: #000000; }",
                ".ashan-reim-voucher-sheet { width: 100%; background: #ffffff; color: #000000; padding: 0; margin: 0; border: none; }",
                ".ashan-voucher-watermark { position: absolute; }",
                baseCss,
                excelCss,
            ].join("\n").replace(/\]\]>/g, "]] >");

            const out = [];
            const scale = 2.0;
            for (const sheet of sheets) {
                const rect = sheet.getBoundingClientRect();
                const w = Math.max(Math.ceil(rect.width), sheet.scrollWidth, 800);
                const h = Math.max(Math.ceil(rect.height), sheet.scrollHeight, 360);
                const clone = sheet.cloneNode(true);
                clone.classList.remove("pts-page-break");
                const xhtml = new XMLSerializer().serializeToString(clone);
                const svgStr = `<svg xmlns="http://www.w3.org/2000/svg" width="${w}" height="${h}"><foreignObject width="100%" height="100%"><div xmlns="http://www.w3.org/1999/xhtml"><style><![CDATA[${combinedCss}]]></style>${xhtml}</div></foreignObject></svg>`;
                const svgUrl = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(svgStr);
                const img = new Image();
                await new Promise((resolve, reject) => {
                    img.onload = resolve;
                    img.onerror = () => reject(new Error("整算单图像渲染失败，请重试"));
                    img.src = svgUrl;
                });
                const canvas = document.createElement("canvas");
                canvas.width = Math.round(w * scale);
                canvas.height = Math.round(h * scale);
                const ctx = canvas.getContext("2d");
                Object.assign(ctx, { fillStyle: "#ffffff" });
                ctx.fillRect(0, 0, canvas.width, canvas.height);
                ctx.scale(scale, scale);
                ctx.drawImage(img, 0, 0);
                out.push(canvas.toDataURL("image/png"));
            }
            return out;
        } finally {
            host.remove();
        }
    }

    function _decodeBase64PdfToBlobUrl(b64Str) {
        const raw = atob(String(b64Str || ""));
        const bytes = new Uint8Array(raw.length);
        for (let i = 0; i < raw.length; i += 1) {
            bytes[i] = raw.charCodeAt(i);
        }
        return URL.createObjectURL(new Blob([bytes], { type: "application/pdf" }));
    }

    AshanUI.openReimbursementPrintPreview = async function (rrNameOrData, opts = {}) {
        let data = (rrNameOrData && typeof rrNameOrData === "object") ? rrNameOrData : null;
        const rrName = data ? data.rr_name : String(rrNameOrData || "").trim();
        let printMode = opts.invoicesOnly
            ? "invoices_only"
            : (opts.includeInvoices ? "with_invoices" : "voucher_only");
        if (!rrName) {
            frappe.msgprint(__("缺少整算单号，无法生成打印凭证。"));
            return;
        }

        if (!data || !Array.isArray(data.invoices) || !data.invoice_print_bundle) {
            try {
                frappe.dom.freeze(__("正在加载报销凭证数据..."));
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_detail_for_edit",
                    args: { rr_name: rrName },
                });
                data = r && r.message;
            } catch (err) {
                frappe.msgprint((err && err.message) || __("加载报销打印数据失败"));
                return;
            } finally {
                frappe.dom.unfreeze();
            }
        }
        if (!data) return;
        if (data.can_print === false) {
            frappe.msgprint(__("您没有打印该整算单的权限。"));
            return;
        }

        const bundle = data.invoice_print_bundle || {};
        if (printMode !== "voucher_only") {
            if (!bundle.has_real_invoices) {
                frappe.msgprint(__("仅限有发票的整算单支持打印发票集合。"));
                return;
            }
            if (!bundle.can_print_with_invoices) {
                frappe.msgprint(frappe.utils.escape_html(bundle.blocked_reason || __("缺少发票原件，禁止打印发票集合。")));
                return;
            }
        }

        $("#ashan-reim-print-preview-overlay").remove();
        $(document).off("keydown.ashanPrintPreview");

        let lastPrintMeta = {
            print_count: Math.max(0, parseInt(data.print_count || 0, 10) || 0),
            last_printed_by_fullname: data.last_printed_by_fullname,
            last_printed_at: data.last_printed_at,
            justPrinted: false,
        };

        const docstatus = Number(data.docstatus || 0);
        const curCount = lastPrintMeta.print_count;
        const esc = frappe.utils.escape_html;
        let activeBlobUrl = "";
        let isMergedPdfStage = false;
        const invCnt = Number(bundle.unique_pdf_count || bundle.ready_invoice_count || 0);

        const computeNotice = () => {
            if (printMode === "invoices_only") {
                return {
                    noticeClass: "",
                    noticeText: `仅打印发票集合模式（共 ${invCnt} 张税局发票原件 PDF，不含报销整算单）：确认后将按顺序合并发票原件并记录审计日志，不计入整算单打印次数。`,
                };
            }
            let noticeClass = "";
            let noticeText = "";
            if (docstatus === 0) {
                noticeClass = "is-watermark";
                noticeText = "当前为草稿状态，打印输出将自动加盖「草稿 · 仅供核对」水印，不计入正式打印次数。";
            } else if (docstatus === 2) {
                noticeClass = "is-watermark";
                noticeText = "当前为已作废单据，打印输出将自动加盖「已作废」水印，不计入正式打印次数。";
            } else if (curCount > 0) {
                noticeClass = "is-reprint";
                const lastWho = data.last_printed_by_fullname || data.last_printed_by || "-";
                const lastWhen = data.last_printed_at || "-";
                noticeText = `该单据已打印 ${curCount} 次（上次打印：${lastWho} / ${lastWhen}），本次确认打印将标注为「补打 · 第 ${curCount + 1} 次打印」。`;
            } else {
                noticeText = "该单据尚未打印，本次确认打印将记为「第 1 次打印」并同步记入系统审计日志。";
            }
            if (printMode === "with_invoices") {
                noticeText = `连同发票打印模式（整算单 + ${invCnt} 张税局发票原件 PDF）：${noticeText}`;
            }
            return { noticeClass, noticeText };
        };

        const computeTitle = () => {
            if (printMode === "invoices_only") return `报销发票合集打印预览 · ${data.rr_name}`;
            if (printMode === "with_invoices") return `报销整算单连同发票打印预览 · ${data.rr_name}`;
            return `报销整算凭证打印预览 · ${data.rr_name}`;
        };

        const computeConfirmLabel = () => {
            if (printMode === "invoices_only") return `确认打印发票合集（${invCnt} 张）`;
            if (printMode === "with_invoices") return `确认打印（含 ${invCnt} 张发票）`;
            return "确认打印";
        };

        const computeFooterHint = () => {
            if (printMode === "invoices_only") return "纸张：按各税局发票原票尺寸原样合成（不含报销整算单，确认后自动合并并调起打印）";
            if (printMode === "with_invoices") return "纸张：整算单 A4 横版 + 发票原件 PDF（确认后自动合并并调起打印）";
            return "纸张方向：A4 横版（Landscape · 老花大字号优化）";
        };

        const renderScrollBodyHtml = () => {
            if (printMode === "invoices_only") {
                return _buildCombinedInvoicesChecklistHtml(data, bundle, { invoicesOnly: true });
            }
            if (printMode === "with_invoices") {
                return AshanUI.buildReimbursementVoucherHtml(data, lastPrintMeta)
                    + _buildCombinedInvoicesChecklistHtml(data, bundle, { invoicesOnly: false });
            }
            return AshanUI.buildReimbursementVoucherHtml(data, lastPrintMeta);
        };

        const hasRealInvoices = Boolean(bundle.has_real_invoices);
        const canBundlePrint = Boolean(bundle.can_print_with_invoices);
        const buildModeToggleHtml = () => {
            if (!hasRealInvoices || isMergedPdfStage) return "";
            const disabledAttr = canBundlePrint ? "" : "disabled";
            const withTitle = esc(canBundlePrint
                ? `切换为整算单连同 ${invCnt} 张发票原件一起打印`
                : (bundle.blocked_reason || "缺少发票原件，禁止连同发票打印"));
            const onlyTitle = esc(canBundlePrint
                ? `单独合并打印本单内 ${invCnt} 张发票原件（不含整算单）`
                : (bundle.blocked_reason || "缺少发票原件，禁止打印发票合集"));
            return `
                <div class="ashan-segmented-control ashan-print-mode-group" id="ashan-print-mode-group" role="tablist" aria-label="打印模式切换">
                    <button type="button" class="ashan-segment-btn ${printMode === "voucher_only" ? "active" : ""}" data-print-mode="voucher_only">仅打整算单</button>
                    <button type="button" class="ashan-segment-btn ${printMode === "with_invoices" ? "active" : ""}" data-print-mode="with_invoices" title="${withTitle}" ${disabledAttr}>连同发票</button>
                    <button type="button" class="ashan-segment-btn ${printMode === "invoices_only" ? "active" : ""}" data-print-mode="invoices_only" title="${onlyTitle}" ${disabledAttr}>仅打发票</button>
                </div>
            `;
        };

        const initNotice = computeNotice();
        const initTitle = computeTitle();
        const initConfirmLabel = computeConfirmLabel();
        const initFooterHint = computeFooterHint();

        const $overlay = $(`
            <div class="ashan-print-preview-overlay" id="ashan-reim-print-preview-overlay" role="dialog" aria-modal="true" aria-labelledby="ashan-print-preview-title">
                <div class="ashan-print-preview-modal">
                    <div class="ashan-print-preview-header">
                        <div class="ashan-print-preview-title-wrap">
                            <h3 class="ashan-print-preview-title" id="ashan-print-preview-title">${esc(initTitle)}</h3>
                            <span id="ashan-print-preview-count-badge">${AshanUI.formatPrintCountBadge(curCount, docstatus)}</span>
                        </div>
                        <div class="ashan-print-preview-header-right">
                            ${buildModeToggleHtml()}
                            ${data.can_edit_print_template ? `<button type="button" class="ashan-btn ashan-btn-secondary${printMode === "invoices_only" ? " ashan-hidden" : ""}" id="ashan-print-edit-template-btn">编辑打印模板</button>` : ""}
                            <button type="button" class="ashan-ws-drawer-close-btn" id="ashan-print-preview-close-x" title="关闭预览 (Esc)">✕</button>
                        </div>
                    </div>
                    <div class="ashan-print-preview-notice ${initNotice.noticeClass}" id="ashan-print-preview-notice">${esc(initNotice.noticeText)}</div>
                    <div class="ashan-print-preview-scroll" id="ashan-print-preview-scroll">
                        ${renderScrollBodyHtml()}
                    </div>
                    <div class="ashan-print-preview-footer">
                        <span class="ashan-print-preview-footer-hint" id="ashan-print-preview-footer-hint">${esc(initFooterHint)}</span>
                        <div class="ashan-print-preview-footer-actions" id="ashan-print-preview-footer-actions">
                            <button type="button" class="ashan-btn ashan-btn-secondary" id="ashan-print-preview-close-btn">关闭预览</button>
                            <button type="button" class="ashan-btn ashan-btn-primary" id="ashan-print-preview-confirm-btn">${esc(initConfirmLabel)}</button>
                        </div>
                    </div>
                </div>
            </div>
        `);

        $("body").append($overlay);
        if (printMode !== "invoices_only") {
            _applyExcelShrinkToFit($overlay[0]);
        }

        const syncModeUi = () => {
            if (isMergedPdfStage) return;
            const n = computeNotice();
            $overlay.find("#ashan-print-preview-title").text(computeTitle());
            $overlay.find("#ashan-print-preview-notice")
                .removeClass("is-reprint is-watermark")
                .addClass(n.noticeClass)
                .text(n.noticeText);
            $overlay.find("#ashan-print-mode-group .ashan-segment-btn").each(function () {
                const $b = $(this);
                $b.toggleClass("active", $b.attr("data-print-mode") === printMode);
            });
            $overlay.find("#ashan-print-edit-template-btn").toggleClass("ashan-hidden", printMode === "invoices_only");
            const $scroll = $overlay.find("#ashan-print-preview-scroll");
            $scroll.html(renderScrollBodyHtml());
            if (printMode !== "invoices_only") {
                _applyExcelShrinkToFit($scroll[0]);
            }
            $overlay.find("#ashan-print-preview-footer-hint").text(computeFooterHint());
            $overlay.find("#ashan-print-preview-confirm-btn").text(computeConfirmLabel());
        };

        const closePreview = () => {
            $(document).off("keydown.ashanPrintPreview");
            if (activeBlobUrl) {
                try { URL.revokeObjectURL(activeBlobUrl); } catch (e) { /* noop */ }
                activeBlobUrl = "";
            }
            $overlay.remove();
        };

        $overlay.on("click", "#ashan-print-preview-close-x, #ashan-print-preview-close-btn", closePreview);
        $overlay.on("click", "#ashan-print-mode-group .ashan-segment-btn", function () {
            if (isMergedPdfStage || $(this).prop("disabled")) return;
            const nextMode = $(this).attr("data-print-mode") || "voucher_only";
            if (nextMode === printMode) return;
            if (nextMode !== "voucher_only" && !canBundlePrint) {
                frappe.msgprint(esc(bundle.blocked_reason || __("缺少发票原件，禁止打印发票集合。")));
                return;
            }
            printMode = nextMode;
            syncModeUi();
        });
        $overlay.on("click", ".ashan-print-bundle-view-pdf", function () {
            const pdfUrl = $(this).attr("data-pdf") || "";
            const invNo = $(this).attr("data-inv") || "";
            if (pdfUrl && typeof AshanUI.openPdfPreviewDialog === "function") {
                AshanUI.openPdfPreviewDialog(pdfUrl, `发票原件 · ${invNo || "PDF"}`);
            }
        });
        $overlay.on("click", "#ashan-print-edit-template-btn", function () {
            closePreview();
            frappe.set_route("print-template-studio", {
                doctype: "Reimbursement Request",
                doc: data.rr_name,
            });
        });
        $(document).on("keydown.ashanPrintPreview", function (e) {
            if (e.key === "Escape") {
                if (document.querySelector("body > .modal[data-ashan-above-print='1']")) {
                    return;
                }
                e.stopPropagation();
                closePreview();
            }
        });

        const tryPrintMergedFrame = () => {
            const frameEl = document.getElementById("ashan-merged-pdf-frame");
            if (!frameEl || !frameEl.contentWindow) return;
            try {
                frameEl.contentWindow.focus();
                frameEl.contentWindow.print();
            } catch (printErr) {
                console.warn("Auto print on merged PDF iframe failed:", printErr);
            }
        };

        $overlay.on("click", "#ashan-merged-pdf-print-btn", tryPrintMergedFrame);

        $overlay.on("click", "#ashan-print-preview-confirm-btn", async function () {
            const $btn = $(this);
            if ($btn.prop("disabled")) return;
            const confirmIdleText = computeConfirmLabel();
            const isWithInvoices = printMode === "with_invoices";
            const isInvoicesOnly = printMode === "invoices_only";
            const isPdfMergeMode = isWithInvoices || isInvoicesOnly;
            $btn.prop("disabled", true).text(
                isInvoicesOnly
                    ? "正在合成发票合集 PDF..."
                    : (isWithInvoices ? "正在合成整算单与发票 PDF..." : "正在登记打印...")
            );
            try {
                let voucherPagesB64 = null;
                if (isWithInvoices) {
                    if (!canBundlePrint) {
                        throw new Error(bundle.blocked_reason || "缺少发票原件，禁止连同发票打印。");
                    }
                    voucherPagesB64 = await _captureVoucherSheetsAsPngDataUrls(data, lastPrintMeta);
                } else if (isInvoicesOnly && !canBundlePrint) {
                    throw new Error(bundle.blocked_reason || "缺少发票原件，禁止打印发票合集。");
                }

                const args = { rr_name: data.rr_name };
                if (isInvoicesOnly) {
                    args.invoices_only = 1;
                } else if (isWithInvoices) {
                    args.include_invoices = 1;
                    args.voucher_pages_b64 = JSON.stringify(voucherPagesB64);
                }
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.reimbursement_picker_service.record_reimbursement_print",
                    type: "POST",
                    args,
                });
                const printRes = (res && res.message) || {};
                data.print_count = printRes.print_count ?? data.print_count;
                data.last_printed_by = printRes.last_printed_by ?? data.last_printed_by;
                data.last_printed_by_fullname = printRes.last_printed_by_fullname ?? data.last_printed_by_fullname;
                data.last_printed_at = printRes.last_printed_at ?? data.last_printed_at;
                if (printRes.excel_print && printRes.excel_print.html) {
                    data.excel_print = printRes.excel_print;
                }

                lastPrintMeta = {
                    print_count: data.print_count,
                    last_printed_by_fullname: data.last_printed_by_fullname,
                    last_printed_at: data.last_printed_at,
                    printed_by_fullname: printRes.printed_by_fullname,
                    printed_at: printRes.printed_at,
                    justPrinted: Boolean(printRes.counted),
                };

                $overlay.find("#ashan-print-preview-count-badge").html(AshanUI.formatPrintCountBadge(data.print_count, docstatus));

                if (!isInvoicesOnly && typeof opts.onPrinted === "function") {
                    try {
                        opts.onPrinted(printRes, data);
                    } catch (cbErr) {
                        console.error("onPrinted callback error:", cbErr);
                    }
                }

                if (isPdfMergeMode) {
                    if (!printRes.merged_pdf_b64) {
                        throw new Error("服务端未返回合成后的 PDF 文件");
                    }
                    if (activeBlobUrl) {
                        try { URL.revokeObjectURL(activeBlobUrl); } catch (e) { /* noop */ }
                    }
                    activeBlobUrl = _decodeBase64PdfToBlobUrl(printRes.merged_pdf_b64);
                    isMergedPdfStage = true;
                    $overlay.find("#ashan-print-mode-group, #ashan-print-edit-template-btn").remove();
                    const pdfName = printRes.merged_pdf_filename || (
                        isInvoicesOnly
                            ? `${data.rr_name}_仅发票合集.pdf`
                            : `${data.rr_name}_含发票.pdf`
                    );
                    const totalPages = Number(printRes.merged_page_count || 1);
                    const invPdfCnt = Number(printRes.invoice_pdf_count || 0);
                    if (isInvoicesOnly) {
                        $overlay.find("#ashan-print-preview-notice")
                            .removeClass("is-reprint is-watermark")
                            .text(`已合成发票原件合集 PDF（共 ${invPdfCnt} 张发票原件，共 ${totalPages} 页；不计入整算单打印次数），正在调起打印...`);
                    } else if (docstatus === 1) {
                        const updatedCnt = Number(data.print_count || 1);
                        $overlay.find("#ashan-print-preview-notice")
                            .removeClass("is-watermark")
                            .toggleClass("is-reprint", updatedCnt > 1)
                            .text(`已登记第 ${updatedCnt} 次打印并合成合集 PDF（整算单 + ${invPdfCnt} 张发票原件，共 ${totalPages} 页），正在调起打印...`);
                    } else {
                        $overlay.find("#ashan-print-preview-notice")
                            .addClass("is-watermark")
                            .text(`已合成合集 PDF（整算单 + ${invPdfCnt} 张发票原件，共 ${totalPages} 页；草稿/作废不计正式打印次数），正在调起打印...`);
                    }
                    const viewUrl = AshanUI.buildPdfViewUrl(activeBlobUrl, "view=FitH&navpanes=0&toolbar=1");
                    const $scroll = $overlay.find("#ashan-print-preview-scroll");
                    $scroll.html(`<iframe class="ashan-merged-pdf-frame" id="ashan-merged-pdf-frame" src="${esc(viewUrl)}" title="${esc(isInvoicesOnly ? "整算内发票集合 PDF" : "整算单与发票合并打印 PDF")}"></iframe>`);
                    $overlay.find("#ashan-print-preview-footer-hint").text(`合集 PDF：${pdfName}（共 ${totalPages} 页）`);
                    $overlay.find("#ashan-print-preview-footer-actions").html(`
                        <button type="button" class="ashan-btn ashan-btn-secondary" id="ashan-print-preview-close-btn">关闭预览</button>
                        <a class="ashan-btn ashan-btn-secondary" id="ashan-merged-pdf-download-btn" href="${esc(activeBlobUrl)}" download="${esc(pdfName)}">下载合集 PDF</a>
                        <a class="ashan-btn ashan-btn-secondary" id="ashan-merged-pdf-newtab-btn" href="${esc(activeBlobUrl)}" target="_blank" rel="noopener">新窗口打开</a>
                        <button type="button" class="ashan-btn ashan-btn-primary" id="ashan-merged-pdf-print-btn">打印全部 PDF</button>
                    `);
                    const frameEl = document.getElementById("ashan-merged-pdf-frame");
                    if (frameEl) {
                        frameEl.addEventListener("load", () => {
                            setTimeout(tryPrintMergedFrame, 200);
                        }, { once: true });
                    }
                    return;
                }

                const sheetHtml = AshanUI.buildReimbursementVoucherHtml(data, lastPrintMeta);
                const $scroll = $overlay.find("#ashan-print-preview-scroll");
                $scroll.html(sheetHtml);
                _applyExcelShrinkToFit($scroll[0]);

                if (docstatus === 1) {
                    const updatedCnt = Number(data.print_count || 1);
                    $overlay.find("#ashan-print-preview-notice")
                        .removeClass("is-watermark")
                        .toggleClass("is-reprint", updatedCnt > 1)
                        .text(`已登记第 ${updatedCnt} 次打印（${printRes.printed_by_fullname || "-"} · ${printRes.printed_at || "-"}），正在调起系统打印...`);
                }

                if (data.excel_print && data.excel_print.html) {
                    AshanUI.printExcelPayload(data.excel_print, `${data.rr_name} - 整算单`);
                } else {
                    const iframe = document.createElement("iframe");
                    iframe.className = "ashan-print-staging-frame";
                    document.body.appendChild(iframe);
                    const doc = iframe.contentWindow.document;
                    doc.open();
                    doc.write(`<!DOCTYPE html><html><head><meta charset="utf-8"><title>${esc(data.rr_name)} - 报销整算凭证</title><style>${_buildReimbursementPrintCss()}</style></head><body>${sheetHtml}</body></html>`);
                    doc.close();
                    _applyExcelShrinkToFit(doc.body);
                    setTimeout(() => {
                        try {
                            _applyExcelShrinkToFit(doc.body);
                            iframe.contentWindow.focus();
                            iframe.contentWindow.print();
                        } finally {
                            setTimeout(() => {
                                if (iframe.parentNode) iframe.parentNode.removeChild(iframe);
                            }, 3000);
                        }
                    }, 250);
                }
            } catch (err) {
                console.error("Failed to record reimbursement print:", err);
                frappe.msgprint((err && err.message) || __("登记打印失败，请稍后重试"));
            } finally {
                if (!isMergedPdfStage) {
                    $btn.prop("disabled", false).text(confirmIdleText);
                }
            }
        });
    };

    AshanUI.openPrintSchemaPreview = async function (opts = {}) {
        const targetDoctype = String(opts.target_doctype || "").trim();
        const docName = String(opts.doc_name || "").trim();
        const company = String(opts.company || "").trim();
        let activeTplName = String(opts.template_name || "").trim();
        if (!targetDoctype) {
            frappe.msgprint(__("缺少打印单据类型，无法预览。"));
            return;
        }

        const fetchPreview = async (tplName) => {
            frappe.dom.freeze(__("正在排版生成打印预览..."));
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.services.print_template_service.get_print_preview_payload",
                    type: "POST",
                    args: {
                        target_doctype: targetDoctype,
                        doc_name: docName,
                        template_name: tplName || "",
                        company: company,
                    },
                });
                return (res && res.message) || null;
            } finally {
                frappe.dom.unfreeze();
            }
        };

        let payload = null;
        try {
            payload = await fetchPreview(activeTplName);
        } catch (err) {
            frappe.msgprint((err && err.message) || __("生成打印预览失败"));
            return;
        }
        if (!payload || !payload.html) {
            frappe.msgprint(__("未获取到可打印内容。"));
            return;
        }
        activeTplName = payload.template_name || activeTplName;

        $("#ashan-schema-print-preview-overlay").remove();
        $(document).off("keydown.ashanSchemaPrintPreview");
        AshanUI.mountExcelPrintCss(payload.css || "");

        const esc = frappe.utils.escape_html;
        const tpls = Array.isArray(payload.templates) ? payload.templates : [];
        const tplOptionsHtml = tpls.map((t) => {
            const selAttr = t.name === activeTplName ? "selected" : "";
            return `<option value="${esc(t.name)}" ${selAttr}>${esc(t.template_title || t.name)}</option>`;
        }).join("");
        const tplSwitcherHtml = tpls.length > 0
            ? `<select class="ashan-print-tpl-select" id="ashan-schema-tpl-select" aria-label="选择打印模板">${tplOptionsHtml}</select>`
            : "";

        const headerTitle = opts.title || `${payload.template_title || targetDoctype} · ${docName || "示例预览"}`;
        const metaInfo = (p) => {
            const m = p.template_meta || {};
            const oriTxt = p.orientation === "portrait" ? "竖版" : "横版";
            return `纸张：${p.paper_size || "A4"} ${oriTxt} · 共 ${m.pages || 1} 页 · ${m.actual_items || 0} 条明细`;
        };

        const $overlay = $(`
            <div class="ashan-print-preview-overlay" id="ashan-schema-print-preview-overlay" role="dialog" aria-modal="true" aria-labelledby="ashan-schema-preview-title">
                <div class="ashan-print-preview-modal">
                    <div class="ashan-print-preview-header">
                        <div class="ashan-print-preview-title-wrap">
                            <h3 class="ashan-print-preview-title" id="ashan-schema-preview-title">${esc(headerTitle)}</h3>
                        </div>
                        <div class="ashan-print-preview-header-right">
                            ${tplSwitcherHtml}
                            ${payload.can_edit_print_template ? '<button type="button" class="ashan-btn ashan-btn-secondary" id="ashan-schema-edit-tpl-btn">编辑打印模板</button>' : ""}
                            <button type="button" class="ashan-ws-drawer-close-btn" id="ashan-schema-close-x" title="关闭预览 (Esc)">✕</button>
                        </div>
                    </div>
                    <div class="ashan-print-preview-scroll" id="ashan-schema-preview-scroll">
                        ${payload.html}
                    </div>
                    <div class="ashan-print-preview-footer">
                        <span class="ashan-print-preview-footer-hint" id="ashan-schema-preview-meta">${esc(metaInfo(payload))}</span>
                        <div class="ashan-print-preview-footer-actions">
                            <button type="button" class="ashan-btn ashan-btn-secondary" id="ashan-schema-close-btn">关闭预览</button>
                            <button type="button" class="ashan-btn ashan-btn-primary" id="ashan-schema-print-btn">打印 / 导出 PDF</button>
                        </div>
                    </div>
                </div>
            </div>
        `);

        $("body").append($overlay);
        _applyExcelShrinkToFit($overlay[0]);

        const closePreview = () => {
            $(document).off("keydown.ashanSchemaPrintPreview");
            $overlay.remove();
        };

        $overlay.on("click", "#ashan-schema-close-x, #ashan-schema-close-btn", closePreview);
        $(document).on("keydown.ashanSchemaPrintPreview", (e) => {
            if (e.key === "Escape") {
                if (document.querySelector("body > .modal[data-ashan-above-print='1']")) {
                    return;
                }
                e.stopPropagation();
                closePreview();
            }
        });

        $overlay.on("change", "#ashan-schema-tpl-select", async (e) => {
            const nextTpl = String($(e.currentTarget).val() || "").trim();
            if (!nextTpl) return;
            try {
                const nextPayload = await fetchPreview(nextTpl);
                if (nextPayload && nextPayload.html) {
                    payload = nextPayload;
                    activeTplName = nextTpl;
                    AshanUI.mountExcelPrintCss(payload.css || "");
                    const $scroll = $overlay.find("#ashan-schema-preview-scroll").html(payload.html);
                    _applyExcelShrinkToFit($scroll[0]);
                    $overlay.find("#ashan-schema-preview-meta").text(metaInfo(payload));
                }
            } catch (err) {
                frappe.msgprint((err && err.message) || __("切换打印模板失败"));
            }
        });

        $overlay.on("click", "#ashan-schema-edit-tpl-btn", () => {
            closePreview();
            frappe.set_route("print-template-studio", {
                doctype: targetDoctype,
                template: activeTplName,
                doc: docName,
            });
        });

        $overlay.on("click", "#ashan-schema-print-btn", () => {
            AshanUI.printExcelPayload(payload, `${headerTitle}`);
        });
    };

    AshanUI.inspectInvoiceQuota = function (opts = {}) {
        return frappe.call({
            method: "ashan_cn_procurement.overrides.purchase_invoice_tax.check_bill_no_duplicate",
            args: {
                bill_no: opts.bill_no || "",
                pi_name: opts.pi_name || "",
                exclude_rr_name: opts.exclude_rr_name || "",
            },
            callback: (r) => {
                const res = r && r.message ? r.message : {};
                if (res.is_duplicate || (res.occupancies && res.occupancies.length)) {
                    AshanUI.showInvoiceQuotaOccupancyModal(res, opts);
                } else if (opts.error_message) {
                    frappe.msgprint(opts.error_message);
                }
            },
        });
    };

    AshanUI.tryShowQuotaErrorModal = function (errOrMsg, context = {}) {
        let msg = "";
        if (typeof errOrMsg === "string") {
            msg = errOrMsg;
        } else if (errOrMsg && errOrMsg.message) {
            msg = String(errOrMsg.message);
        } else if (errOrMsg && errOrMsg._server_messages) {
            try {
                const arr = JSON.parse(errOrMsg._server_messages);
                msg = arr.map((x) => {
                    try { return JSON.parse(x).message || x; } catch (e) { return x; }
                }).join("\n");
            } catch (e) {
                msg = String(errOrMsg._server_messages || "");
            }
        }
        const isQuotaErr = /额度不足|超额占用|已被整算单|禁止重复|无法重复录入/.test(msg);
        if (!isQuotaErr) return false;

        let piName = context.pi_name || "";
        let billNo = context.bill_no || "";
        if (!piName) {
            const mPi = msg.match(/(FP-\d+)/);
            if (mPi) piName = mPi[1];
        }
        if (!billNo) {
            const mBill = msg.match(/税局发票【([^】]+)】|发票【([^】]+)】|发票号【([^】]+)】/);
            if (mBill) billNo = mBill[1] || mBill[2] || mBill[3] || "";
        }
        if (piName || billNo) {
            AshanUI.inspectInvoiceQuota({
                pi_name: piName,
                bill_no: billNo,
                exclude_rr_name: context.exclude_rr_name || "",
                error_message: msg.replace(/<[^>]+>/g, " ").trim(),
                onOpenDoc: context.onOpenDoc,
            });
            return true;
        }
        return false;
    };

    AshanUI.openReimbursementPayeeManagerDialog = function (opts = {}) {
        const esc = frappe.utils.escape_html;
        let currentRows = Array.isArray(opts.initialPayees) ? opts.initialPayees.slice() : [];
        let busy = false;

        const d = new frappe.ui.Dialog({
            title: __("报销人管理"),
            size: "small",
            static: true,
            fields: [
                {
                    fieldtype: "HTML",
                    fieldname: "payee_mgr_html",
                    options: `
                        <div class="ashan-payee-mgr-wrap">
                            <div class="ashan-input-action-row">
                                <input type="text" class="ashan-po-input" id="ashan-payee-new-input" placeholder="输入报销人姓名后回车或点击新增..." maxlength="80" />
                                <button type="button" class="ashan-btn ashan-btn-primary" id="ashan-payee-add-btn">新增报销人</button>
                            </div>
                            <div class="ashan-payee-mgr-note">全局共用报销人名录（仅需姓名）；删除只移出可选项，不影响历史已保存整算单据显示。</div>
                            <div class="ashan-payee-mgr-scroll">
                                <table class="ashan-payee-mgr-table">
                                    <thead>
                                        <tr>
                                            <th class="col-w-seq">#</th>
                                            <th>报销人姓名</th>
                                            <th class="col-w-action text-center">操作</th>
                                        </tr>
                                    </thead>
                                    <tbody id="ashan-payee-mgr-tbody"></tbody>
                                </table>
                            </div>
                        </div>
                    `,
                },
            ],
            secondary_action_label: __("关闭"),
            secondary_action: () => d.hide(),
        });

        const renderRows = (rows) => {
            currentRows = Array.isArray(rows) ? rows : [];
            const $tbody = d.$wrapper.find("#ashan-payee-mgr-tbody");
            if (!currentRows.length) {
                $tbody.html('<tr><td colspan="3" class="ashan-empty-cell text-center text-muted">暂无已保存的报销人，请在上方输入姓名新增。</td></tr>');
                return;
            }
            const allowSelect = typeof opts.onSelect === "function";
            const html = currentRows.map((row, idx) => {
                const nm = String(row.payee_name || row.name || "").trim();
                const escNm = esc(nm);
                const useBtn = allowSelect
                    ? `<button type="button" class="btn btn-xs btn-default ashan-payee-select-btn" data-name="${escNm}">选用</button>`
                    : "";
                return `
                    <tr>
                        <td class="text-center">${idx + 1}</td>
                        <td><strong>${escNm}</strong></td>
                        <td class="text-center">
                            <span class="ashan-payee-mgr-actions">
                                ${useBtn}
                                <button type="button" class="btn btn-xs btn-default ashan-btn-row-del ashan-payee-del-btn" data-name="${escNm}">删除</button>
                            </span>
                        </td>
                    </tr>
                `;
            }).join("");
            $tbody.html(html);
        };

        const reloadPayees = async () => {
            const res = await frappe.call({
                method: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_payees",
                args: { txt: "", limit: 200 },
            });
            const list = Array.isArray(res.message) ? res.message : [];
            renderRows(list);
            if (typeof opts.onChanged === "function") {
                opts.onChanged(list);
            }
            return list;
        };

        const addPayee = async () => {
            if (busy) return;
            const $inp = d.$wrapper.find("#ashan-payee-new-input");
            const raw = String($inp.val() || "").trim();
            if (!raw) {
                $inp.focus();
                frappe.show_alert({ message: __("请输入报销人姓名"), indicator: "orange" });
                return;
            }
            busy = true;
            const $btn = d.$wrapper.find("#ashan-payee-add-btn");
            $btn.prop("disabled", true).text(__("保存中..."));
            try {
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_payee",
                    type: "POST",
                    args: { payee_name: raw },
                });
                if (r.message && r.message.success) {
                    const createdName = r.message.payee_name || raw;
                    $inp.val("").focus();
                    await reloadPayees();
                    frappe.show_alert({ message: __("已新增报销人【{0}】", [createdName]), indicator: "green" });
                    if (typeof opts.onSelect === "function") {
                        opts.onSelect(createdName);
                    }
                }
            } finally {
                busy = false;
                $btn.prop("disabled", false).text(__("新增报销人"));
            }
        };

        d.$wrapper.addClass("ashan-modal-above-drawer");
        d.$wrapper.on("hidden.bs.modal", () => {
            try { d.$wrapper.remove(); } catch (e) {}
        });
        d.$wrapper.on("shown.bs.modal", () => {
            const $inp = d.$wrapper.find("#ashan-payee-new-input");
            if ($inp.length) $inp.focus();
        });
        d.show();
        renderRows(currentRows);
        reloadPayees().catch(() => {});

        d.$wrapper.on("click", "#ashan-payee-add-btn", () => {
            addPayee();
        });
        d.$wrapper.on("keydown", "#ashan-payee-new-input", (e) => {
            if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) {
                e.preventDefault();
                addPayee();
            }
        });
        d.$wrapper.on("click", ".ashan-payee-select-btn", function () {
            const nm = String($(this).attr("data-name") || "").trim();
            if (nm && typeof opts.onSelect === "function") {
                opts.onSelect(nm);
            }
            d.hide();
        });
        d.$wrapper.on("click", ".ashan-payee-del-btn", function () {
            if (busy) return;
            const nm = String($(this).attr("data-name") || "").trim();
            if (!nm) return;
            frappe.confirm(
                __("确定从报销人名录删除【{0}】吗？<br><span class=\"text-muted text-xs\">说明：删除后仅移出可选项，历史已保存整算单据仍保留原姓名展示。</span>", [esc(nm)]),
                async () => {
                    busy = true;
                    try {
                        const r = await frappe.call({
                            method: "ashan_cn_procurement.services.reimbursement_picker_service.delete_reimbursement_payee",
                            type: "POST",
                            args: { payee_name: nm },
                        });
                        if (r.message && r.message.success) {
                            await reloadPayees();
                            frappe.show_alert({ message: __("已删除报销人【{0}】", [nm]), indicator: "green" });
                        }
                    } finally {
                        busy = false;
                    }
                }
            );
        });
        return d;
    };

    AshanUI.openQuickAddReimbursementPayeeDialog = function (opts = {}) {
        const initialName = String(opts.defaultName || "").trim();
        let submitting = false;
        const d = new frappe.ui.Dialog({
            title: __("快捷新增报销人"),
            size: "small",
            static: true,
            fields: [
                {
                    fieldtype: "Data",
                    fieldname: "payee_name",
                    label: __("报销人姓名"),
                    reqd: 1,
                    default: initialName,
                },
            ],
            primary_action_label: __("保存并选中"),
            primary_action: async (values) => {
                if (submitting) return;
                const raw = String((values && values.payee_name) || "").trim();
                if (!raw) {
                    frappe.show_alert({ message: __("请输入报销人姓名"), indicator: "orange" });
                    return;
                }
                submitting = true;
                const $btn = d.get_primary_btn();
                if ($btn && $btn.length) $btn.prop("disabled", true);
                try {
                    const r = await frappe.call({
                        method: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_payee",
                        type: "POST",
                        args: { payee_name: raw },
                    });
                    if (r && r.message && r.message.success) {
                        const createdName = String(r.message.payee_name || raw).trim();
                        let updatedList = null;
                        try {
                            const listRes = await frappe.call({
                                method: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_payees",
                                args: { txt: "", limit: 200 },
                            });
                            if (Array.isArray(listRes && listRes.message)) {
                                updatedList = listRes.message;
                            }
                        } catch (e) {}
                        d.hide();
                        frappe.show_alert({ message: __("已新增并选中报销人【{0}】", [createdName]), indicator: "green" });
                        if (typeof opts.onCreated === "function") {
                            opts.onCreated(createdName, updatedList);
                        }
                    }
                } finally {
                    submitting = false;
                    if ($btn && $btn.length) $btn.prop("disabled", false);
                }
            },
            secondary_action_label: __("取消"),
            secondary_action: () => d.hide(),
        });

        d.$wrapper.addClass("ashan-modal-above-drawer");
        d.$wrapper.on("hidden.bs.modal", () => {
            try { d.$wrapper.remove(); } catch (e) {}
        });
        d.$wrapper.on("shown.bs.modal", () => {
            const $inp = d.fields_dict && d.fields_dict.payee_name && d.fields_dict.payee_name.$input;
            if ($inp && $inp.length) {
                $inp.focus().select();
                $inp.off("keydown.ashanPayeeQuick").on("keydown.ashanPayeeQuick", (e) => {
                    if (e.key === "Enter" && !e.isComposing && e.keyCode !== 229) {
                        e.preventDefault();
                        const $pri = d.get_primary_btn();
                        if ($pri && $pri.length) $pri.trigger("click");
                    }
                });
            }
        });
        d.show();
        return d;
    };

    AshanUI.mountReimbursementPayeeSelector = function (opts = {}) {
        const $input = opts.$input ? $(opts.$input) : $();
        if (!$input.length) return null;

        const esc = frappe.utils.escape_html;
        let $wrap = $input.closest(".ashan-suggest-wrapper");
        if (!$wrap.length) {
            $input.wrap('<div class="ashan-suggest-wrapper ashan-payee-suggest-wrap"></div>');
            $wrap = $input.closest(".ashan-suggest-wrapper");
        } else {
            $wrap.addClass("ashan-payee-suggest-wrap");
        }
        $wrap.find(".ashan-payee-suggest-dropdown").remove();
        const $dd = $('<div class="ashan-suggest-dropdown ashan-payee-suggest-dropdown"></div>');
        $wrap.append($dd);

        const ns = `.ashanPayeeSel_${Math.random().toString(36).slice(2, 9)}`;
        let payees = Array.isArray(opts.initialPayees) ? opts.initialPayees.slice() : [];
        let confirmedValue = String(opts.initialValue || "").trim();
        let showAllMode = true;
        let busyCreate = false;

        const getSavedNames = () => {
            const src = typeof opts.getPayees === "function" ? opts.getPayees() : payees;
            const seen = new Set();
            const out = [];
            (Array.isArray(src) ? src : []).forEach((row) => {
                const nm = String((row && (row.payee_name || row.name)) || "").trim();
                if (nm && !seen.has(nm)) {
                    seen.add(nm);
                    out.push(nm);
                }
            });
            return out;
        };

        const positionDropdown = () => {
            if (!$input[0]) return;
            const rect = $input[0].getBoundingClientRect();
            const spaceBelow = window.innerHeight - rect.bottom - 12;
            const estHeight = Math.min(268, $dd.outerHeight() || 220);
            const openUp = spaceBelow < 180 && rect.top > estHeight + 16;
            $dd.css({
                top: openUp ? `${Math.max(8, rect.top - estHeight - 4)}px` : `${rect.bottom + 2}px`,
                left: `${rect.left}px`,
                width: `${Math.max(rect.width, 260)}px`,
            });
        };

        const closeDropdown = () => {
            $dd.removeClass("is-open");
        };

        const renderDropdown = (forceShowAll = false) => {
            const savedNames = getSavedNames();
            const rawTyped = String($input.val() || "").trim();
            const kw = (forceShowAll || showAllMode || !rawTyped) ? "" : rawTyped.toLowerCase();
            const matched = kw
                ? savedNames.filter((nm) => nm.toLowerCase().includes(kw))
                : savedNames;

            let listHtml = "";
            if (matched.length) {
                listHtml = matched.map((nm) => {
                    const isSel = nm === confirmedValue;
                    const escNm = esc(nm);
                    return `
                        <div class="ashan-suggest-item ashan-payee-suggest-item ${isSel ? "is-selected is-focused" : ""}" data-name="${escNm}">
                            <span class="ashan-payee-suggest-name">${escNm}</span>
                            ${isSel ? '<span class="ashan-payee-suggest-tag">已选</span>' : ""}
                        </div>
                    `;
                }).join("");
            } else {
                const emptyText = rawTyped ? "未在名录中找到匹配报销人" : "暂无已保存的报销人";
                listHtml = `<div class="ashan-payee-suggest-empty">${emptyText}</div>`;
            }

            const canQuickCreateInline = Boolean(rawTyped && !savedNames.includes(rawTyped));
            const createLabel = canQuickCreateInline
                ? `+ 新增报销人「${esc(rawTyped)}」`
                : "+ 快捷新增报销人";
            const quickAttr = canQuickCreateInline ? esc(rawTyped) : "";

            $dd.html(`
                <div class="ashan-payee-suggest-list">${listHtml}</div>
                <div class="ashan-suggest-create-btn ashan-payee-suggest-create-btn" data-quick-name="${quickAttr}">
                    <span>${createLabel}</span>
                </div>
            `).addClass("is-open");
            positionDropdown();
        };

        const notifyChange = (val, isUserAction) => {
            if (typeof opts.onChange === "function") {
                opts.onChange(val, Boolean(isUserAction));
            }
        };

        const selectSavedName = (nm, isUserAction = true) => {
            const clean = String(nm || "").trim();
            confirmedValue = clean;
            $input.val(clean);
            showAllMode = true;
            closeDropdown();
            notifyChange(clean, isUserAction);
        };

        const syncUpdatedPayees = (updatedList) => {
            if (!Array.isArray(updatedList)) return;
            payees = updatedList.slice();
            if (typeof opts.setPayees === "function") {
                opts.setPayees(updatedList);
            }
        };

        const quickCreateInline = async (rawName) => {
            const clean = String(rawName || "").trim();
            if (!clean || busyCreate) return;
            busyCreate = true;
            try {
                const r = await frappe.call({
                    method: "ashan_cn_procurement.services.reimbursement_picker_service.quick_create_reimbursement_payee",
                    type: "POST",
                    args: { payee_name: clean },
                });
                if (r && r.message && r.message.success) {
                    const createdName = String(r.message.payee_name || clean).trim();
                    let updatedList = null;
                    try {
                        const listRes = await frappe.call({
                            method: "ashan_cn_procurement.services.reimbursement_picker_service.get_reimbursement_payees",
                            args: { txt: "", limit: 200 },
                        });
                        if (Array.isArray(listRes && listRes.message)) {
                            updatedList = listRes.message;
                        }
                    } catch (e) {}
                    if (updatedList) {
                        syncUpdatedPayees(updatedList);
                    } else {
                        const nextList = getSavedNames().map((n) => ({ name: n, payee_name: n }));
                        if (!nextList.some((x) => x.payee_name === createdName)) {
                            nextList.unshift({ name: createdName, payee_name: createdName });
                        }
                        syncUpdatedPayees(nextList);
                    }
                    selectSavedName(createdName, true);
                    frappe.show_alert({ message: __("已新增并选中报销人【{0}】", [createdName]), indicator: "green" });
                }
            } finally {
                busyCreate = false;
            }
        };

        if (confirmedValue) {
            $input.val(confirmedValue);
        }

        $input.off(ns).on(`focus${ns} click${ns}`, () => {
            if ($input.prop("disabled") || $input.prop("readonly")) return;
            const curText = String($input.val() || "").trim();
            showAllMode = !curText || curText === confirmedValue;
            renderDropdown(showAllMode);
        }).on(`input${ns}`, () => {
            showAllMode = false;
            const curText = String($input.val() || "").trim();
            const savedNames = getSavedNames();
            if (!curText) {
                confirmedValue = "";
                notifyChange("", true);
            } else if (savedNames.includes(curText)) {
                confirmedValue = curText;
                notifyChange(curText, true);
            } else {
                confirmedValue = "";
                notifyChange("", true);
            }
            renderDropdown(false);
        }).on(`keydown${ns}`, (e) => {
            if (e.isComposing || e.keyCode === 229) return;
            if (!$dd.hasClass("is-open")) {
                if (e.key === "ArrowDown") {
                    e.preventDefault();
                    showAllMode = true;
                    renderDropdown(true);
                }
                return;
            }
            const $items = $dd.find(".ashan-payee-suggest-item");
            if (e.key === "Escape") {
                e.preventDefault();
                closeDropdown();
                return;
            }
            if (e.key === "ArrowDown" || e.key === "ArrowUp") {
                if (!$items.length) return;
                e.preventDefault();
                const curIdx = $items.index($items.filter(".is-focused").first());
                const nextIdx = e.key === "ArrowDown"
                    ? (curIdx + 1) % $items.length
                    : (curIdx <= 0 ? $items.length - 1 : curIdx - 1);
                $items.removeClass("is-focused");
                const $target = $items.eq(nextIdx).addClass("is-focused");
                if ($target[0]) $target[0].scrollIntoView({ block: "nearest" });
            } else if (e.key === "Enter") {
                const $pick = $items.filter(".is-focused").first();
                if ($pick.length) {
                    e.preventDefault();
                    selectSavedName($pick.attr("data-name"), true);
                } else {
                    const $createBtn = $dd.find(".ashan-payee-suggest-create-btn");
                    const qn = String($createBtn.attr("data-quick-name") || "").trim();
                    if (qn) {
                        e.preventDefault();
                        quickCreateInline(qn);
                    }
                }
            }
        });

        $dd.off(ns)
            .on(`mousedown${ns}`, (e) => {
                // Keep input focus until click runs so outside/blur doesn't race
                e.preventDefault();
            })
            .on(`click${ns}`, ".ashan-payee-suggest-item", function (e) {
                e.stopPropagation();
                selectSavedName($(this).attr("data-name"), true);
            })
            .on(`click${ns}`, ".ashan-payee-suggest-create-btn", function (e) {
                e.stopPropagation();
                const qn = String($(this).attr("data-quick-name") || "").trim();
                closeDropdown();
                if (qn) {
                    quickCreateInline(qn);
                } else {
                    AshanUI.openQuickAddReimbursementPayeeDialog({
                        defaultName: "",
                        onCreated: (createdName, updatedList) => {
                            if (Array.isArray(updatedList)) {
                                syncUpdatedPayees(updatedList);
                            } else {
                                const nextList = getSavedNames().map((n) => ({ name: n, payee_name: n }));
                                if (!nextList.some((x) => x.payee_name === createdName)) {
                                    nextList.unshift({ name: createdName, payee_name: createdName });
                                }
                                syncUpdatedPayees(nextList);
                            }
                            selectSavedName(createdName, true);
                        },
                    });
                }
            });

        $(document).off(ns).on(`mousedown${ns}`, (e) => {
            if (!$(e.target).closest($wrap).length) {
                closeDropdown();
            }
        });
        $input.closest(".ashan-ws-drawer-body, .modal-body").off(ns).on(`scroll${ns}`, () => {
            closeDropdown();
        });

        return {
            getValue() {
                const raw = String($input.val() || "").trim();
                if (!raw) return "";
                const savedNames = getSavedNames();
                if (savedNames.includes(raw)) {
                    confirmedValue = raw;
                    return raw;
                }
                if (confirmedValue && raw === confirmedValue) {
                    return confirmedValue;
                }
                return "";
            },
            getRawText() {
                return String($input.val() || "").trim();
            },
            isSavedSelection() {
                const raw = String($input.val() || "").trim();
                return Boolean(raw && getSavedNames().includes(raw));
            },
            setValue(val) {
                const clean = String(val || "").trim();
                confirmedValue = clean;
                $input.val(clean);
                showAllMode = true;
            },
            setPayees(list) {
                syncUpdatedPayees(Array.isArray(list) ? list : []);
                if ($dd.hasClass("is-open")) {
                    renderDropdown(showAllMode);
                }
            },
            refresh() {
                if ($dd.hasClass("is-open")) {
                    renderDropdown(showAllMode);
                }
            },
            close: closeDropdown,
            destroy() {
                $input.off(ns);
                $dd.off(ns).remove();
                $(document).off(ns);
                $input.closest(".ashan-ws-drawer-body, .modal-body").off(ns);
            },
        };
    };

    if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
    else start();
})();

// =============================================================================
// AshanUI.TaxInvoicePicker — 税局发票三合一选择器组件
// 用于采购发票新建 / 编辑 / 补录三个对话框，统一复用
// =============================================================================
(function () {
    "use strict";

    if (typeof window.AshanUI === "undefined") window.AshanUI = {};

    const TAX_INV_CENTER_API = "ashan_cn_procurement.ashan_cn_procurement.page.tax_invoice_center.tax_invoice_center";
    const TAX_INV_UPLOAD_URL = `/api/method/${TAX_INV_CENTER_API}.upload_tax_invoice_file`;

    /**
     * TaxInvoicePicker
     *
     * 用法：
     *   const picker = new AshanUI.TaxInvoicePicker({ company: "...", supplier: "..." });
     *   picker.preload();
     *   const cleanup = picker.wireInput($input, { onSelect, onDetach });
     *   picker.openPickerModal({ onSelect });
     *   picker.handleUpload(file, { onSelect, $status });
     *   picker.renderComparisonBar($barHost, taxDoc, { dialogTotal, dialogSupplier, onRecalc, onDetach });
     *   await picker.verifyBeforeSubmit({ billNo, docname, linkedTi, dialogTotal, dialogSupplier });
     */
    class TaxInvoicePicker {
        constructor(opts = {}) {
            this.company = String(opts.company || "").trim();
            this.supplier = String(opts.supplier || "").trim();
            this._cache = [];
            this._loaded = false;
            this._loadingPromise = null;
            this._noPerm = false;
            this._dropdownMap = new Map();
        }

        setCompany(company) {
            const next = String(company || "").trim();
            if (next !== this.company) {
                this.company = next;
                this._loaded = false;
                this._cache = [];
            }
        }

        setSupplier(supplier) {
            this.supplier = String(supplier || "").trim();
        }

        _fmtMoney(val) {
            const num = flt(val || 0);
            if (AshanUI.formatMoney) return AshanUI.formatMoney(num);
            return "¥ " + num.toFixed(2);
        }

        _shortCompany(companyName) {
            const raw = String(companyName || "").trim();
            if (!raw) return "";
            if (raw.includes("吉众")) return "吉众";
            if (raw.includes("祺富")) return "祺富";
            return raw.slice(0, 4);
        }

        _isInvoiceSelectable(inv) {
            if (!inv) return false;
            if (Number(inv.is_red_invoice || 0) === 1) return false;
            const status = String(inv.business_status || "待录入");
            if (status !== "待录入") return false;
            if (this.company && inv.company && String(inv.company).trim() !== this.company) return false;
            return true;
        }

        // ── 1. 预加载当前公司最近税局发票（过滤红字） ─────────────────────────
        async preload(force = false) {
            if (this._noPerm || !can_read_tax_invoices()) {
                this._noPerm = true;
                return;
            }
            if (this._loaded && !force) return;
            if (this._loadingPromise && !force) return this._loadingPromise;

            this._loadingPromise = (async () => {
                try {
                    const filters = { workflow_only: 1 };
                    if (this.company) filters.company = this.company;
                    const res = await frappe.call({
                        method: `${TAX_INV_CENTER_API}.get_tax_invoices`,
                        args: { filters: JSON.stringify(filters), start: 0, page_length: 500 },
                    });
                    const rawList = (res && res.message && res.message.invoices) || [];
                    this._cache = rawList.filter((inv) => Number(inv.is_red_invoice || 0) !== 1);
                    this._loaded = true;
                } catch (e) {
                    const msg = String((e && e.message) || "");
                    if (e && (e.status === 403 || msg.includes("Permission") || msg.includes("权限"))) {
                        this._noPerm = true;
                    } else {
                        console.warn("[TaxInvoicePicker] preload failed:", e);
                    }
                    this._cache = [];
                } finally {
                    this._loadingPromise = null;
                }
            })();
            return this._loadingPromise;
        }

        // ── 2. 匹配评分与搜索（先缓存，未命中再回退服务端） ──────────────────
        async runSearch(rawQuery) {
            const q = String(rawQuery || "").trim();
            if (!q) return { rows: [], hint: "" };
            if (!/^\d{5,}$/.test(q)) {
                const hint = /^\d+$/.test(q)
                    ? `请至少输入 5 位发票数字再筛选（支持尾号或中间号段，已输入 ${q.length} 位）。`
                    : "仅支持输入至少 5 位发票号码数字进行联想匹配。";
                return { rows: [], hint };
            }
            if (/^0{4,}/.test(q) && q.length < 14) {
                return { rows: [], hint: "当前输入为连续零位占位号段，请输入有效尾号或中间号段（至少 5 位）。" };
            }

            if (!this._loaded && !this._noPerm) {
                await this.preload();
            }

            const lowerQ = q.toLowerCase();
            const scored = [];
            let prefixOnlyCount = 0;

            for (const inv of this._cache) {
                const fullNo = String(inv.invoice_no || "");
                const lowerNo = fullNo.toLowerCase();
                let matchScore = 0;
                let isPrefixOnly = false;
                if (lowerNo === lowerQ) {
                    matchScore = 100;
                } else if (lowerNo.endsWith(lowerQ)) {
                    matchScore = 90;
                } else if (lowerNo.includes(lowerQ)) {
                    const firstPos = lowerNo.indexOf(lowerQ);
                    const laterPos = lowerNo.indexOf(lowerQ, 1);
                    if (firstPos === 0 && laterPos === -1 && lowerQ.length < 14) {
                        isPrefixOnly = true;
                        prefixOnlyCount += 1;
                    }
                    matchScore = isPrefixOnly ? 55 : 75;
                }
                if (!matchScore) continue;

                const availBonus = this._isInvoiceSelectable(inv) ? 1000 : 0;
                scored.push({
                    inv,
                    rank: availBonus + matchScore * 10,
                    dateKey: String(inv.issue_date || ""),
                });
            }

            if (lowerQ.length < 14 && scored.length >= 4 && prefixOnlyCount === scored.length) {
                return {
                    rows: [],
                    hint: "当前输入为多张发票共用的开头前缀，请输入中间号段或末尾数字。",
                };
            }

            if (scored.length > 0) {
                scored.sort((a, b) => {
                    if (b.rank !== a.rank) return b.rank - a.rank;
                    if (b.dateKey !== a.dateKey) return b.dateKey.localeCompare(a.dateKey);
                    return String(b.inv.invoice_no || "").localeCompare(String(a.inv.invoice_no || ""));
                });
                return { rows: scored.slice(0, 12).map((x) => x.inv), hint: "" };
            }

            // Fallback: API query with invoice_no_contains
            if (this._noPerm || !can_read_tax_invoices()) {
                this._noPerm = true;
                return { rows: [], hint: "" };
            }
            try {
                const filters = { invoice_no_contains: q };
                if (this.company) filters.company = this.company;
                const res = await frappe.call({
                    method: `${TAX_INV_CENTER_API}.get_tax_invoices`,
                    args: { filters: JSON.stringify(filters), start: 0, page_length: 12 },
                });
                const rows = ((res && res.message && res.message.invoices) || []).filter(
                    (inv) => Number(inv.is_red_invoice || 0) !== 1
                );
                return { rows, hint: "" };
            } catch (e) {
                return { rows: [], hint: "" };
            }
        }

        _getOrCreateDropdown($input) {
            const key = $input[0];
            if (this._dropdownMap.has(key)) {
                return this._dropdownMap.get(key);
            }
            const ddId = "ashan-ti-suggest-" + ($input.attr("id") || Math.random().toString(36).slice(2, 8));
            const $dd = $(`<div class="ashan-ti-suggest-dropdown" id="${ddId}"></div>`);
            $(document.body).append($dd);
            this._dropdownMap.set(key, $dd);
            return $dd;
        }

        _positionDropdown($input, $dd) {
            const el = $input[0];
            if (!el || !document.body.contains(el)) return;
            const rect = el.getBoundingClientRect();
            const vw = window.innerWidth || document.documentElement.clientWidth;
            const width = Math.min(Math.max(rect.width, 460), vw - 24);
            const left = Math.max(12, Math.min(rect.left, vw - width - 12));
            const maxTop = (window.innerHeight || document.documentElement.clientHeight) - 240;
            const top = rect.bottom + 2 <= maxTop ? rect.bottom + 2 : Math.max(12, rect.top - 292);
            $dd.css({
                top: `${top}px`,
                left: `${left}px`,
                width: `${width}px`,
            });
        }

        // ── 3. 渲染联想下拉 ────────────────────────────────────────────────────
        renderSuggestDropdown($input, results, query, hintMsg = "") {
            const $dd = this._getOrCreateDropdown($input);
            const esc = frappe.utils.escape_html;
            const q = String(query || "").trim();
            const lowerQ = q.toLowerCase();

            if (!results || !results.length) {
                if (!hintMsg && !q) {
                    $dd.empty().removeClass("is-open");
                    return;
                }
                const msg = hintMsg || `未找到匹配 “${esc(q)}” 的税局发票，可继续手动录入或点击右侧筛选/上传。`;
                $dd.html(`<div class="ashan-ti-suggest-hint">${msg}</div>`).addClass("is-open");
                this._positionDropdown($input, $dd);
                return;
            }

            let focusedAssigned = false;
            const itemsHtml = results.slice(0, 12).map((inv) => {
                const fullNo = String(inv.invoice_no || "");
                const lowerFull = fullNo.toLowerCase();
                let noHtml = esc(fullNo);
                if (lowerQ && lowerFull.endsWith(lowerQ)) {
                    const splitAt = fullNo.length - q.length;
                    noHtml = `<span class="ashan-ti-no-prefix">${esc(fullNo.slice(0, splitAt))}</span><span class="ashan-ti-no-tail">${esc(fullNo.slice(splitAt))}</span>`;
                } else if (lowerQ && lowerFull.includes(lowerQ)) {
                    const matchAt = lowerFull.indexOf(lowerQ);
                    const endAt = matchAt + q.length;
                    noHtml = `<span class="ashan-ti-no-prefix">${esc(fullNo.slice(0, matchAt))}</span><span class="ashan-ti-no-tail">${esc(fullNo.slice(matchAt, endAt))}</span><span class="ashan-ti-no-prefix">${esc(fullNo.slice(endAt))}</span>`;
                }

                const isAvailable = this._isInvoiceSelectable(inv);
                const statusText = String(inv.business_status || "待录入");
                const linkedPi = String(inv.matched_purchase_invoice || "").trim();
                let tagCls = "is-blocked";
                let tagText = linkedPi ? `${statusText} · ${linkedPi}` : statusText;
                let disabledReason = linkedPi
                    ? `该发票已录入关联采购发票【${linkedPi}】，禁止重复关联`
                    : `当前状态为【${statusText}】，不可选用`;
                if (isAvailable) {
                    tagCls = "is-available";
                    tagText = "待录入 · 可选";
                    disabledReason = "";
                }

                const isFocused = isAvailable && !focusedAssigned;
                if (isFocused) focusedAssigned = true;

                const typeShort = String(inv.invoice_type || "").includes("专") ? "专票" : "普票";
                const totalAmt = this._fmtMoney(inv.payable_total != null ? inv.payable_total : inv.invoice_grand_total);
                return `
                    <div class="ashan-ti-suggest-item ${isAvailable ? "" : "is-disabled"} ${isFocused ? "is-focused" : ""}"
                         data-inv-no="${esc(fullNo)}"
                         data-selectable="${isAvailable ? "1" : "0"}"
                         data-disabled-reason="${esc(disabledReason)}">
                        <div class="ashan-ti-suggest-top">
                            <span class="ashan-ti-si-no">${noHtml}</span>
                            <span class="ashan-ti-si-right">
                                <span class="ashan-ti-status-tag ${tagCls}">${esc(tagText)}</span>
                                <span class="ashan-ti-si-total">${typeShort} · ${totalAmt}</span>
                            </span>
                        </div>
                        <div class="ashan-ti-suggest-sub">
                            <span class="ashan-ti-si-seller">${esc(inv.seller_name || "-")}</span>
                            <span>${esc(inv.issue_date || "-")}</span>
                        </div>
                    </div>
                `;
            }).join("");

            $dd.html(itemsHtml).addClass("is-open");
            this._positionDropdown($input, $dd);
        }

        closeSuggestDropdown($input) {
            const $dd = this._dropdownMap.get($input[0]);
            if ($dd) $dd.empty().removeClass("is-open");
        }

        destroyDropdown($input) {
            const $dd = this._dropdownMap.get($input[0]);
            if ($dd) {
                $dd.remove();
                this._dropdownMap.delete($input[0]);
            }
        }

        // ── 4. 获取税局发票详情 ────────────────────────────────────────────────
        async applyInvoice(invoiceNo) {
            if (!invoiceNo) return null;
            try {
                const res = await frappe.call({
                    method: `${TAX_INV_CENTER_API}.get_tax_invoice_detail`,
                    args: { invoice_no: invoiceNo },
                });
                return (res && res.message) || null;
            } catch (e) {
                console.error("[TaxInvoicePicker] applyInvoice failed:", e);
                frappe.msgprint((e && e.message) || __("读取税局发票详情失败"));
                return null;
            }
        }

        // ── 5. 映射发票类型 ────────────────────────────────────────────────────
        mapInvoiceType(taxDocInvoiceType) {
            const t = String(taxDocInvoiceType || "");
            if (t.includes("专")) return "专用发票";
            return "普通发票";
        }

        // ── 6. 计算税率 ────────────────────────────────────────────────────────
        computeTaxRate(taxDoc) {
            if (taxDoc && Array.isArray(taxDoc.items) && taxDoc.items.length > 0) {
                const rates = taxDoc.items
                    .map((it) => {
                        const raw = String(it.tax_rate_text || it.tax_rate || "").trim();
                        if (!raw || raw.includes("免") || raw === "*") return 0;
                        const m = raw.match(/-?\d+(?:\.\d+)?/);
                        return m ? flt(m[0]) : 0;
                    })
                    .filter((r) => r > 0);
                const unique = [...new Set(rates)];
                if (unique.length === 1) return unique[0];
            }
            const wo = flt(taxDoc && taxDoc.amount_without_tax);
            const tax = flt(taxDoc && taxDoc.tax_amount);
            if (wo > 0 && tax > 0) return Math.round((tax / wo) * 10000) / 100;
            return 0;
        }

        // ── 7. 给输入框接入联想（通用） ────────────────────────────────────────
        wireInput($input, optsOrCallback) {
            const self = this;
            const opts = typeof optsOrCallback === "function" ? { onSelect: optsOrCallback } : (optsOrCallback || {});
            const onSelect = opts.onSelect;
            const onManualChange = opts.onManualChange;
            const isDisabled = opts.isDisabled;
            const ns = ".tiPicker_" + ($input.attr("id") || Math.random().toString(36).slice(2, 8));
            const $dd = this._getOrCreateDropdown($input);
            let debounceTimer = null;

            const pickInvoiceNo = async (invNo, selectable, disabledReason) => {
                if (!selectable) {
                    frappe.show_alert({ message: disabledReason || __("该税局发票当前不可选用"), indicator: "orange" }, 4);
                    return;
                }
                self.closeSuggestDropdown($input);
                $input.val(invNo);
                if (typeof onSelect === "function") {
                    const taxDoc = await self.applyInvoice(invNo);
                    if (taxDoc) onSelect(taxDoc);
                }
            };

            $input.off(ns).on("input" + ns, function () {
                clearTimeout(debounceTimer);
                if (typeof isDisabled === "function" && isDisabled()) {
                    self.closeSuggestDropdown($input);
                    return;
                }
                const q = String($(this).val() || "").trim();
                if (typeof onManualChange === "function") {
                    onManualChange(q);
                }
                if (!q) {
                    self.closeSuggestDropdown($input);
                    return;
                }
                if (!/^\d+$/.test(q) || q.length < 5) {
                    if (/^\d{2,4}$/.test(q)) {
                        self.renderSuggestDropdown($input, [], q, `请至少输入 5 位发票数字再筛选（已输入 ${q.length} 位）。`);
                    } else {
                        self.closeSuggestDropdown($input);
                    }
                    return;
                }
                debounceTimer = setTimeout(async () => {
                    const res = await self.runSearch(q);
                    if (String($input.val() || "").trim() !== q) return;
                    self.renderSuggestDropdown($input, res.rows, q, res.hint);
                }, 180);
            });

            $input.on("keydown" + ns, function (e) {
                if (!$dd.hasClass("is-open")) return;
                const $items = $dd.find(".ashan-ti-suggest-item");
                if (!$items.length) return;
                const curIdx = $items.index($items.filter(".is-focused"));
                if (e.key === "ArrowDown") {
                    e.preventDefault();
                    const nextIdx = curIdx < $items.length - 1 ? curIdx + 1 : 0;
                    $items.removeClass("is-focused").eq(nextIdx).addClass("is-focused");
                } else if (e.key === "ArrowUp") {
                    e.preventDefault();
                    const prevIdx = curIdx > 0 ? curIdx - 1 : $items.length - 1;
                    $items.removeClass("is-focused").eq(prevIdx).addClass("is-focused");
                } else if (e.key === "Enter") {
                    const $focused = $items.filter(".is-focused").first();
                    if ($focused.length) {
                        e.preventDefault();
                        pickInvoiceNo(
                            $focused.attr("data-inv-no"),
                            $focused.attr("data-selectable") === "1",
                            $focused.attr("data-disabled-reason")
                        );
                    }
                } else if (e.key === "Escape") {
                    self.closeSuggestDropdown($input);
                }
            });

            $dd.off(ns).on("mousedown" + ns, ".ashan-ti-suggest-item", function (e) {
                e.preventDefault();
                pickInvoiceNo(
                    $(this).attr("data-inv-no"),
                    $(this).attr("data-selectable") === "1",
                    $(this).attr("data-disabled-reason")
                );
            });

            $(document).off("mousedown" + ns).on("mousedown" + ns, function (e) {
                if (!$(e.target).closest($input).length && !$(e.target).closest($dd).length) {
                    self.closeSuggestDropdown($input);
                }
            });
            $input.closest(".ashan-ws-drawer-body, .modal-body").off(ns).on("scroll" + ns, () => {
                self.closeSuggestDropdown($input);
            });

            return () => {
                clearTimeout(debounceTimer);
                $input.off(ns);
                $dd.off(ns);
                $(document).off("mousedown" + ns);
                $input.closest(".ashan-ws-drawer-body, .modal-body").off(ns);
                self.destroyDropdown($input);
            };
        }

        // ── 8. 筛选/选择面板 ──────────────────────────────────────────────────
        openPickerModal(opts = {}) {
            const self = this;
            const esc = frappe.utils.escape_html;
            const onSelect = opts.onSelect;

            if (!frappe.ui || !frappe.ui.Dialog) {
                frappe.msgprint(__("弹窗组件暂不可用"));
                return;
            }

            const statusOpts = ["待录入", "全部"].map((s, i) =>
                `<button type="button" class="ashan-segment-btn ashan-ti-pm-status-btn${i === 0 ? " active" : ""}" data-status="${s}">${s}</button>`
            ).join("");
            const compOpts = this.company
                ? `<div class="ashan-segmented-control">
                        <button type="button" class="ashan-segment-btn ashan-ti-pm-comp-btn active" data-comp="current">${esc(this._shortCompany(this.company) || "当前公司")}</button>
                        <button type="button" class="ashan-segment-btn ashan-ti-pm-comp-btn" data-comp="all">全部公司</button>
                   </div>`
                : "";

            const d = new frappe.ui.Dialog({
                title: __("筛选与选择税局发票"),
                fields: [{ fieldtype: "HTML", fieldname: "body_html" }],
                size: "large",
            });

            const bodyHtml = `
                <div class="ashan-ti-pm-wrap">
                    <div class="ashan-ti-pm-toolbar">
                        <input type="text" class="ashan-ti-pm-search" id="ashan-ti-pm-search-input" placeholder="输入发票号码 / 销方名称即时搜索...">
                        <div class="ashan-ti-pm-filters">
                            ${compOpts}
                            <div class="ashan-segmented-control">${statusOpts}</div>
                        </div>
                    </div>
                    <div class="ashan-ti-pm-table-wrap">
                        <table class="ashan-ti-pm-table">
                            <thead>
                                <tr>
                                    <th>发票号码</th>
                                    <th>销方名称</th>
                                    <th>开票日期</th>
                                    <th class="ashan-ti-pm-num">不含税金额</th>
                                    <th class="ashan-ti-pm-num">税额</th>
                                    <th class="ashan-ti-pm-num">价税合计</th>
                                    <th>类型 / 状态</th>
                                    <th>操作</th>
                                </tr>
                            </thead>
                            <tbody id="ashan-ti-pm-tbody">
                                <tr><td colspan="8" class="ashan-ti-pm-loading">加载中...</td></tr>
                            </tbody>
                        </table>
                    </div>
                </div>
            `;

            d.fields_dict.body_html.$wrapper.html(bodyHtml);
            d.$wrapper.addClass("ashan-ti-picker-modal");
            d.show();
            setTimeout(() => {
                $(".modal-backdrop:last").css("z-index", 1065);
                d.$wrapper.find("#ashan-ti-pm-search-input").trigger("focus");
            }, 30);

            const $wrap = d.$wrapper;
            let currentStatus = "待录入";
            let currentCompMode = this.company ? "current" : "all";
            let currentSearch = "";
            let allRows = [];

            const renderRows = () => {
                const $tbody = $wrap.find("#ashan-ti-pm-tbody");
                const q = currentSearch.trim().toLowerCase();
                const filtered = allRows.filter((inv) => {
                    if (Number(inv.is_red_invoice || 0) === 1) return false;
                    const st = String(inv.business_status || "待录入");
                    const statusMatch = currentStatus === "全部" || st === currentStatus;
                    const searchMatch = !q ||
                        String(inv.invoice_no || "").toLowerCase().includes(q) ||
                        String(inv.seller_name || "").toLowerCase().includes(q);
                    return statusMatch && searchMatch;
                });

                if (!filtered.length) {
                    $tbody.html(`<tr><td colspan="8" class="ashan-ti-pm-empty">暂无匹配的税局发票（已自动过滤红字发票）</td></tr>`);
                    return;
                }

                const rowsHtml = filtered.slice(0, 150).map((inv) => {
                    const no = esc(inv.invoice_no || "");
                    const seller = esc(inv.seller_name || "-");
                    const dt = esc(inv.issue_date || "-");
                    const wo = self._fmtMoney(inv.amount_without_tax);
                    const tax = self._fmtMoney(inv.tax_amount);
                    const total = self._fmtMoney(inv.payable_total != null ? inv.payable_total : inv.invoice_grand_total);
                    const typeShort = String(inv.invoice_type || "").includes("专") ? "专票" : "普票";
                    const st = String(inv.business_status || "待录入");
                    const isAvail = st === "待录入";
                    const canImportLinkedPi = Boolean(opts.allowImportLinkedPi && inv.can_settle && inv.settle_mode === "import_existing_pi");
                    const linkedPi = String(inv.matched_purchase_invoice || "").trim();
                    const statusTag = isAvail
                        ? `<span class="ashan-ti-status-tag is-available">待录入</span>`
                        : (canImportLinkedPi
                            ? `<span class="ashan-ti-status-tag is-available">${esc(`待整算PI · ${linkedPi}`)}</span>`
                            : `<span class="ashan-ti-status-tag is-blocked">${esc(linkedPi ? `${st} · ${linkedPi}` : st)}</span>`);
                    const pdfBtn = inv.invoice_pdf
                        ? `<a class="ashan-btn-quick-create-link" href="${esc(inv.invoice_pdf)}" target="_blank" rel="noopener">原件</a>`
                        : "";
                    const selectBtn = isAvail
                        ? `<button type="button" class="ashan-btn-quick-create-link ashan-ti-pm-select-btn" data-inv-no="${no}" data-settle-mode="new_from_tax">选用</button>`
                        : (canImportLinkedPi
                            ? `<button type="button" class="ashan-btn-quick-create-link ashan-ti-pm-select-btn" data-inv-no="${no}" data-settle-mode="import_existing_pi">导入关联</button>`
                            : "");
                    return `<tr>
                        <td><code class="ashan-ti-pm-no">${no}</code></td>
                        <td>${seller}</td>
                        <td>${dt}</td>
                        <td class="ashan-ti-pm-num">${wo}</td>
                        <td class="ashan-ti-pm-num">${tax}</td>
                        <td class="ashan-ti-pm-num"><strong>${total}</strong></td>
                        <td>${typeShort} ${statusTag}</td>
                        <td><span class="ashan-ti-pm-actions">${selectBtn}${pdfBtn}</span></td>
                    </tr>`;
                }).join("");
                $tbody.html(rowsHtml);
            };

            const loadData = async () => {
                const $tbody = $wrap.find("#ashan-ti-pm-tbody");
                if (this._noPerm || !can_read_tax_invoices()) {
                    this._noPerm = true;
                    $tbody.html('<tr><td colspan="8" class="ashan-ti-pm-empty">当前账号未开通税局发票查看权限</td></tr>');
                    return;
                }
                $tbody.html(`<tr><td colspan="8" class="ashan-ti-pm-loading">加载中...</td></tr>`);
                const filters = { workflow_only: 1 };
                if (currentCompMode === "current" && self.company) {
                    filters.company = self.company;
                }
                if (currentStatus !== "全部") {
                    filters.business_status = currentStatus;
                }
                if (currentSearch.trim()) {
                    filters.search_text = currentSearch.trim();
                }
                try {
                    const res = await frappe.call({
                        method: `${TAX_INV_CENTER_API}.get_tax_invoices`,
                        args: { filters: JSON.stringify(filters), start: 0, page_length: 200 },
                    });
                    allRows = (res && res.message && res.message.invoices) || [];
                    renderRows();
                } catch (e) {
                    $tbody.html(`<tr><td colspan="8" class="ashan-ti-pm-empty">加载失败：${esc(e.message || String(e))}</td></tr>`);
                }
            };

            loadData();

            $wrap.on("click", ".ashan-ti-pm-status-btn", function () {
                $wrap.find(".ashan-ti-pm-status-btn").removeClass("active");
                $(this).addClass("active");
                currentStatus = $(this).attr("data-status");
                loadData();
            });

            $wrap.on("click", ".ashan-ti-pm-comp-btn", function () {
                $wrap.find(".ashan-ti-pm-comp-btn").removeClass("active");
                $(this).addClass("active");
                currentCompMode = $(this).attr("data-comp");
                loadData();
            });

            let searchTimer = null;
            $wrap.on("input", "#ashan-ti-pm-search-input", function () {
                clearTimeout(searchTimer);
                currentSearch = $(this).val();
                renderRows();
                searchTimer = setTimeout(loadData, 260);
            });

            $wrap.on("click", ".ashan-ti-pm-select-btn", async function () {
                const invNo = $(this).attr("data-inv-no");
                d.hide();
                if (typeof onSelect === "function") {
                    const taxDoc = await self.applyInvoice(invNo);
                    if (taxDoc) onSelect(taxDoc);
                }
            });
        }

        // ── 9. 上传发票文件 (PDF / ZIP，multipart FormData POST) ──────────────
        async handleUpload(filesOrFile, optsOrCallback) {
            const fileList = filesOrFile instanceof FileList || Array.isArray(filesOrFile)
                ? Array.from(filesOrFile)
                : (filesOrFile ? [filesOrFile] : []);
            if (!fileList.length) return;

            const opts = typeof optsOrCallback === "function" ? { onSelect: optsOrCallback } : (optsOrCallback || {});
            const onSelect = opts.onSelect;
            const $status = opts.$status || $(".ashan-ti-upload-status");

            for (const file of fileList) {
                const lname = String(file.name || "").toLowerCase();
                if (!lname.endsWith(".pdf") && !lname.endsWith(".zip")) {
                    frappe.msgprint(__("文件 [{0}] 格式不支持，仅支持 PDF 或 ZIP 发票文件。", [file.name]));
                    return;
                }
            }

            if ($status.length) $status.text(`正在上传解析 ${fileList.length} 个文件...`);
            let selectedFirst = false;

            try {
                for (const file of fileList) {
                    const formData = new FormData();
                    formData.append("file", file, file.name);
                    const res = await new Promise((resolve, reject) => {
                        $.ajax({
                            url: TAX_INV_UPLOAD_URL,
                            type: "POST",
                            data: formData,
                            processData: false,
                            contentType: false,
                            headers: { "X-Frappe-CSRF-Token": frappe.csrf_token },
                            success: resolve,
                            error: (xhr) => {
                                let msg = "上传失败";
                                try {
                                    const j = JSON.parse(xhr.responseText || "{}");
                                    if (j._server_messages) {
                                        const arr = JSON.parse(j._server_messages);
                                        const inner = JSON.parse(arr[0] || "{}");
                                        if (inner.message) msg = inner.message;
                                    } else if (j.exception) {
                                        msg = j.exception;
                                    }
                                } catch (e) { /* ignore */ }
                                reject(new Error(msg));
                            },
                        });
                    });

                    const msgData = (res && res.message) || {};
                    const names = Array.isArray(msgData.invoice_names) ? msgData.invoice_names : [];
                    if (msgData.ok && names.length && !selectedFirst) {
                        selectedFirst = true;
                        await this.preload(true);
                        const taxDoc = await this.applyInvoice(names[0]);
                        if (taxDoc && typeof onSelect === "function") {
                            onSelect(taxDoc);
                        }
                    } else if (msgData.ok && msgData.duplicate_count > 0 && !names.length) {
                        await this.preload(true);
                        frappe.show_alert({
                            message: __("文件 [{0}] 中的发票已存在于税局发票库，请在输入框联想或点击筛选选用。", [file.name]),
                            indicator: "blue",
                        }, 5);
                    } else if (!msgData.ok) {
                        frappe.msgprint(msgData.current_message || msgData.error_log || __("发票 [{0}] 解析失败", [file.name]));
                    }
                }
            } catch (e) {
                frappe.msgprint(e.message || __("发票上传失败"));
            } finally {
                if ($status.length) $status.text("");
            }
        }

        // ── 10. 渲染紧凑核对条（供新建 / 编辑 / 补录弹窗复用） ─────────────────
        renderComparisonBar($host, taxDoc, opts = {}) {
            if (!$host || !$host.length) return;
            if (!taxDoc) {
                $host.empty().addClass("ashan-ti-hidden");
                return;
            }
            const esc = frappe.utils.escape_html;
            const tiNo = String(taxDoc.invoice_no || "");
            const seller = String(taxDoc.seller_name || "-").trim();
            const tiWo = flt(taxDoc.amount_without_tax || 0, 2);
            const tiTax = flt(taxDoc.tax_amount || 0, 2);
            const tiTotal = flt(taxDoc.payable_total != null ? taxDoc.payable_total : taxDoc.invoice_grand_total, 2);

            const hasDialogTotal = opts.dialogTotal !== undefined && opts.dialogTotal !== null;
            const dialogTotal = hasDialogTotal ? flt(opts.dialogTotal, 2) : null;
            const diff = hasDialogTotal ? Math.abs(dialogTotal - tiTotal) : 0;
            const isAmtOk = !hasDialogTotal || diff <= 0.5;

            const dialogSupplier = String(opts.dialogSupplier || "").trim();
            const matchedSupp = String(taxDoc.matched_supplier_name || taxDoc.matched_supplier || "").trim();
            let isSuppMismatch = false;
            if (dialogSupplier && dialogSupplier !== "无票供应商") {
                if (matchedSupp) {
                    isSuppMismatch = matchedSupp !== dialogSupplier;
                } else if (seller && seller !== "-") {
                    isSuppMismatch = !seller.includes(dialogSupplier) && !dialogSupplier.includes(seller);
                }
            }

            const isOk = isAmtOk && !isSuppMismatch;
            const diffHtml = hasDialogTotal
                ? (isAmtOk
                    ? `<span class="ashan-ti-diff-ok">🟢 金额一致</span>`
                    : `<span class="ashan-ti-diff-warn">🟡 合计差异 ${this._fmtMoney(diff)}</span>`)
                : `<span class="ashan-ti-diff-ok">🟢 已关联税局发票</span>`;
            const suppWarnHtml = isSuppMismatch
                ? `<span class="ashan-ti-diff-warn">🟡 销方与当前供应商不同</span>`
                : "";
            const pdfBtnHtml = taxDoc.invoice_pdf
                ? `<a class="ashan-btn-quick-create-link" href="${esc(taxDoc.invoice_pdf)}" target="_blank" rel="noopener">查看原件</a>`
                : "";
            const recalcBtnHtml = opts.showRecalc
                ? `<button type="button" class="ashan-btn-quick-create-link" data-ti-action="recalc">按税票税率重算</button>`
                : "";
            const detachBtnHtml = opts.showDetach !== false
                ? `<button type="button" class="ashan-btn-quick-create-link" data-ti-action="detach">清除关联</button>`
                : "";

            $host.html(`
                <div class="ashan-ti-bar ${isOk ? "ashan-ti-bar-ok" : "ashan-ti-bar-warn"}">
                    <div class="ashan-ti-bar-meta">
                        <span>税票: <strong class="ashan-ti-mono">${esc(tiNo)}</strong></span>
                        <span>销方: <strong>${esc(seller)}</strong></span>
                        <span>不含税: <span class="ashan-ti-mono">${this._fmtMoney(tiWo)}</span></span>
                        <span>税额: <span class="ashan-ti-mono">${this._fmtMoney(tiTax)}</span></span>
                        <span>价税合计: <strong class="ashan-ti-mono">${this._fmtMoney(tiTotal)}</strong></span>
                        ${diffHtml}
                        ${suppWarnHtml}
                    </div>
                    <div class="ashan-ti-bar-actions">
                        ${pdfBtnHtml}
                        ${recalcBtnHtml}
                        ${detachBtnHtml}
                    </div>
                </div>
            `).removeClass("ashan-ti-hidden");

            $host.off("click", "[data-ti-action]").on("click", "[data-ti-action]", function () {
                const action = $(this).attr("data-ti-action");
                if (action === "recalc" && typeof opts.onRecalc === "function") opts.onRecalc();
                if (action === "detach" && typeof opts.onDetach === "function") opts.onDetach();
            });
        }

        // ── 11. 检查重复发票号 ─────────────────────────────────────────────────
        async checkDuplicate(billNo, docname = "") {
            if (!billNo) return null;
            try {
                const res = await frappe.call({
                    method: "ashan_cn_procurement.overrides.purchase_invoice_tax.check_bill_no_duplicate",
                    args: { bill_no: billNo, docname: docname || "" },
                });
                return (res && res.message) || null;
            } catch (e) {
                return null;
            }
        }

        // ── 12. 提交前统一校验（查重硬拦截 + 金额/销方差异二次确认） ─────────
        async verifyBeforeSubmit(opts = {}) {
            const billNo = String(opts.billNo || "").trim();
            const docname = String(opts.docname || "").trim();
            const linkedTi = opts.linkedTi || null;

            if (billNo) {
                const dupRes = await this.checkDuplicate(billNo, docname);
                if (dupRes && dupRes.is_duplicate) {
                    frappe.msgprint(
                        dupRes.message ||
                        __("发票号【{0}】已在单据【{1}】中录入，禁止重复！", [billNo, dupRes.duplicate_name || ""])
                    );
                    return false;
                }
            }

            if (linkedTi) {
                const tiTotal = flt(linkedTi.payable_total != null ? linkedTi.payable_total : linkedTi.invoice_grand_total, 2);
                const hasDialogTotal = opts.dialogTotal !== undefined && opts.dialogTotal !== null;
                const dialogTotal = hasDialogTotal ? flt(opts.dialogTotal, 2) : tiTotal;
                const amtDiff = hasDialogTotal ? Math.abs(dialogTotal - tiTotal) : 0;

                const dialogSupplier = String(opts.dialogSupplier || "").trim();
                const matchedSupp = String(linkedTi.matched_supplier_name || linkedTi.matched_supplier || "").trim();
                const seller = String(linkedTi.seller_name || "").trim();
                let suppMismatch = false;
                if (dialogSupplier && dialogSupplier !== "无票供应商") {
                    if (matchedSupp) {
                        suppMismatch = matchedSupp !== dialogSupplier;
                    } else if (seller) {
                        suppMismatch = !seller.includes(dialogSupplier) && !dialogSupplier.includes(seller);
                    }
                }

                if (amtDiff > 0.5 || suppMismatch) {
                    const reasons = [];
                    if (amtDiff > 0.5) {
                        reasons.push(`单据明细合计（${this._fmtMoney(dialogTotal)}）与税局发票价税合计（${this._fmtMoney(tiTotal)}）存在 ${this._fmtMoney(amtDiff)} 差异`);
                    }
                    if (suppMismatch) {
                        reasons.push(`税票销方（${seller || "-"}）与当前供应商（${dialogSupplier}）不一致`);
                    }
                    const proceed = await new Promise((resolve) => {
                        frappe.confirm(
                            __("核对发现以下差异：{0}。是否仍按当前内容继续提交？", [reasons.join("；")]),
                            () => resolve(true),
                            () => resolve(false)
                        );
                    });
                    if (!proceed) return false;
                }
            }

            return true;
        }
    }

    // 员工薪酬档案打印件：头部统计与列宽的渲染器，祺富/吉众两个工作台共用。
    // 列宽不在这里猜——服务端按表头标题的权重表归一化后随返回体下发（roster_column_widths），
    // 打印与 Excel 读的是同一组数字。
    function roster_print_column_css(widths) {
        return (widths || []).map(function (weight, index) {
            return `#roster-table th:nth-child(${index + 1}),#roster-table td:nth-child(${index + 1}){width:${weight}%}`;
        }).join("");
    }

    function roster_print_escape(value) {
        if (window.frappe && frappe.utils && frappe.utils.escape_html) {
            return frappe.utils.escape_html(String(value == null ? "" : value));
        }
        return String(value == null ? "" : value).replace(/[&<>"']/g, function (c) {
            return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c];
        });
    }

    function roster_print_stats_html(stats) {
        if (!stats || !Array.isArray(stats.groups)) return "";
        const total = Number(stats.total || 0);
        const insured = Number(stats.insured || 0);
        const fund = Number(stats.housing_fund || 0);
        const num = function (label, value) {
            return `<span class="stat"><span class="stat-label">${roster_print_escape(label)}</span><span class="stat-value">${value}</span></span>`;
        };
        const typeRow = stats.groups
            .map(function (item) { return num(item.label, item.count); })
            .concat([num("合计", total)])
            .join('<span class="sep">｜</span>');
        const otherGroups = Array.isArray(stats.other_groups) ? stats.other_groups : [];
        const otherRowHtml = otherGroups.length > 0
            ? `<tr><th>其他类型</th><td>${otherGroups.map(function (item) { return num(item.label, item.count); }).join('<span class="sep">｜</span>')}</td></tr>`
            : "";
        const fundRow = [num("参加社保", insured), num("未参保", total - insured), num("缴纳公积金", fund), num("未缴公积金", total - fund)]
            .join('<span class="sep">｜</span>');
        return `<table class="roster-stats">`
            + `<tr><th>人员类型</th><td>${typeRow}</td></tr>`
            + otherRowHtml
            + `<tr><th>社保公积金</th><td>${fundRow}</td></tr>`
            + `</table>`;
    }

    const ITEM_AUTOCODE_PLACEHOLDER = "WL-######";
    const ITEM_NAMING_SERIES = "WL-.#####";

    function enforce_item_form_wl_autocode(frm) {
        if (!frm || !frm.doc || frm.doc.variant_of) return;
        frm.set_df_property("naming_series", "hidden", 1);
        frm.set_df_property("naming_series", "reqd", 0);
        if (!frm.is_new()) {
            frm.set_df_property("item_code", "hidden", 0);
            return;
        }
        if (frm.doc.item_code && frm.doc.item_code !== ITEM_AUTOCODE_PLACEHOLDER && !frm.doc.item_name) {
            frm.doc.item_name = frm.doc.item_code;
            frm.refresh_field("item_name");
        }
        frm.doc.naming_series = ITEM_NAMING_SERIES;
        frm.doc.item_code = ITEM_AUTOCODE_PLACEHOLDER;
        frm.set_df_property("item_code", "hidden", 0);
        frm.set_df_property("item_code", "read_only", 1);
        frm.set_df_property("item_code", "reqd", 0);
        frm.refresh_field("naming_series");
        frm.refresh_field("item_code");
    }

    function install_item_autocode_standardization() {
        const ItemQE = window.frappe?.ui?.form?.ItemQuickEntryForm;
        if (ItemQE && !ItemQE._ashan_wl_wrapped) {
            ItemQE._ashan_wl_wrapped = true;
            const orig_set_meta = ItemQE.prototype.set_meta_and_mandatory_fields;
            const orig_render_dialog = ItemQE.prototype.render_dialog;
            const orig_update_doc = ItemQE.prototype.update_doc;

            ItemQE.prototype.set_meta_and_mandatory_fields = function () {
                orig_set_meta.apply(this, arguments);
                if (this.doc?.variant_of) return;

                const fields = Array.isArray(this.mandatory) ? this.mandatory : [];
                let has_item_code = false;
                fields.forEach((df) => {
                    if (!df) return;
                    if (df.fieldname === "item_code") {
                        has_item_code = true;
                        df.hidden = 0;
                        df.read_only = 1;
                        df.reqd = 0;
                        df.default = ITEM_AUTOCODE_PLACEHOLDER;
                    } else if (df.fieldname === "naming_series") {
                        df.hidden = 1;
                        df.reqd = 0;
                        df.default = ITEM_NAMING_SERIES;
                    } else if (df.fieldname === "item_name") {
                        df.reqd = 1;
                    }
                });

                if (!has_item_code) {
                    const meta_code = frappe.meta.get_docfield("Item", "item_code");
                    const code_df = Object.assign({}, meta_code || {}, {
                        fieldname: "item_code",
                        fieldtype: "Data",
                        label: __("物料代码 / 编号"),
                        hidden: 0,
                        read_only: 1,
                        reqd: 0,
                        default: ITEM_AUTOCODE_PLACEHOLDER,
                    });
                    const ns_idx = fields.findIndex((f) => f && f.fieldname === "naming_series");
                    fields.splice(ns_idx >= 0 ? ns_idx + 1 : 0, 0, code_df);
                }
            };

            ItemQE.prototype.render_dialog = function () {
                const is_variant = Boolean(this.doc?.variant_of);
                let rescued_name = "";
                if (!is_variant && this.doc) {
                    const route_opts = frappe.route_options || {};
                    rescued_name = String(
                        this.doc.item_name ||
                            route_opts.item_name ||
                            route_opts.name_field ||
                            (this.doc.item_code && this.doc.item_code !== ITEM_AUTOCODE_PLACEHOLDER ? this.doc.item_code : "") ||
                            ""
                    ).trim();
                    if (rescued_name && rescued_name !== ITEM_AUTOCODE_PLACEHOLDER) {
                        this.doc.item_name = rescued_name;
                    }
                    this.doc.item_code = ITEM_AUTOCODE_PLACEHOLDER;
                    this.doc.naming_series = ITEM_NAMING_SERIES;
                    frappe.route_options = null;
                }

                orig_render_dialog.apply(this, arguments);

                if (!is_variant && this.dialog) {
                    if ($(".ashan-ws-drawer.is-open, .ashan-ws-drawer.open").length) {
                        this.dialog.$wrapper?.addClass("ashan-modal-above-drawer");
                    }
                    const f_code = this.dialog.fields_dict?.item_code;
                    if (f_code) {
                        f_code.df.hidden = 0;
                        f_code.df.read_only = 1;
                        f_code.df.reqd = 0;
                        f_code.df.default = ITEM_AUTOCODE_PLACEHOLDER;
                        if (this.dialog.doc) {
                            this.dialog.doc.item_code = ITEM_AUTOCODE_PLACEHOLDER;
                        }
                        f_code.set_value?.(ITEM_AUTOCODE_PLACEHOLDER);
                        f_code.refresh?.();
                    }
                    const f_ns = this.dialog.fields_dict?.naming_series;
                    if (f_ns) {
                        f_ns.df.hidden = 1;
                        f_ns.df.reqd = 0;
                        f_ns.df.default = ITEM_NAMING_SERIES;
                        if (this.dialog.doc) {
                            this.dialog.doc.naming_series = ITEM_NAMING_SERIES;
                        }
                        f_ns.refresh?.();
                    }
                    const f_name = this.dialog.fields_dict?.item_name;
                    if (f_name) {
                        if (rescued_name && rescued_name !== ITEM_AUTOCODE_PLACEHOLDER) {
                            f_name.set_value?.(rescued_name);
                        }
                        setTimeout(() => f_name.set_focus?.(), 60);
                    }
                }
            };

            ItemQE.prototype.update_doc = function () {
                const updated = orig_update_doc.apply(this, arguments);
                const target = updated || this.doc;
                if (target && !target.variant_of) {
                    target.naming_series = ITEM_NAMING_SERIES;
                    if (!target.item_code || target.item_code === ITEM_AUTOCODE_PLACEHOLDER) {
                        target.item_code = "";
                    }
                }
                return updated;
            };
        }

        if (window.frappe?.ui?.form?.on && !AshanUI._ashan_item_form_hooked) {
            AshanUI._ashan_item_form_hooked = true;
            frappe.ui.form.on("Item", {
                onload(frm) {
                    enforce_item_form_wl_autocode(frm);
                    setTimeout(() => enforce_item_form_wl_autocode(frm), 0);
                },
                refresh(frm) {
                    enforce_item_form_wl_autocode(frm);
                    setTimeout(() => enforce_item_form_wl_autocode(frm), 0);
                },
                before_save(frm) {
                    if (frm.is_new() && !frm.doc.variant_of) {
                        frm.doc.naming_series = ITEM_NAMING_SERIES;
                        if (frm.doc.item_code === ITEM_AUTOCODE_PLACEHOLDER) {
                            frm.doc.item_code = "";
                        }
                    }
                },
            });
        }
    }

    install_item_autocode_standardization();
    $(document).on("app_ready", install_item_autocode_standardization);

    /**
     * Render a standard two-line item suggestion entry with item_code, item_name (uom), spec_model and rate.
     */
    function render_item_suggest_entry(it, opts = {}) {
        const esc = window.frappe?.utils?.escape_html
            ? frappe.utils.escape_html
            : (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (ch) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", "\"": "&quot;", "'": "&#39;" }[ch]));
        const code = String((it && it.item_code) || "").trim();
        const name = String((it && it.item_name) || "").trim();
        const spec = String((it && (it.spec || it.custom_spec_model || it.custom_guige_xinghao)) || "").trim();
        const uom = String((it && it.uom) || "个").trim() || "个";
        const rate = (it && it.rate) || 0;
        const entryClass = opts.entryClass ? ` ${String(opts.entryClass).trim()}` : "";
        const formatRate = typeof opts.formatRate === "function"
            ? opts.formatRate
            : (v) => `¥ ${Number(v || 0).toFixed(2)}`;
        const hasSpec = Boolean(spec && spec !== "-");
        const specText = hasSpec ? spec : "未维护规格";
        const taxAttr = it && it.tax_rate != null ? ` data-tax="${esc(it.tax_rate)}"` : "";
        const priceHtml = opts.hidePrice ? "" : `<div class="picker-suggest-price">${esc(formatRate(rate))}</div>`;

        return `
            <div class="picker-suggest-item${entryClass}"
                 data-code="${esc(code)}"
                 data-name="${esc(name)}"
                 data-spec="${esc(spec)}"
                 data-uom="${esc(uom)}"
                 data-rate="${esc(rate)}"${taxAttr}
                 title="${esc(`${code} · ${name} (${uom}) | 规格：${specText}`)}">
                <div class="picker-suggest-main">
                    <div class="picker-suggest-main-row">
                        <span class="picker-suggest-code">${esc(code)}</span>
                        <span class="picker-suggest-name">${esc(name)} (${esc(uom)})</span>
                    </div>
                    <div class="picker-suggest-spec-row">
                        <span class="picker-suggest-spec-label">规格：</span>
                        <span class="picker-suggest-spec-val${hasSpec ? "" : " is-empty"}">${esc(specText)}</span>
                    </div>
                </div>
                ${priceHtml}
            </div>
        `;
    }

    /**
     * Position a fixed suggest dropdown cleanly inside the viewport (auto-flips above input near bottom).
     */
    function position_floating_dropdown($input, $dd, opts = {}) {
        if (!$input || !$input.length || !$dd || !$dd.length) return;
        const rect = $input[0].getBoundingClientRect();
        const minW = Number(opts.minWidth || 360);
        const maxW = Number(opts.maxWidth || 640);
        const prefMaxH = Number(opts.preferredMaxHeight || 260);
        const desiredW = Math.min(maxW, Math.max(rect.width, minW));
        const vw = window.innerWidth || document.documentElement.clientWidth || 1366;
        const vh = window.innerHeight || document.documentElement.clientHeight || 768;
        const leftPos = Math.min(rect.left, Math.max(8, vw - desiredW - 12));
        const spaceBelow = vh - rect.bottom - 12;
        const spaceAbove = rect.top - 12;
        const flipUp = spaceBelow < 180 && spaceAbove > spaceBelow;

        if (flipUp) {
            const clampedH = Math.max(120, Math.min(prefMaxH, spaceAbove - 4));
            $dd.css({
                top: "auto",
                bottom: (vh - rect.top + 2) + "px",
                left: leftPos + "px",
                width: desiredW + "px",
                maxHeight: clampedH + "px",
            });
        } else {
            const clampedH = Math.max(120, Math.min(prefMaxH, spaceBelow - 4));
            $dd.css({
                top: (rect.bottom + 2) + "px",
                bottom: "auto",
                left: leftPos + "px",
                width: desiredW + "px",
                maxHeight: clampedH + "px",
            });
        }
    }

    function can_read_tax_invoices() {
        return Boolean(
            window.frappe &&
            frappe.model &&
            typeof frappe.model.can_read === "function" &&
            frappe.model.can_read("Tax Invoice")
        );
    }

    AshanUI.ITEM_AUTOCODE_PLACEHOLDER = ITEM_AUTOCODE_PLACEHOLDER;
    AshanUI.ITEM_NAMING_SERIES = ITEM_NAMING_SERIES;
    AshanUI.installItemAutoCodeStandardization = install_item_autocode_standardization;
    AshanUI.renderItemSuggestEntry = render_item_suggest_entry;
    AshanUI.positionFloatingDropdown = position_floating_dropdown;
    AshanUI.rosterPrintColumnCss = roster_print_column_css;
    AshanUI.rosterPrintStatsHtml = roster_print_stats_html;
    function parse_p2p_flag(val) {
        if (typeof val === "string") {
            return ["1", "true", "yes", "on"].includes(val.trim().toLowerCase());
        }
        return Boolean(val);
    }

    function get_procurement_p2p_flags(rawOverride) {
        const raw = (rawOverride && typeof rawOverride === "object")
            ? rawOverride
            : ((window.frappe && frappe.boot && frappe.boot.ashan_procurement_p2p_flags) || {});
        return {
            overview_readonly_v2: parse_p2p_flag(raw.overview_readonly_v2),
            stage_po_workbench: parse_p2p_flag(raw.stage_po_workbench),
            stage_gr_return: parse_p2p_flag(raw.stage_gr_return),
            stage_pi_center_split: parse_p2p_flag(raw.stage_pi_center_split),
            stage_rr_pay_split: parse_p2p_flag(raw.stage_rr_pay_split),
            native_mr: parse_p2p_flag(raw.native_mr),
            native_po: parse_p2p_flag(raw.native_po),
            native_pr: parse_p2p_flag(raw.native_pr),
            native_pi: parse_p2p_flag(raw.native_pi),
            native_rr: parse_p2p_flag(raw.native_rr),
            native_pe: parse_p2p_flag(raw.native_pe),
        };
    }

    function clone_route_parts(parts) {
        return (Array.isArray(parts) ? parts : []).map((part) => (
            part && typeof part === "object" && !Array.isArray(part)
                ? Object.assign({}, part)
                : part
        ));
    }

    function resolve_procurement_route(stageKey, fallbackRoute) {
        const flagsOverride = (
            fallbackRoute && !Array.isArray(fallbackRoute) && typeof fallbackRoute === "object"
        ) ? fallbackRoute : null;
        const flags = get_procurement_p2p_flags(flagsOverride);
        const key = String(stageKey || "").trim().toLowerCase();
        const map = {
            mr: flags.native_mr ? ["List", "Material Request"] : ["material-request-workbench"],
            item_to_mr: flags.native_mr ? ["List", "Material Request"] : ["material-request-workbench"],
            po: flags.native_po
                ? ["List", "Purchase Order"]
                : (flags.stage_po_workbench ? ["purchase-order-workbench"] : ["procurement-execution-workbench", "mr_to_po"]),
            mr_to_po: flags.native_po
                ? ["List", "Purchase Order"]
                : (flags.stage_po_workbench ? ["purchase-order-workbench"] : ["procurement-execution-workbench", "mr_to_po"]),
            pr: flags.native_pr ? ["List", "Purchase Receipt"] : ["material-receipt-workbench"],
            po_to_pr: flags.native_pr ? ["List", "Purchase Receipt"] : ["material-receipt-workbench"],
            pi: flags.native_pi
                ? ["List", "Purchase Invoice"]
                : (flags.stage_pi_center_split ? ["purchase-invoice-center"] : ["procurement-execution-workbench", "pr_to_pi"]),
            pr_to_pi: flags.native_pi
                ? ["List", "Purchase Invoice"]
                : (flags.stage_pi_center_split ? ["purchase-invoice-center"] : ["procurement-execution-workbench", "pr_to_pi"]),
            rr: flags.native_rr
                ? ["List", "Reimbursement Request"]
                : (flags.stage_rr_pay_split ? ["reimbursement-picker"] : ["procurement-execution-workbench", "pi_to_rr"]),
            pi_to_rr: flags.native_rr
                ? ["List", "Reimbursement Request"]
                : (flags.stage_rr_pay_split ? ["reimbursement-picker"] : ["procurement-execution-workbench", "pi_to_rr"]),
            pe: flags.native_pe
                ? ["List", "Payment Entry", { payment_type: "Pay" }]
                : (flags.stage_rr_pay_split ? ["payment-entry-workbench"] : ["procurement-execution-workbench", "pi_to_pay"]),
            pi_to_pay: flags.native_pe
                ? ["List", "Payment Entry", { payment_type: "Pay" }]
                : (flags.stage_rr_pay_split ? ["payment-entry-workbench"] : ["procurement-execution-workbench", "pi_to_pay"]),
            monthly: ["monthly-settlement-picker"],
            reim: ["reimbursement-picker"],
            wire: ["wire-transfer-picker"],
            stock_issue: ["stock-issue-workbench"],
        };
        if (Object.prototype.hasOwnProperty.call(map, key)) {
            return clone_route_parts(map[key]);
        }
        if (Array.isArray(fallbackRoute)) {
            return clone_route_parts(fallbackRoute);
        }
        if (typeof fallbackRoute === "string" && fallbackRoute.trim()) {
            return [fallbackRoute.trim()];
        }
        return [];
    }

    const P2P_DEFAULT_STAGES = [
        { stage_key: "mr", label: "物料申请", doctype: "Material Request" },
        { stage_key: "po", label: "采购订单", doctype: "Purchase Order" },
        { stage_key: "pr", label: "采购入库", doctype: "Purchase Receipt" },
        { stage_key: "pi", label: "采购发票", doctype: "Purchase Invoice" },
        { stage_key: "rr", label: "整算", doctype: "Reimbursement Request" },
        { stage_key: "pe", label: "付款", doctype: "Payment Entry" },
    ];

    function normalize_timeline_state(rawState, statusLabel) {
        const s = String(rawState || "").trim().toLowerCase();
        if (["done", "completed", "settled", "paid", "submitted", "ordered", "approved"].includes(s)) return "is-done";
        if (["active", "in_progress", "partial", "partly", "open", "pending_action"].includes(s)) return "is-active";
        if (["cancelled", "rejected", "stopped", "void"].includes(s)) return "is-cancelled";
        if (["draft"].includes(s)) return "is-draft";
        const lbl = String(statusLabel || "").trim();
        if (["已完成", "已结清", "已付款", "已生效", "已入库", "已开票", "已订购", "已核准"].includes(lbl)) return "is-done";
        if (["已作废", "已驳回", "已停止"].includes(lbl)) return "is-cancelled";
        if (["草稿", "待提交草稿"].includes(lbl)) return "is-draft";
        if (lbl && lbl !== "-" && lbl !== "未开始" && lbl !== "暂无") return "is-active";
        return "is-pending";
    }

    function is_node_hidden_in_browser(el, stopAtNode) {
        if (!el || el.nodeType !== 1) return false;
        let cur = el;
        while (cur && cur.nodeType === 1 && cur !== stopAtNode) {
            if (cur.hidden) return true;
            if (cur.hasAttribute && cur.hasAttribute("hidden")) return true;
            if (cur.classList && (cur.classList.contains("hide") || cur.classList.contains("hidden"))) return true;
            if (typeof getComputedStyle === "function") {
                try {
                    const cs = getComputedStyle(cur);
                    if (cs && (cs.display === "none" || cs.visibility === "hidden")) return true;
                } catch (e) {}
            }
            cur = cur.parentNode;
        }
        return false;
    }

    function cleanup_inactive_p2p_mounts($activeScope) {
        if (typeof document === "undefined" || typeof $ === "undefined") return;
        const activeNode = $activeScope && $activeScope[0];
        $(".ashan-p2p-timeline-host").each(function (_, el) {
            if (activeNode && activeNode.contains && activeNode.contains(el)) return;
            if (is_node_hidden_in_browser(el, null)) {
                $(el).remove();
            }
        });
        $(".ashan-p2p-list-stats-strip").each(function (_, el) {
            if (activeNode && activeNode.contains && activeNode.contains(el)) return;
            if (is_node_hidden_in_browser(el, null)) {
                $(el).remove();
            }
        });
    }

    function ensure_p2p_router_cleanup_hook() {
        if (AshanUI._ashanP2PRouterHooked) return;
        if (!window.frappe || !frappe.router || typeof frappe.router.on !== "function") return;
        AshanUI._ashanP2PRouterHooked = true;
        frappe.router.on("change", function () {
            setTimeout(function () {
                cleanup_inactive_p2p_mounts(null);
                const frm = window.cur_frm;
                if (frm && frm._ashanP2PTimelineEnabled) {
                    const $lw = (frm.layout && frm.layout.wrapper && $(frm.layout.wrapper))
                        || (frm.$wrapper && frm.$wrapper.find(".form-layout").first())
                        || (frm.page && frm.page.main);
                    if ($lw && $lw.length && !is_node_hidden_in_browser($lw[0], null) && !$lw.find(".ashan-p2p-timeline-host").length) {
                        mount_p2p_document_timeline(frm);
                    }
                }
            }, 0);
        });
    }

    function is_timeline_host_hidden_or_misplaced($host, $layoutWrapper) {
        if (!$host || !$host.length) return false;
        const layoutNode = $layoutWrapper && $layoutWrapper[0];
        if ($host.closest(".tab-pane:not(.active)").length) return true;
        const $tabPane = $host.closest(".tab-pane, .form-tab");
        if ($tabPane.length && !$tabPane.hasClass("active") && !$tabPane.hasClass("show")) {
            return true;
        }
        if ($host.closest(".form-dashboard").length) {
            return true;
        }
        if ($tabPane.length && $layoutWrapper.find(".form-tabs-list").length) {
            return true;
        }
        if ($host.closest(".form-tabs-list").length) {
            return true;
        }
        if (layoutNode && is_node_hidden_in_browser($host[0], layoutNode)) {
            return true;
        }
        return false;
    }

    function find_top_form_section($layoutWrapper) {
        let $visibleSection = $();
        try {
            $visibleSection = $layoutWrapper.find(".form-section:visible").first();
        } catch (e) {
            $visibleSection = $();
        }
        if ($visibleSection && $visibleSection.length) {
            const $tab = $visibleSection.closest(".tab-pane, .form-tab");
            if (!$tab.length || $tab.hasClass("active") || $tab.hasClass("show")) {
                return $visibleSection;
            }
        }
        const $allSections = $layoutWrapper.find(".form-section");
        let chosenNode = null;
        $allSections.each(function (_, el) {
            if (chosenNode) return;
            const $sec = $(el);
            const $tab = $sec.closest(".tab-pane, .form-tab");
            if ($tab.length && !$tab.hasClass("active") && !$tab.hasClass("show")) {
                return;
            }
            if ($sec.closest(".form-dashboard").length) {
                return;
            }
            chosenNode = el;
        });
        return chosenNode ? $(chosenNode) : $allSections.first();
    }

    function place_p2p_timeline_host($host, $layoutWrapper) {
        const layoutNode = $layoutWrapper && $layoutWrapper[0];
        $host.removeClass("hide hidden");
        if ($host[0] && typeof $host[0].removeAttribute === "function") {
            $host[0].removeAttribute("hidden");
        }

        let placed = false;
        $layoutWrapper.find(".form-tabs-list").each(function (_, el) {
            if (placed) return;
            const parentEl = el && el.parentNode;
            if (!parentEl || !is_node_hidden_in_browser(parentEl, layoutNode)) {
                $host.insertBefore($(el));
                placed = true;
            }
        });
        if (placed) return;

        $layoutWrapper.find(".form-page").each(function (_, el) {
            if (placed) return;
            if (!is_node_hidden_in_browser(el, layoutNode)) {
                $(el).prepend($host);
                placed = true;
            }
        });
        if (placed) return;

        const $firstSection = find_top_form_section($layoutWrapper);
        if ($firstSection.length) {
            $host.insertBefore($firstSection);
            return;
        }
        $layoutWrapper.prepend($host);
    }

    function ensure_p2p_timeline_host(frm) {
        if (!frm) return $();
        const $layoutWrapper = (frm.layout && frm.layout.wrapper && $(frm.layout.wrapper))
            || (frm.$wrapper && frm.$wrapper.find(".form-layout").first())
            || (frm.page && frm.page.main);
        if (!$layoutWrapper || !$layoutWrapper.length) return $();

        if (!is_node_hidden_in_browser($layoutWrapper[0], null)) {
            cleanup_inactive_p2p_mounts($layoutWrapper);
        }

        let $host = $layoutWrapper.find(".ashan-p2p-timeline-host").first();
        if (!$host.length) {
            $host = $('<div class="ashan-p2p-timeline-host"></div>');
            place_p2p_timeline_host($host, $layoutWrapper);
        } else if (is_timeline_host_hidden_or_misplaced($host, $layoutWrapper)) {
            place_p2p_timeline_host($host, $layoutWrapper);
        }
        return $host;
    }

    function render_p2p_timeline_content($host, frm, data) {
        const esc = AshanUI.escapeHtml;
        const isRedacted = Boolean(data && (data.redacted === true || data.can_view_commercial === false));
        const lifecycle = Array.isArray(data && data.doc_lifecycle) ? data.doc_lifecycle : [];
        const rawStages = Array.isArray(data && data.p2p_stages) && data.p2p_stages.length
            ? data.p2p_stages
            : P2P_DEFAULT_STAGES.map((st) => ({
                stage_key: st.stage_key,
                label: st.label,
                doctype: st.doctype,
                status_label: "未开始",
                state: "pending",
                qty_summary: "",
                timestamp: "",
                docs: [],
            }));

        const docStatusBadge = typeof AshanUI.formatDocStatus === "function"
            ? AshanUI.formatDocStatus(frm.doctype, frm.doc && frm.doc.status, frm.doc && frm.doc.docstatus, frm.doc)
            : "";

        const redactedBadge = isRedacted
            ? '<span class="ashan-p2p-redacted-badge">仅展示流转进度与数量，单价、金额与供应商已脱敏</span>'
            : "";

        const lifecycleHtml = lifecycle.length
            ? lifecycle.map((ev) => {
                const label = ev.label || ev.action_label || ev.action || "流转节点";
                const actorRaw = ev.user_fullname || ev.actor || ev.owner_fullname || ev.user || ev.owner || "";
                const actor = actorRaw ? AshanUI.formatUser(actorRaw) : "-";
                const ts = ev.timestamp || ev.time || ev.date || "";
                const stateCls = normalize_timeline_state(ev.state || ev.node_type || ev.status, label);
                return `
                    <div class="ashan-p2p-lifecycle-node ${stateCls}">
                        <span class="ashan-p2p-lifecycle-dot"></span>
                        <span class="ashan-p2p-lifecycle-label">${esc(label)}</span>
                        <span class="ashan-p2p-lifecycle-actor">${esc(actor)}</span>
                        ${ts ? `<span class="ashan-p2p-lifecycle-time">${esc(ts)}</span>` : ""}
                    </div>
                `;
            }).join("")
            : '<div class="ashan-p2p-timeline-empty">暂无审批流转节点</div>';

        const stagesHtml = rawStages.map((stage) => {
            const key = String(stage.stage_key || "").trim().toLowerCase();
            const def = P2P_DEFAULT_STAGES.find((d) => d.stage_key === key) || {};
            const label = stage.label || def.label || key || "阶段";
            const statusLabel = stage.status_label || "未开始";
            const stateCls = normalize_timeline_state(stage.state, statusLabel);
            const isCurrent = Boolean(stage.is_current || (def.doctype && def.doctype === frm.doctype));
            const qtySummary = String(stage.qty_summary || "").trim();
            const ts = String(stage.timestamp || "").trim();
            const docs = Array.isArray(stage.docs) ? stage.docs : [];

            const docsHtml = docs.length
                ? `<div class="ashan-p2p-stage-docs">${docs.map((doc) => {
                    const docDt = doc.doctype || def.doctype || "";
                    const docName = doc.name || "";
                    const docNameHtml = doc.clickable === true && docDt && docName
                        ? `<button type="button" class="ashan-p2p-doc-link" data-doctype="${esc(docDt)}" data-name="${esc(docName)}">${esc(docName)}</button>`
                        : `<span class="ashan-p2p-doc-name">${esc(docName || "-")}</span>`;
                    const docQtyHtml = doc.qty_summary
                        ? `<span class="ashan-p2p-stage-qty">${esc(doc.qty_summary)}</span>`
                        : "";
                    const docStatusHtml = doc.status_label
                        ? `<span class="ashan-p2p-stage-status">${esc(doc.status_label)}</span>`
                        : "";

                    let commercialHtml = "";
                    if (!isRedacted) {
                        const supplierText = String(doc.supplier_name || doc.supplier || "").trim();
                        const rawAmt = doc.amount != null ? doc.amount : doc.grand_total;
                        const supplierPart = supplierText
                            ? `<span class="ashan-p2p-doc-supplier" title="${esc(supplierText)}">${esc(supplierText)}</span>`
                            : "";
                        const amountPart = rawAmt != null && rawAmt !== ""
                            ? `<span class="ashan-p2p-doc-amount ashan-money-cell">${esc(AshanUI.formatMoney(rawAmt))}</span>`
                            : "";
                        commercialHtml = `${supplierPart}${amountPart}`;
                    }

                    return `
                        <div class="ashan-p2p-doc-chip">
                            ${docNameHtml}
                            ${docStatusHtml}
                            ${docQtyHtml}
                            ${commercialHtml}
                        </div>
                    `;
                }).join("")}</div>`
                : "";

            return `
                <div class="ashan-p2p-stage-node ${stateCls}${isCurrent ? " is-current" : ""}" data-stage-key="${esc(key)}">
                    <div class="ashan-p2p-stage-head">
                        <span class="ashan-p2p-stage-label">${esc(label)}</span>
                        <span class="ashan-p2p-stage-status">${esc(statusLabel)}</span>
                    </div>
                    <div class="ashan-p2p-stage-meta">
                        ${qtySummary ? `<span class="ashan-p2p-stage-qty">${esc(qtySummary)}</span>` : ""}
                        ${ts ? `<span class="ashan-p2p-stage-time">${esc(ts)}</span>` : ""}
                    </div>
                    ${docsHtml}
                </div>
            `;
        }).join("");

        $host.html(`
            <div class="ashan-p2p-timeline-card">
                <div class="ashan-p2p-timeline-header">
                    <div class="ashan-p2p-timeline-header-left">
                        <span class="ashan-p2p-timeline-title">专属流转时间线</span>
                        ${docStatusBadge}
                        ${redactedBadge}
                    </div>
                    <div class="ashan-p2p-timeline-header-right">
                        <button type="button" class="ashan-p2p-timeline-refresh-btn">刷新</button>
                    </div>
                </div>
                <div class="ashan-p2p-lifecycle-strip">${lifecycleHtml}</div>
                <div class="ashan-p2p-stages-strip">${stagesHtml}</div>
            </div>
        `);

        $host.off("click.ashanP2PTimeline").on("click.ashanP2PTimeline", ".ashan-p2p-doc-link", function () {
            const dt = $(this).attr("data-doctype");
            const name = $(this).attr("data-name");
            if (dt && name && window.frappe && typeof frappe.set_route === "function") {
                frappe.set_route("Form", dt, name);
            }
        });
        $host.on("click.ashanP2PTimeline", ".ashan-p2p-timeline-refresh-btn", function () {
            mount_p2p_document_timeline(frm);
        });
    }

    function mount_p2p_document_timeline(frm) {
        if (!frm) return;
        frm._ashanP2PTimelineEnabled = true;
        ensure_p2p_router_cleanup_hook();

        const $pageWrap = (frm.wrapper && $(frm.wrapper))
            || (frm.page && frm.page.wrapper && $(frm.page.wrapper))
            || (frm.$wrapper && frm.$wrapper.closest(".page-container"));
        if ($pageWrap && $pageWrap.length && typeof $pageWrap.off === "function") {
            $pageWrap.off("show.ashanP2PTimeline").on("show.ashanP2PTimeline", function () {
                mount_p2p_document_timeline(frm);
            });
        }

        const $host = ensure_p2p_timeline_host(frm);
        if (!$host.length) return;

        const nextSeq = (Number($host.data("ashanTimelineSeq")) || 0) + 1;
        $host.data("ashanTimelineSeq", nextSeq);

        const isNew = typeof frm.is_new === "function" ? frm.is_new() : Boolean(!frm.docname || frm.doc?.__islocal);
        if (isNew || !frm.docname) {
            $host.attr("data-doc-key", `${frm.doctype || ""}::new`);
            $host.html(`
                <div class="ashan-p2p-timeline-card ashan-p2p-timeline-placeholder">
                    <span class="ashan-p2p-timeline-placeholder-title">专属流转时间线</span>
                    <span class="ashan-p2p-timeline-placeholder-desc">保存单据后生成专属流转时间线</span>
                </div>
            `);
            return;
        }

        const targetDoctype = frm.doctype;
        const targetName = frm.docname;
        const docKey = `${targetDoctype}::${targetName}`;
        if ($host.attr("data-doc-key") !== docKey) {
            $host.attr("data-doc-key", docKey);
            $host.html(`
                <div class="ashan-p2p-timeline-card ashan-p2p-timeline-placeholder">
                    <span class="ashan-p2p-timeline-placeholder-title">专属流转时间线</span>
                    <span class="ashan-p2p-timeline-loading">正在加载单据流转进度...</span>
                </div>
            `);
        }

        if (!window.frappe || typeof frappe.call !== "function") return;
        frappe.call({
            method: "ashan_cn_procurement.services.procurement_picker_service.get_document_p2p_timeline",
            args: { doctype: targetDoctype, name: targetName },
            freeze: false,
            callback(res) {
                if ($host.data("ashanTimelineSeq") !== nextSeq) return;
                if (!frm || frm.doctype !== targetDoctype || frm.docname !== targetName) return;
                if (typeof frm.is_new === "function" && frm.is_new()) return;
                if ($host[0] && document.body && !document.body.contains($host[0])) return;
                render_p2p_timeline_content($host, frm, (res && res.message) || {});
            },
            error() {
                if ($host.data("ashanTimelineSeq") !== nextSeq) return;
                if (!frm || frm.doctype !== targetDoctype || frm.docname !== targetName) return;
                $host.html(`
                    <div class="ashan-p2p-timeline-card ashan-p2p-timeline-placeholder">
                        <span class="ashan-p2p-timeline-placeholder-title">专属流转时间线</span>
                        <span class="ashan-p2p-timeline-empty">流转时间线暂未加载</span>
                        <button type="button" class="ashan-p2p-timeline-refresh-btn">重试</button>
                    </div>
                `);
                $host.off("click.ashanP2PTimeline").on("click.ashanP2PTimeline", ".ashan-p2p-timeline-refresh-btn", function () {
                    mount_p2p_document_timeline(frm);
                });
            },
        });
    }

    function open_p2p_upstream_picker(frm, cfg) {
        if (!cfg || !cfg.method) return null;
        const esc = AshanUI.escapeHtml;
        const activeCompany = String(
            (typeof cfg.company === "function" ? cfg.company(frm) : cfg.company)
            || (frm && frm.doc && frm.doc.company)
            || (window.AshanWorkContext && AshanWorkContext.getCompany && AshanWorkContext.getCompany())
            || ""
        ).trim();

        const selectedMap = new Map();
        let allRows = [];
        let visibleRows = [];
        let reqSeq = 0;
        let searchTimer = null;
        let searchText = "";

        const getRowKey = (row, idx) => {
            if (typeof cfg.rowKey === "function") return String(cfg.rowKey(row, idx));
            if (typeof cfg.rowKey === "string" && row && row[cfg.rowKey] != null) return String(row[cfg.rowKey]);
            return String(
                (row && (row.mri_name || row.poi_name || row.pri_name || row.pii_name || row.rr_name
                    || row.mr_name || row.po_name || row.pr_name || row.pi_name || row.item_code || row.name))
                || idx
            );
        };

        const getSupplier = typeof cfg.getSupplier === "function"
            ? cfg.getSupplier
            : (row) => String((row && (row.supplier || row.supplier_name || row.default_supplier)) || "").trim();

        const inferColumns = (rows) => {
            if (Array.isArray(cfg.columns) && cfg.columns.length) return cfg.columns;
            const sample = (rows && rows[0]) || {};
            const cols = [];
            if ("mr_name" in sample || "po_name" in sample || "pr_name" in sample || "pi_name" in sample || "rr_name" in sample || "name" in sample) {
                cols.push({
                    key: "doc_name",
                    label: "单号",
                    format: (r) => esc(r.mr_name || r.po_name || r.pr_name || r.pi_name || r.rr_name || r.name || "-"),
                });
            }
            if ("transaction_date" in sample || "posting_date" in sample || "schedule_date" in sample) {
                cols.push({
                    key: "date",
                    label: "日期",
                    cls: "col-w-date",
                    format: (r) => esc(r.posting_date || r.transaction_date || r.schedule_date || "-"),
                });
            }
            if ("item_code" in sample || "item_name" in sample) {
                cols.push({
                    key: "item",
                    label: "物料名称",
                    format: (r) => esc([r.item_code, r.item_name].filter(Boolean).join(" · ") || "-"),
                });
            }
            if ("spec" in sample || "custom_spec_model" in sample || "description" in sample) {
                cols.push({
                    key: "spec",
                    label: "规格",
                    format: (r) => esc(r.spec || r.custom_spec_model || r.description || "-"),
                });
            }
            if ("supplier" in sample || "supplier_name" in sample || "default_supplier" in sample) {
                cols.push({
                    key: "supplier",
                    label: "供应商",
                    format: (r) => esc(r.supplier_name || r.supplier || r.default_supplier || "-"),
                });
            }
            if ("pending_qty" in sample || "qty" in sample) {
                cols.push({
                    key: "qty",
                    label: "数量",
                    cls: "ashan-numeric-cell",
                    format: (r) => {
                        const q = r.pending_qty != null ? r.pending_qty : r.qty;
                        const uom = r.uom || r.stock_uom || "";
                        return esc(uom ? `${q} ${uom}` : String(q ?? "-"));
                    },
                });
            }
            if ("outstanding_amount" in sample || "amount" in sample || "grand_total" in sample) {
                cols.push({
                    key: "amount",
                    label: "金额",
                    cls: "ashan-money-cell",
                    format: (r) => {
                        const amt = r.outstanding_amount != null ? r.outstanding_amount : (r.amount != null ? r.amount : r.grand_total);
                        return amt != null ? esc(AshanUI.formatMoney(amt)) : "-";
                    },
                });
            }
            if (!cols.length) {
                cols.push({
                    key: "name",
                    label: "名称",
                    format: (r) => esc(r.name || JSON.stringify(r)),
                });
            }
            return cols;
        };

        const rowMatchesSearch = (row, q) => {
            if (!q) return true;
            const needle = q.toLowerCase();
            if (typeof cfg.filterRow === "function") return Boolean(cfg.filterRow(row, q));
            const fields = Array.isArray(cfg.searchFields) && cfg.searchFields.length
                ? cfg.searchFields
                : Object.keys(row || {});
            return fields.some((k) => {
                const v = row ? row[k] : "";
                if (v == null || typeof v === "object") return false;
                return String(v).toLowerCase().includes(needle);
            });
        };

        const dialog = AshanUI.createDialog({
            title: cfg.title || __("选择上游来源"),
            size: cfg.size || "extra-large",
            static: true,
            fields: [{ fieldtype: "HTML", fieldname: "picker_host" }],
            primary_action_label: cfg.primaryLabel || __("确认选择"),
            secondary_action_label: cfg.cancelLabel || __("取消"),
            secondary_action: () => dialog.hide(),
            primary_action: () => {
                const selectedRows = Array.from(selectedMap.values());
                if (!selectedRows.length) {
                    if (window.frappe && typeof frappe.show_alert === "function") {
                        frappe.show_alert({ message: __("请至少选择一条记录。"), indicator: "orange" });
                    }
                    return;
                }
                if (cfg.enforceSingleSupplier) {
                    const suppliers = Array.from(new Set(selectedRows.map(getSupplier).filter(Boolean)));
                    const formSupplier = (cfg.matchFormSupplier !== false && frm && frm.doc && frm.doc.supplier)
                        ? String(frm.doc.supplier).trim()
                        : "";
                    if (suppliers.length > 1 || (formSupplier && suppliers.length === 1 && suppliers[0] !== formSupplier)) {
                        if (window.frappe && typeof frappe.msgprint === "function") {
                            frappe.msgprint({
                                title: __("供应商校验未通过"),
                                indicator: "orange",
                                message: __("单张单据仅支持同一供应商，请分单处理或按供应商过滤。"),
                            });
                        }
                        return;
                    }
                }
                if (typeof cfg.validateSelection === "function" && cfg.validateSelection(selectedRows, frm) === false) {
                    return;
                }
                if (typeof cfg.onSelect === "function") {
                    const res = cfg.onSelect(selectedRows, dialog);
                    if (res && typeof res.then === "function") {
                        const $btn = typeof dialog.get_primary_btn === "function" ? dialog.get_primary_btn() : $();
                        $btn.prop("disabled", true);
                        res.then((val) => {
                            if (val !== false && cfg.autoClose) {
                                dialog.hide();
                            }
                        }).finally(() => {
                            $btn.prop("disabled", false);
                        });
                    } else if (res !== false && cfg.autoClose) {
                        dialog.hide();
                    }
                }
            },
        });

        if (!dialog) return null;

        dialog.show();
        if (dialog.$wrapper) {
            dialog.$wrapper.addClass("ashan-p2p-picker-dialog");
            const $closeBtn = dialog.$wrapper.find(".btn-modal-close");
            $closeBtn.attr("aria-label", "关闭").attr("title", "关闭");
            $closeBtn.each(function (_, el) {
                if (el && el.removeAttribute) el.removeAttribute("style");
            });
            $closeBtn.off("click.ashanP2PClose").on("click.ashanP2PClose", function () {
                dialog.hide();
            });
            const wrapperEl = dialog.$wrapper[0];
            if (wrapperEl && typeof wrapperEl.querySelectorAll === "function") {
                Array.from(wrapperEl.querySelectorAll("svg, button")).forEach(function (el) {
                    if (el && el.getAttribute && el.hasAttribute && el.hasAttribute("style")) {
                        const rawStyle = String(el.getAttribute("style") || "").trim();
                        if (!rawStyle) {
                            el.removeAttribute("style");
                        }
                    }
                });
            }
        }

        const $host = dialog.fields_dict && dialog.fields_dict.picker_host && dialog.fields_dict.picker_host.$wrapper;
        if (!$host || !$host.length) return dialog;

        $host.html(`
            <div class="ashan-p2p-picker-wrap">
                ${cfg.subtitle ? `<div class="ashan-p2p-picker-subtitle">${esc(cfg.subtitle)}</div>` : ""}
                <div class="ashan-p2p-picker-toolbar">
                    <div class="ashan-p2p-picker-toolbar-left">
                        <span class="ashan-p2p-picker-company-pill">公司范围：${esc(activeCompany || "全部公司")}</span>
                        <input type="text" class="ashan-p2p-picker-search" placeholder="${esc(cfg.searchPlaceholder || "输入单号、物料、规格或供应商搜索...")}">
                    </div>
                    <div class="ashan-p2p-picker-toolbar-right">
                        <button type="button" class="btn btn-default btn-sm ashan-p2p-picker-refresh">刷新</button>
                        <button type="button" class="btn btn-default btn-sm ashan-p2p-picker-clear">清空已选</button>
                    </div>
                </div>
                <div class="ashan-p2p-picker-table-wrap">
                    <table class="ashan-p2p-picker-table">
                        <thead></thead>
                        <tbody></tbody>
                    </table>
                </div>
                <div class="ashan-p2p-picker-summary">
                    <span>已选 <strong class="ashan-p2p-picker-selected-count">0</strong> 项</span>
                    <span class="ashan-p2p-picker-summary-status">正在加载...</span>
                </div>
            </div>
        `);

        const $thead = $host.find(".ashan-p2p-picker-table thead");
        const $tbody = $host.find(".ashan-p2p-picker-table tbody");
        const $count = $host.find(".ashan-p2p-picker-selected-count");
        const $status = $host.find(".ashan-p2p-picker-summary-status");

        const renderTable = () => {
            visibleRows = allRows.filter((row) => rowMatchesSearch(row, searchText));
            const cols = inferColumns(visibleRows.length ? visibleRows : allRows);
            $thead.html(`
                <tr>
                    <th class="col-w-check"><input type="checkbox" class="ashan-p2p-picker-select-all" title="全选当前结果"></th>
                    ${cols.map((c) => `<th class="${esc(c.cls || "")}">${esc(c.label || "")}</th>`).join("")}
                </tr>
            `);

            if (!visibleRows.length) {
                $tbody.html(`<tr><td colspan="${cols.length + 1}" class="ashan-p2p-picker-empty">${esc(cfg.emptyText || "没有符合条件的记录")}</td></tr>`);
            } else {
                $tbody.html(visibleRows.map((row, idx) => {
                    const key = getRowKey(row, idx);
                    const isChecked = selectedMap.has(key);
                    const cellsHtml = cols.map((c) => {
                        const cellVal = typeof c.format === "function"
                            ? c.format(row, idx)
                            : esc(row && c.key ? (row[c.key] ?? "") : "");
                        return `<td class="${esc(c.cls || "")}">${cellVal}</td>`;
                    }).join("");
                    return `
                        <tr class="ashan-p2p-picker-row${isChecked ? " is-selected" : ""}" data-row-key="${esc(key)}">
                            <td class="col-w-check"><input type="checkbox" class="ashan-p2p-picker-check" data-row-key="${esc(key)}"${isChecked ? " checked" : ""}></td>
                            ${cellsHtml}
                        </tr>
                    `;
                }).join(""));
            }

            const allVisibleChecked = visibleRows.length > 0 && visibleRows.every((r, idx) => selectedMap.has(getRowKey(r, idx)));
            $thead.find(".ashan-p2p-picker-select-all").prop("checked", allVisibleChecked);
            $count.text(String(selectedMap.size));
            $status.text(`当前展示 ${visibleRows.length} 条`);
        };

        const loadRows = () => {
            const currentSeq = ++reqSeq;
            $status.text("正在加载...");
            let args = {};
            if (typeof cfg.buildArgs === "function") {
                args = cfg.buildArgs(searchText, frm, activeCompany) || {};
            } else if (typeof cfg.args === "function") {
                args = cfg.args(searchText, frm, activeCompany) || {};
            } else if (cfg.args && typeof cfg.args === "object") {
                args = Object.assign({}, cfg.args);
            }
            if (!cfg.omitCompanyArg && !Object.prototype.hasOwnProperty.call(args, "company") && !Object.prototype.hasOwnProperty.call(args, "companies")) {
                args.company = activeCompany;
            }
            if (searchText && cfg.searchArgName) {
                args[cfg.searchArgName] = searchText;
            } else if (searchText && String(cfg.method).includes("search_picker_items") && !Object.prototype.hasOwnProperty.call(args, "query")) {
                args.query = searchText;
            }

            frappe.call({
                method: cfg.method,
                args: args,
                freeze: false,
                callback(res) {
                    if (currentSeq !== reqSeq) return;
                    const msg = res && res.message;
                    if (typeof cfg.extractRows === "function") {
                        allRows = cfg.extractRows(res) || [];
                    } else if (Array.isArray(msg)) {
                        allRows = msg;
                    } else if (msg && Array.isArray(msg.rows)) {
                        allRows = msg.rows;
                    } else if (msg && Array.isArray(msg.items)) {
                        allRows = msg.items;
                    } else {
                        allRows = [];
                    }
                    renderTable();
                },
                error() {
                    if (currentSeq !== reqSeq) return;
                    allRows = [];
                    renderTable();
                    $status.text("加载失败，请点击刷新重试");
                },
            });
        };

        $host.on("input", ".ashan-p2p-picker-search", function () {
            searchText = String($(this).val() || "").trim();
            renderTable();
            if (cfg.serverSearch !== false) {
                clearTimeout(searchTimer);
                searchTimer = setTimeout(loadRows, 220);
            }
        });

        $host.on("click", ".ashan-p2p-picker-refresh", function () {
            loadRows();
        });

        $host.on("click", ".ashan-p2p-picker-clear", function () {
            selectedMap.clear();
            renderTable();
        });

        $host.on("change", ".ashan-p2p-picker-select-all", function () {
            const checked = Boolean(this.checked);
            visibleRows.forEach((row, idx) => {
                const key = getRowKey(row, idx);
                if (checked) selectedMap.set(key, row);
                else selectedMap.delete(key);
            });
            renderTable();
        });

        $host.on("change", ".ashan-p2p-picker-check", function () {
            const key = String($(this).attr("data-row-key") || "");
            const row = visibleRows.find((r, idx) => getRowKey(r, idx) === key);
            if (!row) return;
            if (this.checked) selectedMap.set(key, row);
            else selectedMap.delete(key);
            renderTable();
        });

        $host.on("click", ".ashan-p2p-picker-row", function (e) {
            if ($(e.target).closest("input, button, a, select, label").length) return;
            const key = String($(this).attr("data-row-key") || "");
            const row = visibleRows.find((r, idx) => getRowKey(r, idx) === key);
            if (!row) return;
            if (selectedMap.has(key)) selectedMap.delete(key);
            else selectedMap.set(key, row);
            renderTable();
        });

        if (dialog.$wrapper) {
            dialog.$wrapper.on("hidden.bs.modal.ashanP2PPicker", function () {
                clearTimeout(searchTimer);
            });
        }

        dialog._ashanReload = loadRows;
        dialog._ashanGetSelected = () => Array.from(selectedMap.values());
        loadRows();
        return dialog;
    }

    function get_filter_fieldname(filterEntry) {
        if (Array.isArray(filterEntry)) return String(filterEntry[1] || "").trim();
        if (filterEntry && typeof filterEntry === "object") {
            return String(filterEntry.fieldname || filterEntry[1] || "").trim();
        }
        return "";
    }

    function get_filter_company_state(filters) {
        const companyFilters = (Array.isArray(filters) ? filters : []).filter(
            (f) => get_filter_fieldname(f) === "company"
        );
        if (!companyFilters.length) return { count: 0, op: "", value: "" };
        if (companyFilters.length > 1) return { count: companyFilters.length, op: "", value: null };
        const f = companyFilters[0];
        const op = Array.isArray(f) ? String(f[2] || "=").trim() : String(f.condition || "=").trim();
        const val = Array.isArray(f) ? String(f[3] || "").trim() : String(f.value || "").trim();
        return { count: 1, op, value: val };
    }

    function filters_match_company(filters, activeCompany) {
        const state = get_filter_company_state(filters);
        if (!activeCompany) {
            return state.count === 0;
        }
        return state.count === 1 && state.op === "=" && state.value === activeCompany;
    }

    async function read_listview_filters(listview) {
        const fa = listview && listview.filter_area;
        if (!fa) return [];
        if (typeof fa.get === "function") {
            const raw = await Promise.resolve(fa.get());
            if (Array.isArray(raw)) return raw;
        }
        if (fa.filter_list && typeof fa.filter_list.get_filters === "function") {
            const fl = await Promise.resolve(fa.filter_list.get_filters());
            if (Array.isArray(fl)) {
                return fl.map((item) => (typeof item.get_value === "function" ? item.get_value() : item));
            }
        }
        return [];
    }

    async function remove_company_filter_only(listview) {
        const fa = listview && listview.filter_area;
        if (!fa) return;
        const prevTriggerRefresh = fa.trigger_refresh;
        const hasTriggerRefresh = Object.prototype.hasOwnProperty.call(fa, "trigger_refresh");
        if (hasTriggerRefresh) {
            fa.trigger_refresh = false;
        }
        try {
            const fieldsDict = listview.page && listview.page.fields_dict;
            const companyField = fieldsDict && fieldsDict.company;
            if (companyField) {
                const curVal = typeof companyField.get_value === "function"
                    ? companyField.get_value()
                    : companyField.value;
                if (curVal) {
                    if (typeof companyField.set_value === "function") {
                        await Promise.resolve(companyField.set_value(""));
                    } else {
                        companyField.value = "";
                    }
                    if (companyField.$input && typeof companyField.$input.val === "function") {
                        companyField.$input.val("");
                    }
                }
            }

            if (fa.filter_list && typeof fa.filter_list.get_filter === "function") {
                let removedFilterRow = false;
                let guard = 0;
                while (guard < 10) {
                    const fltObj = fa.filter_list.get_filter("company");
                    if (!fltObj || typeof fltObj.remove !== "function") break;
                    removedFilterRow = true;
                    await Promise.resolve(fltObj.remove(false));
                    guard += 1;
                }
                if (removedFilterRow && typeof fa.filter_list.update_filters === "function") {
                    fa.filter_list.update_filters();
                    if (Object.prototype.hasOwnProperty.call(fa.filter_list, "applied_filters")
                        && typeof fa.filter_list.get_filters === "function") {
                        fa.filter_list.applied_filters = JSON.stringify(fa.filter_list.get_filters());
                    }
                }
                if (typeof fa.filter_list.update_filter_button === "function") {
                    fa.filter_list.update_filter_button();
                }
                return;
            }
            if (typeof fa.remove === "function") {
                await Promise.resolve(fa.remove("company", false));
            }
        } finally {
            if (hasTriggerRefresh) {
                fa.trigger_refresh = prevTriggerRefresh;
            }
        }
    }

    function ensure_list_stats_strip(listview) {
        if (!listview) return $();
        const $main = (listview.page && listview.page.main && $(listview.page.main)) || $();
        if ($main.length && !is_node_hidden_in_browser($main[0], null)) {
            cleanup_inactive_p2p_mounts($main);
        }
        const $result = (listview.$result && $(listview.$result)) || $();
        const $frappeList = (listview.$frappe_list && $(listview.$frappe_list))
            || ($main.length ? $main.find(".frappe-list").first() : $());

        let $strip = $main.length ? $main.find(".ashan-p2p-list-stats-strip").first() : $();
        if (!$strip.length && $result.length && $result.parent().length) {
            $strip = $result.parent().find(".ashan-p2p-list-stats-strip").first();
        }
        if (!$strip.length) {
            $strip = $('<div class="ashan-p2p-list-stats-strip"></div>');
            if ($result.length) {
                $strip.insertBefore($result);
            } else if ($frappeList.length) {
                $frappeList.prepend($strip);
            } else if ($main.length) {
                $main.prepend($strip);
            }
        }
        return $strip;
    }

    function render_list_stats_strip(listview, activeCompany, stats) {
        const $strip = ensure_list_stats_strip(listview);
        if (!$strip.length) return;
        const esc = AshanUI.escapeHtml;
        const data = stats || {};
        const scopeLabel = activeCompany || data.company_label || "全部公司";
        const totalCount = data.total_count != null ? data.total_count : (data.total != null ? data.total : data.count);
        const draftCount = data.draft_count != null ? data.draft_count : data.draft;
        const pendingCount = data.pending_count != null
            ? data.pending_count
            : (data.submitted_pending_count != null ? data.submitted_pending_count : data.pending);
        const isRedacted = Boolean(data.redacted === true || data.can_view_commercial === false);
        const rawAmount = !isRedacted
            ? (data.total_amount != null ? data.total_amount : (data.amount != null ? data.amount : data.pending_amount))
            : null;

        const parts = [
            `<span class="ashan-p2p-list-stat-scope">${esc(scopeLabel)}</span>`,
        ];
        if (totalCount != null) {
            parts.push(`<span class="ashan-p2p-list-stat-item"><span class="ashan-p2p-list-stat-label">共</span><span class="ashan-p2p-list-stat-value">${esc(totalCount)} 笔</span></span>`);
        }
        if (draftCount != null) {
            parts.push(`<span class="ashan-p2p-list-stat-item"><span class="ashan-p2p-list-stat-label">草稿</span><span class="ashan-p2p-list-stat-value">${esc(draftCount)} 笔</span></span>`);
        }
        if (pendingCount != null) {
            parts.push(`<span class="ashan-p2p-list-stat-item"><span class="ashan-p2p-list-stat-label">待处理</span><span class="ashan-p2p-list-stat-value">${esc(pendingCount)} 笔</span></span>`);
        }
        if (rawAmount != null && rawAmount !== "") {
            parts.push(`<span class="ashan-p2p-list-stat-item"><span class="ashan-p2p-list-stat-label">合计</span><span class="ashan-p2p-list-stat-value ashan-money-cell">${esc(AshanUI.formatMoney(rawAmount))}</span></span>`);
        }
        $strip.html(parts.join(""));
    }

    function load_list_stats_strip(listview, targetDoctype, activeCompany) {
        if (!window.frappe || typeof frappe.call !== "function") return;
        const nextStatsSeq = (Number(listview._ashanStatsSeq) || 0) + 1;
        listview._ashanStatsSeq = nextStatsSeq;
        frappe.call({
            method: "ashan_cn_procurement.services.procurement_picker_service.get_p2p_doctype_list_stats",
            args: { doctype: targetDoctype, company: activeCompany || "" },
            freeze: false,
            callback(res) {
                if (listview._ashanStatsSeq !== nextStatsSeq) return;
                render_list_stats_strip(listview, activeCompany, (res && res.message) || {});
            },
        });
    }

    function sync_list_view_with_work_context(listview, doctype, opts = {}) {
        if (!listview) return;
        const targetDoctype = doctype || listview.doctype;
        if (!targetDoctype) return;
        ensure_p2p_router_cleanup_hook();

        if (!listview._ashanWorkCtxNs) {
            AshanUI._ashanWorkCtxSeq = (AshanUI._ashanWorkCtxSeq || 0) + 1;
            listview._ashanWorkCtxNs = `ashanListWorkCtx_${String(targetDoctype).replace(/[^A-Za-z0-9_]/g, "_")}_${AshanUI._ashanWorkCtxSeq}`;
        }
        const ns = listview._ashanWorkCtxNs;

        const applySync = async (triggerSource) => {
            const $mainScope = (listview.page && listview.page.main && $(listview.page.main)) || $();
            if ($mainScope.length && !is_node_hidden_in_browser($mainScope[0], null)) {
                cleanup_inactive_p2p_mounts($mainScope);
            }
            const activeCompany = String(
                (window.AshanWorkContext && typeof AshanWorkContext.getCompany === "function"
                    ? AshanWorkContext.getCompany()
                    : "") || ""
            ).trim();

            const currentFilters = await read_listview_filters(listview);
            const faMatches = filters_match_company(currentFilters, activeCompany);
            const hasRouteCompany = Boolean(
                window.frappe && frappe.route_options
                && Object.prototype.hasOwnProperty.call(frappe.route_options, "company")
            );
            const routeMatches = hasRouteCompany
                ? String(frappe.route_options.company || "").trim() === activeCompany
                : null;

            const companyState = get_filter_company_state(currentFilters);
            const alreadyMatchesOnLoad = triggerSource === "onload"
                && ((faMatches && (routeMatches === null || routeMatches === true))
                    || (companyState.count === 0 && routeMatches === true));

            if (!alreadyMatchesOnLoad) {
                await remove_company_filter_only(listview);
                if (activeCompany && listview.filter_area && typeof listview.filter_area.add === "function") {
                    await Promise.resolve(listview.filter_area.add([[targetDoctype, "company", "=", activeCompany]], false));
                }
                if (hasRouteCompany && window.frappe && frappe.route_options) {
                    if (activeCompany) {
                        frappe.route_options.company = activeCompany;
                    } else {
                        delete frappe.route_options.company;
                    }
                }
                if (!opts.skipRefresh && typeof listview.refresh === "function") {
                    listview.refresh();
                }
            }

            if (opts.showStats !== false) {
                load_list_stats_strip(listview, targetDoctype, activeCompany);
            }
        };

        const wrapperEl = (listview.page && listview.page.wrapper && listview.page.wrapper[0])
            || (listview.$result && listview.$result[0])
            || null;
        const wasAttached = Boolean(wrapperEl && document.body && document.body.contains(wrapperEl));

        if (typeof document !== "undefined" && typeof $ !== "undefined") {
            $(document).off(`ashan-work-context-changed.${ns}`).on(`ashan-work-context-changed.${ns}`, function () {
                if (wasAttached && wrapperEl && document.body && !document.body.contains(wrapperEl)) {
                    $(document).off(`ashan-work-context-changed.${ns}`);
                    return;
                }
                applySync("event");
            });
            if (wrapperEl && wrapperEl.nodeType === 1) {
                $(wrapperEl).off(`show.${ns}`).on(`show.${ns}`, function () {
                    applySync("show");
                });
            }
        }

        applySync("onload");
    }

    AshanUI.canReadTaxInvoices = can_read_tax_invoices;
    AshanUI.getProcurementP2PFlags = get_procurement_p2p_flags;
    AshanUI.resolveProcurementRoute = resolve_procurement_route;
    AshanUI.mountP2PDocumentTimeline = mount_p2p_document_timeline;
    AshanUI.openP2PUpstreamPicker = open_p2p_upstream_picker;
    AshanUI.syncListViewWithWorkContext = sync_list_view_with_work_context;

    AshanUI.TaxInvoicePicker = TaxInvoicePicker;
})();

