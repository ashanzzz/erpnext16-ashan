// Copyright (c) 2026, Ashan CN Procurement and contributors
// 采购业务流程总览 (Procurement Flow Overview)

frappe.pages["procurement-flow-overview"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("采购业务流程总览"),
        single_column: true,
    });

    $(page.wrapper).find(".page-head").hide();
    wrapper.procurement_flow_overview = new ProcurementFlowOverview(page);
};

frappe.pages["procurement-flow-overview"].on_page_show = function (wrapper) {
    if (wrapper.procurement_flow_overview) {
        wrapper.procurement_flow_overview.show();
    }
};

const PFO_API = {
    overview: "ashan_cn_procurement.services.procurement_flow_overview_service.get_procurement_flow_overview",
    node_records: "ashan_cn_procurement.services.procurement_flow_overview_service.get_procurement_flow_node_records",
};

const PFO_WORKBENCH_ROUTE = {
    mr: ["material-request-workbench"],
    po: ["procurement-execution-workbench", "mr_to_po"],
    pr: ["material-receipt-workbench"],
    pi: ["procurement-execution-workbench", "pr_to_pi"],
    rr: ["procurement-execution-workbench", "pi_to_rr"],
    pe: ["procurement-execution-workbench", "pi_to_pay"],
    monthly: ["monthly-settlement-picker"],
    reim: ["reimbursement-picker"],
    wire: ["wire-transfer-picker"],
    stock_issue: ["stock-issue-workbench"],
};

const PFO_NODE_LABELS = {
    mr: "物料申请",
    po: "采购订单",
    pr: "采购入库",
    pi: "采购发票",
    rr: "整算单",
    pe: "付款核销",
    monthly: "月结补录",
    reim: "整算申请",
    wire: "自办电汇",
};

class ProcurementFlowOverview {
    constructor(page) {
        this.page = page;
        this.$body = $(page.body);
        this.active_company = window.AshanWorkContext?.getCompany?.() || "All";
        this.scope = "mine";
        this.can_view_company_scope = false;
        this.selected_node = "mr";
        this.overview = null;
        this.node_data = null;
        this._overview_seq = 0;
        this._node_seq = 0;

        this.init();
    }

    show() {
        const ctxCompany = window.AshanWorkContext?.getCompany?.() || "All";
        if (ctxCompany && ctxCompany !== this.active_company) {
            this.active_company = ctxCompany;
        }
        this.refresh_all();
    }

    init() {
        this.render_skeleton();
        this.bind_events();
    }

    render_skeleton() {
        this.$body.html(`
            <div class="pfo-page">
                <div class="pfo-header-bar ashan-clean-title-bar">
                    <div class="picker-title-group">
                        <h2>采购业务流程总览</h2>
                        <span id="pfo-company-indicator"></span>
                    </div>
                    <div class="pfo-header-controls">
                        <div role="group" aria-label="单据范围" id="pfo-scope-control">
                            <button type="button" class="btn btn-default active" data-scope="mine" aria-pressed="${this.scope === "mine"}">与我相关</button>
                        </div>
                        <button type="button" class="btn btn-default" id="pfo-refresh-btn">刷新</button>
                    </div>
                </div>

                <div class="pfo-switcher" role="group" aria-label="业务环节">
                    ${Object.entries(PFO_NODE_LABELS).map(([key, label]) => `
                        <button type="button" data-stage="${key}" aria-pressed="${key === this.selected_node}">${label}</button>
                    `).join("")}
                </div>
                <select class="form-control pfo-stage-select" aria-label="业务环节">
                    ${Object.entries(PFO_NODE_LABELS).map(([key, label]) => `<option value="${key}">${label}</option>`).join("")}
                </select>
                <details class="pfo-overview">
                    <summary>全部环节统计</summary>
                    <div class="pfo-swimlanes-wrap" id="pfo-swimlanes-wrap"></div>
                </details>

                <div class="pfo-detail-panel" id="pfo-detail-panel">
                    <div class="pfo-detail-header">
                        <div class="pfo-detail-title-group">
                            <span class="pfo-detail-title" id="pfo-detail-title" role="status"></span>
                            <span id="pfo-detail-mode-badge"></span>
                        </div>
                        <input type="search" class="form-control" id="pfo-search" hidden placeholder="本页查找单号或摘要" aria-label="本页查找单号或摘要">
                        <div id="pfo-detail-actions"></div>
                    </div>
                    <div class="ashan-table-card">
                        <div class="ashan-table-wrapper pfo-table-scroll" id="pfo-table-scroll">
                            <table class="ashan-data-table" id="pfo-detail-table">
                                <thead id="pfo-table-thead"></thead>
                                <tbody id="pfo-table-tbody">
                                    <tr>
                                        <td colspan="8" class="ashan-empty-cell">
                                            <div class="ashan-empty-state-inner">正在加载流程数据...</div>
                                        </td>
                                    </tr>
                                </tbody>
                            </table>
                        </div>
                    </div>
                </div>
            </div>
        `);
    }

