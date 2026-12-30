// Copyright (c) 2026, Ashan CN Procurement and contributors
// For license information, please see license.txt

(function () {
    "use strict";

    const API = {
        bootstrap: "ashan_cn_procurement.services.authorization_service.get_permission_center_bootstrap",
        saveGroup: "ashan_cn_procurement.services.authorization_service.save_permission_group",
        deleteGroup: "ashan_cn_procurement.services.authorization_service.delete_permission_group",
        saveUserScope: "ashan_cn_procurement.services.authorization_service.save_user_permission_scope",
        batchAssign: "ashan_cn_procurement.services.authorization_service.batch_assign_permission_group",
        simulateSandbox: "ashan_cn_procurement.services.authorization_service.simulate_permission_sandbox",
        saveP2PIfOwnerPolicy: "ashan_cn_procurement.services.authorization_service.save_p2p_if_owner_policy",
        setP2PFlags: "ashan_cn_procurement.services.authorization_service.set_procurement_p2p_flags",
    };

    const P2P_IF_OWNER_DOCTYPES = [
        { doctype: "Purchase Order", label: "采购订单", shortLabel: "PO" },
        { doctype: "Purchase Receipt", label: "采购入库单", shortLabel: "PR" },
        { doctype: "Purchase Invoice", label: "采购发票", shortLabel: "PI" },
    ];

    const P2P_FLAG_DEFS = [
        { key: "native_mr", label: "物料申请原生化", desc: "左侧导航与流程概览跳转到原生 Material Request", group: "native" },
        { key: "native_po", label: "采购订单原生化", desc: "左侧导航与流程概览跳转到原生 Purchase Order", group: "native" },
        { key: "native_pr", label: "收货入库原生化", desc: "左侧导航与流程概览跳转到原生 Purchase Receipt", group: "native" },
        { key: "native_pi", label: "采购发票原生化", desc: "左侧导航与流程概览跳转到原生 Purchase Invoice", group: "native" },
        { key: "native_rr", label: "整算申请原生化", desc: "左侧导航与流程概览跳转到原生 Reimbursement Request", group: "native" },
        { key: "native_pe", label: "付款凭证原生化", desc: "左侧导航与流程概览跳转到原生 Payment Entry", group: "native" },
        { key: "overview_readonly_v2", label: "采购全览只读模式", desc: "启用 v2 只读进度总览", group: "legacy" },
        { key: "stage_po_workbench", label: "独立采购订单工作台", desc: "拆出 purchase-order-workbench", group: "legacy" },
        { key: "stage_gr_return", label: "入库退货能力", desc: "启用入库单退货操作", group: "legacy" },
        { key: "stage_pi_center_split", label: "采购发票中心拆分", desc: "拆出 purchase-invoice-center", group: "legacy" },
        { key: "stage_rr_pay_split", label: "整算与付款拆分", desc: "拆出 payment-entry-workbench", group: "legacy" },
    ];

    const TIER_LEVELS = [
        { val: 0, label: "禁止", cls: "is-deny" },
        { val: 1, label: "只读", cls: "is-read" },
        { val: 2, label: "制单+导出", cls: "is-write" },
        { val: 3, label: "全权", cls: "is-full" },
    ];

    const FLAG_GROUPS = [
        {
            key: "view",
            title: "查看与外发",
            desc: "看单, 引用, 报表与导出/外发",
            flags: [
                { key: "read", label: "查看单据", code: "read", hint: "基础进入与列表详情查看" },
                { key: "select", label: "下拉引用", code: "select", hint: "在关联单据下拉中被检索选择" },
                { key: "report", label: "报表查询", code: "report", hint: "运行原生报表与台账统计" },
                { key: "export", label: "导出 Excel", code: "export", hint: "独立控制导出台账, 账单与明细" },
                { key: "print", label: "打印凭据", code: "print", hint: "独立控制打印或生成 PDF 凭据" },
                { key: "email", label: "邮件发送", code: "email", hint: "从单据直接发送邮件" },
            ],
        },
        {
            key: "edit",
            title: "制单与过账",
            desc: "添加草稿, 修改与提交生效",
            flags: [
                { key: "create", label: "新建制单", code: "create", hint: "允许新增单据或登记新记录" },
                { key: "write", label: "修改保存", code: "write", hint: "编辑草稿内容或台账明细并保存" },
                { key: "submit", label: "提交过账", code: "submit", hint: "把草稿正式提交过账, 仅可提交单据生效", requiresSubmittable: true },
            ],
        },
        {
            key: "admin",
            title: "高危回退与管理",
            desc: "删单, 冲销, 修订与封账配置",
            flags: [
                { key: "delete", label: "删除单据", code: "delete", hint: "删除未提交草稿, 作废单或普通记录" },
                { key: "cancel", label: "作废冲销", code: "cancel", hint: "取消已过账单据, 仅可提交单据生效", requiresSubmittable: true },
                { key: "amend", label: "修订重开", code: "amend", hint: "基于已作废单据发起修订, 仅可提交单据生效", requiresSubmittable: true },
                { key: "lock", label: "封账与配置", code: "lock/configure", hint: "执行月度封账, 反审核解锁或规则配置", requiresLockable: true },
            ],
        },
        {
            key: "scope",
            title: "数据边界隔离",
            desc: "控制仅看本人或全员协同",
            flags: [
                { key: "if_owner", label: "仅限本人创建", code: "if_owner", hint: "开启后仅可操作本人创建的记录" },
            ],
        },
    ];

    const ALL_FLAG_KEYS = FLAG_GROUPS.flatMap((g) => g.flags.map((f) => f.key));

    const FLAG_LABEL_SHORT = {
        read: "查看",
        select: "引用",
        report: "报表",
        export: "导出",
        print: "打印",
        email: "邮件",
        create: "新建",
        write: "修改",
        submit: "提交",
        delete: "删除",
        cancel: "作废",
        amend: "修订",
        lock: "封账配置",
        if_owner: "仅限本人",
    };

    const PRESET_DEFS = [
        { key: "none", label: "禁止", cls: "is-none" },
        { key: "read", label: "只读", cls: "is-read" },
        { key: "draft", label: "仅草稿", cls: "is-draft" },
        { key: "submit", label: "制单过账", cls: "is-submit" },
        { key: "full", label: "全权", cls: "is-full" },
    ];

    const PRESET_LABEL_MAP = {
        none: "禁止",
        read: "只读",
        draft: "仅草稿",
        submit: "制单过账",
        full: "全权",
        custom: "自定义组合",
    };

    function emptyFlags() {
        const out = {};
        ALL_FLAG_KEYS.forEach((k) => { out[k] = 0; });
        return out;
    }

    function normalizeFlagsDict(raw) {
        const out = emptyFlags();
        if (!raw || typeof raw !== "object") return out;
        ALL_FLAG_KEYS.forEach((k) => { out[k] = Number(raw[k] || 0) ? 1 : 0; });
        if (["select", "report", "export", "print", "email", "create", "write", "submit", "delete", "cancel", "amend", "lock"].some((k) => out[k])) {
            out.read = 1;
        }
        if (out.create || out.submit) out.write = 1;
        if (out.amend) {
            out.cancel = 1;
            out.submit = 1;
            out.write = 1;
            out.create = 1;
        }
        if (!out.write) out.submit = 0;
        if (!out.cancel) out.amend = 0;
        if (!out.read) return emptyFlags();
        return out;
    }

    function tierIntToFlags(tierVal, pageMeta) {
        const lvl = Math.max(0, Math.min(3, Number(tierVal || 0)));
        const out = emptyFlags();
        if (lvl <= 0) return out;
        out.read = 1;
        out.select = 1;
        out.report = 1;
        if (lvl >= 2) {
            out.export = 1;
            out.print = 1;
            out.create = 1;
            out.write = 1;
            if (!pageMeta || pageMeta.submittable !== false) out.submit = 1;
        }
        if (lvl >= 3) {
            out.email = 1;
            out.delete = 1;
            if (!pageMeta || pageMeta.submittable !== false) {
                out.cancel = 1;
                out.amend = 1;
            }
            if (!pageMeta || pageMeta.lockable !== false) out.lock = 1;
        }
        return out;
    }

    function flagsToTierInt(flags) {
        if (!flags || !flags.read) return 0;
        if (flags.delete || flags.cancel || flags.amend || flags.lock) return 3;
        if (flags.create || flags.write || flags.submit || flags.export || flags.print || flags.email) return 2;
        return 1;
    }

    function makePresetFlags(presetKey, pageMeta) {
        const out = emptyFlags();
        const sub = !pageMeta || Boolean(pageMeta.submittable);
        const lockable = !pageMeta || Boolean(pageMeta.lockable);
        if (presetKey === "none") return out;
        out.read = 1;
        out.select = 1;
        out.report = 1;
        if (presetKey === "read") return out;
        out.create = 1;
        out.write = 1;
        if (presetKey === "draft") return out;
        if (sub) out.submit = 1;
        if (presetKey === "submit") return out;
        out.export = 1;
        out.print = 1;
        out.email = 1;
        out.delete = 1;
        if (sub) {
            out.cancel = 1;
            out.amend = 1;
        }
        if (lockable) out.lock = 1;
        return out;
    }

    function resolvePairFlags(pair, tierKey, pageMeta) {
        if (!pair || typeof pair !== "object") return emptyFlags();
        const fk = `${tierKey}_flags`;
        if (pair[fk] && typeof pair[fk] === "object") {
            return normalizeFlagsDict(pair[fk]);
        }
        return tierIntToFlags(pair[tierKey], pageMeta);
    }

    function isFlagApplicable(flagDef, pageMeta) {
        if (flagDef.requiresSubmittable && pageMeta && pageMeta.submittable === false) return false;
        if (flagDef.requiresLockable && pageMeta && pageMeta.lockable === false) return false;
        return true;
    }

    function matchesPreset(flags, pageMeta) {
        for (const p of PRESET_DEFS) {
            const target = makePresetFlags(p.key, pageMeta);
            const same = ALL_FLAG_KEYS.every((k) => {
                const fl = { requiresSubmittable: k === "submit" || k === "cancel" || k === "amend", requiresLockable: k === "lock" };
                if (!isFlagApplicable(fl, pageMeta)) return true;
                return Number(flags[k] || 0) === Number(target[k] || 0);
            });
            if (same) return p.key;
        }
        return "custom";
    }

    function applyFlagWithDependencies(flags, flagKey, checked, pageMeta) {
        const next = normalizeFlagsDict(flags);
        const val = checked ? 1 : 0;
        next[flagKey] = val;
        if (val === 1) {
            if (flagKey !== "read" && flagKey !== "if_owner") next.read = 1;
            if (flagKey === "create" || flagKey === "submit") next.write = 1;
            if (flagKey === "amend" && (!pageMeta || pageMeta.submittable)) {
                next.cancel = 1;
                next.submit = 1;
                next.write = 1;
                next.create = 1;
            }
        } else {
            if (flagKey === "read") return emptyFlags();
            if (flagKey === "write") next.submit = 0;
            if (flagKey === "cancel") next.amend = 0;
        }
        return normalizeFlagsDict(next);
    }

    function summarizeTierCapabilities(flags, pageMeta) {
        const viewLabels = [];
        if (flags.read) viewLabels.push("查");
        if (flags.report) viewLabels.push("报");
        const hasExport = Boolean(flags.export);
        const hasPrint = Boolean(flags.print);

        const editParts = [];
        if (flags.create) editParts.push("建");
        if (flags.write) editParts.push("改");
        if ((!pageMeta || pageMeta.submittable) && flags.submit) editParts.push("提");

        const adminParts = [];
        if (flags.delete) adminParts.push("删");
        if ((!pageMeta || pageMeta.submittable) && flags.cancel) adminParts.push("作废");
        if ((!pageMeta || pageMeta.submittable) && flags.amend) adminParts.push("修");
        if ((!pageMeta || pageMeta.lockable) && flags.lock) adminParts.push("封账/配置");

        return {
            hasAny: ALL_FLAG_KEYS.some((k) => k !== "if_owner" && Boolean(flags[k])),
            viewText: viewLabels.length ? viewLabels.join("·") : "禁看",
            exportText: hasExport ? (hasPrint ? "可导出·印" : "可导出") : (hasPrint ? "禁导·可印" : "禁导出"),
            hasExport: hasExport,
            editText: editParts.length ? editParts.join("·") : "禁止制单",
            hasEdit: editParts.length > 0,
            adminText: adminParts.length ? adminParts.join("·") : "无删/管理",
            hasAdmin: adminParts.length > 0,
            ifOwner: Boolean(flags.if_owner),
        };
    }

    function groupAllowsConfidentialForTier(groupObj, tierKey) {
        if (!groupObj) return false;
        const field = tierKey === "manager" ? "allow_confidential_manager" : "allow_confidential_staff";
        if (Object.prototype.hasOwnProperty.call(groupObj, field)) {
            const hasSplit = Boolean(Number(groupObj.allow_confidential_staff || 0) || Number(groupObj.allow_confidential_manager || 0));
            if (hasSplit || !Number(groupObj.allow_confidential || 0)) {
                return Boolean(Number(groupObj[field] || 0));
            }
        }
        return Boolean(Number(groupObj.allow_confidential || 0));
    }

    function esc(value) {
        if (value === null || value === undefined) return "";
        if (window.AshanUI && typeof AshanUI.escapeHtml === "function") {
            return AshanUI.escapeHtml(value);
        }
        if (window.frappe && frappe.utils && typeof frappe.utils.escape_html === "function") {
            return frappe.utils.escape_html(String(value));
        }
        return String(value)
            .replace(/&/g, "&amp;")
            .replace(/</g, "&lt;")
            .replace(/>/g, "&gt;")
            .replace(/"/g, "&quot;")
            .replace(/'/g, "&#39;");
    }

    function deepClone(obj) {
        return JSON.parse(JSON.stringify(obj));
    }

    function personKeyOf(p) {
        if (!p) return "";
        if (p.person_key) return String(p.person_key);
        if (p.emp_id) return `emp:${p.emp_id}`;
        if (p.user_id) return `usr:${p.user_id}`;
        return "";
    }

    function isPersonSystemManager(p) {
        if (!p) return false;
        if (p.user_id === "Administrator") return true;
        return Array.isArray(p.direct_roles) && p.direct_roles.indexOf("System Manager") !== -1;
    }

    function getErrorMessage(err, fallback) {
        if (!err) return fallback || "请求失败";
        if (typeof err === "string") return err;
        if (err._server_messages) {
            try {
                const msgs = JSON.parse(err._server_messages);
                if (Array.isArray(msgs) && msgs.length) {
                    const first = JSON.parse(msgs[0]);
                    if (first && first.message) return String(first.message);
                }
            } catch (e) {}
        }
        if (err.message) return String(err.message);
        if (err.responseJSON && err.responseJSON.exception) return String(err.responseJSON.exception);
        return fallback || "请求失败，请检查服务状态后重试";
    }

    class PermissionCenterController {
        constructor(page, wrapper) {
            this.page = page;
            this.wrapper = wrapper;
            this._skipInitialShow = false;
            this._destroyed = false;
            this._sandboxSeq = 0;

            this.state = {
                activeTab: "groups",
                groupSub: "members",
                selectedGroupKey: "",
                workingGroup: null,
                isGroupDirty: false,
                onlyEnabledPages: false,
                onlyDiffPages: false,
                matrixViewMode: "staff",
                matrixSearch: "",
                matrixDomainFilter: "",
                expandedPages: new Set(),
                expandedTierTab: {},

                companies: [],
                departments: [],
                pages: [],
                workspaces: [],
                people: [],
                groups: [],
                audits: [],
                baselineStatus: null,
                p2pIfOwnerPolicy: { doctypes: ["Purchase Order", "Purchase Receipt", "Purchase Invoice"], role_map: {}, user_map: {}, roles: [] },
                p2pFlags: {},

                selectedUserIds: new Set(),
                pickerTier: "staff",
                pickerSel: new Set(),

                drawerPersonKey: "",
                drawerAssignments: new Map(),
                drawerScopeCompanies: [],
                drawerP2PIfOwnerDoctypes: [],
                roleDraftMap: new Map(),
                p2pFlagDraft: {},

                loading: false,
                loadError: "",
            };

            this.initDom();
            this.bindEvents();
            this.loadBootstrap();
        }

        show() {
            if (this._destroyed) {
                this.bindEvents();
                this._destroyed = false;
            }
            if (this._skipInitialShow) {
                this._skipInitialShow = false;
                return;
            }
            this.loadBootstrap();
        }

        destroy() {
            this._destroyed = true;
            if (this.$root) {
                this.$root.off(".permission_center");
            }
            if (window.AshanUI && typeof AshanUI.cleanupScopedListeners === "function") {
                AshanUI.cleanupScopedListeners(this.wrapper, "permission_center");
            } else {
                $(document).off(".permission_center");
            }
        }

        callApi(method, args, httpMethod) {
            return new Promise((resolve, reject) => {
                frappe.call({
                    method: method,
                    type: httpMethod || "GET",
                    args: args || {},
                    callback: (r) => {
                        if (r && !r.exc) {
                            resolve(r.message || {});
                        } else {
                            reject(r || new Error("API 调用失败"));
                        }
                    },
                    error: (err) => {
                        reject(err);
                    },
                });
            });
        }

        initDom() {
            this.page.main.empty();
            this.$root = $(`
                <div class="ashan-permission-center-page">
                    <header class="pc-header-card">
                        <div class="pc-header-left">
                            <div class="pc-title-row">
                                <span class="pc-breadcrumb">系统设置 /</span>
                                <h1 class="pc-page-title">权限中心</h1>
                                <span class="pc-stat-summary" id="pc-hdr-stats">0 个权限组 · 0 名启用账号</span>
                            </div>
                            <p class="pc-header-subtitle">统一管理业务权限组成员、管理岗与员工岗 14 项原生细粒度权限、高权限受限单据、多组叠加及公司数据范围。</p>
                        </div>
                        <div class="pc-header-actions">
                            <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-open-role-if-owner">按角色仅看本人</button>
                            <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-open-p2p-flags">P2P 原生开关</button>
                            <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-open-sandbox">权限沙盒验证</button>
                            <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-open-audit">
                                <span>变更记录</span>
                                <span class="ashan-btn-count-badge" id="pc-audit-cnt">0</span>
                            </button>
                            <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-refresh">刷新</button>
                        </div>
                    </header>

                    <div class="pc-tabbar-card">
                        <nav class="pc-tablist" role="tablist" aria-label="权限中心主视图">
                            <button type="button" class="pc-main-tab is-active" data-tab="groups" role="tab" aria-selected="true" id="pc-tab-btn-groups">权限组管理</button>
                            <button type="button" class="pc-main-tab" data-tab="people" role="tab" aria-selected="false" id="pc-tab-btn-people">员工与公司范围</button>
                        </nav>
                        <div class="pc-tabbar-hint" id="pc-tabbar-hint">选择左侧权限组以维护组内成员及岗位权限矩阵</div>
                    </div>

                    <div class="pc-alert-banner ashan-hidden" id="pc-error-banner" role="alert">
                        <span id="pc-error-text"></span>
                        <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-retry">重新加载</button>
                    </div>

                    <section id="pc-view-groups" class="pc-groups-grid" role="tabpanel" aria-labelledby="pc-tab-btn-groups">
                        <aside class="pc-group-aside">
                            <div class="pc-aside-head">
                                <h2 class="pc-aside-title">业务权限组</h2>
                                <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-add-group">+ 新建组</button>
                            </div>
                            <div class="pc-aside-search">
                                <input type="text" class="pc-input pc-input-full" id="pc-g-search" placeholder="搜索组名或组内员工" aria-label="搜索组名或组内员工" />
                            </div>
                            <div class="pc-group-list" id="pc-g-list"></div>
                        </aside>

                        <div class="pc-group-workspace" id="pc-group-workspace">
                            <div class="pc-ws-head">
                                <div class="pc-ws-title-block">
                                    <div class="pc-ws-title-row">
                                        <h2 class="pc-ws-title" id="pc-gd-name">正在加载...</h2>
                                        <span class="ashan-status-badge ashan-status-gray" id="pc-gd-state">-</span>
                                        <span class="ashan-status-badge ashan-status-amber ashan-hidden" id="pc-gd-dirty">未保存</span>
                                    </div>
                                    <p class="pc-ws-desc" id="pc-gd-desc"></p>
                                </div>
                                <div class="pc-ws-controls">
                                    <div class="ashan-segmented-control" role="tablist" aria-label="权限组视图切换">
                                        <button type="button" class="ashan-segment-btn active" id="pc-sub-btn-members" data-sub="members" aria-pressed="true">
                                            <span>组内成员</span>
                                            <span class="ashan-btn-count-badge" id="pc-sub-cnt-members">0</span>
                                        </button>
                                        <button type="button" class="ashan-segment-btn" id="pc-sub-btn-matrix" data-sub="matrix" aria-pressed="false">权限矩阵</button>
                                    </div>
                                    <button type="button" class="ashan-btn-danger pc-btn-compact" id="pc-btn-delete-group">删除本组</button>
                                    <button type="button" class="ashan-btn-primary pc-btn-compact" id="pc-btn-save-group">保存本组</button>
                                </div>
                            </div>

                            <div class="pc-ws-body" id="pc-sub-members">
                                <div class="pc-sub-toolbar">
                                    <div class="pc-sub-hint">组内分为管理岗与员工岗；首次加入成员时按员工档案所属公司授予单公司范围。</div>
                                    <div class="pc-btn-row">
                                        <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-add-mgr">+ 添加管理成员</button>
                                        <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-add-stf">+ 添加员工成员</button>
                                    </div>
                                </div>
                                <div class="pc-table-scroll">
                                    <table class="pc-table pc-table-members">
                                        <thead>
                                            <tr>
                                                <th>姓名与部门岗位</th>
                                                <th>本组层级</th>
                                                <th>公司范围</th>
                                                <th>叠加权限组</th>
                                                <th class="pc-col-right">操作</th>
                                            </tr>
                                        </thead>
                                        <tbody id="pc-gd-m-tbody">
                                            <tr><td colspan="5" class="pc-empty-cell">正在加载权限组数据...</td></tr>
                                        </tbody>
                                    </table>
                                </div>
                            </div>

                            <div class="pc-ws-body ashan-hidden" id="pc-sub-matrix">
                                <div class="pc-toggle-grid">
                                    <div class="pc-policy-card" id="pc-card-conf-rag">
                                        <div>
                                            <div class="pc-policy-card-head">
                                                <div class="ashan-toggle-card-title">高权限受限单据可见</div>
                                                <span class="ashan-status-badge ashan-status-gray" id="pc-badge-conf-scope">全组禁止</span>
                                            </div>
                                            <div class="ashan-toggle-card-desc">勾选受限单据后含物料申请与下游采购, 入库, 发票, 整算单据仅已授权岗位可见, 无权者列表隐藏且直链拦截。</div>
                                        </div>
                                        <div class="pc-policy-card-footer">
                                            <label class="pc-inline-check">
                                                <input type="checkbox" id="pc-chk-conf-staff" />
                                                <span>员工/操作岗可看</span>
                                            </label>
                                            <label class="pc-inline-check">
                                                <input type="checkbox" id="pc-chk-conf-mgr" />
                                                <span>管理岗可看</span>
                                            </label>
                                        </div>
                                    </div>

                                    <div class="pc-policy-card" id="pc-card-mask-stock">
                                        <div>
                                            <div class="pc-policy-card-head">
                                                <div class="ashan-toggle-card-title">库存台账屏蔽单价与金额</div>
                                                <span class="ashan-status-badge ashan-status-amber" id="pc-badge-mask-stock">仅看数量</span>
                                            </div>
                                            <div class="ashan-toggle-card-desc">开启后库存收发流水台账不显示也不下发单价与金额数据, 仅保留数量列。</div>
                                        </div>
                                        <div class="pc-policy-card-footer">
                                            <label class="pc-inline-check">
                                                <input type="checkbox" id="pc-chk-mask-stock" />
                                                <span>屏蔽库存单价与金额</span>
                                            </label>
                                        </div>
                                    </div>
                                </div>

                                <div class="pc-meta-form-grid">
                                    <label class="pc-field-label">
                                        <span class="pc-field-caption">权限组名称</span>
                                        <input type="text" class="pc-input pc-input-full" id="pc-inp-g-name" placeholder="输入权限组名称" />
                                    </label>
                                    <label class="pc-field-label">
                                        <span class="pc-field-caption">适用职责说明</span>
                                        <input type="text" class="pc-input pc-input-full" id="pc-inp-g-desc" placeholder="输入职责说明" />
                                    </label>
                                </div>

                                <div class="pc-matrix-head-bar">
                                    <h3 class="pc-section-title">工作台与单据权限对照表</h3>
                                    <div class="ashan-segmented-control" role="tablist" aria-label="岗位视角切换">
                                        <button type="button" class="ashan-segment-btn active" data-matrix-view="staff" aria-pressed="true">配置: 员工/操作岗</button>
                                        <button type="button" class="ashan-segment-btn" data-matrix-view="manager" aria-pressed="false">配置: 管理岗</button>
                                        <button type="button" class="ashan-segment-btn" data-matrix-view="compare" aria-pressed="false">双岗对照总览</button>
                                    </div>
                                </div>

                                <div class="pc-matrix-toolbar">
                                    <div class="pc-matrix-filter-group">
                                        <input type="text" class="pc-input pc-matrix-search" id="pc-m-search" placeholder="搜索页面名, page_name 或单据" aria-label="搜索工作台页面" />
                                        <select class="pc-select" id="pc-m-domain" aria-label="按业务域筛选">
                                            <option value="">全部业务域</option>
                                        </select>
                                        <label class="pc-inline-check">
                                            <input type="checkbox" id="pc-chk-only-enabled-pages" />
                                            <span>仅显示已授权页面</span>
                                        </label>
                                        <label class="pc-inline-check">
                                            <input type="checkbox" id="pc-chk-only-diff-pages" />
                                            <span>仅看双岗有差异</span>
                                        </label>
                                    </div>
                                    <div class="pc-btn-row">
                                        <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-sync-mgr-from-stf">管理岗同步员工岗并补全删/作废</button>
                                        <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-collapse-all">收起全部明细</button>
                                    </div>
                                </div>

                                <div class="pc-table-scroll">
                                    <table class="pc-table pc-table-matrix">
                                        <thead id="pc-gd-p-thead">
                                            <tr>
                                                <th class="pc-col-page">工作台与联动单据</th>
                                                <th class="pc-col-preset">快捷预设</th>
                                                <th class="pc-col-caps">能力实时状态</th>
                                                <th class="pc-col-diff">双岗差异提示</th>
                                                <th class="pc-col-ops">明细</th>
                                            </tr>
                                        </thead>
                                        <tbody id="pc-gd-p-tbody"></tbody>
                                    </table>
                                </div>

                                <div class="pc-footer-union-strip">
                                    <div class="pc-footer-union-head">
                                        <span class="pc-cell-primary">Custom DocPerm 并集联动实时试算</span>
                                        <span class="pc-scope-muted pc-tabular" id="pc-matrix-summary-counts">-</span>
                                    </div>
                                    <div class="pc-union-grid" id="pc-docperm-union-preview"></div>
                                </div>

                                <details class="pc-tech-details">
                                    <summary>查看底层授权映射</summary>
                                    <pre class="pc-tech-pre" id="pc-gd-tech-map"></pre>
                                </details>
                            </div>
                        </div>
                    </section>

                    <section id="pc-view-people" class="ashan-hidden" role="tabpanel" aria-labelledby="pc-tab-btn-people">
                        <div class="pc-people-toolbar">
                            <div class="pc-filter-cluster">
                                <input type="text" class="pc-input pc-people-search" id="pc-p-search" placeholder="搜索姓名、部门、账号或权限组" aria-label="搜索员工或账号" />
                                <select class="pc-select" id="pc-p-filter-grp" aria-label="按权限组筛选"></select>
                                <select class="pc-select" id="pc-p-filter-comp" aria-label="按公司范围筛选">
                                    <option value="">全部公司范围</option>
                                    <option value="single">仅单公司</option>
                                    <option value="multi">多公司授权</option>
                                    <option value="pending">待设公司</option>
                                </select>
                            </div>
                            <div class="pc-batch-cluster">
                                <span class="pc-scope-muted pc-tabular" id="pc-p-sel-hint">已选 0 人</span>
                                <select class="pc-select" id="pc-p-batch-grp" aria-label="选择批量叠加权限组"></select>
                                <select class="pc-select" id="pc-p-batch-tier" aria-label="选择批量岗位层级">
                                    <option value="staff">员工岗</option>
                                    <option value="manager">管理岗</option>
                                </select>
                                <button type="button" class="ashan-btn-primary pc-btn-compact" id="pc-btn-p-batch" disabled>批量叠加到组</button>
                            </div>
                        </div>

                        <div class="pc-panel-card">
                            <div class="pc-table-scroll">
                                <table class="pc-table pc-table-people">
                                    <thead>
                                        <tr>
                                            <th class="pc-col-check" title="选择">
                                                <input type="checkbox" id="pc-p-chk-all" aria-label="全选员工" />
                                            </th>
                                            <th>姓名与部门岗位</th>
                                            <th>系统账号</th>
                                            <th>叠加权限组</th>
                                            <th>公司数据范围</th>
                                            <th>有效页面数</th>
                                            <th class="pc-col-right">操作</th>
                                        </tr>
                                    </thead>
                                    <tbody id="pc-p-tbody"></tbody>
                                </table>
                            </div>
                        </div>
                    </section>

                    <!-- Roster Picker Static Modal -->
                    <div class="ashan-backdrop-modal" id="pc-picker-modal" role="dialog" aria-modal="true" aria-labelledby="pc-pk-title" aria-hidden="true">
                        <div class="ashan-backdrop-modal-dialog">
                            <div class="ashan-backdrop-modal-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-pk-title">添加成员</h3>
                                    <p class="ashan-slide-drawer-subtitle">来自在职员工花名册与启用系统账号；首次加入将按档案所属公司授予单公司范围。</p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-pk-x" aria-label="关闭选人窗口">✕</button>
                            </div>
                            <div class="pc-picker-filters">
                                <input type="text" class="pc-input pc-picker-search" id="pc-pk-q" placeholder="搜索姓名、部门、岗位或账号" aria-label="搜索候选成员" />
                                <select class="pc-select" id="pc-pk-dept" aria-label="按部门筛选"></select>
                                <select class="pc-select" id="pc-pk-comp" aria-label="按所属公司筛选"></select>
                            </div>
                            <div class="ashan-backdrop-modal-body">
                                <table class="pc-table pc-table-picker">
                                    <thead>
                                        <tr>
                                            <th class="pc-col-check" title="选择">
                                                <input type="checkbox" id="pc-pk-all" aria-label="全选候选人员" />
                                            </th>
                                            <th>姓名与工号</th>
                                            <th>部门与岗位</th>
                                            <th>所属公司</th>
                                            <th>系统账号</th>
                                            <th>状态</th>
                                        </tr>
                                    </thead>
                                    <tbody id="pc-pk-tbody"></tbody>
                                </table>
                            </div>
                            <div class="ashan-backdrop-modal-footer">
                                <span class="pc-scope-muted pc-tabular" id="pc-pk-hint">已选 0 人</span>
                                <div class="pc-btn-row">
                                    <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-pk-cancel">✕ 取消</button>
                                    <button type="button" class="ashan-btn-primary pc-btn-compact" id="pc-btn-pk-ok" disabled>确认加入本组</button>
                                </div>
                            </div>
                        </div>
                    </div>

                    <!-- Person Scope Slide Drawer -->
                    <div class="ashan-slide-drawer-backdrop" id="pc-person-drawer" role="dialog" aria-modal="true" aria-labelledby="pc-dr-name" aria-hidden="true">
                        <div class="ashan-slide-drawer">
                            <div class="ashan-slide-drawer-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-dr-name">-</h3>
                                    <p class="ashan-slide-drawer-subtitle" id="pc-dr-meta"></p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-dr-x">✕ 关闭</button>
                            </div>
                            <div class="ashan-slide-drawer-body">
                                <div class="pc-drawer-section">
                                    <div class="pc-section-title">多权限组叠加</div>
                                    <div class="pc-drawer-list" id="pc-dr-groups"></div>
                                </div>

                                <div class="pc-drawer-section">
                                    <div class="pc-drawer-section-head">
                                        <span class="pc-section-title">公司数据范围</span>
                                        <div class="pc-btn-row">
                                            <span class="ashan-status-badge ashan-status-gray" id="pc-dr-comp-badge">待设公司</span>
                                            <button type="button" class="pc-link-btn" id="pc-dr-comp-toggle-all">全选</button>
                                        </div>
                                    </div>
                                    <div class="pc-drawer-box" id="pc-dr-comp-list"></div>
                                </div>

                                <div class="pc-drawer-section">
                                    <div class="pc-drawer-section-head">
                                        <span class="pc-section-title">采购单据仅看本人 (if_owner)</span>
                                        <span class="ashan-status-badge ashan-status-gray" id="pc-dr-p2p-badge">默认协同</span>
                                    </div>
                                    <div class="pc-drawer-box" id="pc-dr-p2p-owner-list"></div>
                                    <div class="pc-scope-muted">勾选后该账号在对应单据仅可查看本人创建记录, 优先级高于权限组协同授权.</div>
                                </div>

                                <div class="pc-drawer-section">
                                    <div class="pc-section-title">合并最终权限摘要</div>
                                    <div class="pc-drawer-box" id="pc-dr-summary"></div>
                                </div>
                            </div>
                            <div class="ashan-slide-drawer-footer pc-drawer-footer-between">
                                <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-dr-test">沙盒测试此人</button>
                                <div class="pc-btn-row">
                                    <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-dr-cancel">✕ 取消</button>
                                    <button type="button" class="ashan-btn-primary pc-btn-compact" id="pc-btn-dr-save">保存授权</button>
                                </div>
                            </div>
                        </div>
                    </div>

                    <!-- Sandbox Simulation Slide Drawer -->
                    <div class="ashan-slide-drawer-backdrop" id="pc-sandbox-drawer" role="dialog" aria-modal="true" aria-labelledby="pc-sb-title" aria-hidden="true">
                        <div class="ashan-slide-drawer">
                            <div class="ashan-slide-drawer-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-sb-title">权限沙盒验证</h3>
                                    <p class="ashan-slide-drawer-subtitle">实时调用服务端权限矩阵与公司范围守卫校验最终访问结果。</p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-sb-x">✕ 关闭</button>
                            </div>
                            <div class="ashan-slide-drawer-body">
                                <label class="pc-field-label">
                                    <span class="pc-field-caption">测试账号</span>
                                    <select class="pc-select pc-select-full" id="pc-sb-user"></select>
                                </label>
                                <label class="pc-field-label">
                                    <span class="pc-field-caption">目标工作台页面</span>
                                    <select class="pc-select pc-select-full" id="pc-sb-page"></select>
                                </label>
                                <div class="pc-sandbox-grid">
                                    <label class="pc-field-label">
                                        <span class="pc-field-caption">请求公司</span>
                                        <select class="pc-select pc-select-full" id="pc-sb-comp"></select>
                                    </label>
                                    <label class="pc-field-label">
                                        <span class="pc-field-caption">执行动作</span>
                                        <select class="pc-select pc-select-full" id="pc-sb-act">
                                            <option value="read">查看 read</option>
                                            <option value="export">导出 Excel export</option>
                                            <option value="print">打印凭据 print</option>
                                            <option value="create">新建制单 create</option>
                                            <option value="write">修改保存 write</option>
                                            <option value="submit">提交过账 submit</option>
                                            <option value="delete">删除单据 delete</option>
                                            <option value="cancel">作废冲销 cancel</option>
                                            <option value="amend">修订重开 amend</option>
                                            <option value="lock">封账与配置 lock</option>
                                            <option value="full">全权操作 full</option>
                                        </select>
                                    </label>
                                </div>
                                <div class="pc-sandbox-verdict-row">
                                    <span class="pc-section-title">判定结果</span>
                                    <span class="ashan-status-badge ashan-status-gray" id="pc-sb-verdict">待验证</span>
                                </div>
                                <div class="pc-drawer-section" id="pc-sb-steps"></div>
                            </div>
                            <div class="ashan-slide-drawer-footer">
                                <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-sb-close">✕ 关闭</button>
                            </div>
                        </div>
                    </div>

                    <!-- Audit Log Slide Drawer -->
                    <div class="ashan-slide-drawer-backdrop" id="pc-audit-drawer" role="dialog" aria-modal="true" aria-labelledby="pc-au-title" aria-hidden="true">
                        <div class="ashan-slide-drawer">
                            <div class="ashan-slide-drawer-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-au-title">权限变更记录</h3>
                                    <p class="ashan-slide-drawer-subtitle">记录权限组维护、公司范围调整及基线收敛历史。</p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-au-x">✕ 关闭</button>
                            </div>
                            <div class="ashan-slide-drawer-body" id="pc-au-list"></div>
                            <div class="ashan-slide-drawer-footer">
                                <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-au-close">✕ 关闭</button>
                            </div>
                        </div>
                    </div>

                    <!-- Per-Role P2P if_owner Policy Slide Drawer -->
                    <div class="ashan-slide-drawer-backdrop" id="pc-role-if-owner-drawer" role="dialog" aria-modal="true" aria-labelledby="pc-ri-title" aria-hidden="true">
                        <div class="ashan-slide-drawer">
                            <div class="ashan-slide-drawer-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-ri-title">按角色限制仅看本人</h3>
                                    <p class="ashan-slide-drawer-subtitle">为业务角色勾选 Purchase Order / Purchase Receipt / Purchase Invoice 仅看本人 (if_owner) 限制并同步 Custom DocPerm.</p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-ri-x">✕ 关闭</button>
                            </div>
                            <div class="ashan-slide-drawer-body">
                                <div class="pc-role-policy-note">
                                    Material Request 与 Reimbursement Request 默认对普通员工强制仅看本人; PO / PR / PI 默认协同, 在此勾选后立即按角色强制生效.
                                </div>
                                <input type="text" class="pc-input pc-input-full" id="pc-ri-search" placeholder="筛选系统业务角色" aria-label="筛选系统业务角色" />
                                <div class="pc-drawer-list pc-role-policy-list" id="pc-ri-list"></div>
                            </div>
                            <div class="ashan-slide-drawer-footer">
                                <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-ri-close">✕ 关闭</button>
                            </div>
                        </div>
                    </div>

                    <!-- P2P Native Flags Slide Drawer -->
                    <div class="ashan-slide-drawer-backdrop" id="pc-p2p-flags-drawer" role="dialog" aria-modal="true" aria-labelledby="pc-pf-title" aria-hidden="true">
                        <div class="ashan-slide-drawer">
                            <div class="ashan-slide-drawer-header">
                                <div>
                                    <h3 class="ashan-slide-drawer-title" id="pc-pf-title">P2P 原生单据切换开关</h3>
                                    <p class="ashan-slide-drawer-subtitle">按环节渐进切换为 ERPNext 原生单据入口, 支持一键全部回退至原工作台.</p>
                                </div>
                                <button type="button" class="ashan-slide-drawer-close" id="pc-btn-pf-x">✕ 关闭</button>
                            </div>
                            <div class="ashan-slide-drawer-body" id="pc-pf-list"></div>
                            <div class="ashan-slide-drawer-footer pc-drawer-footer-between">
                                <button type="button" class="ashan-btn-danger pc-btn-compact" id="pc-btn-p2p-rollback">一键全部回退</button>
                                <div class="pc-btn-row">
                                    <button type="button" class="ashan-btn-outline pc-btn-compact" id="pc-btn-pf-close">✕ 取消</button>
                                    <button type="button" class="ashan-btn-primary pc-btn-compact" id="pc-btn-p2p-save">保存开关</button>
                                </div>
                            </div>
                        </div>
                    </div>
                </div>
            `);
            this.page.main.append(this.$root);
        }

        bindEvents() {
            const self = this;
            const $r = this.$root;
            $r.off(".permission_center");

            // Top utility buttons
            $r.on("click.permission_center", "#pc-btn-refresh", () => {
                if (this.state.isGroupDirty) {
                    frappe.confirm("当前权限组存在未保存修改，确定重新加载并放弃未保存更改吗？", () => {
                        this.loadBootstrap();
                    });
                    return;
                }
                this.loadBootstrap();
            });
            $r.on("click.permission_center", "#pc-btn-retry", () => this.loadBootstrap());
            $r.on("click.permission_center", "#pc-btn-open-sandbox", () => this.openSandboxDrawer());
            $r.on("click.permission_center", "#pc-btn-open-audit", () => this.openAuditDrawer());
            $r.on("click.permission_center", "#pc-btn-open-role-if-owner", () => this.openRoleIfOwnerDrawer());
            $r.on("click.permission_center", "#pc-btn-open-p2p-flags", () => this.openP2PFlagsDrawer());

            // Main 2 tabs
            $r.on("click.permission_center", ".pc-main-tab", function () {
                const tab = String($(this).data("tab") || "groups");
                self.switchMainTab(tab);
            });

            // Group sidebar search & select & create
            $r.on("input.permission_center", "#pc-g-search", () => this.renderGroupList());
            $r.on("click.permission_center", ".pc-group-item", function () {
                const key = String($(this).attr("data-group-key") || "");
                self.selectGroupByKey(key);
            });
            $r.on("click.permission_center", "#pc-btn-add-group", () => this.createNewGroupDraft());

            // Group sub-tabs
            $r.on("click.permission_center", "#pc-sub-btn-members, #pc-sub-btn-matrix", function () {
                const sub = String($(this).data("sub") || "members");
                self.switchGroupSub(sub);
            });

            // Save & Delete group
            $r.on("click.permission_center", "#pc-btn-save-group", function () {
                self.saveWorkingGroup($(this));
            });
            $r.on("click.permission_center", "#pc-btn-delete-group", function () {
                self.deleteWorkingGroup($(this));
            });

            // Group members actions
            $r.on("click.permission_center", "#pc-btn-add-mgr", () => this.openPickerModal("manager"));
            $r.on("click.permission_center", "#pc-btn-add-stf", () => this.openPickerModal("staff"));
            $r.on("click.permission_center", "[data-member-tier]", function () {
                const uid = String($(this).attr("data-user-id") || "");
                const tier = String($(this).attr("data-member-tier") || "staff");
                self.setMemberTier(uid, tier);
            });
            $r.on("click.permission_center", ".pc-btn-open-member-scope", function () {
                const pKey = String($(this).attr("data-person-key") || "");
                self.openPersonDrawer(pKey);
            });
            $r.on("click.permission_center", ".pc-btn-del-member", function () {
                const uid = String($(this).attr("data-user-id") || "");
                self.removeWorkingMember(uid);
            });

            // Matrix toggles, metadata, 14-flag matrix & perspective controls
            $r.on("change.permission_center", "#pc-chk-conf-staff, #pc-chk-conf-mgr", function () {
                const g = self.state.workingGroup;
                if (!g) return;
                g.allow_confidential_staff = self.$root.find("#pc-chk-conf-staff").prop("checked") ? 1 : 0;
                g.allow_confidential_manager = self.$root.find("#pc-chk-conf-mgr").prop("checked") ? 1 : 0;
                g.allow_confidential = (g.allow_confidential_staff || g.allow_confidential_manager) ? 1 : 0;
                self.markGroupDirty();
                self.renderToggleCards();
                self.renderTechMap();
            });
            $r.on("change.permission_center", "#pc-chk-mask-stock", function () {
                if (!self.state.workingGroup) return;
                self.state.workingGroup.mask_stock_amount = this.checked ? 1 : 0;
                self.markGroupDirty();
                self.renderToggleCards();
                self.renderMatrixRows();
                self.renderTechMap();
            });
            $r.on("input.permission_center", "#pc-inp-g-name", function () {
                if (!self.state.workingGroup) return;
                self.state.workingGroup.group_name = $(this).val();
                self.$root.find("#pc-gd-name").text(self.state.workingGroup.group_name || "新建权限组");
                self.markGroupDirty();
            });
            $r.on("input.permission_center", "#pc-inp-g-desc", function () {
                if (!self.state.workingGroup) return;
                self.state.workingGroup.description = $(this).val();
                self.$root.find("#pc-gd-desc").text(self.state.workingGroup.description || "");
                self.markGroupDirty();
            });
            $r.on("click.permission_center", "[data-matrix-view]", function () {
                self.state.matrixViewMode = String($(this).attr("data-matrix-view") || "staff");
                self.renderMatrixRows();
            });
            $r.on("input.permission_center", "#pc-m-search", function () {
                self.state.matrixSearch = String($(this).val() || "");
                self.renderMatrixRows();
            });
            $r.on("change.permission_center", "#pc-m-domain", function () {
                self.state.matrixDomainFilter = String($(this).val() || "");
                self.renderMatrixRows();
            });
            $r.on("change.permission_center", "#pc-chk-only-enabled-pages", function () {
                self.state.onlyEnabledPages = Boolean(this.checked);
                self.renderMatrixRows();
            });
            $r.on("change.permission_center", "#pc-chk-only-diff-pages", function () {
                self.state.onlyDiffPages = Boolean(this.checked);
                self.renderMatrixRows();
            });
            $r.on("click.permission_center", "#pc-btn-sync-mgr-from-stf", () => {
                self.syncManagerFromStaff();
            });
            $r.on("click.permission_center", "#pc-btn-collapse-all", () => {
                self.state.expandedPages.clear();
                self.renderMatrixRows();
            });
            $r.on("click.permission_center", "[data-matrix-preset]", function () {
                const pageId = String($(this).attr("data-page-id") || "");
                const roleTier = String($(this).attr("data-role-tier") || "");
                const presetKey = String($(this).attr("data-matrix-preset") || "none");
                self.applyPresetForPageTier(pageId, roleTier, presetKey);
            });
            $r.on("click.permission_center", "[data-toggle-expand]", function () {
                const pageId = String($(this).attr("data-toggle-expand") || "");
                if (!pageId) return;
                if (self.state.expandedPages.has(pageId)) self.state.expandedPages.delete(pageId);
                else self.state.expandedPages.add(pageId);
                self.renderMatrixRows();
            });
            $r.on("click.permission_center", "[data-expand-focus]", function () {
                const parts = String($(this).attr("data-expand-focus") || "").split(":");
                const pageId = parts[0];
                const roleTier = parts[1];
                if (!pageId) return;
                self.state.expandedPages.add(pageId);
                if (self.state.matrixViewMode === "compare" && (roleTier === "staff" || roleTier === "manager")) {
                    self.state.expandedTierTab[pageId] = roleTier;
                }
                self.renderMatrixRows();
            });
            $r.on("click.permission_center", "[data-drawer-tier-page]", function () {
                const pageId = String($(this).attr("data-drawer-tier-page") || "");
                const tier = String($(this).attr("data-drawer-tier") || "staff");
                if (pageId) {
                    self.state.expandedTierTab[pageId] = tier;
                    self.renderMatrixRows();
                }
            });
            $r.on("click.permission_center", "[data-quick-toggle-export]", function () {
                const parts = String($(this).attr("data-quick-toggle-export") || "").split(":");
                const pageId = parts[0];
                const roleTier = parts[1];
                if (!pageId || !roleTier) return;
                const pageMeta = self.state.pages.find((pg) => pg.page_name === pageId);
                const perm = self.ensurePagePermEntry(pageId, pageMeta);
                const fk = `${roleTier}_flags`;
                const nextFlags = applyFlagWithDependencies(perm[fk], "export", !perm[fk].export, pageMeta);
                perm[fk] = nextFlags;
                perm[roleTier] = flagsToTierInt(nextFlags);
                self.markGroupDirty();
                self.renderGroupList();
                self.renderMatrixRows();
                self.renderTechMap();
            });
            $r.on("change.permission_center", "[data-flag-page]", function () {
                const pageId = String($(this).attr("data-flag-page") || "");
                const roleTier = String($(this).attr("data-flag-tier") || "");
                const flagKey = String($(this).attr("data-flag-key") || "");
                if (!pageId || !roleTier || !flagKey) return;
                const pageMeta = self.state.pages.find((pg) => pg.page_name === pageId);
                const perm = self.ensurePagePermEntry(pageId, pageMeta);
                const fk = `${roleTier}_flags`;
                const nextFlags = applyFlagWithDependencies(perm[fk], flagKey, Boolean(this.checked), pageMeta);
                perm[fk] = nextFlags;
                perm[roleTier] = flagsToTierInt(nextFlags);
                self.markGroupDirty();
                self.renderGroupList();
                self.renderMatrixRows();
                self.renderTechMap();
            });

            // View 2: People & Company Scope
            $r.on("input.permission_center", "#pc-p-search", () => this.renderPeopleTable());
            $r.on("change.permission_center", "#pc-p-filter-grp, #pc-p-filter-comp", () => this.renderPeopleTable());
            $r.on("change.permission_center", "#pc-p-chk-all", function () {
                const checked = Boolean(this.checked);
                self.$root.find(".pc-p-row-chk:not(:disabled)").each(function () {
                    const uid = String($(this).attr("data-user-id") || "");
                    if (!uid) return;
                    if (checked) self.state.selectedUserIds.add(uid);
                    else self.state.selectedUserIds.delete(uid);
                    this.checked = checked;
                });
                self.updateBatchButtonState();
            });
            $r.on("change.permission_center", ".pc-p-row-chk", function () {
                const uid = String($(this).attr("data-user-id") || "");
                if (!uid) return;
                if (this.checked) self.state.selectedUserIds.add(uid);
                else self.state.selectedUserIds.delete(uid);
                self.updateBatchButtonState();
            });
            $r.on("change.permission_center", "#pc-p-batch-grp", () => this.updateBatchButtonState());
            $r.on("click.permission_center", "#pc-btn-p-batch", function () {
                self.executeBatchAssign($(this));
            });
            $r.on("click.permission_center", ".pc-person-row", function (e) {
                if ($(e.target).closest("input, button, label").length) return;
                const pKey = String($(this).attr("data-person-key") || "");
                self.openPersonDrawer(pKey);
            });
            $r.on("click.permission_center", ".pc-btn-edit-person", function () {
                const pKey = String($(this).attr("data-person-key") || "");
                self.openPersonDrawer(pKey);
            });

            // Roster Picker Modal (static backdrop: clicking backdrop does NOT close)
            $r.on("click.permission_center", "#pc-btn-pk-x, #pc-btn-pk-cancel", () => this.closePickerModal());
            $r.on("input.permission_center", "#pc-pk-q", () => this.renderPickerRows());
            $r.on("change.permission_center", "#pc-pk-dept, #pc-pk-comp", () => this.renderPickerRows());
            $r.on("change.permission_center", "#pc-pk-all", function () {
                const checked = Boolean(this.checked);
                self.$root.find(".pc-pk-row-chk:not(:disabled)").each(function () {
                    const pKey = String($(this).attr("data-person-key") || "");
                    if (!pKey) return;
                    if (checked) self.state.pickerSel.add(pKey);
                    else self.state.pickerSel.delete(pKey);
                    this.checked = checked;
                });
                self.updatePickerFooter();
            });
            $r.on("change.permission_center", ".pc-pk-row-chk", function () {
                const pKey = String($(this).attr("data-person-key") || "");
                if (!pKey) return;
                if (this.checked) self.state.pickerSel.add(pKey);
                else self.state.pickerSel.delete(pKey);
                self.updatePickerFooter();
            });
            $r.on("click.permission_center", "#pc-btn-pk-ok", () => this.confirmPickerAdd());

            // Person Scope Drawer
            $r.on("click.permission_center", "#pc-btn-dr-x, #pc-btn-dr-cancel", () => this.closePersonDrawer());
            $r.on("change.permission_center", ".pc-dr-grp-chk", function () {
                const gName = String($(this).attr("data-group-name") || "");
                if (!gName) return;
                if (this.checked) {
                    const existing = self.state.drawerAssignments.get(gName) || "staff";
                    self.state.drawerAssignments.set(gName, existing);
                } else {
                    self.state.drawerAssignments.delete(gName);
                }
                self.renderPersonDrawerGroups();
                self.renderPersonDrawerSummary();
            });
            $r.on("change.permission_center", ".pc-dr-grp-tier", function () {
                const gName = String($(this).attr("data-group-name") || "");
                const tier = String($(this).val() || "staff");
                if (gName && self.state.drawerAssignments.has(gName)) {
                    self.state.drawerAssignments.set(gName, tier);
                    self.renderPersonDrawerSummary();
                }
            });
            $r.on("click.permission_center", "#pc-dr-comp-toggle-all", () => {
                const allNames = this.state.companies.map((c) => c.name).filter(Boolean);
                const allSelected = allNames.length > 0 && allNames.every((n) => this.state.drawerScopeCompanies.includes(n));
                this.state.drawerScopeCompanies = allSelected ? [] : allNames;
                this.renderPersonDrawerCompanies();
                this.renderPersonDrawerSummary();
            });
            $r.on("change.permission_center", ".pc-dr-comp-input", function () {
                const comp = String($(this).val() || "");
                if (!comp) return;
                const next = new Set(self.state.drawerScopeCompanies);
                if (this.checked) next.add(comp);
                else next.delete(comp);
                self.state.drawerScopeCompanies = Array.from(next);
                self.renderPersonDrawerCompanies();
                self.renderPersonDrawerSummary();
            });
            $r.on("change.permission_center", ".pc-dr-p2p-owner-input", function () {
                const dt = String($(this).val() || "");
                if (!dt) return;
                const next = new Set(self.state.drawerP2PIfOwnerDoctypes);
                if (this.checked) next.add(dt);
                else next.delete(dt);
                self.state.drawerP2PIfOwnerDoctypes = P2P_IF_OWNER_DOCTYPES
                    .map((d) => d.doctype)
                    .filter((d) => next.has(d));
                self.renderPersonDrawerP2POwner();
                self.renderPersonDrawerSummary();
            });
            $r.on("click.permission_center", "#pc-btn-dr-test", () => {
                const p = this.findPerson(this.state.drawerPersonKey);
                this.closePersonDrawer();
                this.openSandboxDrawer(p ? p.user_id : "");
            });
            $r.on("click.permission_center", "#pc-btn-dr-save", function () {
                self.savePersonScope($(this));
            });

            // Sandbox Drawer (backdrop click closes)
            $r.on("click.permission_center", "#pc-btn-sb-x, #pc-btn-sb-close", () => this.closeSandboxDrawer());
            $r.on("click.permission_center", "#pc-sandbox-drawer", function (e) {
                if (e.target === this) self.closeSandboxDrawer();
            });
            $r.on("change.permission_center", "#pc-sb-user, #pc-sb-page, #pc-sb-comp, #pc-sb-act", () => {
                this.runSandboxSimulation();
            });

            // Audit Drawer (backdrop click closes)
            $r.on("click.permission_center", "#pc-btn-au-x, #pc-btn-au-close", () => this.closeAuditDrawer());
            $r.on("click.permission_center", "#pc-audit-drawer", function (e) {
                if (e.target === this) self.closeAuditDrawer();
            });

            // Role if_owner Drawer
            $r.on("click.permission_center", "#pc-btn-ri-x, #pc-btn-ri-close", () => this.closeRoleIfOwnerDrawer());
            $r.on("click.permission_center", "#pc-role-if-owner-drawer", function (e) {
                if (e.target === this) self.closeRoleIfOwnerDrawer();
            });
            $r.on("input.permission_center", "#pc-ri-search", () => this.renderRoleIfOwnerList());
            $r.on("change.permission_center", ".pc-ri-role-chk", function () {
                const roleName = String($(this).attr("data-role-name") || "");
                const dt = String($(this).attr("data-p2p-doctype") || "");
                if (!roleName || !dt) return;
                const cur = new Set(self.state.roleDraftMap.get(roleName) || []);
                if (this.checked) cur.add(dt);
                else cur.delete(dt);
                const ordered = P2P_IF_OWNER_DOCTYPES.map((d) => d.doctype).filter((d) => cur.has(d));
                self.state.roleDraftMap.set(roleName, ordered);
                self.renderRoleIfOwnerList();
            });
            $r.on("click.permission_center", ".pc-btn-save-role-if-owner", function () {
                const roleName = String($(this).attr("data-role-name") || "");
                self.saveRoleIfOwnerPolicy(roleName, $(this));
            });

            // P2P Flags Drawer
            $r.on("click.permission_center", "#pc-btn-pf-x, #pc-btn-pf-close", () => this.closeP2PFlagsDrawer());
            $r.on("click.permission_center", "#pc-p2p-flags-drawer", function (e) {
                if (e.target === this) self.closeP2PFlagsDrawer();
            });
            $r.on("change.permission_center", ".pc-pf-flag-chk", function () {
                const key = String($(this).attr("data-flag-key") || "");
                if (!key) return;
                self.state.p2pFlagDraft[key] = Boolean(this.checked);
            });
            $r.on("click.permission_center", "#pc-btn-p2p-save", function () {
                self.saveP2PFlags($(this), false);
            });
            $r.on("click.permission_center", "#pc-btn-p2p-rollback", function () {
                const $btn = $(this);
                frappe.confirm("确定将 6 个 P2P 原生单据开关全部回退至原工作台入口吗?", () => {
                    self.saveP2PFlags($btn, true);
                });
            });

            // Escape closes topmost modal/drawer
            const onKeyDown = (e) => {
                if (e.key !== "Escape") return;
                if ($r.find("#pc-picker-modal").hasClass("is-open")) {
                    this.closePickerModal();
                } else if ($r.find("#pc-person-drawer").hasClass("is-open")) {
                    this.closePersonDrawer();
                } else if ($r.find("#pc-role-if-owner-drawer").hasClass("is-open")) {
                    this.closeRoleIfOwnerDrawer();
                } else if ($r.find("#pc-p2p-flags-drawer").hasClass("is-open")) {
                    this.closeP2PFlagsDrawer();
                } else if ($r.find("#pc-sandbox-drawer").hasClass("is-open")) {
                    this.closeSandboxDrawer();
                } else if ($r.find("#pc-audit-drawer").hasClass("is-open")) {
                    this.closeAuditDrawer();
                }
            };
            if (window.AshanUI && typeof AshanUI.bindScopedListener === "function") {
                AshanUI.bindScopedListener(this.wrapper, document, "keydown", onKeyDown, "permission_center");
            } else {
                $(document).off("keydown.permission_center").on("keydown.permission_center", onKeyDown);
            }
        }

        async loadBootstrap() {
            this.state.loading = true;
            this.state.loadError = "";
            this.$root.find("#pc-error-banner").addClass("ashan-hidden");
            try {
                const res = await this.callApi(API.bootstrap, {}, "GET");
                this.applyBootstrapPayload(res);
            } catch (err) {
                const msg = getErrorMessage(err, "加载权限中心数据失败，请确认当前账号拥有系统管理员权限。");
                this.state.loadError = msg;
                this.$root.find("#pc-error-text").text(msg);
                this.$root.find("#pc-error-banner").removeClass("ashan-hidden");
            } finally {
                this.state.loading = false;
            }
        }

        applyBootstrapPayload(res) {
            this.state.companies = Array.isArray(res.companies) ? res.companies : [];
            this.state.pages = (Array.isArray(res.pages) ? res.pages : []).map((pg) => ({
                name: pg.name || pg.page_name || "",
                page_name: pg.page_name || pg.name || "",
                title: pg.title || pg.page_name || pg.name || "",
                domain: pg.domain || "其他业务",
                doctypes: Array.isArray(pg.doctypes) ? pg.doctypes : [],
                module: pg.module || "",
                full_note: pg.full_note || "",
                roles: Array.isArray(pg.roles) ? pg.roles : [],
            }));
            this.state.workspaces = Array.isArray(res.workspaces) ? res.workspaces : [];
            this.state.people = (Array.isArray(res.people) ? res.people : []).map((p) => ({
                ...p,
                person_key: personKeyOf(p),
            }));
            this.state.groups = Array.isArray(res.groups) ? res.groups : [];
            this.state.audits = Array.isArray(res.audits) ? res.audits : [];
            this.state.baselineStatus = res.baseline_status || null;
            this.state.p2pIfOwnerPolicy = res.p2p_if_owner_policy || {
                doctypes: ["Purchase Order", "Purchase Receipt", "Purchase Invoice"],
                role_map: {},
                user_map: {},
                roles: [],
            };
            this.state.p2pFlags = res.p2p_flags || {};

            const deptSet = new Set();
            this.state.people.forEach((p) => {
                const d = String(p.dept || "").trim();
                if (d && d !== "-") deptSet.add(d);
            });
            this.state.departments = Array.from(deptSet).sort();

            const validUsers = new Set(this.state.people.map((p) => p.user_id).filter(Boolean));
            Array.from(this.state.selectedUserIds).forEach((uid) => {
                if (!validUsers.has(uid)) this.state.selectedUserIds.delete(uid);
            });

            const existingKey = this.state.selectedGroupKey;
            const matched = this.state.groups.find((g) => this.groupKey(g) === existingKey);
            if (matched) {
                this.setWorkingGroup(matched);
            } else if (this.state.groups.length) {
                this.setWorkingGroup(this.state.groups[0]);
            } else {
                this.state.selectedGroupKey = "";
                this.state.workingGroup = null;
                this.state.isGroupDirty = false;
            }

            this.renderHeaderStats();
            this.renderAllViews();
        }

        groupKey(g) {
            if (!g) return "";
            return String(g.name || g.group_name || g._tempKey || "");
        }

        setWorkingGroup(groupObj) {
            this.state.selectedGroupKey = this.groupKey(groupObj);
            this.state.workingGroup = groupObj ? deepClone(groupObj) : null;
            this.state.isGroupDirty = Boolean(groupObj && groupObj._isNew);
        }

        markGroupDirty() {
            this.state.isGroupDirty = true;
            this.$root.find("#pc-gd-dirty").removeClass("ashan-hidden");
        }

        companyShort(companyName) {
            const full = String(companyName || "").trim();
            if (!full) return "";
            const found = this.state.companies.find((c) => c.name === full);
            if (found && found.abbr) return found.abbr;
            if (window.AshanUI && typeof AshanUI.formatCompanyShort === "function") {
                return AshanUI.formatCompanyShort(full).shortName;
            }
            return full;
        }

        findPerson(keyOrUserId) {
            const k = String(keyOrUserId || "");
            if (!k) return null;
            return this.state.people.find(
                (p) => personKeyOf(p) === k || p.user_id === k || p.emp_id === k
            ) || null;
        }

        getPersonGroupsFromState(person) {
            const uid = String((person && person.user_id) || "");
            if (!uid) return [];
            return this.state.groups.map((g) => {
                const mem = (g.members || []).find((m) => String(m.user_id || "") === uid);
                return mem ? { group: g, tier: mem.tier || "staff" } : null;
            }).filter(Boolean);
        }

        renderHeaderStats() {
            const groupCount = this.state.groups.length;
            const userCount = this.state.people.filter((p) => Boolean(p.has_user && p.user_id)).length;
            this.$root.find("#pc-hdr-stats").text(`${groupCount} 个权限组 · ${userCount} 名启用账号`);
            this.$root.find("#pc-audit-cnt").text(String(this.state.audits.length));
        }

        renderAllViews() {
            this.renderGroupList();
            this.renderGroupWorkspace();
            this.renderPeopleFilters();
            this.renderPeopleTable();
            if (this.$root.find("#pc-audit-drawer").hasClass("is-open")) {
                this.renderAuditList();
            }
        }

        switchMainTab(tab) {
            this.state.activeTab = tab === "people" ? "people" : "groups";
            const isGroups = this.state.activeTab === "groups";
            this.$root.find(".pc-main-tab").each(function () {
                const on = $(this).data("tab") === (isGroups ? "groups" : "people");
                $(this).toggleClass("is-active", on).attr("aria-selected", on ? "true" : "false");
            });
            this.$root.find("#pc-view-groups").toggleClass("ashan-hidden", !isGroups);
            this.$root.find("#pc-view-people").toggleClass("ashan-hidden", isGroups);
            this.$root.find("#pc-tabbar-hint").text(
                isGroups
                    ? "选择左侧权限组以维护组内成员及岗位权限矩阵"
                    : "查看员工叠加权限组并直接勾选所属公司数据范围"
            );
            if (isGroups) {
                this.renderGroupList();
                this.renderGroupWorkspace();
            } else {
                this.renderPeopleFilters();
                this.renderPeopleTable();
            }
        }

        switchGroupSub(sub) {
            this.state.groupSub = sub === "matrix" ? "matrix" : "members";
            const isMem = this.state.groupSub === "members";
            this.$root.find("#pc-sub-members").toggleClass("ashan-hidden", !isMem);
            this.$root.find("#pc-sub-matrix").toggleClass("ashan-hidden", isMem);
            this.$root.find("#pc-sub-btn-members")
                .toggleClass("active", isMem)
                .attr("aria-pressed", isMem ? "true" : "false");
            this.$root.find("#pc-sub-btn-matrix")
                .toggleClass("active", !isMem)
                .attr("aria-pressed", !isMem ? "true" : "false");
        }

        selectGroupByKey(key) {
            if (!key || key === this.state.selectedGroupKey) return;
            const target = this.state.groups.find((g) => this.groupKey(g) === key);
            if (!target) return;
            const proceed = () => {
                this.setWorkingGroup(target);
                this.renderGroupList();
                this.renderGroupWorkspace();
            };
            if (this.state.isGroupDirty) {
                frappe.confirm("当前权限组有未保存修改，是否放弃并切换至所选权限组？", proceed);
                return;
            }
            proceed();
        }

        createNewGroupDraft() {
            const proceed = () => {
                const tempKey = `__new_${Date.now()}`;
                const fresh = {
                    _isNew: true,
                    _tempKey: tempKey,
                    name: "",
                    group_name: "",
                    is_active: 1,
                    description: "",
                    allow_confidential: 0,
                    allow_confidential_staff: 0,
                    allow_confidential_manager: 0,
                    mask_stock_amount: 1,
                    manager_role_profile: "",
                    staff_role_profile: "",
                    perms: {},
                    members: [],
                };
                this.state.selectedGroupKey = tempKey;
                this.state.workingGroup = fresh;
                this.state.isGroupDirty = true;
                this.switchGroupSub("matrix");
                this.renderGroupList();
                this.renderGroupWorkspace();
                const $nameInput = this.$root.find("#pc-inp-g-name");
                if ($nameInput.length) $nameInput.trigger("focus");
            };
            if (this.state.isGroupDirty) {
                frappe.confirm("当前权限组有未保存修改，是否放弃并新建权限组？", proceed);
                return;
            }
            proceed();
        }

        renderGroupList() {
            const q = String(this.$root.find("#pc-g-search").val() || "").trim().toLowerCase();
            const $list = this.$root.find("#pc-g-list");
            const items = [...this.state.groups];
            if (this.state.workingGroup && this.state.workingGroup._isNew) {
                items.unshift(this.state.workingGroup);
            }

            const filtered = items.filter((g) => {
                if (!q) return true;
                const memNames = (g.members || []).map((m) => {
                    const p = this.findPerson(m.user_id || m.emp_id);
                    return p ? `${p.name} ${p.user_id || ""}` : `${m.name || ""} ${m.user_id || ""}`;
                }).join(" ");
                const haystack = `${g.group_name || g.name || ""} ${g.description || ""} ${memNames}`.toLowerCase();
                return haystack.includes(q);
            });

            if (!filtered.length) {
                $list.html(`<div class="pc-empty-cell">未找到匹配的权限组</div>`);
                return;
            }

            const html = filtered.map((g) => {
                const key = this.groupKey(g);
                const isSelected = key === this.state.selectedGroupKey;
                const activeGroup = isSelected && this.state.workingGroup ? this.state.workingGroup : g;
                const members = activeGroup.members || [];
                const mgrs = members.filter((m) => m.tier === "manager").length;
                const stfs = members.filter((m) => m.tier !== "manager").length;
                const perms = activeGroup.perms || {};
                const activePages = this.state.pages.filter((pg) => {
                    const p = perms[pg.page_name] || {};
                    return Number(p.staff || 0) > 0 || Number(p.manager || 0) > 0;
                }).length;
                const displayName = activeGroup.group_name || activeGroup.name || "新建权限组";
                return `
                    <button type="button" class="pc-group-item ${isSelected ? "is-selected" : ""}" data-group-key="${esc(key)}">
                        <div class="pc-group-item-main">
                            <div class="pc-group-item-name">${esc(displayName)}</div>
                            <div class="pc-group-item-meta">管理 ${mgrs} 人 · 员工 ${stfs} 人</div>
                        </div>
                        <span class="pc-group-item-pages">${activePages} 页</span>
                    </button>
                `;
            }).join("");
            $list.html(html);
        }

        renderGroupWorkspace() {
            const g = this.state.workingGroup;
            const $delBtn = this.$root.find("#pc-btn-delete-group");
            const $saveBtn = this.$root.find("#pc-btn-save-group");

            if (!g) {
                this.$root.find("#pc-gd-name").text("暂无权限组");
                this.$root.find("#pc-gd-desc").text("请点击左侧「+ 新建组」创建业务权限组。");
                this.$root.find("#pc-gd-state").text("-").attr("class", "ashan-status-badge ashan-status-gray");
                this.$root.find("#pc-gd-dirty").addClass("ashan-hidden");
                this.$root.find("#pc-sub-cnt-members").text("0");
                this.$root.find("#pc-gd-m-tbody").html(`<tr><td colspan="5" class="pc-empty-cell">请先新建或选择一个权限组</td></tr>`);
                this.$root.find("#pc-gd-p-tbody").empty();
                this.$root.find("#pc-gd-tech-map").text("");
                $delBtn.prop("disabled", true);
                $saveBtn.prop("disabled", true);
                return;
            }

            $delBtn.prop("disabled", false);
            $saveBtn.prop("disabled", false);

            const title = g.group_name || g.name || "新建权限组";
            this.$root.find("#pc-gd-name").text(title);
            this.$root.find("#pc-gd-desc").text(g.description || "暂未填写适用职责说明");

            const isActive = g.is_active === undefined || g.is_active === null ? true : Boolean(Number(g.is_active));
            this.$root.find("#pc-gd-state")
                .text(isActive ? "启用中" : "已停用")
                .attr("class", `ashan-status-badge ${isActive ? "ashan-status-green" : "ashan-status-gray"}`);

            this.$root.find("#pc-gd-dirty").toggleClass("ashan-hidden", !this.state.isGroupDirty);

            const members = g.members || [];
            this.$root.find("#pc-sub-cnt-members").text(String(members.length));

            this.renderGroupMembersRows();
            this.renderToggleCards();
            this.$root.find("#pc-inp-g-name").val(g.group_name || g.name || "");
            this.$root.find("#pc-inp-g-desc").val(g.description || "");
            this.renderMatrixRows();
            this.renderTechMap();
        }

        renderGroupMembersRows() {
            const g = this.state.workingGroup;
            const $tbody = this.$root.find("#pc-gd-m-tbody");
            const members = (g && g.members) || [];

            if (!members.length) {
                $tbody.html(`<tr><td colspan="5" class="pc-empty-cell">本组暂无成员，请点击上方「+ 添加管理成员」或「+ 添加员工成员」。</td></tr>`);
                return;
            }

            const sorted = [...members].sort((a, b) => {
                if (a.tier === b.tier) return 0;
                return a.tier === "manager" ? -1 : 1;
            });

            const rowsHtml = sorted.map((m) => {
                const uid = String(m.user_id || "");
                const p = this.findPerson(uid || m.emp_id) || {
                    emp_id: m.emp_id || "",
                    user_id: uid,
                    name: m.name || uid,
                    dept: m.dept || "系统账号",
                    post: m.post || "-",
                    scope_companies: Array.isArray(m.scope_companies) ? m.scope_companies : [],
                    direct_roles: [],
                };
                const pKey = personKeyOf(p);
                const dept = p.dept || "系统账号";
                const post = p.post || "-";

                const scopes = Array.isArray(p.scope_companies) ? p.scope_companies : [];
                let compLabel = "待设公司";
                let scopeTag = "待设";
                if (scopes.length) {
                    compLabel = scopes.map((c) => this.companyShort(c)).join(" + ");
                    scopeTag = scopes.length > 1 ? "多公司" : "单公司";
                } else if (isPersonSystemManager(p)) {
                    compLabel = "全局范围";
                    scopeTag = "系统管理员";
                }

                const others = this.getPersonGroupsFromState(p).filter(
                    (item) => this.groupKey(item.group) !== this.groupKey(g)
                );
                const othersHtml = others.length
                    ? `<div class="pc-chip-wrap">${others.map((x) => {
                        const gn = x.group.group_name || x.group.name;
                        const tl = x.tier === "manager" ? "管理岗" : "员工岗";
                        return `<span class="pc-group-chip ${x.tier === "manager" ? "is-manager" : ""}">${esc(gn)} · ${esc(tl)}</span>`;
                    }).join("")}</div>`
                    : `<span class="pc-scope-muted">仅本组</span>`;

                const isMgr = m.tier === "manager";
                return `
                    <tr>
                        <td>
                            <div class="pc-cell-primary">${esc(p.name)} <span class="pc-scope-muted">· ${esc(dept)} / ${esc(post)}</span></div>
                            <div class="pc-cell-secondary pc-mono">${esc(uid || "-")}</div>
                        </td>
                        <td>
                            <div class="ashan-tier-seg-group" role="group" aria-label="组内岗位层级">
                                <button type="button" class="ashan-tier-seg-btn ${isMgr ? "is-active is-full" : ""}" data-user-id="${esc(uid)}" data-member-tier="manager" aria-pressed="${isMgr ? "true" : "false"}">管理岗</button>
                                <button type="button" class="ashan-tier-seg-btn ${!isMgr ? "is-active is-read" : ""}" data-user-id="${esc(uid)}" data-member-tier="staff" aria-pressed="${!isMgr ? "true" : "false"}">员工岗</button>
                            </div>
                        </td>
                        <td>
                            <button type="button" class="pc-link-btn pc-btn-open-member-scope" data-person-key="${esc(pKey)}">
                                <span>${esc(compLabel)}</span>
                                <span class="pc-scope-muted"> · ${esc(scopeTag)}</span>
                            </button>
                        </td>
                        <td>${othersHtml}</td>
                        <td class="pc-col-right">
                            <button type="button" class="pc-link-btn is-danger pc-btn-del-member" data-user-id="${esc(uid)}">移出</button>
                        </td>
                    </tr>
                `;
            }).join("");

            $tbody.html(rowsHtml || `<tr><td colspan="5" class="pc-empty-cell">暂无有效成员记录</td></tr>`);
        }

        setMemberTier(uid, tier) {
            const g = this.state.workingGroup;
            if (!g || !Array.isArray(g.members) || !uid) return;
            const target = g.members.find((m) => String(m.user_id || "") === uid);
            if (!target || target.tier === tier) return;
            target.tier = tier === "manager" ? "manager" : "staff";
            this.markGroupDirty();
            this.renderGroupList();
            this.renderGroupMembersRows();
        }

        removeWorkingMember(uid) {
            const g = this.state.workingGroup;
            if (!g || !Array.isArray(g.members) || !uid) return;
            g.members = g.members.filter((m) => String(m.user_id || "") !== uid);
            this.markGroupDirty();
            this.renderGroupList();
            this.$root.find("#pc-sub-cnt-members").text(String(g.members.length));
            this.renderGroupMembersRows();
        }

        renderToggleCards() {
            const g = this.state.workingGroup;
            if (!g) return;
            const stfOn = groupAllowsConfidentialForTier(g, "staff");
            const mgrOn = groupAllowsConfidentialForTier(g, "manager");
            const maskOn = Boolean(Number(g.mask_stock_amount));

            this.$root.find("#pc-chk-conf-staff").prop("checked", stfOn);
            this.$root.find("#pc-chk-conf-mgr").prop("checked", mgrOn);
            this.$root.find("#pc-card-conf-rag").toggleClass("is-checked", stfOn || mgrOn);

            const $confBadge = this.$root.find("#pc-badge-conf-scope");
            if (stfOn && mgrOn) {
                $confBadge.text("员工与管理岗均可见").attr("class", "ashan-status-badge ashan-status-green");
            } else if (mgrOn) {
                $confBadge.text("仅管理岗可见 · 员工屏蔽").attr("class", "ashan-status-badge ashan-status-blue");
            } else if (stfOn) {
                $confBadge.text("仅员工岗可见").attr("class", "ashan-status-badge ashan-status-amber");
            } else {
                $confBadge.text("全组禁止看受限单据").attr("class", "ashan-status-badge ashan-status-gray");
            }

            this.$root.find("#pc-chk-mask-stock").prop("checked", maskOn);
            this.$root.find("#pc-card-mask-stock").toggleClass("is-checked", maskOn);
            this.$root.find("#pc-badge-mask-stock")
                .text(maskOn ? "仅看数量" : "可看单价与金额")
                .attr("class", `ashan-status-badge ${maskOn ? "ashan-status-amber" : "ashan-status-green"}`);
        }

        ensurePagePermEntry(pageName, pageMeta) {
            const g = this.state.workingGroup;
            if (!g.perms) g.perms = {};
            const cur = g.perms[pageName] || {};
            const stfFlags = resolvePairFlags(cur, "staff", pageMeta);
            const mgrFlags = resolvePairFlags(cur, "manager", pageMeta);
            const normalized = {
                staff: flagsToTierInt(stfFlags),
                manager: flagsToTierInt(mgrFlags),
                staff_flags: stfFlags,
                manager_flags: mgrFlags,
            };
            g.perms[pageName] = normalized;
            return normalized;
        }

        getPermForPage(groupObj, pageName) {
            const perms = (groupObj && groupObj.perms) || {};
            const p = perms[pageName] || {};
            const pageMeta = this.state.pages.find((pg) => pg.page_name === pageName);
            const stfFlags = resolvePairFlags(p, "staff", pageMeta);
            const mgrFlags = resolvePairFlags(p, "manager", pageMeta);
            return {
                staff: flagsToTierInt(stfFlags),
                manager: flagsToTierInt(mgrFlags),
                staff_flags: stfFlags,
                manager_flags: mgrFlags,
            };
        }

        applyPresetForPageTier(pageId, roleTier, presetKey) {
            if (!this.state.workingGroup || !pageId || (roleTier !== "staff" && roleTier !== "manager")) return;
            const pageMeta = this.state.pages.find((pg) => pg.page_name === pageId);
            const entry = this.ensurePagePermEntry(pageId, pageMeta);
            const flags = makePresetFlags(presetKey, pageMeta);
            entry[`${roleTier}_flags`] = flags;
            entry[roleTier] = flagsToTierInt(flags);
            this.markGroupDirty();
            this.renderGroupList();
            this.renderMatrixRows();
            this.renderTechMap();
        }

        syncManagerFromStaff() {
            const g = this.state.workingGroup;
            if (!g) return;
            this.state.pages.forEach((pg) => {
                const entry = this.ensurePagePermEntry(pg.page_name, pg);
                const mgr = normalizeFlagsDict(entry.staff_flags);
                if (mgr.read) {
                    mgr.export = 1;
                    mgr.print = 1;
                    mgr.delete = 1;
                    if (pg.submittable !== false) {
                        mgr.submit = 1;
                        mgr.cancel = 1;
                        mgr.amend = 1;
                    }
                    if (pg.lockable !== false) {
                        mgr.lock = 1;
                    }
                    mgr.if_owner = 0;
                }
                entry.manager_flags = mgr;
                entry.manager = flagsToTierInt(mgr);
            });
            this.markGroupDirty();
            this.renderGroupList();
            this.renderMatrixRows();
            this.renderTechMap();
        }

        computeDiffInfo(groupObj, pageObj) {
            const perm = this.getPermForPage(groupObj, pageObj.page_name);
            const s = perm.staff_flags;
            const m = perm.manager_flags;
            const mgrMore = [];
            const stfMore = [];
            ALL_FLAG_KEYS.forEach((k) => {
                if ((k === "submit" || k === "cancel" || k === "amend") && pageObj.submittable === false) return;
                if (k === "lock" && pageObj.lockable === false) return;
                const sv = Number(s[k] || 0);
                const mv = Number(m[k] || 0);
                if (k === "if_owner") {
                    if (sv === 1 && mv === 0) mgrMore.push("全司范围");
                    if (sv === 0 && mv === 1) stfMore.push("全司范围");
                    return;
                }
                if (mv > sv) mgrMore.push(FLAG_LABEL_SHORT[k] || k);
                if (sv > mv) stfMore.push(FLAG_LABEL_SHORT[k] || k);
            });

            if (!mgrMore.length && !stfMore.length) {
                const preset = matchesPreset(s, pageObj);
                if (pageObj.page_name === "stock-ledger-workbench" && Number(groupObj.mask_stock_amount) && s.read) {
                    return { text: "同级: 仅看数量, 单价金额已脱敏", tone: "is-warn" };
                }
                const sameMap = {
                    none: "均禁止进入",
                    read: "均为仅查看",
                    draft: "均为仅存草稿",
                    submit: "均为制单过账",
                    full: "均为全权",
                    custom: "两岗明细一致",
                };
                return { text: sameMap[preset] || "两岗一致", tone: "is-muted" };
            }
            if (stfMore.length && !mgrMore.length) {
                return {
                    text: `员工岗多出: ${stfMore.slice(0, 4).join("、")}${stfMore.length > 4 ? " 等" : ""}`,
                    tone: "is-warn",
                };
            }
            if (stfMore.length && mgrMore.length) {
                return { text: `交叉差异: 管理+${mgrMore.length} / 员工+${stfMore.length}`, tone: "is-warn" };
            }
            return {
                text: `管理岗多出: ${mgrMore.slice(0, 4).join("、")}${mgrMore.length > 4 ? ` 等${mgrMore.length}项` : ""}`,
                tone: "is-primary",
            };
        }

        renderPresetGroupHtml(pageObj, roleTier, flags) {
            const current = matchesPreset(flags, pageObj);
            const btns = PRESET_DEFS.map((d) => {
                const active = current === d.key;
                return `<button type="button" class="pc-preset-btn ${active ? d.cls : ""}" data-page-id="${esc(pageObj.page_name)}" data-role-tier="${esc(roleTier)}" data-matrix-preset="${esc(d.key)}" aria-pressed="${active ? "true" : "false"}">${esc(d.label)}</button>`;
            }).join("");
            const customTag = current === "custom" ? `<span class="pc-preset-badge">已微调</span>` : "";
            return `<div class="pc-preset-wrap"><div class="pc-preset-group" role="group" aria-label="${esc(pageObj.page_name)} ${roleTier === "manager" ? "管理岗" : "员工岗"}">${btns}</div>${customTag}</div>`;
        }

        renderCapabilityChipsHtml(pageObj, roleTier, flags) {
            const s = summarizeTierCapabilities(flags, pageObj);
            return `
                <div class="pc-cap-chip-row">
                    <button type="button" class="pc-cap-chip ${s.hasExport ? "is-export-on" : (s.hasAny ? "is-on" : "")}" data-expand-focus="${esc(pageObj.page_name)}:${esc(roleTier)}:view">
                        <span class="pc-cap-dot"></span>
                        <span>${esc(s.viewText)} · <strong>${esc(s.exportText)}</strong></span>
                    </button>
                    <button type="button" class="pc-cap-chip ${s.hasEdit ? "is-on" : ""}" data-expand-focus="${esc(pageObj.page_name)}:${esc(roleTier)}:edit">
                        <span class="pc-cap-dot"></span>
                        <span>${esc(s.editText)}</span>
                    </button>
                    <button type="button" class="pc-cap-chip ${s.hasAdmin ? "is-danger-on" : ""}" data-expand-focus="${esc(pageObj.page_name)}:${esc(roleTier)}:admin">
                        <span class="pc-cap-dot"></span>
                        <span>${esc(s.adminText)}</span>
                    </button>
                    ${s.ifOwner ? `
                        <button type="button" class="pc-cap-chip is-owner-on" data-expand-focus="${esc(pageObj.page_name)}:${esc(roleTier)}:scope">
                            <span class="pc-cap-dot"></span>
                            <span>仅本人</span>
                        </button>
                    ` : ""}
                </div>
            `;
        }

        computeDocTypeUnionForGroupTier(groupObj, roleTier, doctypesList) {
            return (doctypesList || []).map((dt) => {
                const union = emptyFlags();
                const sourcePages = [];
                this.state.pages.forEach((other) => {
                    if (!Array.isArray(other.doctypes) || !other.doctypes.includes(dt)) return;
                    const p = this.getPermForPage(groupObj, other.page_name);
                    const f = roleTier === "manager" ? p.manager_flags : p.staff_flags;
                    if (f.read) sourcePages.push(other.title || other.page_name);
                    ALL_FLAG_KEYS.forEach((k) => {
                        if (k !== "if_owner" && f[k]) union[k] = 1;
                    });
                });
                const granted = ["read", "create", "write", "submit", "export", "print", "delete", "cancel", "amend"]
                    .filter((k) => union[k])
                    .map((k) => FLAG_LABEL_SHORT[k] || k);
                return {
                    dt: dt,
                    sources: sourcePages,
                    summary: granted.length ? granted.join(" · ") : "无访问权, 不生成 Custom DocPerm",
                };
            });
        }

        renderExpandedDrawerHtml(groupObj, pageObj, perm) {
            const viewMode = this.state.matrixViewMode || "staff";
            const editTier = viewMode === "compare"
                ? (this.state.expandedTierTab[pageObj.page_name] || "staff")
                : viewMode;
            const flags = editTier === "manager" ? perm.manager_flags : perm.staff_flags;
            const tierTitle = editTier === "manager" ? "管理岗" : "员工/操作岗";
            const dts = Array.isArray(pageObj.doctypes) ? pageObj.doctypes : [];
            const unionRows = this.computeDocTypeUnionForGroupTier(groupObj, editTier, dts);

            const groupCards = FLAG_GROUPS.map((fg) => {
                const cards = fg.flags.map((fl) => {
                    const applicable = isFlagApplicable(fl, pageObj);
                    const checked = applicable && Boolean(flags[fl.key]);
                    return `
                        <label class="pc-switch-card ${applicable ? "" : "is-disabled"}">
                            <input type="checkbox" ${checked ? "checked" : ""} ${applicable ? "" : "disabled"} data-flag-page="${esc(pageObj.page_name)}" data-flag-tier="${esc(editTier)}" data-flag-key="${esc(fl.key)}" />
                            <div>
                                <div class="pc-switch-label-row">
                                    <span class="pc-switch-title">${esc(fl.label)}</span>
                                    <span class="pc-switch-code pc-mono">${esc(fl.code)}</span>
                                </div>
                                <div class="pc-switch-hint">${esc(applicable ? fl.hint : "该工作台主单据不支持此动作")}</div>
                            </div>
                        </label>
                    `;
                }).join("");

                return `
                    <div class="pc-flag-group-card">
                        <div class="pc-flag-group-head">
                            <span class="pc-switch-title">${esc(fg.title)}</span>
                            <span class="pc-scope-muted">${esc(fg.desc)}</span>
                        </div>
                        <div class="pc-flag-group-grid">${cards}</div>
                    </div>
                `;
            }).join("");

            const compareTierSwitcher = viewMode === "compare"
                ? `
                    <div class="ashan-segmented-control" role="group" aria-label="切换编辑岗位">
                        <button type="button" class="ashan-segment-btn ${editTier === "staff" ? "active" : ""}" data-drawer-tier-page="${esc(pageObj.page_name)}" data-drawer-tier="staff">员工岗</button>
                        <button type="button" class="ashan-segment-btn ${editTier === "manager" ? "active" : ""}" data-drawer-tier-page="${esc(pageObj.page_name)}" data-drawer-tier="manager">管理岗</button>
                    </div>
                `
                : "";

            const unionGrid = unionRows.length
                ? `<div class="pc-union-grid">${unionRows.map((u) => `
                    <div class="pc-union-card">
                        <div class="pc-cell-primary pc-mono">${esc(u.dt)}</div>
                        <div class="pc-union-caps">${esc(u.summary)}</div>
                        <div class="pc-scope-muted">授权来源页: ${esc(u.sources.length ? u.sources.join("、") : "无")}</div>
                    </div>
                `).join("")}</div>`
                : `<div class="pc-scope-muted">该页面为工作台聚合页面, 不直接写入独立单据 Custom DocPerm</div>`;

            return `
                <div class="pc-detail-panel">
                    <div class="pc-detail-head">
                        <div class="pc-detail-title-wrap">
                            <span class="pc-cell-primary">${esc(pageObj.title || pageObj.page_name)} · 14 项原生细粒度配置</span>
                            <span class="ashan-status-badge ashan-status-blue">正在编辑: ${esc(tierTitle)}</span>
                            ${compareTierSwitcher}
                        </div>
                        <div class="pc-btn-row">
                            <button type="button" class="pc-link-btn" data-quick-toggle-export="${esc(pageObj.page_name)}:${esc(editTier)}">${flags.export ? "一键关闭导出" : "一键仅开导出"}</button>
                            <button type="button" class="pc-link-btn" data-toggle-expand="${esc(pageObj.page_name)}">收起明细</button>
                        </div>
                    </div>
                    <div class="pc-detail-grid">${groupCards}</div>
                    <div class="pc-union-box">
                        <div class="pc-cell-primary">工作台与底层 Custom DocPerm 联动预览 · ${esc(tierTitle)}</div>
                        <div class="pc-scope-muted">工作台按钮与后端接口按上方 14 项独立拦截, 关联原生 DocType 取同岗位各页面并集同步写入 Custom DocPerm。</div>
                        ${unionGrid}
                    </div>
                </div>
            `;
        }

        renderMatrixRows() {
            const g = this.state.workingGroup;
            const $thead = this.$root.find("#pc-gd-p-thead");
            const $tbody = this.$root.find("#pc-gd-p-tbody");
            const $domSel = this.$root.find("#pc-m-domain");
            if (!g) {
                $tbody.empty();
                return;
            }

            if ($domSel.find("option").length <= 1 && this.state.pages.length) {
                const domains = Array.from(new Set(this.state.pages.map((p) => p.domain).filter(Boolean)));
                $domSel.html(`<option value="">全部业务域</option>` + domains.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`).join(""));
                if (this.state.matrixDomainFilter) $domSel.val(this.state.matrixDomainFilter);
            }

            const viewMode = this.state.matrixViewMode || "staff";
            this.$root.find("[data-matrix-view]").each((_, el) => {
                const mv = String($(el).attr("data-matrix-view") || "");
                const isAct = mv === viewMode;
                $(el).toggleClass("active", isAct).attr("aria-pressed", isAct ? "true" : "false");
            });

            if (viewMode === "compare") {
                $thead.html(`
                    <tr>
                        <th class="pc-col-page">工作台与联动单据</th>
                        <th class="pc-col-cmp-caps">员工/操作岗能力摘要</th>
                        <th class="pc-col-cmp-caps">管理岗能力摘要</th>
                        <th class="pc-col-diff">双岗差异提示</th>
                        <th class="pc-col-ops">明细</th>
                    </tr>
                `);
            } else {
                const tierLabel = viewMode === "manager" ? "管理岗" : "员工/操作岗";
                $thead.html(`
                    <tr>
                        <th class="pc-col-page">工作台与联动单据</th>
                        <th class="pc-col-preset">${esc(tierLabel)}快捷预设 · 均不捆绑导出</th>
                        <th class="pc-col-caps">4 大能力实时状态 · 点击芯片展开精调</th>
                        <th class="pc-col-diff">双岗差异提示</th>
                        <th class="pc-col-ops">明细</th>
                    </tr>
                `);
            }

            const q = String(this.state.matrixSearch || "").trim().toLowerCase();
            const domFilter = String(this.state.matrixDomainFilter || "");

            const rows = this.state.pages.filter((pg) => {
                if (domFilter && pg.domain !== domFilter) return false;
                if (q) {
                    const dts = Array.isArray(pg.doctypes) ? pg.doctypes.join(" ") : "";
                    const hay = `${pg.title || ""} ${pg.page_name || ""} ${pg.domain || ""} ${dts}`.toLowerCase();
                    if (!hay.includes(q)) return false;
                }
                const p = this.getPermForPage(g, pg.page_name);
                if (this.state.onlyEnabledPages && p.staff === 0 && p.manager === 0) return false;
                if (this.state.onlyDiffPages) {
                    const diff = this.computeDiffInfo(g, pg);
                    if (diff.tone === "is-muted") return false;
                }
                return true;
            });

            if (!rows.length) {
                $tbody.html(`<tr><td colspan="5" class="pc-empty-cell">当前筛选条件下暂无匹配工作台页面</td></tr>`);
                this.renderMatrixUnionFooter(g);
                return;
            }

            const htmlParts = [];
            rows.forEach((pg) => {
                const perm = this.getPermForPage(g, pg.page_name);
                const diff = this.computeDiffInfo(g, pg);
                const isExp = this.state.expandedPages.has(pg.page_name);
                const dtsText = Array.isArray(pg.doctypes) && pg.doctypes.length ? pg.doctypes.join(", ") : "无直接主单据";
                const pageCell = `
                    <div class="pc-cell-primary">${esc(pg.title || pg.page_name)}</div>
                    <div class="pc-cell-secondary">${esc(pg.domain || "其他业务")} · <span class="pc-mono">${esc(pg.page_name)}</span></div>
                    <div class="pc-cell-secondary">联动: <span class="pc-mono">${esc(dtsText)}</span></div>
                `;

                if (viewMode === "compare") {
                    const stfPreset = matchesPreset(perm.staff_flags, pg);
                    const mgrPreset = matchesPreset(perm.manager_flags, pg);
                    htmlParts.push(`
                        <tr class="${isExp ? "pc-row-expanded" : ""}">
                            <td>${pageCell}</td>
                            <td>
                                <div class="pc-cmp-preset-line">预设: ${esc(PRESET_LABEL_MAP[stfPreset] || "自定义")}</div>
                                ${this.renderCapabilityChipsHtml(pg, "staff", perm.staff_flags)}
                            </td>
                            <td>
                                <div class="pc-cmp-preset-line">预设: ${esc(PRESET_LABEL_MAP[mgrPreset] || "自定义")}</div>
                                ${this.renderCapabilityChipsHtml(pg, "manager", perm.manager_flags)}
                            </td>
                            <td><div class="pc-diff-note ${diff.tone}">${esc(diff.text)}</div></td>
                            <td class="pc-col-right">
                                <button type="button" class="pc-link-btn" data-toggle-expand="${esc(pg.page_name)}">${isExp ? "收起" : "精调14项"}</button>
                            </td>
                        </tr>
                    `);
                } else {
                    const flags = viewMode === "manager" ? perm.manager_flags : perm.staff_flags;
                    htmlParts.push(`
                        <tr class="${isExp ? "pc-row-expanded" : ""}">
                            <td>${pageCell}</td>
                            <td>${this.renderPresetGroupHtml(pg, viewMode, flags)}</td>
                            <td>${this.renderCapabilityChipsHtml(pg, viewMode, flags)}</td>
                            <td><div class="pc-diff-note ${diff.tone}">${esc(diff.text)}</div></td>
                            <td class="pc-col-right">
                                <button type="button" class="pc-link-btn" data-toggle-expand="${esc(pg.page_name)}">${isExp ? "收起" : "精调14项"}</button>
                            </td>
                        </tr>
                    `);
                }

                if (isExp) {
                    htmlParts.push(`
                        <tr class="pc-detail-row">
                            <td colspan="5">${this.renderExpandedDrawerHtml(g, pg, perm)}</td>
                        </tr>
                    `);
                }
            });

            $tbody.html(htmlParts.join(""));
            this.renderMatrixUnionFooter(g);
        }

        renderMatrixUnionFooter(g) {
            const $cnt = this.$root.find("#pc-matrix-summary-counts");
            const $grid = this.$root.find("#pc-docperm-union-preview");
            if (!$cnt.length || !$grid.length) return;

            let stfOn = 0;
            let mgrOn = 0;
            let stfExp = 0;
            this.state.pages.forEach((pg) => {
                const perm = this.getPermForPage(g, pg.page_name);
                if (perm.staff_flags.read) stfOn += 1;
                if (perm.manager_flags.read) mgrOn += 1;
                if (perm.staff_flags.export) stfExp += 1;
            });
            $cnt.text(`员工岗 ${stfOn}/${this.state.pages.length} 页 · 可导出 ${stfExp} 页 ｜ 管理岗 ${mgrOn}/${this.state.pages.length} 页`);

            const targetTier = this.state.matrixViewMode === "manager" ? "manager" : "staff";
            const tierLabel = targetTier === "manager" ? "管理岗" : "员工岗";
            const keyDoctypes = ["Material Request", "Purchase Order", "Purchase Invoice"];
            const cards = this.computeDocTypeUnionForGroupTier(g, targetTier, keyDoctypes);
            $grid.html(cards.map((c) => `
                <div class="pc-union-card">
                    <div class="pc-policy-card-head">
                        <span class="pc-cell-primary pc-mono">${esc(c.dt)}</span>
                        <span class="pc-scope-muted">${esc(tierLabel)}</span>
                    </div>
                    <div class="pc-union-caps">${esc(c.summary)}</div>
                    <div class="pc-scope-muted">来源页: ${esc(c.sources.length ? c.sources.join("、") : "无")}</div>
                </div>
            `).join(""));
        }

        renderTechMap() {
            const g = this.state.workingGroup;
            const $pre = this.$root.find("#pc-gd-tech-map");
            if (!g) {
                $pre.text("");
                return;
            }
            const gName = g.group_name || g.name || "新建权限组";
            const mgrProfile = g.manager_role_profile || `${gName}-管理`;
            const stfProfile = g.staff_role_profile || `${gName}-员工`;
            const enabledPages = this.state.pages.filter((pg) => {
                const p = this.getPermForPage(g, pg.page_name);
                return p.staff > 0 || p.manager > 0;
            }).map((pg) => pg.page_name);

            const wsNames = this.state.workspaces.map((ws) => {
                if (typeof ws === "string") return ws;
                return ws.title || ws.name || "";
            }).filter(Boolean);

            const stfConf = groupAllowsConfidentialForTier(g, "staff") ? "是" : "否";
            const mgrConf = groupAllowsConfidentialForTier(g, "manager") ? "是" : "否";
            const lines = [
                `管理岗 Role Profile: ${mgrProfile}`,
                `员工岗 Role Profile: ${stfProfile}`,
                `高权限受限单据可见: 员工岗 ${stfConf} / 管理岗 ${mgrConf}`,
                `库存台账脱敏策略: ${Number(g.mask_stock_amount) ? "仅看数量" : "显示单价与金额"}`,
                `已授权页面总数: ${enabledPages.length} 页`,
                enabledPages.length ? `授权页面列表: ${enabledPages.join(", ")}` : "授权页面列表: 无",
                wsNames.length ? `系统工作区目录: ${wsNames.join(", ")}` : "",
            ].filter(Boolean);
            $pre.text(lines.join("\n"));
        }

        async saveWorkingGroup($btn) {
            const g = this.state.workingGroup;
            if (!g) return;
            const groupName = String(g.group_name || g.name || "").trim();
            if (!groupName) {
                frappe.show_alert({ message: "请填写权限组名称后再保存。", indicator: "orange" });
                this.switchGroupSub("matrix");
                this.$root.find("#pc-inp-g-name").trigger("focus");
                return;
            }

            const stfConf = Boolean(Number(g.allow_confidential_staff !== undefined ? g.allow_confidential_staff : g.allow_confidential));
            const mgrConf = Boolean(Number(g.allow_confidential_manager !== undefined ? g.allow_confidential_manager : g.allow_confidential));
            const payload = {
                name: g.name || "",
                group_name: groupName,
                is_active: g.is_active === undefined ? 1 : Number(Boolean(Number(g.is_active))),
                description: String(g.description || "").trim(),
                allow_confidential: (stfConf || mgrConf) ? 1 : 0,
                allow_confidential_staff: stfConf ? 1 : 0,
                allow_confidential_manager: mgrConf ? 1 : 0,
                mask_stock_amount: Number(Boolean(Number(g.mask_stock_amount))),
                perms: g.perms || {},
                members: (g.members || []).map((m) => ({
                    user_id: m.user_id || "",
                    tier: m.tier === "manager" ? "manager" : "staff",
                })),
            };

            const res = await AshanUI.runActionWithLock(
                $btn,
                () => this.callApi(API.saveGroup, { group_data: payload }, "POST"),
                { errorMessage: "保存权限组失败，请检查输入或权限配置。" }
            );
            if (!res) return;

            if (Array.isArray(res.groups)) this.state.groups = res.groups;
            if (Array.isArray(res.people)) {
                this.state.people = res.people.map((p) => ({ ...p, person_key: personKeyOf(p) }));
            }
            if (Array.isArray(res.audits)) this.state.audits = res.audits;
            if (res.baseline_status) this.state.baselineStatus = res.baseline_status;

            const savedGroup = res.group || this.state.groups.find((x) => (x.group_name || x.name) === groupName);
            if (savedGroup) {
                this.setWorkingGroup(savedGroup);
            } else {
                this.state.isGroupDirty = false;
            }

            this.renderHeaderStats();
            this.renderAllViews();

            const latestAudit = this.state.audits[0];
            const autoScoped = (latestAudit && latestAudit.details && Array.isArray(latestAudit.details.auto_scoped))
                ? latestAudit.details.auto_scoped
                : [];
            const note = autoScoped.length
                ? `已保存权限组「${groupName}」，并自动初始化 ${autoScoped.length} 名成员的单公司默认范围。`
                : `已保存权限组「${groupName}」。`;
            frappe.show_alert({ message: esc(note), indicator: "green" });
        }

        deleteWorkingGroup($btn) {
            const g = this.state.workingGroup;
            if (!g) return;
            if (g._isNew || !g.name) {
                this.state.isGroupDirty = false;
                if (this.state.groups.length) {
                    this.setWorkingGroup(this.state.groups[0]);
                } else {
                    this.state.selectedGroupKey = "";
                    this.state.workingGroup = null;
                }
                this.renderGroupList();
                this.renderGroupWorkspace();
                return;
            }

            const label = g.group_name || g.name;
            frappe.confirm(
                `确定删除权限组「${esc(label)}」吗？删除后将解绑相关人员角色配置与页面授权。`,
                async () => {
                    const res = await AshanUI.runActionWithLock(
                        $btn,
                        () => this.callApi(API.deleteGroup, { group_name: g.name }, "POST"),
                        { errorMessage: "删除权限组失败" }
                    );
                    if (!res) return;
                    if (Array.isArray(res.groups)) this.state.groups = res.groups;
                    if (Array.isArray(res.people)) {
                        this.state.people = res.people.map((p) => ({ ...p, person_key: personKeyOf(p) }));
                    }
                    if (Array.isArray(res.audits)) this.state.audits = res.audits;
                    if (res.baseline_status) this.state.baselineStatus = res.baseline_status;
                    this.state.selectedGroupKey = "";
                    if (this.state.groups.length) {
                        this.setWorkingGroup(this.state.groups[0]);
                    } else {
                        this.state.workingGroup = null;
                        this.state.isGroupDirty = false;
                    }
                    this.renderHeaderStats();
                    this.renderAllViews();
                    frappe.show_alert({ message: esc(`已删除权限组「${label}」。`), indicator: "green" });
                }
            );
        }

        // --- Roster Picker Modal ---
        openPickerModal(tier) {
            if (!this.state.workingGroup) {
                frappe.show_alert({ message: "请先选择或创建一个权限组。", indicator: "orange" });
                return;
            }
            this.state.pickerTier = tier === "manager" ? "manager" : "staff";
            this.state.pickerSel.clear();
            this.$root.find("#pc-pk-title").text(
                this.state.pickerTier === "manager" ? "添加管理岗成员" : "添加员工岗成员"
            );
            this.$root.find("#pc-pk-q").val("");
            this.$root.find("#pc-pk-all").prop("checked", false);

            const deptOpts = [`<option value="">全部部门</option>`].concat(
                this.state.departments.map((d) => `<option value="${esc(d)}">${esc(d)}</option>`)
            );
            this.$root.find("#pc-pk-dept").html(deptOpts.join(""));

            const compOpts = [`<option value="">全部所属公司</option>`].concat(
                this.state.companies.map((c) => `<option value="${esc(c.name)}">${esc(c.abbr || c.name)}</option>`)
            );
            this.$root.find("#pc-pk-comp").html(compOpts.join(""));

            this.renderPickerRows();
            this.$root.find("#pc-picker-modal").addClass("is-open").attr("aria-hidden", "false");
        }

        closePickerModal() {
            this.$root.find("#pc-picker-modal").removeClass("is-open").attr("aria-hidden", "true");
        }

        renderPickerRows() {
            const g = this.state.workingGroup;
            const q = String(this.$root.find("#pc-pk-q").val() || "").trim().toLowerCase();
            const deptFilter = String(this.$root.find("#pc-pk-dept").val() || "");
            const compFilter = String(this.$root.find("#pc-pk-comp").val() || "");

            const existingUsers = new Set(
                ((g && g.members) || []).map((m) => String(m.user_id || "")).filter(Boolean)
            );

            const filtered = this.state.people.filter((p) => {
                const dept = String(p.dept || "-");
                if (deptFilter && dept !== deptFilter) return false;
                if (compFilter && (p.hr_company || "") !== compFilter) return false;
                if (!q) return true;
                const haystack = `${p.name || ""} ${p.emp_id || ""} ${dept} ${p.post || ""} ${p.user_id || ""} ${p.hr_company || ""}`.toLowerCase();
                return haystack.includes(q);
            });

            const $tbody = this.$root.find("#pc-pk-tbody");
            if (!filtered.length) {
                $tbody.html(`<tr><td colspan="6" class="pc-empty-cell">没有符合筛选条件的员工或账号</td></tr>`);
                this.updatePickerFooter();
                return;
            }

            const html = filtered.map((p) => {
                const pKey = personKeyOf(p);
                const noAccount = !(p.has_user && p.user_id);
                const inGroup = Boolean(p.user_id && existingUsers.has(p.user_id));
                const disabled = noAccount || inGroup;
                const checked = !disabled && this.state.pickerSel.has(pKey);
                const dept = p.dept || "系统账号";
                const post = p.post || "-";
                const compDisp = p.hr_company ? this.companyShort(p.hr_company) : "待设公司";
                const statusBadge = inGroup
                    ? `<span class="ashan-status-badge ashan-status-gray">已在组内</span>`
                    : (noAccount
                        ? `<span class="ashan-status-badge ashan-status-amber">无登录账号</span>`
                        : `<span class="ashan-status-badge ashan-status-green">可添加</span>`);

                return `
                    <tr class="${disabled ? "pc-row-disabled" : ""}">
                        <td class="pc-col-check">
                            <input type="checkbox" class="pc-pk-row-chk" data-person-key="${esc(pKey)}" ${checked ? "checked" : ""} ${disabled ? "disabled" : ""} aria-label="选择 ${esc(p.name)}" />
                        </td>
                        <td>
                            <div class="pc-cell-primary">${esc(p.name)}</div>
                            <div class="pc-cell-secondary pc-mono">${esc(p.emp_id || "-")}</div>
                        </td>
                        <td>${esc(dept)} / ${esc(post)}</td>
                        <td>${esc(compDisp)}</td>
                        <td class="pc-mono">${esc(p.user_id || "-")}</td>
                        <td>${statusBadge}</td>
                    </tr>
                `;
            }).join("");

            $tbody.html(html);
            this.updatePickerFooter();
        }

        updatePickerFooter() {
            const count = this.state.pickerSel.size;
            this.$root.find("#pc-pk-hint").text(`已选 ${count} 人`);
            this.$root.find("#pc-btn-pk-ok").prop("disabled", count === 0);
        }

        confirmPickerAdd() {
            const g = this.state.workingGroup;
            if (!g) return;
            if (!Array.isArray(g.members)) g.members = [];
            let added = 0;

            this.state.pickerSel.forEach((pKey) => {
                const p = this.findPerson(pKey);
                if (!p || !(p.has_user && p.user_id)) return;
                const already = g.members.some((m) => String(m.user_id || "") === p.user_id);
                if (already) return;
                g.members.push({
                    emp_id: p.emp_id || "",
                    user_id: p.user_id,
                    tier: this.state.pickerTier,
                    name: p.name || p.user_id,
                    dept: p.dept || "-",
                    post: p.post || "-",
                    hr_company: p.hr_company || "",
                    scope_companies: Array.isArray(p.scope_companies) ? [...p.scope_companies] : [],
                });
                added += 1;
            });

            this.closePickerModal();
            if (added > 0) {
                this.markGroupDirty();
                this.switchGroupSub("members");
                this.renderGroupList();
                this.renderGroupWorkspace();
                frappe.show_alert({
                    message: esc(`已将 ${added} 名成员加入本组草稿，请点击「保存本组」生效。`),
                    indicator: "blue",
                });
            }
        }

        // --- View 2: People & Company Scope ---
        renderPeopleFilters() {
            const $grpFilter = this.$root.find("#pc-p-filter-grp");
            const curFilter = String($grpFilter.val() || "");
            const grpFilterOpts = [
                `<option value="">全部权限组</option>`,
                `<option value="__none">未分配权限组</option>`,
            ].concat(
                this.state.groups.map((g) => {
                    const gn = g.group_name || g.name;
                    return `<option value="${esc(g.name)}">${esc(gn)}</option>`;
                })
            );
            $grpFilter.html(grpFilterOpts.join(""));
            if (curFilter) $grpFilter.val(curFilter);

            const $batchGrp = this.$root.find("#pc-p-batch-grp");
            const curBatch = String($batchGrp.val() || "");
            if (!this.state.groups.length) {
                $batchGrp.html(`<option value="">暂无可用权限组</option>`);
            } else {
                $batchGrp.html(
                    this.state.groups.map((g) => {
                        const gn = g.group_name || g.name;
                        return `<option value="${esc(g.name)}">${esc(gn)}</option>`;
                    }).join("")
                );
                if (curBatch && this.state.groups.some((g) => g.name === curBatch)) {
                    $batchGrp.val(curBatch);
                }
            }
        }

        getUserEffectivePages(person) {
            if (person && typeof person.effective_page_count === "number") {
                return person.effective_page_count;
            }
            if (isPersonSystemManager(person)) {
                return this.state.pages.length;
            }
            const personGroups = this.getPersonGroupsFromState(person);
            let count = 0;
            this.state.pages.forEach((pg) => {
                let best = 0;
                personGroups.forEach(({ group, tier }) => {
                    const perm = this.getPermForPage(group, pg.page_name);
                    const lvl = tier === "manager" ? perm.manager : perm.staff;
                    if (lvl > best) best = lvl;
                });
                if (best > 0) count += 1;
            });
            return count;
        }

        renderPeopleTable() {
            const q = String(this.$root.find("#pc-p-search").val() || "").trim().toLowerCase();
            const grpFilter = String(this.$root.find("#pc-p-filter-grp").val() || "");
            const compFilter = String(this.$root.find("#pc-p-filter-comp").val() || "");

            const filtered = this.state.people.filter((p) => {
                const pgs = this.getPersonGroupsFromState(p);
                const scopes = Array.isArray(p.scope_companies) ? p.scope_companies : [];
                const sysMgr = isPersonSystemManager(p);
                if (grpFilter === "__none" && pgs.length > 0) return false;
                if (grpFilter && grpFilter !== "__none" && !pgs.some((x) => x.group.name === grpFilter)) {
                    return false;
                }
                if (compFilter === "single" && scopes.length !== 1) return false;
                if (compFilter === "multi" && scopes.length <= 1) return false;
                if (compFilter === "pending" && (scopes.length > 0 || sysMgr)) return false;
                if (!q) return true;
                const grpText = pgs.map((x) => x.group.group_name || x.group.name).join(" ");
                const haystack = `${p.name || ""} ${p.emp_id || ""} ${p.dept || "系统账号"} ${p.post || ""} ${p.user_id || ""} ${grpText}`.toLowerCase();
                return haystack.includes(q);
            });

            const $tbody = this.$root.find("#pc-p-tbody");
            if (!filtered.length) {
                $tbody.html(`<tr><td colspan="7" class="pc-empty-cell">没有匹配的员工或系统账号</td></tr>`);
                this.updateBatchButtonState();
                return;
            }

            const html = filtered.map((p) => {
                const pKey = personKeyOf(p);
                const uid = String(p.user_id || "");
                const hasAccount = Boolean(p.has_user && uid);
                const checked = hasAccount && this.state.selectedUserIds.has(uid);
                const pgs = this.getPersonGroupsFromState(p);
                const scopes = Array.isArray(p.scope_companies) ? p.scope_companies : [];
                const sysMgr = isPersonSystemManager(p);

                const dept = p.dept || "系统账号";
                const post = p.post || "-";

                let groupsHtml = "";
                if (pgs.length) {
                    const chips = pgs.map((x) => {
                        const gn = x.group.group_name || x.group.name;
                        const tl = x.tier === "manager" ? "管理岗" : "员工岗";
                        return `<span class="pc-group-chip ${x.tier === "manager" ? "is-manager" : ""}">${esc(gn)} · ${esc(tl)}</span>`;
                    });
                    if (sysMgr) {
                        chips.unshift(`<span class="pc-group-chip is-manager">系统管理员</span>`);
                    }
                    groupsHtml = `<div class="pc-chip-wrap">${chips.join("")}</div>`;
                } else if (sysMgr) {
                    groupsHtml = `<div class="pc-chip-wrap"><span class="pc-group-chip is-manager">系统管理员</span></div>`;
                } else {
                    groupsHtml = `<span class="pc-scope-muted">未分配权限组</span>`;
                }

                let scopeHtml = `<span class="pc-scope-pending">待设公司</span>`;
                if (scopes.length) {
                    const names = scopes.map((c) => this.companyShort(c)).join(" + ");
                    const modeLabel = scopes.length > 1 ? "多公司" : "单公司";
                    scopeHtml = `<span>${esc(names)}</span> <span class="pc-scope-muted">· ${esc(modeLabel)}</span>`;
                } else if (sysMgr) {
                    scopeHtml = `<span class="pc-cell-primary">全局范围</span>`;
                }

                const effPages = this.getUserEffectivePages(p);
                const effText = sysMgr ? `全部 ${effPages} 页` : `${effPages} 页`;
                const ownerDts = Array.isArray(p.p2p_if_owner_doctypes) ? p.p2p_if_owner_doctypes : [];
                const ownerShort = ownerDts.map((dt) => {
                    const hit = P2P_IF_OWNER_DOCTYPES.find((d) => d.doctype === dt);
                    return hit ? hit.shortLabel : dt;
                });
                const ownerHintHtml = ownerShort.length
                    ? `<div class="pc-cell-secondary">仅看本人: ${esc(ownerShort.join("/"))}</div>`
                    : "";

                return `
                    <tr class="pc-person-row ${hasAccount ? "pc-row-clickable" : "pc-row-disabled"}" data-person-key="${esc(pKey)}">
                        <td class="pc-col-check">
                            <input type="checkbox" class="pc-p-row-chk" data-user-id="${esc(uid)}" ${checked ? "checked" : ""} ${hasAccount ? "" : "disabled"} aria-label="选择 ${esc(p.name)}" />
                        </td>
                        <td>
                            <div class="pc-cell-primary">${esc(p.name)} <span class="pc-scope-muted">· ${esc(dept)} / ${esc(post)}</span></div>
                            <div class="pc-cell-secondary pc-mono">${esc(p.emp_id || "-")}</div>
                        </td>
                        <td class="pc-mono">${esc(uid || "无登录账号")}</td>
                        <td>${groupsHtml}</td>
                        <td>${scopeHtml}</td>
                        <td class="pc-tabular">
                            <div>${esc(effText)}</div>
                            ${ownerHintHtml}
                        </td>
                        <td class="pc-col-right">
                            <button type="button" class="pc-link-btn pc-btn-edit-person" data-person-key="${esc(pKey)}" ${hasAccount ? "" : "disabled"}>配置</button>
                        </td>
                    </tr>
                `;
            }).join("");

            $tbody.html(html);
            this.$root.find("#pc-p-chk-all").prop("checked", false);
            this.updateBatchButtonState();
        }

        updateBatchButtonState() {
            const count = this.state.selectedUserIds.size;
            const grp = String(this.$root.find("#pc-p-batch-grp").val() || "");
            this.$root.find("#pc-p-sel-hint").text(`已选 ${count} 人`);
            this.$root.find("#pc-btn-p-batch").prop("disabled", count === 0 || !grp);
        }

        async executeBatchAssign($btn) {
            const userIds = Array.from(this.state.selectedUserIds);
            const groupName = String(this.$root.find("#pc-p-batch-grp").val() || "");
            const tier = String(this.$root.find("#pc-p-batch-tier").val() || "staff");
            if (!userIds.length || !groupName) return;

            const res = await AshanUI.runActionWithLock(
                $btn,
                () => this.callApi(API.batchAssign, { user_ids: userIds, group_name: groupName, tier: tier }, "POST"),
                { errorMessage: "批量叠加权限组失败" }
            );
            if (!res) return;

            if (Array.isArray(res.groups)) this.state.groups = res.groups;
            if (Array.isArray(res.people)) {
                this.state.people = res.people.map((p) => ({ ...p, person_key: personKeyOf(p) }));
            }
            if (Array.isArray(res.audits)) this.state.audits = res.audits;
            this.state.selectedUserIds.clear();

            const cur = this.state.groups.find((g) => this.groupKey(g) === this.state.selectedGroupKey);
            if (cur && !this.state.isGroupDirty) this.setWorkingGroup(cur);

            this.renderHeaderStats();
            this.renderAllViews();
            const cnt = Number(res.assigned_count || userIds.length);
            const autoScoped = Array.isArray(res.auto_scoped) ? res.auto_scoped : [];
            const msg = autoScoped.length
                ? `已为 ${cnt} 名账号叠加「${groupName}」，并自动初始化 ${autoScoped.length} 人默认公司范围。`
                : `已为 ${cnt} 名账号叠加「${groupName}」。`;
            frappe.show_alert({ message: esc(msg), indicator: "green" });
        }

        // --- Person Scope Drawer ---
        openPersonDrawer(pKey) {
            const p = this.findPerson(pKey);
            if (!p) return;
            if (!(p.has_user && p.user_id)) {
                frappe.show_alert({ message: "该员工尚未绑定系统账号，无法分配权限。", indicator: "orange" });
                return;
            }
            this.state.drawerPersonKey = personKeyOf(p);
            const dept = p.dept || "系统账号";
            const post = p.post || "-";
            this.$root.find("#pc-dr-name").text(p.name || p.user_id);
            this.$root.find("#pc-dr-meta").text(`${dept} · ${post} · ${p.user_id}`);

            this.state.drawerAssignments = new Map();
            this.getPersonGroupsFromState(p).forEach((x) => {
                this.state.drawerAssignments.set(x.group.name, x.tier);
            });

            const scopes = Array.isArray(p.scope_companies) ? [...p.scope_companies] : [];
            this.state.drawerScopeCompanies = scopes;
            const userMap = (this.state.p2pIfOwnerPolicy && this.state.p2pIfOwnerPolicy.user_map) || {};
            const rawOwnerDts = Array.isArray(p.p2p_if_owner_doctypes)
                ? p.p2p_if_owner_doctypes
                : (Array.isArray(userMap[p.user_id]) ? userMap[p.user_id] : []);
            this.state.drawerP2PIfOwnerDoctypes = P2P_IF_OWNER_DOCTYPES
                .map((d) => d.doctype)
                .filter((d) => rawOwnerDts.includes(d));

            this.renderPersonDrawerGroups();
            this.renderPersonDrawerCompanies();
            this.renderPersonDrawerP2POwner();
            this.renderPersonDrawerSummary();
            this.$root.find("#pc-person-drawer").addClass("is-open").attr("aria-hidden", "false");
        }

        closePersonDrawer() {
            this.$root.find("#pc-person-drawer").removeClass("is-open").attr("aria-hidden", "true");
        }

        renderPersonDrawerGroups() {
            const $box = this.$root.find("#pc-dr-groups");
            if (!this.state.groups.length) {
                $box.html(`<div class="pc-empty-cell">暂无已保存的权限组</div>`);
                return;
            }
            const html = this.state.groups.map((g) => {
                const gId = g.name;
                const gLabel = g.group_name || g.name;
                const checked = this.state.drawerAssignments.has(gId);
                const tier = this.state.drawerAssignments.get(gId) || "staff";
                return `
                    <div class="pc-drawer-item ${checked ? "is-active" : ""}">
                        <label class="pc-inline-check">
                            <input type="checkbox" class="pc-dr-grp-chk" data-group-name="${esc(gId)}" ${checked ? "checked" : ""} />
                            <span>${esc(gLabel)}</span>
                        </label>
                        <select class="pc-select pc-dr-grp-tier" data-group-name="${esc(gId)}" ${checked ? "" : "disabled"} aria-label="${esc(gLabel)} 岗位层级">
                            <option value="staff" ${tier === "staff" ? "selected" : ""}>员工岗</option>
                            <option value="manager" ${tier === "manager" ? "selected" : ""}>管理岗</option>
                        </select>
                    </div>
                `;
            }).join("");
            $box.html(html);
        }

        renderPersonDrawerCompanies() {
            const count = this.state.drawerScopeCompanies.length;
            const $badge = this.$root.find("#pc-dr-comp-badge");
            if (count === 0) {
                $badge.text("待设公司").attr("class", "ashan-status-badge ashan-status-amber");
            } else if (count === 1) {
                $badge.text("单公司").attr("class", "ashan-status-badge ashan-status-blue");
            } else {
                $badge.text(`多公司 · ${count} 家`).attr("class", "ashan-status-badge ashan-status-green");
            }

            const allNames = this.state.companies.map((c) => c.name).filter(Boolean);
            const allSelected = allNames.length > 0 && allNames.every((n) => this.state.drawerScopeCompanies.includes(n));
            this.$root.find("#pc-dr-comp-toggle-all").text(allSelected ? "清空" : "全选");

            const $list = this.$root.find("#pc-dr-comp-list");
            if (!this.state.companies.length) {
                $list.html(`<div class="pc-scope-muted">系统中暂无公司记录</div>`);
                return;
            }

            const html = this.state.companies.map((c) => {
                const checked = this.state.drawerScopeCompanies.includes(c.name);
                return `
                    <label class="pc-comp-option">
                        <span class="pc-comp-option-main">
                            <input type="checkbox" class="pc-dr-comp-input" value="${esc(c.name)}" ${checked ? "checked" : ""} />
                            <span>${esc(c.name)}</span>
                        </span>
                        <span class="pc-scope-muted">${esc(c.abbr || "")}</span>
                    </label>
                `;
            }).join("");
            $list.html(html);
        }

        renderPersonDrawerP2POwner() {
            const p = this.findPerson(this.state.drawerPersonKey);
            const sysMgr = isPersonSystemManager(p);
            const selected = new Set(this.state.drawerP2PIfOwnerDoctypes || []);
            const $badge = this.$root.find("#pc-dr-p2p-badge");
            if (sysMgr) {
                $badge.text("系统管理员豁免").attr("class", "ashan-status-badge ashan-status-gray");
            } else if (selected.size) {
                $badge.text(`仅看本人 ${selected.size} 项`).attr("class", "ashan-status-badge ashan-status-amber");
            } else {
                $badge.text("默认协同").attr("class", "ashan-status-badge ashan-status-blue");
            }

            const $box = this.$root.find("#pc-dr-p2p-owner-list");
            const html = P2P_IF_OWNER_DOCTYPES.map((item) => {
                const checked = !sysMgr && selected.has(item.doctype);
                return `
                    <label class="pc-comp-option">
                        <span class="pc-comp-option-main">
                            <input type="checkbox" class="pc-dr-p2p-owner-input" value="${esc(item.doctype)}" ${checked ? "checked" : ""} ${sysMgr ? "disabled" : ""} />
                            <span>${esc(item.label)} ${esc(item.doctype)}</span>
                        </span>
                        <span class="pc-scope-muted">${checked ? "仅本人" : "按角色/组"}</span>
                    </label>
                `;
            }).join("");
            $box.html(html);
        }

        renderPersonDrawerSummary() {
            const p = this.findPerson(this.state.drawerPersonKey);
            const $sum = this.$root.find("#pc-dr-summary");
            if (!p) {
                $sum.empty();
                return;
            }

            const sysMgr = isPersonSystemManager(p);
            let allowConf = false;
            let hasStockPage = false;
            let stockUnmasked = false;
            const enabledSet = new Set();

            this.state.drawerAssignments.forEach((tier, gId) => {
                const g = this.state.groups.find((x) => x.name === gId);
                if (!g) return;
                if (groupAllowsConfidentialForTier(g, tier)) allowConf = true;
                this.state.pages.forEach((pg) => {
                    const perm = this.getPermForPage(g, pg.page_name);
                    const lvl = tier === "manager" ? perm.manager : perm.staff;
                    if (lvl > 0) {
                        enabledSet.add(pg.page_name);
                        if (pg.page_name === "stock-ledger-workbench") {
                            hasStockPage = true;
                            if (!Number(g.mask_stock_amount)) stockUnmasked = true;
                        }
                    }
                });
            });

            const directRoles = Array.isArray(p.direct_roles) ? p.direct_roles : [];
            const isAccountsDirect = directRoles.includes("Accounts Manager") || directRoles.includes("Accounts User");
            const scopeStr = this.state.drawerScopeCompanies.length
                ? this.state.drawerScopeCompanies.map((c) => this.companyShort(c)).join(" + ")
                : (sysMgr ? "全局范围" : "待设公司");

            const stockPolicy = sysMgr || (hasStockPage ? stockUnmasked : isAccountsDirect)
                ? "库存显示单价与金额"
                : "库存台账仅看数量";
            const confPolicy = sysMgr || allowConf || (!this.state.drawerAssignments.size && isAccountsDirect)
                ? "可看机密费用与受限单据"
                : "屏蔽机密费用与受限单据";

            const p2pOwnerNote = (!sysMgr && (this.state.drawerP2PIfOwnerDoctypes || []).length)
                ? this.state.drawerP2PIfOwnerDoctypes.join(" / ")
                : "跟随角色与权限组";

            $sum.html(`
                <div class="pc-tabular">有效页面：<strong>${sysMgr ? this.state.pages.length : enabledSet.size}</strong> 页</div>
                <div>公司数据范围：<strong>${esc(scopeStr)}</strong></div>
                <div>PO/PR/PI 仅看本人：<strong>${esc(p2pOwnerNote)}</strong></div>
                <div>安全策略：${esc(confPolicy)} · ${esc(stockPolicy)}</div>
            `);
        }

        async savePersonScope($btn) {
            const p = this.findPerson(this.state.drawerPersonKey);
            if (!p || !p.user_id) return;

            const groupAssignments = [];
            this.state.drawerAssignments.forEach((tier, gName) => {
                groupAssignments.push({ group_name: gName, tier: tier });
            });
            const scopeCompanies = [...this.state.drawerScopeCompanies];
            const prevOwnerDts = Array.isArray(p.p2p_if_owner_doctypes) ? p.p2p_if_owner_doctypes : [];
            const nextOwnerDts = [...(this.state.drawerP2PIfOwnerDoctypes || [])];
            const ownerPolicyChanged = !isPersonSystemManager(p) && (
                prevOwnerDts.length !== nextOwnerDts.length
                || prevOwnerDts.some((d, idx) => d !== nextOwnerDts[idx])
            );

            const res = await AshanUI.runActionWithLock(
                $btn,
                async () => {
                    const scopeRes = await this.callApi(
                        API.saveUserScope,
                        {
                            user_id: p.user_id,
                            group_assignments: groupAssignments,
                            scope_companies: scopeCompanies,
                        },
                        "POST"
                    );
                    if (!ownerPolicyChanged) return scopeRes;
                    const policyRes = await this.callApi(
                        API.saveP2PIfOwnerPolicy,
                        {
                            target_type: "user",
                            target_name: p.user_id,
                            doctypes: nextOwnerDts,
                        },
                        "POST"
                    );
                    return { ...scopeRes, ...policyRes };
                },
                { errorMessage: "保存个人权限与公司范围失败" }
            );
            if (!res) return;

            if (Array.isArray(res.groups)) this.state.groups = res.groups;
            if (Array.isArray(res.people)) {
                this.state.people = res.people.map((item) => ({ ...item, person_key: personKeyOf(item) }));
            }
            if (Array.isArray(res.audits)) this.state.audits = res.audits;
            if (res.p2p_if_owner_policy) this.state.p2pIfOwnerPolicy = res.p2p_if_owner_policy;

            const cur = this.state.groups.find((g) => this.groupKey(g) === this.state.selectedGroupKey);
            if (cur && !this.state.isGroupDirty) this.setWorkingGroup(cur);

            this.closePersonDrawer();
            this.renderHeaderStats();
            this.renderAllViews();
            frappe.show_alert({ message: esc(`已更新「${p.name}」的权限组叠加、公司范围与单据隔离配置。`), indicator: "green" });
        }

        // --- Sandbox Drawer ---
        openSandboxDrawer(preselectedUserId) {
            const enabledPeople = this.state.people.filter((p) => Boolean(p.has_user && p.user_id));
            const $uSel = this.$root.find("#pc-sb-user");
            $uSel.html(
                enabledPeople.map((p) => {
                    const dept = p.dept || "系统账号";
                    return `<option value="${esc(p.user_id)}">${esc(p.name)} · ${esc(dept)} · ${esc(p.user_id)}</option>`;
                }).join("")
            );
            if (preselectedUserId && enabledPeople.some((p) => p.user_id === preselectedUserId)) {
                $uSel.val(preselectedUserId);
            }

            this.$root.find("#pc-sb-page").html(
                this.state.pages.map((pg) => `<option value="${esc(pg.page_name)}">${esc(pg.title || pg.page_name)} · ${esc(pg.domain || "")}</option>`).join("")
            );

            this.$root.find("#pc-sb-comp").html(
                this.state.companies.map((c) => `<option value="${esc(c.name)}">${esc(c.abbr || c.name)} · ${esc(c.name)}</option>`).join("")
            );

            this.$root.find("#pc-sandbox-drawer").addClass("is-open").attr("aria-hidden", "false");
            this.runSandboxSimulation();
        }

        closeSandboxDrawer() {
            this.$root.find("#pc-sandbox-drawer").removeClass("is-open").attr("aria-hidden", "true");
        }

        async runSandboxSimulation() {
            const userId = String(this.$root.find("#pc-sb-user").val() || "");
            const pageName = String(this.$root.find("#pc-sb-page").val() || "");
            const company = String(this.$root.find("#pc-sb-comp").val() || "");
            const action = String(this.$root.find("#pc-sb-act").val() || "read");

            const $verdict = this.$root.find("#pc-sb-verdict");
            const $steps = this.$root.find("#pc-sb-steps");

            if (!userId || !pageName || !company) {
                $verdict.text("缺少参数").attr("class", "ashan-status-badge ashan-status-gray");
                $steps.html(`<div class="pc-empty-cell">请选择测试账号、页面与公司以执行模拟。</div>`);
                return;
            }

            const seq = ++this._sandboxSeq;
            $verdict.text("验证中...").attr("class", "ashan-status-badge ashan-status-amber");

            try {
                const res = await this.callApi(
                    API.simulateSandbox,
                    { user_id: userId, page_name: pageName, company: company, action: action },
                    "GET"
                );
                if (seq !== this._sandboxSeq) return;

                const allowed = Boolean(res.allowed);
                const statusCode = res.http_status || (allowed ? 200 : 403);
                const verdictText = res.verdict || (allowed ? `${statusCode} 允许` : `${statusCode} 拒绝访问`);
                $verdict
                    .text(verdictText)
                    .attr("class", `ashan-status-badge ${allowed ? "ashan-status-green" : "ashan-status-red"}`);

                const checks = Array.isArray(res.checks) ? res.checks : [];
                const stepCards = checks.map((s) => `
                    <div class="pc-step-card ${s.passed ? "is-ok" : "is-fail"}">
                        <div class="pc-step-head">
                            <span>${esc(s.label || s.key || "校验项")}</span>
                            <span>${s.passed ? "通过" : "拦截"}</span>
                        </div>
                        <div class="pc-step-detail">${esc(s.detail || "")}</div>
                    </div>
                `).join("");

                const effTier = res.effective_tier !== undefined ? res.effective_tier : "-";
                const reqTier = res.required_tier !== undefined ? res.required_tier : "-";
                const tierLabel = res.tier_label ? ` · ${res.tier_label}` : "";
                const matchedGroups = Array.isArray(res.matched_groups) ? res.matched_groups : [];
                const matchedText = matchedGroups.length
                    ? matchedGroups.map((mg) => `${mg.group_name} · ${mg.tier === "manager" ? "管理岗" : "员工岗"}`).join("、")
                    : (res.is_system_manager ? "系统管理员" : "无匹配权限组");

                const summaryCard = `
                    <div class="pc-step-card">
                        <div class="pc-step-head">
                            <span>服务端运行口径</span>
                            <span class="pc-tabular">有效档位 ${esc(String(effTier))}${esc(tierLabel)} / 要求 ${esc(String(reqTier))}</span>
                        </div>
                        <div class="pc-step-detail">
                            来源组：${esc(matchedText)}
                        </div>
                        <div class="pc-step-detail">
                            ${res.mask_stock_amount ? "库存台账仅看数量" : "库存台账可看金额"} · ${res.allow_confidential ? "允许查看机密费用与受限单据" : "屏蔽机密费用与受限单据"}
                        </div>
                    </div>
                `;
                $steps.html(stepCards + summaryCard);
            } catch (err) {
                if (seq !== this._sandboxSeq) return;
                $verdict.text("模拟失败").attr("class", "ashan-status-badge ashan-status-red");
                $steps.html(`<div class="pc-step-card is-fail"><div class="pc-step-detail">${esc(getErrorMessage(err, "沙盒模拟调用失败"))}</div></div>`);
            }
        }

        // --- Audit Drawer ---
        openAuditDrawer() {
            this.renderAuditList();
            this.$root.find("#pc-audit-drawer").addClass("is-open").attr("aria-hidden", "false");
        }

        closeAuditDrawer() {
            this.$root.find("#pc-audit-drawer").removeClass("is-open").attr("aria-hidden", "true");
        }

        renderAuditList() {
            const $list = this.$root.find("#pc-au-list");
            if (!this.state.audits.length) {
                $list.html(`<div class="pc-empty-cell">暂无权限变更记录</div>`);
                return;
            }
            const html = this.state.audits.map((a) => {
                const actor = a.actor_name || a.actor || "";
                const ts = String(a.timestamp || "").slice(0, 19);
                return `
                    <div class="pc-audit-item">
                        <div class="pc-audit-top">
                            <span class="pc-audit-action">${esc(a.action || "权限变更")}</span>
                            <span class="pc-audit-time pc-mono">${esc(ts)}</span>
                        </div>
                        <div class="pc-cell-secondary">${esc(actor)}${a.target ? ` · ${esc(a.target)}` : ""}</div>
                    <div class="pc-audit-detail">${esc(a.summary || "")}</div>
                    </div>
                `;
            }).join("");
            $list.html(html);
        }

        // --- Per-Role PO/PR/PI if_owner Drawer ---
        openRoleIfOwnerDrawer() {
            const policy = this.state.p2pIfOwnerPolicy || {};
            const roles = Array.isArray(policy.roles) ? policy.roles : [];
            const roleMap = policy.role_map || {};
            this.state.roleDraftMap = new Map();
            roles.forEach((item) => {
                const rname = String(item.role || "");
                const dts = Array.isArray(item.doctypes) ? item.doctypes : (roleMap[rname] || []);
                if (rname) this.state.roleDraftMap.set(rname, [...dts]);
            });
            this.$root.find("#pc-ri-search").val("");
            this.renderRoleIfOwnerList();
            this.$root.find("#pc-role-if-owner-drawer").addClass("is-open").attr("aria-hidden", "false");
        }

        closeRoleIfOwnerDrawer() {
            this.$root.find("#pc-role-if-owner-drawer").removeClass("is-open").attr("aria-hidden", "true");
        }

        renderRoleIfOwnerList() {
            const $list = this.$root.find("#pc-ri-list");
            const policy = this.state.p2pIfOwnerPolicy || {};
            const roles = Array.isArray(policy.roles) ? policy.roles : [];
            const savedMap = policy.role_map || {};
            const q = String(this.$root.find("#pc-ri-search").val() || "").trim().toLowerCase();

            const filtered = roles.filter((item) => {
                const rname = String(item.role || "");
                return !q || rname.toLowerCase().includes(q);
            });

            if (!filtered.length) {
                $list.html(`<div class="pc-empty-cell">未找到匹配的业务角色</div>`);
                return;
            }

            const html = filtered.map((item) => {
                const rname = String(item.role || "");
                const draftDts = this.state.roleDraftMap.get(rname) || [];
                const savedDts = savedMap[rname] || [];
                const isDirty = draftDts.length !== savedDts.length || draftDts.some((d, i) => d !== savedDts[i]);
                const badgeCls = draftDts.length ? "ashan-status-amber" : "ashan-status-gray";
                const badgeText = draftDts.length ? `仅看本人 ${draftDts.length} 项` : "协同查看";
                const checksHtml = P2P_IF_OWNER_DOCTYPES.map((d) => {
                    const checked = draftDts.includes(d.doctype);
                    return `
                        <label class="pc-inline-check">
                            <input type="checkbox" class="pc-ri-role-chk" data-role-name="${esc(rname)}" data-p2p-doctype="${esc(d.doctype)}" ${checked ? "checked" : ""} />
                            <span>${esc(d.label)}</span>
                        </label>
                    `;
                }).join("");
                return `
                    <div class="pc-role-policy-card ${draftDts.length ? "is-restricted" : ""}">
                        <div class="pc-role-policy-head">
                            <div class="pc-cell-primary">${esc(rname)}</div>
                            <div class="pc-btn-row">
                                <span class="ashan-status-badge ${badgeCls}">${esc(badgeText)}</span>
                                <button type="button" class="ashan-btn-primary pc-btn-compact pc-btn-save-role-if-owner" data-role-name="${esc(rname)}">${isDirty ? "保存变更" : "保存"}</button>
                            </div>
                        </div>
                        <div class="pc-role-policy-checks">${checksHtml}</div>
                    </div>
                `;
            }).join("");
            $list.html(html);
        }

        async saveRoleIfOwnerPolicy(roleName, $btn) {
            if (!roleName) return;
            const doctypes = this.state.roleDraftMap.get(roleName) || [];
            const res = await AshanUI.runActionWithLock(
                $btn,
                () => this.callApi(
                    API.saveP2PIfOwnerPolicy,
                    {
                        target_type: "role",
                        target_name: roleName,
                        doctypes: doctypes,
                    },
                    "POST"
                ),
                { errorMessage: "保存角色仅看本人策略失败" }
            );
            if (!res) return;
            if (res.p2p_if_owner_policy) {
                this.state.p2pIfOwnerPolicy = res.p2p_if_owner_policy;
                const roleMap = this.state.p2pIfOwnerPolicy.role_map || {};
                this.state.roleDraftMap.set(roleName, [...(roleMap[roleName] || [])]);
            }
            if (Array.isArray(res.audits)) this.state.audits = res.audits;
            this.renderHeaderStats();
            this.renderRoleIfOwnerList();
            frappe.show_alert({
                message: esc(`已保存角色「${roleName}」的 PO/PR/PI 仅看本人策略.`),
                indicator: "green",
            });
        }

        // --- P2P Flags Drawer ---
        openP2PFlagsDrawer() {
            this.state.p2pFlagDraft = { ...(this.state.p2pFlags || {}) };
            this.renderP2PFlagsList();
            this.$root.find("#pc-p2p-flags-drawer").addClass("is-open").attr("aria-hidden", "false");
        }

        closeP2PFlagsDrawer() {
            this.$root.find("#pc-p2p-flags-drawer").removeClass("is-open").attr("aria-hidden", "true");
        }

        renderP2PFlagsList() {
            const $list = this.$root.find("#pc-pf-list");
            const draft = this.state.p2pFlagDraft || {};
            const renderGroup = (groupKey, title) => {
                const items = P2P_FLAG_DEFS.filter((f) => f.group === groupKey);
                const rows = items.map((f) => {
                    const checked = Boolean(draft[f.key]);
                    return `
                        <label class="pc-role-policy-card ${checked ? "is-restricted" : ""}">
                            <div class="pc-role-policy-head">
                                <span class="pc-cell-primary">${esc(f.label)} <span class="pc-scope-muted pc-mono">${esc(f.key)}</span></span>
                                <input type="checkbox" class="pc-pf-flag-chk" data-flag-key="${esc(f.key)}" ${checked ? "checked" : ""} />
                            </div>
                            <div class="pc-cell-secondary">${esc(f.desc)}</div>
                        </label>
                    `;
                }).join("");
                return `
                    <div class="pc-drawer-section">
                        <div class="pc-section-title">${esc(title)}</div>
                        <div class="pc-drawer-list pc-role-policy-list">${rows}</div>
                    </div>
                `;
            };
            $list.html(
                renderGroup("native", "原生单据阶段开关") + renderGroup("legacy", "工作台拆分辅助开关")
            );
        }

        async saveP2PFlags($btn, rollbackAll) {
            const payload = rollbackAll
                ? { rollback_all: 1 }
                : { p2p_flags: this.state.p2pFlagDraft || {}, rollback_all: 0 };
            const res = await AshanUI.runActionWithLock(
                $btn,
                () => this.callApi(API.setP2PFlags, payload, "POST"),
                { errorMessage: "保存 P2P 原生切换开关失败" }
            );
            if (!res) return;
            if (res.flags) {
                this.state.p2pFlags = res.flags;
                this.state.p2pFlagDraft = { ...res.flags };
            }
            if (Array.isArray(res.audits)) this.state.audits = res.audits;
            this.renderHeaderStats();
            this.renderP2PFlagsList();
            frappe.show_alert({
                message: rollbackAll ? "已一键回退全部原生单据开关至原工作台." : "已保存 P2P 原生切换开关配置, 刷新页面后侧边栏立即生效.",
                indicator: "green",
            });
        }
    }

    frappe.pages["permission-center"].on_page_load = function (wrapper) {
        const page = frappe.ui.make_app_page({
            parent: wrapper,
            title: __("权限中心"),
            single_column: true,
        });
        $(page.wrapper).find(".page-head").hide();
        wrapper.permission_center = new PermissionCenterController(page, wrapper);
        wrapper.permission_center._skipInitialShow = true;
    };

    frappe.pages["permission-center"].on_page_show = function (wrapper) {
        if (wrapper.permission_center) {
            wrapper.permission_center.show();
        }
    };

    frappe.pages["permission-center"].on_page_hide = function (wrapper) {
        if (wrapper.permission_center) {
            wrapper.permission_center.destroy();
        }
    };
})();
