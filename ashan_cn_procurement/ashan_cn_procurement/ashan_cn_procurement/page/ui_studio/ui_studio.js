// Copyright (c) 2026, Ashan CN Procurement and contributors
// Admin-only visual component catalog and layout review surface.

frappe.pages["ui-studio"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("UI Studio"),
        single_column: true,
    });
    wrapper.ui_studio = new AshanUIStudio(page);
};

frappe.pages["ui-studio"].on_page_show = function (wrapper) {
    wrapper.ui_studio?.show();
};

const UI_STUDIO_REGIONS = [
    { id: "identity", label: "页面身份", description: "标题、说明与页面级状态" },
    { id: "context", label: "业务上下文", description: "公司、账期及范围信息" },
    { id: "stages", label: "任务阶段", description: "主要工作流阶段或导航" },
    { id: "filters", label: "筛选条件", description: "搜索、筛选和视图选项" },
    { id: "actions", label: "选择摘要与动作", description: "当前选择、批量操作与主动作" },
    { id: "workspace", label: "核心工作区", description: "表格、台账或主要编辑区域" },
    { id: "evidence", label: "证据与详情", description: "穿透信息、审计记录或辅助详情" },
    { id: "feedback", label: "异步状态", description: "加载、空数据、错误和成功反馈" },
];

const UI_STUDIO_COMPONENTS = [
    { name: "AshanUI.formatMoney", kind: "金额格式化", source: "public/js/ashan_ui_kit.js", purpose: "统一金额展示" },
    { name: "AshanUI.formatDocStatus", kind: "状态展示", source: "public/js/ashan_ui_kit.js", purpose: "统一单据状态语义" },
    { name: "AshanUI.renderPeriodSelector", kind: "账期选择", source: "public/js/ashan_ui_kit.js", purpose: "统一期间切换" },
    { name: "AshanUI.renderEntityTabs", kind: "实体切换", source: "public/js/ashan_ui_kit.js", purpose: "短选项实体范围切换" },
    { name: "AshanUI.keyedTable", kind: "表格运行时", source: "public/js/ashan_ui_kit.js", purpose: "增量 DOM、滚动与冻结列辅助" },
    { name: "AshanUI.workspaceDrawer", kind: "工作区抽屉", source: "public/js/ashan_ui_kit.js", purpose: "当前页面内查看关联详情" },
    { name: "AshanProductShell", kind: "页面外壳", source: "public/js/ashan_product_shell.js", purpose: "页面状态与 Inspector 能力" },
    { name: ".ashan-domain-workbench", kind: "视觉基座", source: "public/css/ashan_ui_kit.css", purpose: "统一颜色、排版和工作台样式" },
];

const UI_STUDIO_STORAGE_KEY = "ashan-ui-studio-layout-v1";

class AshanUIStudio {
    constructor(page) {
        this.page = page;
        this.root = $(page.body);
        this.layout = this.loadLayout();
        this.target = "";
        this.draggedId = null;
        this.render();
        this.bindEvents();
    }

    show() {
        this.render();
    }

    loadLayout() {
        try {
            const saved = JSON.parse(localStorage.getItem(UI_STUDIO_STORAGE_KEY) || "{}");
            const order = Array.isArray(saved.order) ? saved.order : UI_STUDIO_REGIONS.map((item) => item.id);
            const valid = new Set(UI_STUDIO_REGIONS.map((item) => item.id));
            return {
                order: [...new Set(order.filter((id) => valid.has(id))), ...UI_STUDIO_REGIONS.map((item) => item.id).filter((id) => !order.includes(id))],
                hidden: Array.isArray(saved.hidden) ? saved.hidden.filter((id) => valid.has(id)) : [],
                density: saved.density === "comfortable" ? "comfortable" : "standard",
            };
        } catch (_error) {
            return { order: UI_STUDIO_REGIONS.map((item) => item.id), hidden: [], density: "standard" };
        }
    }

    persist() {
        localStorage.setItem(UI_STUDIO_STORAGE_KEY, JSON.stringify(this.layout));
    }