    bind_events() {
        const self = this;

        const onPfoResize = () => {
            const detailTable = self.$body.find("#pfo-detail-table")[0];
            const detailScroll = detailTable ? detailTable.closest(".ashan-table-wrapper, .pfo-table-wrap") : null;
            if (detailScroll && window.AshanUI?.keyedTable && detailTable.tHead.rows.length && self.$body.is(":visible")) {
                this.sync_width(detailTable);
                AshanUI.keyedTable.scheduleViewportHeight(detailScroll, 24, 240);
            }
        };
        if (!this._resizeBound) {
            this._resizeBound = true;
            $(window).off("resize.pfo").on("resize.pfo", onPfoResize);
            document.addEventListener("ashan-layout-resize", onPfoResize);
        }

        document.addEventListener("ashan-work-context-changed", (event) => {
            const nextCompany = event.detail?.company || "All";
            if (nextCompany === self.active_company) return;
            self.active_company = nextCompany;
            if (self.$body.is(":visible")) self.refresh_all();
            else self.clear_overview();
        });

        this.$body.on("click", "#pfo-scope-control [data-scope]", function () {
            const nextScope = $(this).data("scope");
            if (!nextScope || nextScope === self.scope) return;
            self.scope = nextScope;
            self.$body.find("#pfo-scope-control [data-scope]").removeClass("active").attr("aria-pressed", "false");
            $(this).addClass("active").attr("aria-pressed", "true");
            self.refresh_all();
        });

        this.$body.find(".pfo-overview").on("toggle", () => {
            if (this.$body.find(".pfo-overview").prop("open") && this.overview) this.render_swimlanes();
            onPfoResize();
        });
        this.$body.on("click", "#pfo-refresh-btn, #pfo-retry", () => {
            self.refresh_all();
        });

        this.$body.on("click", ".pfo-node-jump-btn", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const routeKey = $(this).attr("data-route-key");
            self.navigate_to_workbench(routeKey);
        });