    render() {
        const regionRows = this.layout.order.map((id, index) => {
            const region = UI_STUDIO_REGIONS.find((item) => item.id === id);
            const hidden = this.layout.hidden.includes(id);
            return `<li class="ui-studio-region${hidden ? " is-hidden" : ""}" data-region="${region.id}" draggable="true">
                <span class="ui-studio-drag" aria-hidden="true">拖动</span>
                <span class="ui-studio-region-copy"><strong>${region.label}</strong><small>${region.description}</small></span>
                <span class="ui-studio-region-controls">
                    <button class="btn btn-default btn-xs" type="button" data-move="up" data-id="${region.id}" aria-label="上移${region.label}" ${index === 0 ? "disabled" : ""}>上移</button>
                    <button class="btn btn-default btn-xs" type="button" data-move="down" data-id="${region.id}" aria-label="下移${region.label}" ${index === this.layout.order.length - 1 ? "disabled" : ""}>下移</button>
                    <label class="ui-studio-toggle"><input type="checkbox" data-toggle="${region.id}" ${hidden ? "" : "checked"}> 显示</label>
                </span>
            </li>`;
        }).join("");
        const components = UI_STUDIO_COMPONENTS.map((item) => `<tr><td><code>${item.name}</code></td><td>${item.kind}</td><td>${item.purpose}</td><td><code>${item.source}</code></td></tr>`).join("");
        this.root.html(`<main class="ashan-ui-studio-page ashan-domain-workbench" data-density="${this.layout.density}">
            <header class="ui-studio-header">
                <div><h2>UI Studio</h2><p>查看项目共用 UI Kit，并生成可交给 Codex 的结构化视觉调整任务包。此工具不会直接修改业务页面。</p></div>
                <div class="ui-studio-header-actions">
                    <label for="ui-studio-density">页面密度</label>
                    <select id="ui-studio-density" class="form-control input-sm"><option value="standard" ${this.layout.density === "standard" ? "selected" : ""}>标准</option><option value="comfortable" ${this.layout.density === "comfortable" ? "selected" : ""}>舒适</option></select>
                    <button class="btn btn-default" type="button" data-action="reset">恢复标准布局</button>
                    <button class="btn btn-primary" type="button" data-action="export">生成 Codex 任务包</button>
                </div>
            </header>
            <section class="ui-studio-panel ui-studio-target-panel" aria-labelledby="ui-studio-target-heading">
                <h3 id="ui-studio-target-heading">本次要调整的页面</h3>
                <label for="ui-studio-target">页面路由、名称或需要优化的问题</label>
                <input id="ui-studio-target" class="form-control ui-studio-target" type="text" maxlength="240" value="${this.escapeHtml(this.target)}" placeholder="例如：祺富薪酬工作台的宽表横向滚动" autocomplete="off">
                <p>这个描述会放进 Codex 任务包。布局预览只用于确认页面区域顺序，不会直接改业务页面。</p>
            </section>
            <section class="ui-studio-workbench">
                <section class="ui-studio-panel" aria-labelledby="ui-studio-layout-heading">
                    <div class="ui-studio-panel-heading"><div><h3 id="ui-studio-layout-heading">标准页面区域</h3><p>拖拽排序，也可用上移、下移按钮完成键盘可操作的调整。</p></div></div>
                    <ol class="ui-studio-region-list">${regionRows}</ol>
                </section>
                <section class="ui-studio-panel" aria-labelledby="ui-studio-component-heading">
                    <div class="ui-studio-panel-heading"><div><h3 id="ui-studio-component-heading">共享组件目录</h3><p>组件以当前项目 canonical 文件为准；目录只读，避免形成第二套 UI Kit。</p></div><span class="ui-studio-count">${UI_STUDIO_COMPONENTS.length} 项</span></div>
                    <div class="ui-studio-table-wrap"><table class="table table-bordered ui-studio-component-table"><thead><tr><th>组件 / Token</th><th>类型</th><th>用途</th><th>Canonical 来源</th></tr></thead><tbody>${components}</tbody></table></div>
                </section>
            </section>
            <section class="ui-studio-panel ui-studio-preview" aria-labelledby="ui-studio-preview-heading">
                <div class="ui-studio-panel-heading"><div><h3 id="ui-studio-preview-heading">布局预览</h3><p>示例只展示结构，不含真实业务数据。</p></div><span class="ui-studio-readonly">只读预览</span></div>
                <div class="ui-studio-preview-canvas">${this.layout.order.filter((id) => !this.layout.hidden.includes(id)).map((id) => `<div class="ui-studio-preview-region" data-preview-region="${id}">${UI_STUDIO_REGIONS.find((item) => item.id === id).label}</div>`).join("")}</div>
            </section>
            <div class="ui-studio-status" role="status" aria-live="polite">布局保存在当前浏览器，不会写入业务页面或服务器。</div>
        </main>`);
    }