        this.$body.on("click", ".pfo-sub-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const routeKey = $(this).attr("data-route-key");
            self.navigate_to_workbench(routeKey);
        });

        this.$body.on("keydown", ".pfo-node-card", function (event) {
            if (event.target === this && ["Enter", " "].includes(event.key)) {
                event.preventDefault();
                this.click();
            }
        });
        this.$body.on("click", ".pfo-node-card, [data-stage]", function () {
            const nodeKey = this.dataset.node || this.dataset.stage;
            self.$body.find(".pfo-stage-select").val(nodeKey);
            if (!nodeKey || !self.overview) return;
            self.$body.find(".pfo-overview").prop("open", false);
            self.$body.find("[data-stage]").attr("aria-pressed", "false");
            const active = self.$body.find(`[data-stage="${nodeKey}"]`).attr("aria-pressed", "true");
            if (this.dataset.node) (active.is(":visible") ? active : self.$body.find(".pfo-stage-select")).trigger("focus");
            if (nodeKey === self.selected_node) return;
            self.selected_node = nodeKey;
            self.$body.find(".pfo-node-card").removeClass("is-selected");
            self.$body.find(`[data-node="${nodeKey}"]`).addClass("is-selected");
            self.load_node_records();
        });

        this.$body.on("change", ".pfo-stage-select", function () {
            self.$body.find(`[data-stage="${this.value}"]`).trigger("click");
        });
        this.$body.on("input", "#pfo-search", function () {
            if (!self.node_data) return;
            const query = this.value.trim().toLowerCase();
            const rows = self.node_data.rows.filter(row => [row.docname, row.item_summary].some(
                value => String(value || "").toLowerCase().includes(query)
            ));
            self.$body.find("#pfo-table-scroll").scrollTop(0);
            self.render_detail_table({ ...self.node_data, rows });
        });
        this.$body.on("click", ".pfo-expand", function () {
            const expanded = this.getAttribute("aria-expanded") !== "true";
            this.setAttribute("aria-expanded", String(expanded));
            $(this).closest("tr").next(".pfo-more").prop("hidden", !expanded);
        });

        this.$body.on("click", ".pfo-doc-link", function (e) {
            e.preventDefault();
            e.stopPropagation();
            const dt = $(this).attr("data-doctype");
            const nm = $(this).attr("data-name");
            if (dt && nm) {
                frappe.set_route("Form", dt, nm);
            }
        });
    }

    navigate_to_workbench(routeKey) {
        const routeParts = (window.AshanUI && typeof AshanUI.resolveProcurementRoute === "function")
            ? AshanUI.resolveProcurementRoute(routeKey)
            : PFO_WORKBENCH_ROUTE[routeKey];
        if (!routeParts || !routeParts.length) return;
        frappe.set_route(...routeParts);
    }

    clear_records() {
        ++this._node_seq;
        this.node_data = null;
        this.$body.find("#pfo-search").val("").prop("hidden", true);
        this.$body.find("#pfo-table-scroll").scrollTop(0).scrollLeft(0);
        this.$body.find("#pfo-table-thead, #pfo-table-tbody, #pfo-detail-mode-badge, #pfo-detail-actions").empty();
        this.$body.find("#pfo-detail-title").text("加载中…");
        this.$body.find("#pfo-detail-panel").attr("aria-busy", "true");
    }

    clear_overview() {
        ++this._overview_seq;
        this.overview = null;
        this.clear_records();
        this.$body.find("#pfo-swimlanes-wrap, #pfo-company-indicator").empty();
        this.$body.find("[data-stage], .pfo-stage-select").prop("disabled", true);
    }

    show_error() {
        this.clear_records();
        this.$body.find("#pfo-detail-title").text("加载失败");
        this.$body.find("#pfo-detail-panel").attr("aria-busy", "false");
        this.$body.find("#pfo-detail-actions").html('<button type="button" class="btn btn-default" id="pfo-retry">重试</button>');
    }

    async refresh_all() {
        this.clear_overview();
        const seq = this._overview_seq;
        try {
            const r = await frappe.call({
                method: PFO_API.overview,
                args: {
                    company: this.active_company,
                    scope: this.scope,
                },
            });
            if (seq !== this._overview_seq) return;
            const data = r.message;
            if (!data?.nodes || !data.scope) return this.show_error();
            this.overview = data;
            this.scope = data.scope || "mine";
            this.can_view_company_scope = Boolean(data.can_view_company_scope);
            this.render_scope_control();
            this.render_company_indicator();
            this.$body.find("[data-stage], .pfo-stage-select").prop("disabled", false);
            if (this.$body.find(".pfo-overview").prop("open")) this.render_swimlanes();
        } catch (e) {
            if (seq === this._overview_seq) this.show_error();
            return;
        }
        await this.load_node_records();
    }

    render_scope_control() {
        const $ctrl = this.$body.find("#pfo-scope-control");
        let html = `<button type="button" class="btn btn-default ${this.scope === "mine" ? "active" : ""}" data-scope="mine" aria-pressed="${this.scope === "mine"}">与我相关</button>`;
        if (this.can_view_company_scope) {
            html += `<button type="button" class="btn btn-default ${this.scope === "company" ? "active" : ""}" data-scope="company" aria-pressed="${this.scope === "company"}">公司范围</button>`;
        }
        $ctrl.html(html);
    }

    render_company_indicator() {
        const comp = this.overview?.active_company;
        const text = comp === "All" ? "全部授权公司" : comp || "";
        this.$body.find("#pfo-company-indicator").text(text);
    }

    build_node_card_html(cfg) {
        const nodes = this.overview?.nodes || {};
        const node = nodes[cfg.key] || { access_mode: "restricted_muted", metrics: [] };
        const mode = node.access_mode || "restricted_muted";
        const isSelected = this.selected_node === cfg.key;
        const modeCls = mode === "operable"
            ? "is-operable"
            : (mode === "tracked_readonly" ? "is-tracked" : "is-muted");

        let rightBadge = "";
        if (mode === "tracked_readonly") {
            rightBadge = `<span class="pfo-node-access-pill is-tracked">本人进度追踪</span>`;
        } else if (mode !== "operable") {
            rightBadge = `<span class="pfo-node-access-pill is-muted">专岗处理</span>`;
        }

        const metrics = (mode === "restricted_muted" ? [] : node.metrics || []).map((m) => {
            const val = Number(m.value || 0);
            const pendingCls = val > 0 ? "has-pending" : "";
            return `<span class="pfo-metric-chip ${pendingCls}">${frappe.utils.escape_html(m.label)} <strong>${val}</strong></span>`;
        }).join("");

        let extraHtml = "";
        if (mode !== "restricted_muted" && cfg.key === "pi" && node.origins) {
            const o = node.origins;
            extraHtml = `
                <div class="pfo-origins-bar">
                    <span class="pfo-origin-pill">标准 ${o.standard || 0}</span>
                    <span class="pfo-origin-pill">月结 ${o.monthly || 0}</span>
                    <span class="pfo-origin-pill">报销 ${o.reim || 0}</span>
                    <span class="pfo-origin-pill">电汇 ${o.wire || 0}</span>
                </div>
            `;
        }

        let subHtml = "";
        if (cfg.key === "pr" && this.overview?.capabilities?.se_read) {
            const seDrafts = Number(node.stock_issue_drafts || 0);
            subHtml += `<button type="button" class="btn btn-default pfo-sub-link" data-route-key="stock_issue">材料出库${seDrafts > 0 ? ` (草稿 ${seDrafts})` : ""}</button>`;
        }

        return `
            <div class="pfo-node-card ${modeCls} ${isSelected ? "is-selected" : ""}" data-node="${cfg.key}" role="button" tabindex="0">
                <div class="pfo-node-top">
                    <div class="pfo-node-title-group">
                        <span class="pfo-step-num">${frappe.utils.escape_html(cfg.step)}</span>
                        <span class="pfo-node-title">${frappe.utils.escape_html(cfg.title)}</span>
                    </div>
                    ${rightBadge}
                </div>
                <div class="pfo-node-metrics">${metrics || `<span class="pfo-metric-chip">暂无记录</span>`}</div>
                ${extraHtml}
            </div>
            ${subHtml}
        `;
    }

    render_swimlanes() {
        const card = (key, step) => this.build_node_card_html({ key, step, title: PFO_NODE_LABELS[key] });
        this.$body.find("#pfo-swimlanes-wrap").html(`
            <div class="pfo-lane">
                <div class="pfo-main-flow">
                    ${card("mr", "1")}
                    <div class="pfo-arrow-col">→</div>
                    ${card("po", "2")}
                    <div class="pfo-arrow-col">→</div>
                    <div class="pfo-fork-col">
                        ${card("pr", "3A")}
                        ${card("pi", "3B")}
                    </div>
                    <div class="pfo-arrow-col">→</div>
                    ${card("rr", "4")}
                    <div class="pfo-arrow-col">→</div>
                    ${card("pe", "5")}
                </div>
            </div>

            <div class="pfo-bypass-grid">
                <div class="pfo-bypass-lane">
                    <div class="pfo-bypass-flow">
                        ${card("monthly", "A")}
                    </div>
                </div>

                <div class="pfo-bypass-lane">
                    <div class="pfo-bypass-flow">
                        ${card("reim", "B")}
                    </div>
                </div>

                <div class="pfo-bypass-lane">
                    <div class="pfo-bypass-flow">
                        ${card("wire", "C")}
                    </div>
                </div>
            </div>
        `);
    }

    async load_node_records() {
        this.clear_records();
        const seq = this._node_seq;
        const nodeKey = this.selected_node || "mr";
        const $title = this.$body.find("#pfo-detail-title");
        const $badge = this.$body.find("#pfo-detail-mode-badge");
        const $actions = this.$body.find("#pfo-detail-actions");

        try {
            const r = await frappe.call({
                method: PFO_API.node_records,
                args: {
                    node_key: nodeKey,
                    company: this.active_company,
                    scope: this.scope,
                },
            });
            if (seq !== this._node_seq) return;
            const res = r.message;
            if (res?.node_key !== nodeKey || !Array.isArray(res.rows)) return this.show_error();
            if (!["operable", "tracked_readonly", "restricted_muted"].includes(res.access_mode)) return this.show_error();
            if (res.access_mode === "restricted_muted" && res.rows.length) return this.show_error();
            const node = this.overview.nodes[nodeKey];
            const limited = res.access_mode !== "operable" || res.redacted !== false || res.rows.some(row => row.redacted);
            this.node_data = { ...res, redacted: limited };
            this.$body.find("#pfo-detail-panel").attr("aria-busy", "false");
            const metrics = node?.access_mode === "restricted_muted" ? [] : node?.metrics || [];
            $title.text(metrics.map(item => `${item.label} ${item.value}`).join("　") || PFO_NODE_LABELS[nodeKey]);

            if (limited && res.rows.length) $badge.text("脱敏");
            if (res.access_mode === "operable" && node?.access_mode === "operable") {
                const label = PFO_NODE_LABELS[nodeKey];
                $actions.html(`<button type="button" class="btn btn-primary pfo-node-jump-btn" data-route-key="${nodeKey}">打开${label}</button>`);
            }
            this.$body.find("#pfo-search").prop("hidden", !res.rows.length);
            this.render_detail_table(this.node_data);
        } catch (e) {
            if (seq !== this._node_seq) return;
            this.show_error();
        }
    }

    sync_width(detailTable) {
        const stacked = window.matchMedia("(max-width: 64rem)").matches;
        detailTable.classList.toggle("ashan-layout-managed", stacked);
        if (stacked) detailTable.dataset.ashanLayout = "page";
        else delete detailTable.dataset.ashanLayout;
        AshanUI.keyedTable.syncCanonicalColgroup(detailTable);
    }

    render_detail_table(res) {
        const rows = res.rows || [];
        const redacted = Boolean(res.redacted);

        let headHtml = `
            <tr>
                <th class="col-w-seq cell-center"><span class="sr-only">详情</span></th>
                <th class="col-w-spec">单据编号</th>
                <th class="col-w-company-badge">公司</th>
                ${redacted ? `<th class="col-w-date cell-center">预计交期</th>` : ""}
                <th class="col-w-status cell-center">当前状态</th>
                <th class="col-w-fluid">摘要</th>
                <th class="col-w-remarks">进度</th>
                ${redacted ? "" : `<th class="col-w-total cell-right">单据金额</th>`}
            </tr>
        `;
        this.$body.find("#pfo-detail-table").attr("aria-label", PFO_NODE_LABELS[this.selected_node]);
        const $thead = this.$body.find("#pfo-table-thead");
        if (window.AshanUI?.keyedTable?.syncHeader) {
            AshanUI.keyedTable.syncHeader($thead[0], `${redacted ? "REDACTED" : "FULL"}`, headHtml);
        } else {
            $thead.html(headHtml);
        }
        if (window.AshanUI?.keyedTable?.bindWheelScroll) {
            AshanUI.keyedTable.bindWheelScroll(
                this.$body.find("#pfo-table-scroll")[0],
                $thead[0]
            );
        }

        const colCount = 7;
        const $tbody = this.$body.find("#pfo-table-tbody");

        if (!rows.length) {
            this.sync_width(this.$body.find("#pfo-detail-table")[0]);
            const emptyMsg = res.access_mode === "restricted_muted"
                ? "当前范围没有可见记录"
                : this.node_data.rows.length ? "本页没有匹配的单据" : "当前范围暂无单据";
            $tbody.html(`
                <tr>
                    <td colspan="${colCount}" class="ashan-empty-cell">
                        <div class="ashan-empty-state-inner">${frappe.utils.escape_html(emptyMsg)}</div>
                    </td>
                </tr>
            `);
            return;
        }

        const bodyHtml = rows.map((row, idx) => {
            const stepsHtml = (row.steps || []).map((st, sIdx) => {
                const arrow = sIdx > 0 ? `<span class="pfo-pipe-arrow">→</span>` : "";
                const cls = st.state === "done" ? "is-done" : (st.state === "active" ? "is-active" : "");
                return `${arrow}<span class="pfo-pipe-step ${cls}">${frappe.utils.escape_html(st.label)}</span>`;
            }).join("");

            const date = `<small>${frappe.utils.escape_html(row.posting_date || "-")}</small>`;
            const docCell = redacted
                ? `<span class="font-mono">${frappe.utils.escape_html(row.docname)}${date}</span>`
                : `<button type="button" class="pfo-doc-link" data-doctype="${frappe.utils.escape_html(row.doctype)}" data-name="${frappe.utils.escape_html(row.docname)}">${frappe.utils.escape_html(row.docname)}${date}</button>`;

            const statusCls = (row.status_label || "").includes("草稿") || (row.status_label || "").includes("待")
                ? "ashan-status-amber"
                : ((row.status_label || "").includes("已完成") || (row.status_label || "").includes("已结清") || (row.status_label || "").includes("已付款") || (row.status_label || "").includes("已入库")
                    ? "ashan-status-green"
                    : "ashan-status-blue");

            const moneyText = (!redacted && row.amount !== null && row.amount !== undefined)
                ? AshanUI.formatMoney(row.amount)
                : "-";
            const userHtml = (!redacted && row.owner)
                ? (window.AshanUI?.formatUser ? frappe.utils.escape_html(AshanUI.formatUser(row.owner)) : frappe.utils.escape_html(row.owner))
                : "-";

            const compCellHtml = window.AshanUI?.formatCompanyShort
                ? AshanUI.formatCompanyShort(row.company).html
                : frappe.utils.escape_html(row.company || "-");

            return `
                <tr>
                    <td class="cell-center"><button type="button" class="pfo-expand" aria-expanded="false" aria-controls="pfo-more-${idx}" aria-label="${frappe.utils.escape_html(row.docname)} 详情">${frappe.utils.icon("right", "sm")}</button></td>
                    <td class="pfo-doc">${docCell}</td>
                    <td>${compCellHtml}</td>
                    ${redacted ? `<td class="cell-center font-mono">${frappe.utils.escape_html(row.eta_date || "-")}</td>` : ""}
                    <td class="cell-center"><span class="ashan-status-badge ${statusCls}">${frappe.utils.escape_html(row.status_label || "-")}</span></td>
                    <td>${frappe.utils.escape_html(row.item_summary || "-")}</td>
                    <td>${frappe.utils.escape_html(row.progress_text || "-")}</td>
                    ${redacted ? "" : `<td class="ashan-money-cell">${moneyText}</td>`}
                </tr>
                <tr class="pfo-more" id="pfo-more-${idx}" hidden>
                    <td colspan="${colCount}">
                        <div class="pfo-pipeline">${stepsHtml}</div>
                        ${redacted ? "" : `<span>供应商　${frappe.utils.escape_html(row.supplier || "-")}</span>
                            <span>制单人　${userHtml}</span>`}
                    </td>
                </tr>
            `;
        }).join("");

        $tbody.html(bodyHtml);
        const detailTable = this.$body.find("#pfo-detail-table")[0];
        const detailScroll = detailTable ? detailTable.closest(".ashan-table-wrapper, .pfo-table-wrap") : null;
        if (detailTable && window.AshanUI?.keyedTable) {
            AshanUI.keyedTable.resetSort(detailTable);
            this.sync_width(detailTable);
            AshanUI.keyedTable.syncStickyOffsets(detailTable);
            if (detailScroll) {
                if (detailTable.tHead) {
                    AshanUI.keyedTable.bindWheelScroll(detailScroll, detailTable.tHead);
                }
                AshanUI.keyedTable.scheduleViewportHeight(detailScroll, 24, 240);
            }
        }
    }
}