    bindEvents() {
        this.root.off("click.uiStudio input.uiStudio change.uiStudio dragstart.uiStudio dragover.uiStudio drop.uiStudio dragend.uiStudio");
        this.root.on("input.uiStudio", ".ui-studio-target", (event) => { this.target = event.currentTarget.value; });
        this.root.on("click.uiStudio", "[data-move]", (event) => {
            const id = event.currentTarget.dataset.id;
            const index = this.layout.order.indexOf(id);
            const target = index + (event.currentTarget.dataset.move === "up" ? -1 : 1);
            if (target < 0 || target >= this.layout.order.length) return;
            [this.layout.order[index], this.layout.order[target]] = [this.layout.order[target], this.layout.order[index]];
            this.saveAndRender("区域顺序已更新。");
        });
        this.root.on("click.uiStudio", "[data-action='reset']", () => {
            this.layout = { order: UI_STUDIO_REGIONS.map((item) => item.id), hidden: [], density: "standard" };
            this.saveAndRender("已恢复标准页面区域。");
        });
        this.root.on("click.uiStudio", "[data-action='export']", () => this.exportTaskPackage());
        this.root.on("change.uiStudio", "[data-toggle]", (event) => {
            const id = event.currentTarget.dataset.toggle;
            this.layout.hidden = event.currentTarget.checked ? this.layout.hidden.filter((item) => item !== id) : [...new Set([...this.layout.hidden, id])];
            this.saveAndRender("区域显示设置已更新。");
        });
        this.root.on("change.uiStudio", "#ui-studio-density", (event) => {
            this.layout.density = event.currentTarget.value === "comfortable" ? "comfortable" : "standard";
            this.saveAndRender("页面密度已更新。");
        });
        this.root.on("dragstart.uiStudio", ".ui-studio-region", (event) => {
            this.draggedId = event.currentTarget.dataset.region;
            event.originalEvent.dataTransfer.effectAllowed = "move";
            event.originalEvent.dataTransfer.setData("text/plain", this.draggedId);
        });
        this.root.on("dragover.uiStudio", ".ui-studio-region", (event) => event.preventDefault());
        this.root.on("drop.uiStudio", ".ui-studio-region", (event) => {
            event.preventDefault();
            const targetId = event.currentTarget.dataset.region;
            const sourceId = this.draggedId || event.originalEvent.dataTransfer.getData("text/plain");
            if (!sourceId || sourceId === targetId) return;
            const order = this.layout.order.filter((id) => id !== sourceId);
            order.splice(order.indexOf(targetId), 0, sourceId);
            this.layout.order = order;
            this.saveAndRender("区域拖拽顺序已更新。");
        });
        this.root.on("dragend.uiStudio", () => { this.draggedId = null; });
    }

    saveAndRender(message) {
        this.persist();
        this.render();
        this.root.find(".ui-studio-status").text(message);
    }

    exportTaskPackage() {
        this.target = this.root.find(".ui-studio-target").val().trim();
        if (!this.target) {
            frappe.show_alert({ message: "请先填写要调整的页面或问题。", indicator: "orange" });
            this.root.find(".ui-studio-target").trigger("focus");
            return;
        }
        const manifest = {
            schema_version: 1,
            generated_at: new Date().toISOString(),
            project: "ERPNext 16 / Ashan CN Procurement",
            target: this.target,
            constraints: ["复用 AshanUI 和 UI Kit canonical 类，不建立第二套组件库", "不写运行时代码，不直接修改业务页面", "无新增 inline style、装饰 Emoji、全局 CSS 或未经登记的架构文件", "提供键盘操作并遵守项目低配设备性能规范"],
            layout: { order: this.layout.order, hidden: this.layout.hidden, density: this.layout.density },
            regions: UI_STUDIO_REGIONS,
            components: UI_STUDIO_COMPONENTS,
            evidence: { capture_command: "python scripts/capture_ui_context.py --url <页面地址> --output <输出目录>" },
            request: "请先检查目标页面和现有 canonical 组件，再提出最小修改，并附上验证结果。",
        };
        const blob = new Blob([JSON.stringify(manifest, null, 2)], { type: "application/json" });
        const link = document.createElement("a");
        link.href = URL.createObjectURL(blob);
        link.download = "ui-studio-task-package.json";
        link.click();
        window.setTimeout(() => URL.revokeObjectURL(link.href), 1000);
        this.root.find(".ui-studio-status").text("Codex 任务包已下载；加入截图与 capture_ui_context.py 输出即可交给 AI 分析。");
    }

    escapeHtml(value) {
        const entities = { "&": "&amp;", "<": "&lt;", ">": "&gt;", [String.fromCharCode(34)]: "&quot;", [String.fromCharCode(39)]: "&#39;" };
        return String(value).replace(/[&<>"']/g, (character) => entities[character]);
    }

}
