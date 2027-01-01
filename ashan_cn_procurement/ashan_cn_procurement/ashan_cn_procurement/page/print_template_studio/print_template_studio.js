// Copyright (c) 2026, Ashan CN Procurement and contributors
// 全系统打印模板中心 (Print Template Studio - Native A4 WYSIWYG Grid Designer)

frappe.pages["print-template-studio"].on_page_load = function (wrapper) {
    const page = frappe.ui.make_app_page({
        parent: wrapper,
        title: __("打印模板中心"),
        single_column: true,
    });
    $(page.wrapper).find(".page-head").hide();
    wrapper.print_studio = new PrintTemplateStudio(page);
};

frappe.pages["print-template-studio"].on_page_show = function (wrapper) {
    if (wrapper.print_studio) {
        wrapper.print_studio.handleRouteEntry();
    }
};

frappe.pages["print-template-studio"].on_page_hide = function (wrapper) {
    wrapper.print_studio?.leaveStudio();
};

const PTS_API = {
    bootstrap: "ashan_cn_procurement.services.print_template_service.get_print_studio_bootstrap",
    samples: "ashan_cn_procurement.services.print_template_service.list_sample_documents",
    preview: "ashan_cn_procurement.services.print_template_service.preview_print_schema",
    save: "ashan_cn_procurement.services.print_template_service.save_print_template",
    duplicate: "ashan_cn_procurement.services.print_template_service.duplicate_print_template",
    setDefault: "ashan_cn_procurement.services.print_template_service.set_default_print_template",
    resetFactory: "ashan_cn_procurement.services.print_template_service.reset_print_template_factory",
    del: "ashan_cn_procurement.services.print_template_service.delete_print_template",
    importXlsx: "ashan_cn_procurement.services.print_template_service.import_xlsx_to_print_schema",
    versions: "ashan_cn_procurement.services.print_template_service.get_print_template_versions",
    previewVersion: "ashan_cn_procurement.services.print_template_service.preview_print_template_version",
    rollbackVersion: "ashan_cn_procurement.services.print_template_service.rollback_print_template_version",
    toggleActive: "ashan_cn_procurement.services.print_template_service.toggle_print_template_active",
    exportJson: "ashan_cn_procurement.services.print_template_service.export_print_template_json",
    importJson: "ashan_cn_procurement.services.print_template_service.import_print_template_json",
};

const PTS_BORDER_CSS = {
    none: "none",
    thin: "1px solid #000000",
    medium: "2px solid #000000",
    dotted: "1px dotted #000000",
    dashed: "1px dashed #000000",
    double: "3px double #000000",
};

const PTS_BORDER_CYCLE = ["none", "thin", "medium", "dotted"];

const PTS_FONT_FAMILIES = {
    simsun: '"SimSun", "Songti SC", "Noto Serif CJK SC", "Source Han Serif SC", serif',
    simhei: '"SimHei", "Heiti SC", "Microsoft YaHei", "Noto Sans CJK SC", sans-serif',
    yahei: '"Microsoft YaHei", "PingFang SC", "Noto Sans CJK SC", sans-serif',
    kaiti: '"KaiTi", "Kaiti SC", "STKaiti", serif',
    mono: '"Consolas", "Courier New", "SimSun", monospace',
};

function ptsColLetter(idx) {
    let n = idx + 1;
    let res = "";
    while (n > 0) {
        const rem = (n - 1) % 26;
        res = String.fromCharCode(65 + rem) + res;
        n = Math.floor((n - 1) / 26);
    }
    return res;
}

function ptsDeepClone(obj) {
    return JSON.parse(JSON.stringify(obj));
}

class PrintTemplateStudio {
    constructor(page) {
        this.page = page;
        this.$body = $(page.body);
        this.templates = [];
        this.fieldCatalog = {};
        this.bandFields = [];
        this.paperPresets = {};
        this.sampleDocs = [];
        this.allowedCompanies = [];
        this.capabilities = { can_edit: false, can_create: false, can_delete: false };
        this.activeTemplate = null;
        this.schema = null;
        this.dirty = false;
        this._savingTemplate = false;
        this._editRevision = 0;
        this._bootstrapRequestId = 0;
        this._previewRequestId = 0;
        this._sampleLoadRequestId = 0;
        this._xlsxImportRequestId = 0;
        this._jsonImportRequestId = 0;
        this._directPrintRequestId = 0;
        this._pendingBootstrap = null;
        this._bootstrapConfirmPending = false;
        this._versionPreviewSession = null;
        this._versionPreviewRequestId = 0;
        this.undoStack = [];
        this.redoStack = [];
        this.formatPainter = null;
        this.cellClipboard = null;
        this.studioTab = "console";
        this.consoleStatus = "";
        this.catalogTruncated = false;
        this._canvasReady = false;
        this.consoleFilterDt = "";
        this.consoleQuery = "";
        this._ctxPos = { x: 0, y: 0 };
        this.selection = { r1: 0, c1: 0, r2: 0, c2: 0, anchorR: 0, anchorC: 0 };
        this.activeBandTarget = null;
        this.zoomMode = "auto";
        this.effectiveZoom = 1.0;
        this.isDraggingSel = false;
        this.dragStart = null;
        this.previewMode = false;
        this.activePreviewDoc = "";
        this.lastPreviewPayload = null;
        this._inlineInputActive = false;
        this._hasLoadedOnce = false;
        this._pendingSourceAction = "保存修改";

        this.renderShell();
        this.bindEvents();
        this.handleRouteEntry();
    }

    _readRouteParams() {
        const opts = Object.assign({}, frappe.route_options || {});
        if (frappe.route_options && Object.keys(frappe.route_options).length) {
            frappe.route_options = null;
        }
        const route = frappe.get_route ? frappe.get_route() : [];
        const qs = new URLSearchParams(window.location.search || "");
        return {
            template: opts.template || qs.get("template") || (route[1] && !route[1].includes("=") ? route[1] : ""),
            doctype: opts.doctype || qs.get("doctype") || "",
            doc: opts.doc || qs.get("doc") || "",
        };
    }

    handleRouteEntry() {
        const params = this._readRouteParams();
        const hasExplicitParams = Boolean(params.template || params.doctype || params.doc);
        if (this._hasLoadedOnce && !hasExplicitParams) {
            return;
        }
        this._hasLoadedOnce = true;
        this._switchStudioMode(hasExplicitParams ? "designer" : "console");
        this.loadBootstrap(params.template, params.doctype, { requestedDoc: params.doc });
    }

    leaveStudio() {
        this._resetPreviewSource();
        if (this._pane) this._setPane();
        this._closeContextMenu();
        this._el("details.pts-row-menu, #pts-management-actions, #pts-format-ribbon").prop("open", false);
        this.isDraggingSel = false;
        $(window).off(".ptsResize");
    }

    _resetPreviewSource() {
        this._previewLoading = false;
        this._sampleLoadRequestId += 1;
        this._previewRequestId += 1;
        this._directPrintRequestId += 1;
        this.sampleDocs = [];
        this.activePreviewDoc = "";
        this.previewMode = false;
        this.lastPreviewPayload = null;
        this._el("#pts-preview-stage").empty().addClass("pts-hidden");
        this._el("#pts-desk-scroll").removeClass("pts-hidden");
        this._el("#pts-btn-test-print, #pts-load-docs").prop("disabled", false);
        this._el("#pts-load-docs").text("选择单据");
        this._populateSampleDocs();
        this._syncActionStates();
    }

    async _loadSourceDocuments() {
        if (this.activePreviewDoc) this._resetPreviewSource();
        const id = ++this._sampleLoadRequestId;
        const dt = this.activeTemplate?.target_doctype;
        const company = this._getSelectedCompanyScope();
        if (!dt) return;
        const button = this._el("#pts-load-docs").prop("disabled", true).text("加载中…");
        try {
            const { message } = await frappe.call({ method: PTS_API.samples, args: { target_doctype: dt, company } });
            if (id !== this._sampleLoadRequestId || company !== this._getSelectedCompanyScope()) return;
            this.sampleDocs = message?.has_access && Array.isArray(message.docs)
                ? message.docs.filter((row) => !company || row.company === company) : [];
            this._populateSampleDocs();
            if (this.sampleDocs.length) this._el("#pts-sample-doc-select")[0]?.focus();
            else frappe.show_alert({ message: __("没有可选单据。"), indicator: "orange" });
        } catch (error) {
            if (id === this._sampleLoadRequestId) frappe.msgprint(__("无法加载单据，请检查公司与打印权限后重试。"));
        } finally {
            if (id === this._sampleLoadRequestId) button.prop("disabled", false).text("选择单据");
        }
    }

    _confirmDiscardChanges(actionLabel) {
        if (!this.dirty) return Promise.resolve(true);
        const actionContext = this._captureEditorContext();
        return new Promise((resolve) => {
            frappe.confirm(
                __("当前模板有未保存修改。继续{0}将丢弃这些修改，是否继续？", [actionLabel]),
                () => {
                    if (!this._isEditorContextCurrent(actionContext)) {
                        frappe.show_alert({ message: __("确认期间画布已发生变化，已取消操作以保护新修改。"), indicator: "orange" });
                        resolve(false);
                        return;
                    }
                    resolve(true);
                },
                () => resolve(false)
            );
        });
    }

    _confirmEditorContext(message, actionContext = this._captureEditorContext()) {
        return new Promise((resolve) => {
            frappe.confirm(
                message,
                () => {
                    if (!this._isEditorContextCurrent(actionContext)) {
                        frappe.show_alert({ message: __("确认期间当前模板或画布已变化，已取消操作以保护当前内容。"), indicator: "orange" });
                        resolve(false);
                        return;
                    }
                    resolve(true);
                },
                () => resolve(false)
            );
        });
    }

    async _refreshAfterActionIfContextCurrent(actionContext, templateName, targetDoctype, actionLabel) {
        if (!this._isEditorContextCurrent(actionContext)) {
            frappe.show_alert({ message: __("操作已完成，但画布内容已变化。为保护当前修改，未自动刷新画布。"), indicator: "orange" });
            return false;
        }
        return this.loadBootstrap(templateName, targetDoctype, { confirmed: true });
    }

    renderShell() {
        const tool = (id, icon, title) => frappe.ui.button.html({
            icon, title: __(title), variant: "ghost", attrs: { id: `pts-btn-${id}` },
        });
        this.$body.html(`
            <div class="ashan-print-studio-page is-catalog" id="ashan-print-studio-root">
                <div class="pts-topbar">
                    <div class="pts-title-box">
                        <h2>打印模板中心</h2>
                        <button type="button" id="pts-mode-console" class="es-button" data-variant="ghost" aria-label="返回模板列表" title="返回模板列表">${frappe.utils.icon("arrow-left", "sm", "", "", "", true)}</button>
                        <div class="pts-meta-controls" id="pts-meta-context">
                            <span id="pts-current-template"></span>
                                <input type="text" class="pts-input" id="pts-title-input" placeholder="模板名称" aria-label="模板名称">
                            <span class="pts-new-template-indicator pts-hidden" id="pts-new-template-indicator">新建草稿</span>
                            <span id="pts-status-pill" role="status"></span>
                        </div>
                        <button type="button" class="pts-btn" id="pts-mode-designer">继续编辑</button>
                    </div>
                    <div class="pts-topbar-actions">
                        <button type="button" class="pts-btn pts-hidden" id="pts-con-import-json-btn">导入备份</button>
                        <button type="button" class="pts-btn is-primary pts-hidden" id="pts-con-new-btn">新建模板</button>
                        <input type="file" id="pts-json-import-input" class="pts-hidden" accept=".json" aria-label="选择模板备份">
                        <div class="pts-primary-actions" role="group" aria-label="预览和保存">
                            <button type="button" class="pts-btn" id="pts-btn-toggle-preview">打印预览</button>
                            <button type="button" class="pts-btn is-primary" id="pts-btn-test-print">测试打印</button>
                            <button type="button" class="pts-btn is-primary" id="pts-btn-save">保存</button>
                        </div>
                        <details class="pts-action-disclosure" id="pts-management-actions">
                            <summary aria-label="模板操作" title="模板操作">${frappe.utils.icon("ellipsis", "sm", "", "", "", true)}</summary>
                            <div class="pts-action-menu" role="group" aria-label="模板操作">
                                <button type="button" class="pts-btn" id="pts-btn-import-xlsx">导入 Excel</button>
                                <input type="file" id="pts-xlsx-file-input" class="pts-hidden" accept=".xlsx" aria-label="选择 Excel 模板文件">
                                <button type="button" class="pts-btn" id="pts-btn-new-blank">新建模板</button>
                                <button type="button" class="pts-btn" id="pts-btn-duplicate">复制模板</button>
                                <span class="pts-action-menu-separator" aria-hidden="true"></span>
                                <button type="button" class="pts-btn" id="pts-btn-set-default">设为默认</button>
                                <button type="button" class="pts-btn" id="pts-btn-versions">历史版本 (<span id="pts-ver-badge">v1</span>)</button>
                                <button type="button" class="pts-btn is-danger" id="pts-btn-reset-factory">恢复出厂</button>
                                <button type="button" class="pts-btn is-danger" id="pts-btn-delete">删除模板</button>
                            </div>
                        </details>
                    </div>
                </div>
                <div class="pts-command-row" role="group" aria-label="编辑工具">
                    <div class="pts-quick">
                        <div class="pts-tools" role="group" aria-label="撤销和重做">
                            ${tool("undo", "undo-2", "撤销 (Ctrl+Z)")}
                            ${tool("redo", "redo-2", "重做 (Ctrl+Y)")}
                        </div>
                        <div class="pts-tools pts-type" role="group" aria-label="字体">
                            <select class="pts-font-select pts-select-font-family" id="pts-font-family-select" aria-label="字体">
                                <option value="simsun">宋体</option>
                                <option value="simhei">黑体</option>
                                <option value="yahei">微软雅黑</option>
                                <option value="kaiti">楷体</option>
                                <option value="mono">等宽数字</option>
                            </select>
                            <select class="pts-font-select" id="pts-font-pt-select" aria-label="字号">
                                <option value="8">8pt</option>
                                <option value="9">9pt</option>
                                <option value="10" selected>10pt</option>
                                <option value="11">11pt</option>
                                <option value="12">12pt</option>
                                <option value="14">14pt</option>
                                <option value="16">16pt</option>
                                <option value="18">18pt</option>
                                <option value="22">22pt</option>
                            </select>
                            ${tool("bold", "bold", "加粗")}
                            ${tool("italic", "italic", "斜体")}
                            ${tool("underline", "underline", "下划线")}
                        </div>
                        <div class="pts-tools pts-align" role="group" aria-label="对齐">
                            ${tool("align-l", "text-align-start", "左对齐")}
                            ${tool("align-c", "text-align-center", "居中")}
                            ${tool("align-r", "text-align-end", "右对齐")}
                            ${tool("merge", "table-cells-merge", "合并单元格")}
                        </div>
                    </div>
                    <details class="pts-tools-disclosure" id="pts-format-ribbon">
                        <summary>更多格式</summary>
                        <div class="pts-ribbon">
                            <div class="pts-ribbon-group">
                                <span class="pts-group-lbl">表格结构</span>
                                    <button type="button" class="pts-tool-btn" id="pts-btn-split">拆分</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-equal-cols">均分列宽</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-equal-rows">均分行高</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-mark-detail">标为明细区</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-row-rep-title">重复标题行</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-row-rep-all">每页显示</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-row-rep-first">仅首页</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-row-rep-last">仅末页</button>
                            </div>
                            <div class="pts-ribbon-group">
                                <span class="pts-group-lbl">工具</span>
                                <button type="button" class="pts-tool-btn" id="pts-btn-format-painter">格式刷</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-copy-cell">复制</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-paste-cell">粘贴</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-clear-cell">清空</button>
                            </div>
                            <div class="pts-ribbon-group">
                                <span class="pts-group-lbl">行列</span>
                                <button type="button" class="pts-tool-btn" id="pts-btn-ins-row-above">上方插行</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-ins-row-below">下方插行</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-del-row">删除行</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-ins-col-left">左侧插列</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-ins-col-right">右侧插列</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-del-col">删除列</button>
                            </div>
                            <div class="pts-ribbon-group">
                                <span class="pts-group-lbl">文字与内容</span>
                                <select class="pts-font-select pts-color-select" id="pts-text-color-select" title="文字颜色">
                                    <option value="#000000">字:黑</option>
                                    <option value="#1e293b">字:深灰</option>
                                    <option value="#1d4ed8">字:蓝</option>
                                    <option value="#b91c1c">字:红</option>
                                    <option value="#047857">字:绿</option>
                                </select>
                                <select class="pts-font-select pts-color-select" id="pts-bg-color-select" title="背景底色">
                                    <option value="#ffffff">底:白</option>
                                    <option value="#f8fafc">底:浅灰</option>
                                    <option value="#f1f5f9">底:灰</option>
                                    <option value="#eff6ff">底:浅蓝</option>
                                    <option value="#fef2f2">底:浅红</option>
                                    <option value="#fffbeb">底:浅黄</option>
                                    <option value="#ecfdf5">底:浅绿</option>
                                </select>
                                <select class="pts-font-select pts-format-select" id="pts-cell-format-select" title="数字格式">
                                    <option value="auto">默认格式</option>
                                    <option value="money">千分位</option>
                                    <option value="money_yen">¥金额</option>
                                    <option value="int">整数</option>
                                    <option value="pct">百分比</option>
                                </select>
                                <select class="pts-font-select pts-widget-select" id="pts-widget-type-select" title="组件类型">
                                    <option value="text">普通文本</option>
                                    <option value="qrcode">二维码 QR</option>
                                    <option value="barcode">条码 128</option>
                                    <option value="image">图片/公章</option>
                                </select>
                                <button type="button" class="pts-tool-btn pts-hidden" id="pts-btn-upload-img">上传图章</button>
                                <input type="file" id="pts-cell-img-input" class="pts-hidden" accept=".png,.jpg,.jpeg,.webp,.svg">
                                <button type="button" class="pts-tool-btn" id="pts-btn-valign-t">顶</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-valign-m">垂中</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-valign-b">底</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-center-both">双居中</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-vertical">竖排</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-shrink">缩字</button>
                                <button type="button" class="pts-tool-btn" id="pts-btn-wrap">换行</button>
                            </div>
                            <div class="pts-ribbon-group">
                                <span class="pts-group-lbl">边框</span>
                                <button type="button" class="pts-tool-btn" id="pts-bdr-none">全无</button>
                                <button type="button" class="pts-tool-btn" id="pts-bdr-thin">全细</button>
                                <button type="button" class="pts-tool-btn" id="pts-bdr-outer-med">外粗</button>
                                <button type="button" class="pts-tool-btn" id="pts-bdr-dotted">虚线</button>
                                <button type="button" class="pts-tool-btn pts-bdr-edge" data-edge="t">上</button>
                                <button type="button" class="pts-tool-btn pts-bdr-edge" data-edge="r">右</button>
                                <button type="button" class="pts-tool-btn pts-bdr-edge" data-edge="b">下</button>
                                <button type="button" class="pts-tool-btn pts-bdr-edge" data-edge="l">左</button>
                            </div>
                            </div>
                        </details>
                    <div class="pts-tools pts-page-tools">
                        <button type="button" class="es-button" data-variant="ghost" id="pts-page-options" aria-controls="pts-inspector-disclosure" aria-expanded="false" aria-label="页面设置" title="页面设置">
                            ${frappe.utils.icon("settings-2", "sm", "", "", "", true)}<span id="pts-grid-summary">页面设置</span>
                        </button>
                    </div>
                </div>
                <div class="pts-entry-bar">
                    <label for="pts-cell-text-input" id="pts-sel-coord">A1</label>
                    <textarea rows="1" id="pts-cell-text-input" aria-label="单元格内容" placeholder="输入内容"></textarea>
                    <button type="button" id="pts-field-toggle" class="es-button" data-variant="ghost" aria-controls="pts-field-palette-disclosure" aria-expanded="false">
                        ${frappe.utils.icon("braces", "sm", "", "", "", true)} 插入字段
                    </button>
                </div>
                <div class="pts-review-tools">
                    <label for="pts-sample-doc-select">数据来源</label>
                    <select class="pts-select" id="pts-sample-doc-select" aria-label="选择用于预览的示例或单据"></select>
                    <button type="button" id="pts-load-docs" class="pts-btn">选择单据</button>
                </div>
                <div class="pts-workspace" id="pts-workspace">
                    <div class="pts-canvas-pane">
                            <div class="pts-desk-scroll" id="pts-desk-scroll">
                                <div class="pts-paper-zoom-wrap" id="pts-paper-zoom-wrap">
                                    <div class="pts-physical-paper" id="pts-editor-stage"></div>
                                </div>
                            </div>
                            <div class="pts-live-preview-wrap pts-hidden" id="pts-preview-stage"></div>
                        </div>
                    <aside class="pts-side pts-hidden" id="pts-field-palette-disclosure" aria-label="插入字段">
                        <div class="pts-pane-head"><strong>插入字段</strong><span id="pts-field-summary-count"></span>${tool("close-fields", "x", "关闭字段")}</div>
                        <input class="pts-input" type="search" id="pts-field-search" placeholder="搜索字段" aria-label="搜索字段">
                        <div id="pts-field-palette"></div>
                        <div id="pts-no-fields" class="pts-hidden" role="status">未找到字段</div>
                    </aside>
                    <aside class="pts-side pts-hidden" id="pts-inspector-disclosure" aria-label="页面设置">
                        <div class="pts-pane-head"><strong>页面设置</strong>${tool("close-page", "x", "关闭设置")}</div>
                        <label for="pts-company-select">适用公司</label>
                        <select class="pts-select" id="pts-company-select" aria-label="适用公司">
                            <option value="">全部公司</option>
                        </select>
                        <div class="pts-card-sec">
                            <h4 class="pts-sec-title">纸张与边距</h4>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-paper-size-select">纸张规格</label>
                                <select class="pts-select" id="pts-paper-size-select">
                                    <option value="A4">A4 (210×297mm)</option>
                                    <option value="A5">A5 (148×210mm)</option>
                                    <option value="DL">DL 信封 (110×220mm)</option>
                                    <option value="241-1">送货联单 (241×140mm)</option>
                                    <option value="Custom">自定义 (mm)</option>
                                </select>
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-orientation-select">打印方向</label>
                                <select class="pts-select" id="pts-orientation-select">
                                    <option value="landscape">横版</option>
                                    <option value="portrait">竖版</option>
                                </select>
                            </div>
                            <div class="pts-kv-row pts-hidden" id="pts-custom-size-row">
                                <label class="pts-kv-lbl" for="pts-paper-w-input">尺寸 mm</label>
                                <input type="number" class="pts-num-input" id="pts-paper-w-input" aria-label="纸张宽度（毫米）" min="50" max="600" step="1">
                                <span>×</span>
                                <input type="number" class="pts-num-input" id="pts-paper-h-input" aria-label="纸张高度（毫米）" min="50" max="600" step="1">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-pagination-select">明细分页</label>
                                <select class="pts-select" id="pts-pagination-select">
                                    <option value="fixed_page">固定行数</option>
                                    <option value="expand">顺延扩行</option>
                                    <option value="card_per_page">每页1人卡片</option>
                                </select>
                            </div>
                            <div class="pts-margin-grid">
                                <label class="pts-margin-item">上(mm)<input type="number" id="pts-m-top" min="0" max="50" step="0.5"></label>
                                <label class="pts-margin-item">下(mm)<input type="number" id="pts-m-bottom" min="0" max="50" step="0.5"></label>
                                <label class="pts-margin-item">左(mm)<input type="number" id="pts-m-left" min="0" max="50" step="0.5"></label>
                                <label class="pts-margin-item">右(mm)<input type="number" id="pts-m-right" min="0" max="50" step="0.5"></label>
                            </div>
                        </div>
                        <button type="button" class="pts-btn" id="pts-btn-fit-paper-width" title="按打印区域等比修改列宽">等比调整列宽</button>
                        <details class="pts-inspector-section">
                            <summary>行高与列宽</summary>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-col-px-input">当前列宽</label>
                                <input type="number" class="pts-num-input" id="pts-col-px-input" min="16" max="900" step="1">
                                <span>px</span>
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-row-pt-input">当前行高</label>
                                <input type="number" class="pts-num-input" id="pts-row-pt-input" min="10" max="300" step="0.25">
                                <span>pt</span>
                            </div>
                        </details>
                        <details class="pts-card-sec pts-inspector-section">
                            <summary class="pts-sec-title">页眉与页脚</summary>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-hdr-left">页眉左</label>
                                <input type="text" class="pts-input" id="pts-hdr-left">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-hdr-center">页眉中</label>
                                <input type="text" class="pts-input" id="pts-hdr-center">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-hdr-right">页眉右</label>
                                <input type="text" class="pts-input" id="pts-hdr-right">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-ftr-left">页脚左</label>
                                <input type="text" class="pts-input" id="pts-ftr-left">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-ftr-center">页脚中</label>
                                <input type="text" class="pts-input" id="pts-ftr-center">
                            </div>
                            <div class="pts-kv-row">
                                <label class="pts-kv-lbl" for="pts-ftr-right">页脚右</label>
                                <input type="text" class="pts-input" id="pts-ftr-right">
                            </div>
                        </details>

                        <details class="pts-card-sec pts-inspector-section">
                            <summary class="pts-sec-title">修改备注</summary>
                            <input type="text" class="pts-input" id="pts-change-note-input" aria-label="修改备注" placeholder="选填">
                        </details>
                        <details class="pts-inspector-section">
                            <summary>切换模板</summary>
                            <select class="pts-select" id="pts-doctype-select" aria-label="单据类型"></select>
                            <select class="pts-select pts-select-title" id="pts-template-select" aria-label="打印模板"></select>
                        </details>
                    </aside>
                </div>
                <div class="pts-foot">
                    <span id="pts-doc-label"></span>
                    <span id="pts-layout-note" role="status" class="pts-hidden"></span>
                    <span id="pts-paper-occupancy-pill"></span>
                    <label for="pts-zoom-select">缩放</label>
                    <select class="pts-select" id="pts-zoom-select">
                        <option value="auto" selected>整页</option>
                        <option value="width">页宽</option>
                        <option value="0.75">75%</option>
                        <option value="0.85">85%</option>
                        <option value="1">100%</option>
                        <option value="1.25">125%</option>
                    </select>
                </div>
                            <div class="pts-console-view pts-hidden" id="pts-console-view"></div>
                <div class="pts-live-status sr-only" id="pts-live-status" role="status" aria-live="polite" aria-atomic="true"></div>
                <div class="pts-ctx-menu pts-hidden" id="pts-ctx-menu"></div>
            </div>
        `);
    }

    _el(selector) {
        return this.$body.find(selector);
    }

    _getSelectedCompanyScope() {
        const selection = this._el("#pts-company-select").val();
        return String(selection !== undefined && selection !== null
            ? selection
            : (this.activeTemplate?.company || "")).trim();
    }

    _announceStatus(message) {
        const liveRegion = this._el("#pts-live-status");
        if (liveRegion.length) liveRegion.text(String(message || ""));
    }

    _pushUndo() {
        if (!this.schema) return;
        this.undoStack.push(ptsDeepClone(this.schema));
        if (this.undoStack.length > 40) {
            this.undoStack.shift();
        }
        this.redoStack = [];
        this._markDirty(true);
    }

    _captureEditorContext() {
        return {
            templateName: this.activeTemplate?.name || "",
            targetDoctype: this.activeTemplate?.target_doctype || "",
            bootstrapRequestId: this._bootstrapRequestId,
            editRevision: this._editRevision,
        };
    }

    _isEditorContextCurrent(context) {
        if (!context) return false;
        return this._editRevision === context.editRevision
            && this._bootstrapRequestId === context.bootstrapRequestId
            && (this.activeTemplate?.name || "") === context.templateName
            && (this.activeTemplate?.target_doctype || "") === context.targetDoctype;
    }

    _markDirty(flag) {
        this.dirty = Boolean(flag);
        if (this.dirty) {
            this._editRevision += 1;
        }
        const $pill = this._el("#pts-status-pill");
        if (!this.capabilities.can_edit && !this.capabilities.can_create) {
            $pill.text("只读").removeClass("is-dirty").addClass("is-readonly");
        } else if (this.dirty) {
            $pill.text("未保存").addClass("is-dirty").removeClass("is-readonly");
        } else {
            $pill.text(this.activeTemplate?.factory_preview ? "出厂版式" : "已保存").removeClass("is-dirty is-readonly");
        }
        this._announceStatus(this.dirty ? __("模板有未保存修改") : (this.activeTemplate?.is_default ? __("默认模板已保存") : __("模板已保存")));
        this._syncActionStates();
    }

    async loadBootstrap(templateName = "", targetDoctype = "", options = {}) {
        if (this._pendingBootstrap || this._bootstrapConfirmPending) return false;
        const $selectors = this._el("#pts-template-select, #pts-doctype-select");
        const selector = options.selector ? this._el(options.selector) : null;
        const previousValue = options.previousValue !== undefined
            ? options.previousValue
            : (options.selector === "#pts-template-select"
                ? (this.activeTemplate?.name || "")
                : (this.activeTemplate?.target_doctype || "Reimbursement Request"));
        $selectors.prop("disabled", true);
        if (!options.confirmed) {
            this._bootstrapConfirmPending = true;
            const confirmed = await this._confirmDiscardChanges("切换模板或单据类型");
            this._bootstrapConfirmPending = false;
            if (!confirmed) {
                if (selector) selector.val(previousValue);
                $selectors.prop("disabled", false);
                return false;
            }
        }
        const requestId = ++this._bootstrapRequestId;
        const editRevision = this._editRevision;
        this._pendingBootstrap = { requestId, templateName, targetDoctype };
        try {
            const res = await frappe.call({
                method: PTS_API.bootstrap,
                args: {
                    template_name: templateName || "",
                    target_doctype: targetDoctype || "",
                },
            });
            if (requestId !== this._bootstrapRequestId) return false;
            if (this._editRevision !== editRevision) {
                if (selector) selector.val(previousValue);
                frappe.show_alert({ message: __("加载期间画布发生了新修改，已保留当前内容；请重新选择目标后再加载。"), indicator: "orange" });
                return false;
            }
            if (typeof options.beforeLoad === "function") options.beforeLoad();
            const payload = (res && res.message) || {};
            this.templates = payload.templates || [];
            this.fieldCatalog = payload.field_catalog || {};
            this.bandFields = payload.band_fields || [];
            this.paperPresets = payload.paper_presets || {};
            this._resetPreviewSource();
            this.activePreviewDoc = options.requestedDoc || "";
            this.catalogTruncated = Boolean(payload.catalog_truncated);
            this._canvasReady = false;
            this.allowedCompanies = payload.allowed_companies || [];
            this.capabilities = payload.capabilities || { can_edit: false, can_create: false, can_delete: false };
            this.activeTemplate = payload.active_template || null;
            this.consoleTemplates = payload.all_templates || payload.templates || [];
            this.schema = this.activeTemplate ? ptsDeepClone(this.activeTemplate.schema) : null;
            this.undoStack = [];
            this.redoStack = [];
            this.formatPainter = null;
            this.previewMode = false;
            this._previewRequestId += 1;
            this._el("#pts-preview-stage").empty().addClass("pts-hidden");
            this._el("#pts-desk-scroll").removeClass("pts-hidden");
            this.activeBandTarget = null;
            this.selection = { r1: 0, c1: 0, r2: 0, c2: 0, anchorR: 0, anchorC: 0 };

            this._populateHeaderControls();
            this._populateSampleDocs();
            this._fieldCursor = null;
            this._el("#pts-editor-stage, #pts-field-palette").empty();
            this._syncActionStates();
            if (this.studioTab === "console") this._renderConsoleView();
            else {
                this._ensureCanvas();
                if (this.activeTemplate?.target_doctype?.startsWith("Payroll ") && !this._getSelectedCompanyScope()) {
                    this._setPane("page");
                }
            }
            this._markDirty(false);

            $(window).off("resize.ptsAutoZoom").on("resize.ptsAutoZoom", () => {
                if (this.studioTab !== "designer" || !this._canvasReady || !this._el("#ashan-print-studio-root").is(":visible")) return;
                if (this.previewMode) {
                    this._fitLivePreview();
                } else if (["auto", "width"].includes(this.zoomMode)) {
                    this._updateDynamicEditorCss();
                }
            });
            return true;
        } catch (err) {
            if (requestId === this._bootstrapRequestId) {
                if (selector) selector.val(previousValue);
                console.error("Failed to load print studio bootstrap:", err);
                frappe.msgprint((err && err.message) || __("加载打印模板中心失败"));
            }
            return false;
        } finally {
            if (requestId === this._bootstrapRequestId) {
                this._pendingBootstrap = null;
                $selectors.prop("disabled", false);
            }
        }
    }

    _ensureCanvas() {
        if (!this.schema || this._canvasReady) return;
        this._renderFieldPalette();
        this._syncPageSettingsInputs();
        this._renderEditorCanvas();
        this._canvasReady = true;
    }

    _populateHeaderControls() {
        const esc = frappe.utils.escape_html;
        const activeDt = this.activeTemplate?.target_doctype || "Reimbursement Request";
        const dtOptions = Object.keys(this.fieldCatalog).map((dt) => {
            const lbl = (this.fieldCatalog[dt] && this.fieldCatalog[dt].label) || dt;
            return `<option value="${esc(dt)}" ${dt === activeDt ? "selected" : ""}>${esc(lbl)}</option>`;
        }).join("");
        this._el("#pts-doctype-select").html(dtOptions);

        const activeName = this.activeTemplate?.name || "";
        const choices = this.templates.filter((tpl) => tpl.target_doctype === activeDt);
        if (activeName && !choices.some((row) => row.name === activeName)) choices.unshift(this.activeTemplate);
        const tplOptions = choices.map((tpl) => {
            const defTag = tpl.is_default ? " [默认]" : "";
            return `<option value="${esc(tpl.name)}" ${tpl.name === activeName ? "selected" : ""}>${esc(tpl.template_title || tpl.name)}${defTag}</option>`;
        }).join("");
        this._el("#pts-template-select").html(tplOptions || '<option value="">草稿模板</option>');
        this._el("#pts-title-input").val(this.activeTemplate?.template_title || "");

        const activeComp = this.activeTemplate?.company || "";
        const companyPrompt = activeDt.startsWith("Payroll ") ? "请选择所属公司" : "全部公司";
        const compOpts = [`<option value="">${companyPrompt}</option>`].concat(
            this.allowedCompanies.map((c) => `<option value="${esc(c)}" ${c === activeComp ? "selected" : ""}>${esc(c)}</option>`)
        );
        this._el("#pts-company-select").html(compOpts.join(""));
    }

    _populateSampleDocs() {
        const esc = frappe.utils.escape_html;
        const opts = ['<option value="">示例数据</option>'].concat(
            this.sampleDocs.map((d) => `<option value="${esc(d.name)}" ${d.name === this.activePreviewDoc ? "selected" : ""}>${esc(d.label)}</option>`)
        );
        if (this.activePreviewDoc && !this.sampleDocs.some((d) => d.name === this.activePreviewDoc)) {
            const requestedDoc = esc(this.activePreviewDoc);
            opts.push(`<option value="${requestedDoc}" selected>指定单据：${requestedDoc}</option>`);
        }
        this._el("#pts-sample-doc-select").html(opts.join("")).val(this.activePreviewDoc || "");
    }

    _renderFieldPalette() {
        const esc = frappe.utils.escape_html;
        const dt = this.activeTemplate?.target_doctype || "Reimbursement Request";
        const spec = this.fieldCatalog[dt] || { header_fields: [], detail_fields: [] };
        const hdrHtml = (spec.header_fields || []).map((f) => `
            <button type="button" class="pts-field-chip" data-token="${esc(f.token)}" title="${esc(f.sample)}">${esc(f.label)}</button>
        `).join("");
        const detHtml = (spec.detail_fields || []).map((f) => `
            <button type="button" class="pts-field-chip is-detail" data-token="${esc(f.token)}" title="${esc(f.sample)}">${esc(f.label)}</button>
        `).join("");
        const bandHtml = (this.bandFields || []).map((f) => `
            <button type="button" class="pts-field-chip is-band" data-token="${esc(f.token)}" title="${esc(f.sample)}">${esc(f.label)}</button>
        `).join("");
        const fieldCount = (spec.header_fields || []).length + (spec.detail_fields || []).length + (this.bandFields || []).length;
        this._el("#pts-field-summary-count").text(String(fieldCount));
        this._el("#pts-field-search").val("");
        this._el("#pts-no-fields").addClass("pts-hidden");
        this._el("#pts-field-palette").html(`
            <div class="pts-field-group-lbl">主表</div>
            <div class="pts-field-chips">${hdrHtml}</div>
            <div class="pts-field-group-lbl">分页与总计</div>
            <div class="pts-field-chips">${bandHtml}</div>
            <div class="pts-field-group-lbl">明细行</div>
            <div class="pts-field-chips">${detHtml}</div>
        `);
    }

    _syncPageSettingsInputs() {
        if (!this.schema) return;
        const ps = this.schema.paper_size || "A4";
        const dims = this._resolvePaperDims();
        this._el("#pts-paper-size-select").val(ps);
        this._el("#pts-orientation-select").val(this.schema.orientation || "landscape");
        this._el("#pts-custom-size-row").toggleClass("pts-hidden", ps !== "Custom");
        this._el("#pts-paper-w-input").val(dims.w_mm);
        this._el("#pts-paper-h-input").val(dims.h_mm);
        this._el("#pts-pagination-select").val(this.schema.pagination_mode || "fixed_page");

        const m = this.schema.margins_mm || {};
        const mVal = (k, def) => (m[k] !== undefined && m[k] !== null && m[k] !== "") ? m[k] : def;
        this._el("#pts-m-top").val(mVal("top", 7.6));
        this._el("#pts-m-bottom").val(mVal("bottom", 11.4));
        this._el("#pts-m-left").val(mVal("left", 7.6));
        this._el("#pts-m-right").val(mVal("right", 7.6));
        this._el("#pts-zoom-select").val(this.zoomMode || "auto");

        const hdr = this.schema.header || {};
        this._el("#pts-hdr-left").val(hdr.left || "");
        this._el("#pts-hdr-center").val(hdr.center || "");
        this._el("#pts-hdr-right").val(hdr.right || "");
        const ftr = this.schema.footer || {};
        this._el("#pts-ftr-left").val(ftr.left || "");
        this._el("#pts-ftr-center").val(ftr.center || "");
        this._el("#pts-ftr-right").val(ftr.right || "");
    }

    _syncActionStates() {
        const canEdit = Boolean(this.capabilities.can_edit);
        const canCreate = Boolean(this.capabilities.can_create);
        const canDelete = Boolean(this.capabilities.can_delete);
        const hasSaved = Boolean(this.activeTemplate?.name);
        const isFactory = ["REIMBURSEMENT-CLASSIC", "PAYROLL-JZ-SUMMARY-A4", "PAYROLL-JZ-SLIP-DL", "PAYROLL-QF-SUMMARY-A4", "PAYROLL-QF-SLIP-A4"].includes(
            this.activeTemplate?.name || ""
        );
        const isConsole = this.studioTab === "console";
        const isNewTemplate = !hasSaved && canCreate;

        this._el("#ashan-print-studio-root").toggleClass("is-catalog", isConsole).toggleClass("is-preview", this.previewMode);

        const payroll = Boolean(this.activeTemplate?.target_doctype?.startsWith("Payroll "));
        const unbound = payroll && !this._getSelectedCompanyScope();
        const note = unbound ? "请先选择薪资所属公司" : "";
        this._el("#pts-layout-note").text(note).toggleClass("pts-hidden", isConsole || !note);
        this._el("#pts-doc-label").text([this.fieldCatalog?.[this.activeTemplate?.target_doctype]?.label,
            this._getSelectedCompanyScope() || (payroll ? "" : "全部公司")].filter(Boolean).join(" · "));
        this._el("#pts-mode-designer").toggleClass("pts-hidden", !isConsole || !this.dirty);
        this._el("#pts-current-template").text(this._el("#pts-title-input").val() || this.activeTemplate?.template_title || "");
        this._el("#pts-con-new-btn, #pts-con-import-json-btn").toggleClass("pts-hidden", !isConsole || !canCreate);
        this._el("#pts-format-ribbon").toggleClass("pts-hidden", isConsole || this.previewMode);
        this._el("#pts-load-docs, #pts-btn-test-print").prop("disabled", unbound || !this.schema);
        this._el("#pts-btn-fit-paper-width").prop("disabled", !(canEdit || canCreate) || this.previewMode);
        this._el(".pts-workspace").toggleClass("pts-hidden", isConsole);
        this._el("#pts-console-view").toggleClass("pts-hidden", !isConsole);
        this._el("#pts-meta-context").toggleClass("pts-hidden", false);
        this._el("#pts-title-input, #pts-company-select").prop("disabled", isConsole || !(canEdit || canCreate));
        this._el("#pts-inspector-disclosure input, #pts-inspector-disclosure select:not(#pts-doctype-select, #pts-template-select), #pts-field-palette button, #pts-cell-text-input, #pts-field-toggle, .pts-type :input, .pts-align button").prop("disabled", !(canEdit || canCreate) || this.previewMode);
        this._el("#pts-title-input").prop("disabled", isConsole || this.previewMode || !(canEdit || canCreate));
        this._el("#pts-status-pill").toggleClass("pts-hidden", !this.dirty && !this.activeTemplate?.factory_preview && (canEdit || canCreate));
        this._el(".pts-primary-actions, #pts-management-actions").toggleClass("pts-hidden", isConsole);
        this._el("#pts-status-pill").attr("title", this.activeTemplate?.factory_preview ? "保存后应用出厂版式" : "");
        this._el("#pts-btn-save").toggleClass("pts-hidden", isConsole || this.previewMode);
        this._el("#pts-new-template-indicator").toggleClass("pts-hidden", !isNewTemplate || isConsole);
        this._el("#pts-btn-set-default").toggleClass("pts-hidden", isNewTemplate);
        this._el("#pts-btn-versions").toggleClass("pts-hidden", !hasSaved);

        this._el("#pts-btn-save").prop("disabled", this._savingTemplate || unbound || !(hasSaved ? canEdit : canCreate));
        this._el("#pts-btn-undo").prop("disabled", isConsole || !(canEdit || canCreate) || this.undoStack.length === 0);
        this._el("#pts-btn-redo").prop("disabled", isConsole || !(canEdit || canCreate) || this.redoStack.length === 0);
        this._el("#pts-btn-format-painter").toggleClass("is-on", Boolean(this.formatPainter));
        this._el("#pts-btn-import-xlsx").prop("disabled", isConsole || !(canEdit || canCreate));
        this._el("#pts-btn-new-blank").prop("disabled", !canCreate);
        this._el("#pts-btn-duplicate").prop("disabled", isConsole || !canCreate);
        this._el("#pts-btn-set-default").prop("disabled", isConsole || !canEdit || !hasSaved || (payroll && !this.activeTemplate.company));
        this._el("#pts-btn-versions").prop("disabled", isConsole || !hasSaved);
        const verNo = Math.max(1, Number(this.activeTemplate?.current_version || 1));
        this._el("#pts-ver-badge").text(`v${verNo}`);
        this._el("#pts-btn-reset-factory").prop("disabled", isConsole || !canEdit || !hasSaved || !this.activeTemplate?.has_factory_backup);
        this._el("#pts-btn-delete").prop("disabled", isConsole || !canDelete || !hasSaved || isFactory);
        this._el("#pts-format-ribbon button, #pts-format-ribbon select").prop("disabled", !(canEdit || canCreate) || this.previewMode);
        this._el("#pts-btn-upload-img").prop("disabled", !(canEdit || canCreate) || this.previewMode);
        this._el("#pts-btn-toggle-preview")
            .prop("disabled", isConsole || unbound || !this.schema)
            .toggleClass("is-active", this.previewMode)
            .text(this.previewMode ? "返回编辑" : "打印预览");
    }

    _cellCovers(cell, r, c) {
        return r >= cell.r && r < (cell.r + cell.rs) && c >= cell.c && c < (cell.c + cell.cs);
    }

    _findCellAt(r, c) {
        if (!this.schema) return null;
        return this.schema.cells.find((cell) => this._cellCovers(cell, r, c)) || null;
    }

    _isEditableCanvasTarget(target) {
        if (!target) return false;
        const tag = String(target.tagName || "").toUpperCase();
        if (["INPUT", "TEXTAREA", "SELECT", "BUTTON"].includes(tag) || target.isContentEditable) return true;
        return Boolean(target.closest && target.closest("[contenteditable='true'], [contenteditable=''], input, textarea, select, button"));
    }

    _handleCanvasCellKeydown(event) {
        if (this._isEditableCanvasTarget(event.target) || !this.schema) return;
        const row = Number(event.currentTarget?.getAttribute?.("data-r"));
        const col = Number(event.currentTarget?.getAttribute?.("data-c"));
        const cell = this._findCellAt(row, col);
        if (!cell) return;
        const canEdit = Boolean(this.capabilities.can_edit || this.capabilities.can_create);

        if (canEdit && ["Enter", "F2", "Delete", "Backspace"].includes(event.key) &&
            (this.activeBandTarget || this.selection?.anchorR !== cell.r || this.selection?.anchorC !== cell.c)) {
            this.activeBandTarget = null;
            this.selection = { r1: cell.r, c1: cell.c, r2: cell.r + cell.rs - 1, c2: cell.c + cell.cs - 1,
                anchorR: cell.r, anchorC: cell.c };
            this._refreshSelectionHighlight();
        }
        const maxRow = Math.max(0, this.schema.rows.length - 1);
        const maxCol = Math.max(0, this.schema.cols.length - 1);
        let nextRow = row;
        let nextCol = col;
        if (event.key === "ArrowUp") nextRow = Math.max(0, row - 1);
        else if (event.key === "ArrowDown") nextRow = Math.min(maxRow, row + cell.rs);
        else if (event.key === "ArrowLeft") nextCol = Math.max(0, col - 1);
        else if (event.key === "ArrowRight") nextCol = Math.min(maxCol, col + cell.cs);
        else if (event.key === "Enter" || event.key === "F2") {
            if (!canEdit) return;
            event.preventDefault();
            this._openInlineCellEditor($(event.currentTarget));
            return;
        } else if (event.key === "Delete" || event.key === "Backspace") {
            if (!canEdit) return;
            event.preventDefault();
            this._clearSelectedCells();
            return;
        } else {
            return;
        }

        event.preventDefault();
        const nextCell = this._findCellAt(nextRow, nextCol);
        if (!nextCell) return;
        this.activeBandTarget = null;
        this.selection = {
            r1: nextCell.r, c1: nextCell.c,
            r2: nextCell.r + nextCell.rs - 1, c2: nextCell.c + nextCell.cs - 1,
            anchorR: nextCell.r, anchorC: nextCell.c,
        };
        this._refreshSelectionHighlight();
        const focusTarget = document.querySelector(`#pts-editor-stage td.pts-c-${nextCell.r}-${nextCell.c}`);
        if (focusTarget && typeof focusTarget.focus === "function") focusTarget.focus();
    }

    _handleCanvasContextMenu(event) {
        if (this._inlineInputActive || (!this.capabilities.can_edit && !this.capabilities.can_create)) return false;
        event.preventDefault();
        const target = event.currentTarget;
        const row = Number(target?.getAttribute?.("data-r"));
        const col = Number(target?.getAttribute?.("data-c"));
        const cell = this._findCellAt(row, col);
        if (!cell) return false;
        const selection = this.selection;
        if (row < selection.r1 || row > selection.r2 || col < selection.c1 || col > selection.c2) {
            this.selection = {
                r1: cell.r, c1: cell.c,
                r2: cell.r + cell.rs - 1, c2: cell.c + cell.cs - 1,
                anchorR: cell.r, anchorC: cell.c,
            };
            this._refreshSelectionHighlight();
        }
        this._openContextMenu(event.clientX, event.clientY);
        return true;
    }

    _expandRectAcrossMerges(r1, c1, r2, c2) {
        let minR = Math.min(r1, r2);
        let maxR = Math.max(r1, r2);
        let minC = Math.min(c1, c2);
        let maxC = Math.max(c1, c2);
        let changed = true;
        while (changed) {
            changed = false;
            for (const cell of this.schema.cells) {
                const cr2 = cell.r + cell.rs - 1;
                const cc2 = cell.c + cell.cs - 1;
                const overlaps = !(cr2 < minR || cell.r > maxR || cc2 < minC || cell.c > maxC);
                if (overlaps) {
                    if (cell.r < minR) { minR = cell.r; changed = true; }
                    if (cr2 > maxR) { maxR = cr2; changed = true; }
                    if (cell.c < minC) { minC = cell.c; changed = true; }
                    if (cc2 > maxC) { maxC = cc2; changed = true; }
                }
            }
        }
        return { r1: minR, c1: minC, r2: maxR, c2: maxC };
    }

    _cellsInSelection() {
        const s = this.selection;
        return (this.schema?.cells || []).filter((cell) => {
            const cr2 = cell.r + cell.rs - 1;
            const cc2 = cell.c + cell.cs - 1;
            return !(cr2 < s.r1 || cell.r > s.r2 || cc2 < s.c1 || cell.c > s.c2);
        });
    }

    _resolvePaperDims() {
        const defaults = {
            A4: { label: "A4", w_mm: 210, h_mm: 297 },
            A5: { label: "A5", w_mm: 148, h_mm: 210 },
            DL: { label: "DL 信封", w_mm: 110, h_mm: 220 },
            "241-1": { label: "送货联单", w_mm: 241, h_mm: 140 },
            Custom: { label: "自定义", w_mm: 210, h_mm: 297 },
        };
        const presets = Object.assign(defaults, this.paperPresets || {});
        const ps = this.schema?.paper_size || "A4";
        const ori = this.schema?.orientation || "landscape";
        let wMm;
        let hMm;
        if (ps === "Custom") {
            wMm = Math.max(50, Math.min(600, Number(this.schema?.paper_width_mm) || 210));
            hMm = Math.max(50, Math.min(600, Number(this.schema?.paper_height_mm) || 297));
        } else {
            const spec = presets[ps] || presets.A4;
            const shortSide = Math.min(Number(spec.w_mm) || 210, Number(spec.h_mm) || 297);
            const longSide = Math.max(Number(spec.w_mm) || 210, Number(spec.h_mm) || 297);
            wMm = ori === "portrait" ? shortSide : longSide;
            hMm = ori === "portrait" ? longSide : shortSide;
        }
        return {
            ps,
            ori,
            label: (presets[ps] && presets[ps].label) || ps,
            w_mm: +wMm.toFixed(1),
            h_mm: +hMm.toFixed(1),
        };
    }

    _computePaperMetrics() {
        const dims = this._resolvePaperDims();
        const m = this.schema?.margins_mm || {};
        const mVal = (k, def) => (
            (m[k] !== undefined && m[k] !== null && m[k] !== "")
                ? Math.max(0, Number(m[k]) || 0)
                : def
        );
        const mTop = mVal("top", 7.6);
        const mBottom = mVal("bottom", 11.4);
        const mLeft = mVal("left", 7.6);
        const mRight = mVal("right", 7.6);

        const pxPerMm = 96 / 25.4;
        const paperW_px = +(dims.w_mm * pxPerMm).toFixed(1);
        const paperH_px = +(dims.h_mm * pxPerMm).toFixed(1);
        const mTopPx = +(mTop * pxPerMm).toFixed(1);
        const mRightPx = +(mRight * pxPerMm).toFixed(1);
        const mBottomPx = +(mBottom * pxPerMm).toFixed(1);
        const mLeftPx = +(mLeft * pxPerMm).toFixed(1);
        const safeW_px = Math.max(40, +(paperW_px - mLeftPx - mRightPx).toFixed(1));
        const safeH_px = Math.max(40, +(paperH_px - mTopPx - mBottomPx).toFixed(1));

        const availW_mm = Math.max(20, +(dims.w_mm - mLeft - mRight).toFixed(1));
        const footerAllowanceMm = 7.0;
        const availH_mm = Math.max(20, +(dims.h_mm - mTop - mBottom - footerAllowanceMm).toFixed(1));

        const colsTotalPx = (this.schema?.cols || []).reduce((acc, c) => acc + (Number(c.px) || 0), 0);
        const totalPt = (this.schema?.rows || []).reduce((acc, r) => acc + (Number(r.pt) || 0), 0);
        const contentW_mm = +(colsTotalPx / pxPerMm).toFixed(1);
        const contentH_mm = +((totalPt * 25.4) / 72).toFixed(1);
        const overH = contentH_mm > availH_mm + 0.5;
        const pctH = Math.round((contentH_mm / availH_mm) * 100);

        let zoom = 1.0;
        if (this.zoomMode && !["auto", "width"].includes(this.zoomMode)) {
            zoom = Math.max(0.4, Math.min(1.5, Number(this.zoomMode) || 1.0));
        } else {
            const deskEl = this._el("#pts-desk-scroll")[0];
            const deskW = deskEl && deskEl.clientWidth > 120 ? deskEl.clientWidth : 900;
            const deskH = deskEl && deskEl.clientHeight > 120 ? deskEl.clientHeight : 600;
            const spacing = deskEl ? window.getComputedStyle(deskEl) : {};
            const innerW = deskW - (parseFloat(spacing.paddingLeft) || 0) - (parseFloat(spacing.paddingRight) || 0);
            const innerH = deskH - (parseFloat(spacing.paddingTop) || 0) - (parseFloat(spacing.paddingBottom) || 0);
            zoom = Math.max(0.1, Math.min(1, innerW / paperW_px, this.zoomMode === "width" ? 1 : innerH / paperH_px));
            zoom = Math.floor(zoom * 100) / 100;
        }
        this.effectiveZoom = zoom;

        return {
            dims,
            mTop,
            mBottom,
            mLeft,
            mRight,
            paperW_px,
            paperH_px,
            mTopPx,
            mRightPx,
            mBottomPx,
            mLeftPx,
            safeW_px,
            safeH_px,
            availW_mm,
            availH_mm,
            colsTotalPx,
            contentW_mm,
            contentH_mm,
            overH,
            isOver: overH,
            pctH,
            pagesEst: Math.max(1, Math.ceil(contentH_mm / availH_mm)),
            zoom,
        };
    }

    _updateDynamicEditorCss() {
        if (!this.schema) return;
        let cssEl = document.getElementById("ashan-print-studio-dynamic-css");
        if (!cssEl) {
            cssEl = document.createElement("style");
            cssEl.id = "ashan-print-studio-dynamic-css";
            document.head.appendChild(cssEl);
        }

        const parts = [];
        const cols = this.schema.cols;
        const rows = this.schema.rows;
        const pm = this._computePaperMetrics();
        // Output renders relative column widths across the printable area. Never mutate the saved widths on zoom.
        const gridWidth = pm.safeW_px;
        const totalTablePx = gridWidth + 54;
        const hdrCfg = this.schema.header || { font_pt: 9, bold: false };
        const ftrCfg = this.schema.footer || { font_pt: 9, bold: false };
        parts.push(`#ashan-print-studio-root .pts-paper-zoom-wrap { zoom: ${pm.zoom}; }`);
        parts.push(
            `#ashan-print-studio-root .pts-physical-paper { `
            + `width: ${pm.paperW_px}px; min-height: ${pm.paperH_px}px; `
            + `padding: ${pm.mTopPx}px ${pm.mRightPx}px ${pm.mBottomPx}px ${pm.mLeftPx}px; }`
        );
        parts.push(
            `#ashan-print-studio-root .pts-paper-margin-box { `
            + `top: ${pm.mTopPx}px; left: ${pm.mLeftPx}px; `
            + `width: ${pm.safeW_px}px; height: ${pm.safeH_px}px; }`
        );
        parts.push(`#ashan-print-studio-root table.pts-editor-table { width: ${totalTablePx}px; }`);
        parts.push(`#ashan-print-studio-root .pts-header-editor-bar { width: ${gridWidth}px; font-size: ${Number(hdrCfg.font_pt || 9)}pt; font-weight: ${hdrCfg.bold ? 700 : 400}; }`);
        parts.push(`#ashan-print-studio-root .pts-footer-editor-bar { width: ${gridWidth}px; font-size: ${Number(ftrCfg.font_pt || 9)}pt; font-weight: ${ftrCfg.bold ? 700 : 400}; }`);
        cols.forEach((col, cIdx) => {
            parts.push(`#ashan-print-studio-root col.pts-ed-c${cIdx} { width: ${gridWidth * col.px / pm.colsTotalPx}px; }`);
        });
        rows.forEach((row, rIdx) => {
            parts.push(
                `#ashan-print-studio-root tr.pts-ed-r${rIdx} { height: ${row.pt.toFixed(2)}pt; } `
                + `#ashan-print-studio-root tr.pts-ed-r${rIdx} > td.pts-cell:not([rowspan]) { height: ${row.pt.toFixed(2)}pt; }`
            );
        });

        parts.push(`#ashan-print-studio-root .pts-ctx-menu { left: ${Math.max(8, Math.round(this._ctxPos.x || 0))}px; top: ${Math.max(8, Math.round(this._ctxPos.y || 0))}px; }`);

        for (const cell of this.schema.cells) {
            const b = cell.borders || {};
            const cid = `pts-c-${cell.r}-${cell.c}`;
            const fontStack = PTS_FONT_FAMILIES[cell.font_family || "simsun"] || PTS_FONT_FAMILIES.simsun;
            const ruleList = [
                `font-family: ${fontStack};`,
                `font-size: ${cell.font_pt}pt;`,
                `font-weight: ${cell.bold ? "700" : "400"};`,
                `font-style: ${cell.italic ? "italic" : "normal"};`,
                `text-decoration: ${cell.underline ? "underline" : "none"};`,
                `color: ${cell.text_color || "#000000"};`,
                `background-color: ${cell.bg_color || "#ffffff"};`,
                `text-align: ${cell.align};`,
                `vertical-align: ${cell.valign};`,
                `border-top: ${PTS_BORDER_CSS[b.t] || "1px solid #000000"};`,
                `border-right: ${PTS_BORDER_CSS[b.r] || "1px solid #000000"};`,
                `border-bottom: ${PTS_BORDER_CSS[b.b] || "1px solid #000000"};`,
                `border-left: ${PTS_BORDER_CSS[b.l] || "1px solid #000000"};`,
                "box-sizing: border-box;",
                "overflow: hidden;",
            ];
            if (cell.vertical) {
                ruleList.push("writing-mode: vertical-lr; text-orientation: upright; letter-spacing: 2px; padding: 2px 0; white-space: nowrap;");
            } else if (cell.wrap) {
                ruleList.push("padding: 1px 3px; white-space: normal; word-break: break-word; line-height: 1.18;");
            } else if (String(cell.text || "").includes("  ")) {
                ruleList.push("padding: 0 2px; white-space: pre;");
            } else {
                ruleList.push("padding: 0 2px; white-space: nowrap;");
            }
            parts.push(`#ashan-print-studio-root td.${cid} { ${ruleList.join(" ")} }`);
        }

        cssEl.textContent = parts.join("\n");
        // 列宽/字号变化后重新贴合（老 DOM 上执行无害，渲染完会在 _renderEditorCanvas 里再跑一次）
        this._applyEditorTextFit();
    }

    _renderEditorCanvas() {
        if (!this.schema) return;
        this._updateDynamicEditorCss();

        const esc = frappe.utils.escape_html;
        const cols = this.schema.cols;
        const rows = this.schema.rows;
        const dband = this.schema.detail_band;
        const pm = this._computePaperMetrics();

        this._el("#pts-grid-summary").text(`${pm.dims.label} · ${pm.dims.w_mm > pm.dims.h_mm ? "横向" : "纵向"}`);
        const occTxt = pm.overH ? `高度超出，预计 ${pm.pagesEst} 页` : "";
        this._el("#pts-paper-occupancy-pill").text(occTxt).toggleClass("is-over", pm.isOver)
            .prop("role", "status")
            .prop("aria-live", "polite")
            .prop("aria-label", pm.isOver ? `打印范围异常：${occTxt}` : "");

        const colgroup = `<colgroup><col class="pts-ed-corner">${cols.map((_, idx) => `<col class="pts-ed-c${idx}">`).join("")}</colgroup>`;
        const colRuler = `<tr><th class="pts-corner-th" id="pts-select-all-th">全选</th>${cols.map((col, cIdx) => {
            const isSelCol = cIdx >= this.selection.c1 && cIdx <= this.selection.c2;
            // 列宽标尺按设计宽度渲染（38/60/68…），文字本身比列宽更宽，交给全局「缩小字体填充」引擎等比缩字，绝不改列宽
            return `<th class="pts-col-ruler-th ashan-fit-cell ${isSelCol ? "is-col-sel" : ""}" data-c="${cIdx}"><span class="ashan-fit-txt">${ptsColLetter(cIdx)}</span><span class="pts-col-resizer" data-c="${cIdx}"></span></th>`;
        }).join("")}</tr>`;

        const byRow = {};
        for (const cell of this.schema.cells) {
            if (!byRow[cell.r]) byRow[cell.r] = [];
            byRow[cell.r].push(cell);
        }

        const trRows = rows.map((rowMeta, rIdx) => {
            const isSelRow = rIdx >= this.selection.r1 && rIdx <= this.selection.r2;
            const isDetailRow = Boolean(dband && rIdx >= dband.start_row && rIdx <= dband.end_row);
            const rep = rowMeta.repeat || "every_page";
            const isPrintTitle = !isDetailRow && rep === "print_title";
            const repTag = rep === "print_title"
                ? "标题"
                : (rep === "first_page_only" ? "首页" : (rep === "last_page_only" ? "末页" : ""));
            const rowHint = [isDetailRow ? "明细" : repTag, `${rowMeta.pt} pt`].filter(Boolean).join(" · ");
            const rowRuler = `<td class="pts-row-ruler-td ${isSelRow ? "is-row-sel" : ""} ${isDetailRow ? "is-detail-row" : ""} ${isPrintTitle ? "is-print-title" : ""}" title="${esc(rowHint)}" data-r="${rIdx}">${rIdx + 1}<span class="pts-row-resizer" data-r="${rIdx}"></span></td>`;
            const rowCells = (byRow[rIdx] || []).sort((a, b) => a.c - b.c);
            const tds = rowCells.map((cell) => {
                const cr2 = cell.r + cell.rs - 1;
                const cc2 = cell.c + cell.cs - 1;
                const isSel = !(cr2 < this.selection.r1 || cell.r > this.selection.r2 || cc2 < this.selection.c1 || cell.c > this.selection.c2);
                const isAnchor = cell.r === this.selection.anchorR && cell.c === this.selection.anchorC;
                const rsAttr = cell.rs > 1 ? ` rowspan="${cell.rs}"` : "";
                const csAttr = cell.cs > 1 ? ` colspan="${cell.cs}"` : "";
                const cls = `pts-cell pts-c-${cell.r}-${cell.c} ${isSel ? "is-sel" : ""} ${isAnchor ? "is-anchor" : ""}`;
                // 明细区占位符（{{明细.姓名}} 之类）比设计列宽更宽：编辑器里去掉 {{ }} 只显示绑定路径，
                // 交给「缩小字体填充」引擎等比缩字；完整占位符保存在 title，打印仍用 schema 原文，输出零变化。
                const rawCellText = String(cell.text || "");
                const isTokenText = this._isTokenText(rawCellText);
                const displayCellText = this._cellDisplayText(rawCellText);
                const txtHtml = esc(displayCellText);
                const wType = cell.widget_type || "text";
                let inner = "";
                if (wType === "qrcode") {
                    inner = `<span class="pts-ed-widget-badge">二维码</span> ${txtHtml}`;
                } else if (wType === "barcode") {
                    inner = `<span class="pts-ed-widget-badge">条码</span> ${txtHtml}`;
                } else if (wType === "image") {
                    const hasImg = /^data:image\/(png|jpeg|jpg|gif|webp|svg\+xml);base64,/i.test(String(cell.image_data || ""));
                    inner = hasImg
                        ? `<img class="pts-ed-img-preview" src="${esc(cell.image_data)}" alt="图章">`
                        : `<span class="pts-ed-widget-badge">图片/公章</span>`;
                } else {
                    inner = (isTokenText || (cell.shrink_to_fit && !cell.wrap && !cell.vertical && cell.text))
                        ? `<span class="ashan-fit-txt">${txtHtml}</span>`
                        : txtHtml;
                }
                const cellTitleAttr = isTokenText ? ` title="${esc(rawCellText.trim())}"` : "";
                const fitCls = isTokenText ? " ashan-fit-cell" : "";
                return `<td class="${cls}${fitCls}" data-r="${cell.r}" data-c="${cell.c}" data-rs="${cell.rs}" data-cs="${cell.cs}" role="gridcell" tabindex="${isAnchor ? "0" : "-1"}" aria-selected="${isSel}" aria-label="第 ${cell.r + 1} 行第 ${cell.c + 1} 列${cell.text ? `：${esc(displayCellText)}` : ""}"${rsAttr}${csAttr}${cellTitleAttr}>${inner}</td>`;
            }).join("");
            return `<tr class="pts-ed-r${rIdx}">${rowRuler}${tds}</tr>`;
        }).join("");

        const renderSlot = (bar, slot, placeholder) => {
            const val = String((this.schema[bar] && this.schema[bar][slot]) || "");
            const isAct = this.activeBandTarget && this.activeBandTarget.bar === bar && this.activeBandTarget.slot === slot;
            const inner = val ? esc(val) : "";
            return `<div class="pts-band-slot ${isAct ? "is-active" : ""}" title="${esc(placeholder)}" data-bar="${bar}" data-slot="${slot}">${inner}</div>`;
        };
        const stageHtml = `
            <div class="pts-paper-margin-box ${pm.isOver ? "is-over" : ""}" id="pts-paper-margin-box"></div>
            <div class="pts-paper-content-slot">
                <div class="pts-header-editor-bar" id="pts-header-editor-bar">
                    ${renderSlot("header", "left", "页眉左")}
                    ${renderSlot("header", "center", "页眉中")}
                    ${renderSlot("header", "right", "页眉右")}
                </div>
                <div class="pts-ruler-grid-wrap">
                    <table class="pts-editor-table ashan-layout-managed" data-ashan-layout="page" role="grid" aria-label="打印版式设计画布">
                        ${colgroup}
                        <thead>${colRuler}</thead>
                        <tbody>${trRows}</tbody>
                    </table>
                </div>
                <div class="pts-footer-editor-bar" id="pts-footer-editor-bar">
                    ${renderSlot("footer", "left", "页脚左")}
                    ${renderSlot("footer", "center", "页脚中")}
                    ${renderSlot("footer", "right", "页脚右")}
                </div>
            </div>
        `;
        this._el("#pts-editor-stage").html(stageHtml);
        this._applyEditorTextFit();
        this._syncInspectorAndRibbon();
    }

    // 复用全局「缩小字体填充」引擎：只等比缩字号/横向压缩，绝不改列宽、不折行，因此打印 schema 与输出完全不受影响
    _applyEditorTextFit() {
        const stage = this._el("#pts-editor-stage")[0];
        if (!stage || !window.AshanUI || typeof window.AshanUI.applyExcelShrinkToFit !== "function") return;
        window.AshanUI.applyExcelShrinkToFit(stage);
    }

    _isTokenText(rawText) {
        return /^\{\{[\s\S]+\}\}$/.test(String(rawText || "").trim());
    }

    // 编辑器展示用：{{明细.姓名}} → 明细.姓名（只影响画布显示，schema 原文与打印输出不变）
    _cellDisplayText(rawText) {
        const raw = String(rawText || "");
        return this._isTokenText(raw)
            ? raw.trim().replace(/^\{\{\s*|\s*\}\}$/g, "").trim()
            : raw;
    }

    _refreshSelectionHighlight() {
        const s = this.selection;
        this._el("#pts-editor-stage td.pts-cell").each((_, node) => {
            const $n = $(node);
            const r = Number($n.attr("data-r"));
            const c = Number($n.attr("data-c"));
            const rs = Number($n.attr("data-rs") || 1);
            const cs = Number($n.attr("data-cs") || 1);
            const isSel = !((r + rs - 1) < s.r1 || r > s.r2 || (c + cs - 1) < s.c1 || c > s.c2);
            const isAnchor = r === s.anchorR && c === s.anchorC;
            $n.toggleClass("is-sel", isSel)
                .toggleClass("is-anchor", isAnchor)
                .attr("tabindex", isAnchor ? "0" : "-1")
                .attr("aria-selected", String(isSel));
        });
        this._el(".pts-col-ruler-th").each((_, node) => {
            const c = Number($(node).attr("data-c"));
            $(node).toggleClass("is-col-sel", c >= s.c1 && c <= s.c2);
        });
        this._el(".pts-row-ruler-td").each((_, node) => {
            const r = Number($(node).attr("data-r"));
            $(node).toggleClass("is-row-sel", r >= s.r1 && r <= s.r2);
        });
        this._syncInspectorAndRibbon();
    }

    _syncInspectorAndRibbon() {
        if (!this.schema) return;
        if (this.activeBandTarget) {
            const { bar, slot } = this.activeBandTarget;
            const barObj = this.schema[bar] || {};
            const slotLabel = { left: "左", center: "中", right: "右" }[slot] || slot;
            this._el("#pts-sel-coord").text(`${bar === "header" ? "页眉" : "页脚"} · ${slotLabel}`);
            this._el("#pts-col-px-input").val("").attr("placeholder", "-");
            this._el("#pts-row-pt-input").val("").attr("placeholder", "-");
            const $txt = this._el("#pts-cell-text-input");
            if (!$txt.is(":focus")) {
                $txt.val(barObj[slot] || "");
            }
            this._el("#pts-font-family-select").val("simsun");
            this._el("#pts-font-pt-select").val(String(Math.round(barObj.font_pt || 9)));
            this._el("#pts-btn-bold").toggleClass("is-on", Boolean(barObj.bold));
            this._el("#pts-btn-italic, #pts-btn-underline, #pts-btn-row-rep-title, #pts-btn-row-rep-all, #pts-btn-row-rep-first, #pts-btn-row-rep-last").removeClass("is-on");
            this._el("#pts-btn-upload-img").addClass("pts-hidden");
            return;
        }

        const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC) || this.schema.cells[0];
        if (!anchor) return;

        const sel = this.selection;
        const isMulti = sel.r2 - sel.r1 + 1 > anchor.rs || sel.c2 - sel.c1 + 1 > anchor.cs;
        const coordText = isMulti
            ? `${ptsColLetter(sel.c1)}${sel.r1 + 1}:${ptsColLetter(sel.c2)}${sel.r2 + 1}`
            : `${ptsColLetter(anchor.c)}${anchor.r + 1}`;
        this._el("#pts-sel-coord").text(coordText);

        const $colInp = this._el("#pts-col-px-input");
        const isMultiColRange = sel.c2 > sel.c1 && (sel.c2 - sel.c1 + 1) > anchor.cs;
        if (isMultiColRange) {
            const colVals = [];
            for (let cc = sel.c1; cc <= sel.c2; cc += 1) colVals.push(this.schema.cols[cc]?.px || 0);
            const allSameCol = colVals.every((v) => v === colVals[0]);
            $colInp.val(allSameCol ? colVals[0] : "").attr("placeholder", allSameCol ? "" : "多列不同值(统一设宽)");
        } else {
            let sumPx = 0;
            for (let cc = anchor.c; cc < anchor.c + anchor.cs; cc += 1) {
                sumPx += this.schema.cols[cc]?.px || 0;
            }
            $colInp.val(anchor.cs === 1 ? this.schema.cols[anchor.c]?.px : Math.round(sumPx)).attr("placeholder", "");
        }

        const $rowInp = this._el("#pts-row-pt-input");
        const isMultiRowRange = sel.r2 > sel.r1 && (sel.r2 - sel.r1 + 1) > anchor.rs;
        if (isMultiRowRange) {
            const rowVals = [];
            for (let rr = sel.r1; rr <= sel.r2; rr += 1) rowVals.push(Number((this.schema.rows[rr]?.pt || 0).toFixed(2)));
            const allSameRow = rowVals.every((v) => Math.abs(v - rowVals[0]) < 0.01);
            $rowInp.val(allSameRow ? rowVals[0] : "").attr("placeholder", allSameRow ? "" : "多行不同值(统一设高)");
        } else {
            let sumPt = 0;
            for (let rr = anchor.r; rr < anchor.r + anchor.rs; rr += 1) {
                sumPt += this.schema.rows[rr]?.pt || 0;
            }
            $rowInp.val(anchor.rs === 1 ? this.schema.rows[anchor.r]?.pt : Number(sumPt.toFixed(2))).attr("placeholder", "");
        }

        const $txt = this._el("#pts-cell-text-input");
        if (!$txt.is(":focus")) {
            $txt.val(anchor.text || "");
        }

        this._el("#pts-font-family-select").val(anchor.font_family || "simsun");
        this._el("#pts-font-pt-select").val(String(Math.round(anchor.font_pt || 10)));
        this._el("#pts-btn-bold").toggleClass("is-on", Boolean(anchor.bold));
        this._el("#pts-btn-italic").toggleClass("is-on", Boolean(anchor.italic));
        this._el("#pts-btn-underline").toggleClass("is-on", Boolean(anchor.underline));
        this._el("#pts-text-color-select").val(anchor.text_color || "#000000");
        this._el("#pts-bg-color-select").val(anchor.bg_color || "#ffffff");
        this._el("#pts-cell-format-select").val(anchor.format || "auto");
        const wType = anchor.widget_type || "text";
        this._el("#pts-widget-type-select").val(wType);
        this._el("#pts-btn-upload-img").toggleClass("pts-hidden", wType !== "image");
        this._el("#pts-btn-align-l").toggleClass("is-on", anchor.align === "left");
        this._el("#pts-btn-align-c").toggleClass("is-on", anchor.align === "center");
        this._el("#pts-btn-align-r").toggleClass("is-on", anchor.align === "right");
        this._el("#pts-btn-valign-t").toggleClass("is-on", anchor.valign === "top");
        this._el("#pts-btn-valign-m").toggleClass("is-on", (anchor.valign || "middle") === "middle");
        this._el("#pts-btn-valign-b").toggleClass("is-on", anchor.valign === "bottom");
        this._el("#pts-btn-center-both").toggleClass("is-on", anchor.align === "center" && (anchor.valign || "middle") === "middle");
        this._el("#pts-btn-vertical").toggleClass("is-on", Boolean(anchor.vertical));
        this._el("#pts-btn-shrink").toggleClass("is-on", Boolean(anchor.shrink_to_fit));
        this._el("#pts-btn-wrap").toggleClass("is-on", Boolean(anchor.wrap));

        const anchorRep = this.schema.rows[sel.anchorR]?.repeat || "every_page";
        this._el("#pts-btn-row-rep-title").toggleClass("is-on", anchorRep === "print_title");
        for (const button of this._el(".pts-type button, .pts-align button:not(#pts-btn-merge)").get?.() || []) {
            button.setAttribute("aria-pressed", String(button.classList.contains("is-on")));
        }
        this._el("#pts-btn-row-rep-all").toggleClass("is-on", anchorRep === "every_page");
        this._el("#pts-btn-row-rep-first").toggleClass("is-on", anchorRep === "first_page_only");
        this._el("#pts-btn-row-rep-last").toggleClass("is-on", anchorRep === "last_page_only");
    }

    _mutateSelectedCells(mutatorFn) {
        const targets = this._cellsInSelection();
        if (!targets.length) return;
        this._pushUndo();
        targets.forEach((cell) => mutatorFn(cell));
        this._renderEditorCanvas();
    }

    _mergeSelectedCells() {
        const s = this.selection;
        if (s.r1 === s.r2 && s.c1 === s.c2) {
            frappe.show_alert({ message: __("请框选至少 2 个单元格再合并。"), indicator: "orange" });
            return;
        }
        this._pushUndo();
        const inside = this._cellsInSelection();
        const topLeft = inside.find((x) => x.r === s.r1 && x.c === s.c1) || inside[0];
        const mergedText = inside.map((x) => (x.text || "").trim()).filter(Boolean)[0] || topLeft.text || "";

        // Keep outer perimeter border thickness around merged block
        const topEdge = inside.filter((x) => x.r === s.r1)[0]?.borders?.t || "thin";
        const leftEdge = inside.filter((x) => x.c === s.c1)[0]?.borders?.l || "thin";
        const rightEdge = inside.filter((x) => (x.c + x.cs - 1) === s.c2)[0]?.borders?.r || "thin";
        const bottomEdge = inside.filter((x) => (x.r + x.rs - 1) === s.r2)[0]?.borders?.b || "thin";

        const insideSet = new Set(inside);
        this.schema.cells = this.schema.cells.filter((c) => !insideSet.has(c));
        this.schema.cells.push({
            r: s.r1,
            c: s.c1,
            rs: s.r2 - s.r1 + 1,
            cs: s.c2 - s.c1 + 1,
            text: mergedText,
            font_family: topLeft.font_family || "simsun",
            font_pt: topLeft.font_pt || 10,
            bold: Boolean(topLeft.bold),
            italic: Boolean(topLeft.italic),
            underline: Boolean(topLeft.underline),
            text_color: topLeft.text_color || "#000000",
            bg_color: topLeft.bg_color || "#ffffff",
            format: topLeft.format || "auto",
            widget_type: topLeft.widget_type || "text",
            image_data: topLeft.image_data || "",
            align: topLeft.align || "center",
            valign: topLeft.valign || "middle",
            vertical: Boolean(topLeft.vertical),
            shrink_to_fit: topLeft.shrink_to_fit !== false,
            wrap: Boolean(topLeft.wrap),
            borders: { t: topEdge, r: rightEdge, b: bottomEdge, l: leftEdge },
        });
        this.schema.cells.sort((a, b) => (a.r - b.r) || (a.c - b.c));
        this.selection.anchorR = s.r1;
        this.selection.anchorC = s.c1;
        this._renderEditorCanvas();
    }

    _splitSelectedCells() {
        const targets = this._cellsInSelection().filter((c) => c.rs > 1 || c.cs > 1);
        if (!targets.length) {
            frappe.show_alert({ message: __("当前选中区域没有合并单元格。"), indicator: "blue" });
            return;
        }
        this._pushUndo();
        const targetSet = new Set(targets);
        const remaining = this.schema.cells.filter((c) => !targetSet.has(c));
        for (const m of targets) {
            for (let rr = m.r; rr < m.r + m.rs; rr += 1) {
                for (let cc = m.c; cc < m.c + m.cs; cc += 1) {
                    const isTL = rr === m.r && cc === m.c;
                    remaining.push({
                        r: rr,
                        c: cc,
                        rs: 1,
                        cs: 1,
                        text: isTL ? m.text : "",
                        font_family: m.font_family || "simsun",
                        font_pt: m.font_pt,
                        bold: m.bold,
                        align: m.align,
                        valign: m.valign,
                        vertical: m.vertical,
                        shrink_to_fit: m.shrink_to_fit,
                        wrap: m.wrap,
                        borders: {
                            t: rr === m.r ? m.borders.t : "thin",
                            b: rr === (m.r + m.rs - 1) ? m.borders.b : "thin",
                            l: cc === m.c ? m.borders.l : "thin",
                            r: cc === (m.c + m.cs - 1) ? m.borders.r : "thin",
                        },
                    });
                }
            }
        }
        remaining.sort((a, b) => (a.r - b.r) || (a.c - b.c));
        this.schema.cells = remaining;
        this._renderEditorCanvas();
    }

    _equalizeSelectedColumns() {
        const s = this.selection;
        if (s.c2 <= s.c1) {
            frappe.show_alert({ message: __("请框选至少两列或两个连续签字格后再点“均分列宽”。"), indicator: "orange" });
            return;
        }
        this._pushUndo();
        const isFullColSel = s.r1 === 0 && s.r2 === (this.schema.rows.length - 1);
        // Check if top row of a sub-row selection contains multiple horizontal blocks (e.g., 6 signatory boxes!)
        const topBlocks = !isFullColSel
            ? this.schema.cells
                .filter((cell) => cell.r <= s.r1 && (cell.r + cell.rs - 1) >= s.r1 && cell.c >= s.c1 && (cell.c + cell.cs - 1) <= s.c2)
                .sort((a, b) => a.c - b.c)
            : [];

        const coveredCols = topBlocks.reduce((acc, b) => acc + b.cs, 0);
        if (!isFullColSel && topBlocks.length >= 2 && coveredCols === (s.c2 - s.c1 + 1)) {
            let totalPx = 0;
            for (let cc = s.c1; cc <= s.c2; cc += 1) totalPx += this.schema.cols[cc].px;
            const targetPerBlock = totalPx / topBlocks.length;
            let runningAssigned = 0;
            topBlocks.forEach((blk, bIdx) => {
                const desiredBlockW = bIdx === topBlocks.length - 1
                    ? Math.max(20, Math.round(totalPx - runningAssigned))
                    : Math.max(20, Math.round(targetPerBlock));
                runningAssigned += desiredBlockW;
                let curBlkW = 0;
                for (let k = 0; k < blk.cs; k += 1) curBlkW += this.schema.cols[blk.c + k].px;
                let accCol = 0;
                for (let k = 0; k < blk.cs; k += 1) {
                    const colIdx = blk.c + k;
                    if (k === blk.cs - 1) {
                        this.schema.cols[colIdx].px = Math.max(16, desiredBlockW - accCol);
                    } else {
                        const part = Math.max(16, Math.round((this.schema.cols[colIdx].px / (curBlkW || 1)) * desiredBlockW));
                        this.schema.cols[colIdx].px = part;
                        accCol += part;
                    }
                }
            });
            frappe.show_alert({ message: __("已将选中的 {0} 栏均分为等宽（每栏约 {1} px）。", [topBlocks.length, Math.round(targetPerBlock)]), indicator: "green" });
        } else {
            let totalPx = 0;
            const n = s.c2 - s.c1 + 1;
            for (let cc = s.c1; cc <= s.c2; cc += 1) totalPx += this.schema.cols[cc].px;
            const avg = Math.max(16, Math.round(totalPx / n));
            let acc = 0;
            for (let cc = s.c1; cc <= s.c2; cc += 1) {
                if (cc === s.c2) {
                    this.schema.cols[cc].px = Math.max(16, totalPx - acc);
                } else {
                    this.schema.cols[cc].px = avg;
                    acc += avg;
                }
            }
            frappe.show_alert({ message: __("已将选中的 {0} 列均分为 {1} px。", [n, avg]), indicator: "green" });
        }
        this._renderEditorCanvas();
    }

    _equalizeSelectedRows() {
        const s = this.selection;
        if (s.r2 <= s.r1) {
            frappe.show_alert({ message: __("请选中至少 2 行后再点击均分行高。"), indicator: "orange" });
            return;
        }
        this._pushUndo();
        let sumPt = 0;
        const n = s.r2 - s.r1 + 1;
        for (let rr = s.r1; rr <= s.r2; rr += 1) sumPt += this.schema.rows[rr].pt;
        const avg = Math.max(12, Math.round((sumPt / n) * 4) / 4);
        for (let rr = s.r1; rr <= s.r2; rr += 1) {
            this.schema.rows[rr].pt = avg;
        }
        this._renderEditorCanvas();
    }

    _fitColumnsToPaperWidth() {
        if (!this.schema || !this.schema.cols?.length) return;
        const pm = this._computePaperMetrics();
        const targetPx = Math.max(80, Math.floor(pm.safeW_px));
        const curPx = this.schema.cols.reduce((acc, c) => acc + (Number(c.px) || 0), 0);
        if (!curPx) return;
        this._pushUndo();
        let acc = 0;
        const n = this.schema.cols.length;
        for (let i = 0; i < n; i += 1) {
            if (i === n - 1) {
                this.schema.cols[i].px = Math.max(16, targetPx - acc);
            } else {
                const scaled = Math.max(16, Math.round((this.schema.cols[i].px / curPx) * targetPx));
                this.schema.cols[i].px = scaled;
                acc += scaled;
            }
        }
        this._announceStatus(__("已调整列宽"));
        this._renderEditorCanvas();
    }

    _setSelectedRowsRepeat(repMode) {
        const s = this.selection;
        if (!this.schema || s.r1 == null) return;
        const dband = this.schema.detail_band;
        const rowsToSet = [];
        for (let rr = s.r1; rr <= s.r2; rr += 1) {
            if (repMode === "print_title" && dband && rr >= dband.start_row && rr <= dband.end_row) {
                continue;
            }
            if (this.schema.rows[rr]) rowsToSet.push(rr);
        }
        if (!rowsToSet.length) {
            frappe.show_alert({ message: __("明细循环行不可直接设为打印标题，请选择表头/页头行。"), indicator: "orange" });
            return;
        }
        this._pushUndo();
        rowsToSet.forEach((rr) => {
            this.schema.rows[rr].repeat = repMode;
        });
        const labelMap = {
            print_title: "打印标题行 (翻页重复)",
            every_page: "每页重复打印",
            first_page_only: "仅第 1 页打印",
            last_page_only: "仅最后 1 页打印",
        };
        frappe.show_alert({ message: __("已将第 {0}~{1} 行设为：{2}", [s.r1 + 1, s.r2 + 1, labelMap[repMode] || repMode]), indicator: "green" });
        this._renderEditorCanvas();
    }

    _redo() {
        if (!this.redoStack.length || !this.schema) return;
        this.undoStack.push(ptsDeepClone(this.schema));
        this.schema = this.redoStack.pop();
        this._renderEditorCanvas();
        this._syncPageSettingsInputs();
        this._markDirty(true);
    }

    _copySelectedCells() {
        if (!this.schema) return;
        const s = this.selection;
        const picked = this._cellsInSelection();
        if (!picked.length) return;
        this.cellClipboard = {
            rSpan: s.r2 - s.r1 + 1,
            cSpan: s.c2 - s.c1 + 1,
            baseR: s.r1,
            baseC: s.c1,
            cells: picked.map((c) => ptsDeepClone(c)),
        };
        frappe.show_alert({ message: __("已复制 {0} 个单元格", [picked.length]), indicator: "green" });
    }

    _pasteToSelection() {
        if (!this.schema || !this.cellClipboard || !this.cellClipboard.cells.length) {
            frappe.show_alert({ message: __("剪贴板为空"), indicator: "orange" });
            return;
        }
        const s = this.selection;
        const targets = this._cellsInSelection();
        if (!targets.length) return;
        this._pushUndo();
        const clip = this.cellClipboard;
        const singleClip = clip.cells.length === 1 ? clip.cells[0] : null;
        if (singleClip) {
            for (const dst of targets) {
                Object.assign(dst, {
                    text: singleClip.text || "",
                    font_family: singleClip.font_family || "simsun",
                    font_pt: singleClip.font_pt || 10,
                    bold: Boolean(singleClip.bold),
                    italic: Boolean(singleClip.italic),
                    underline: Boolean(singleClip.underline),
                    text_color: singleClip.text_color || "#000000",
                    bg_color: singleClip.bg_color || "#ffffff",
                    format: singleClip.format || "auto",
                    widget_type: singleClip.widget_type || "text",
                    image_data: singleClip.image_data || "",
                    align: singleClip.align || "center",
                    valign: singleClip.valign || "middle",
                    vertical: Boolean(singleClip.vertical),
                    shrink_to_fit: singleClip.shrink_to_fit !== false,
                    wrap: Boolean(singleClip.wrap),
                });
            }
        } else {
            const originR = s.anchorR;
            const originC = s.anchorC;
            for (const src of clip.cells) {
                const dst = this._findCellAt(originR + (src.r - clip.baseR), originC + (src.c - clip.baseC));
                if (!dst) continue;
                Object.assign(dst, {
                    text: src.text || "",
                    font_family: src.font_family || "simsun",
                    font_pt: src.font_pt || 10,
                    bold: Boolean(src.bold),
                    italic: Boolean(src.italic),
                    underline: Boolean(src.underline),
                    text_color: src.text_color || "#000000",
                    bg_color: src.bg_color || "#ffffff",
                    format: src.format || "auto",
                    widget_type: src.widget_type || "text",
                    image_data: src.image_data || "",
                    align: src.align || "center",
                    valign: src.valign || "middle",
                    vertical: Boolean(src.vertical),
                    shrink_to_fit: src.shrink_to_fit !== false,
                    wrap: Boolean(src.wrap),
                });
            }
        }
        this._renderEditorCanvas();
    }

    _clearSelectedCells() {
        if (!this.schema) return;
        const targets = this._cellsInSelection();
        if (!targets.length) return;
        this._pushUndo();
        for (const cell of targets) {
            cell.text = "";
            cell.widget_type = "text";
            cell.image_data = "";
            cell.format = "auto";
        }
        this._renderEditorCanvas();
    }

    _toggleFormatPainter() {
        if (!this.schema) return;
        if (this.formatPainter) {
            this.formatPainter = null;
            this._syncActionStates();
            return;
        }
        const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
        if (!anchor) return;
        this.formatPainter = {
            font_family: anchor.font_family || "simsun",
            font_pt: anchor.font_pt || 10,
            bold: Boolean(anchor.bold),
            italic: Boolean(anchor.italic),
            underline: Boolean(anchor.underline),
            text_color: anchor.text_color || "#000000",
            bg_color: anchor.bg_color || "#ffffff",
            format: anchor.format || "auto",
            align: anchor.align || "center",
            valign: anchor.valign || "middle",
            vertical: Boolean(anchor.vertical),
            shrink_to_fit: anchor.shrink_to_fit !== false,
            wrap: Boolean(anchor.wrap),
            borders: ptsDeepClone(anchor.borders || { t: "thin", r: "thin", b: "thin", l: "thin" }),
        };
        this._syncActionStates();
        frappe.show_alert({ message: __("已吸取格式：点击或拖选目标单元格即可应用"), indicator: "blue" });
    }

    _applyFormatPainterToSelection() {
        if (!this.formatPainter || !this.schema) return;
        const snap = this.formatPainter;
        this.formatPainter = null;
        this._mutateSelectedCells((cell) => {
            cell.font_family = snap.font_family;
            cell.font_pt = snap.font_pt;
            cell.bold = snap.bold;
            cell.italic = snap.italic;
            cell.underline = snap.underline;
            cell.text_color = snap.text_color;
            cell.bg_color = snap.bg_color;
            cell.format = snap.format;
            cell.align = snap.align;
            cell.valign = snap.valign;
            cell.vertical = snap.vertical;
            cell.shrink_to_fit = snap.shrink_to_fit;
            cell.wrap = snap.wrap;
            cell.borders = ptsDeepClone(snap.borders);
        });
        this._syncActionStates();
    }

    _setPane(pane = "", restoreFocus = false) {
        const previous = this._pane;
        this._pane = pane;
        for (const [key, trigger, panel] of [["fields", "#pts-field-toggle", "#pts-field-palette-disclosure"],
            ["page", "#pts-page-options", "#pts-inspector-disclosure"]]) {
            this._el(panel).toggleClass("pts-hidden", key !== pane);
            this._el(trigger).attr("aria-expanded", String(key === pane));
            if (!pane && restoreFocus && previous === key) this._el(trigger)[0]?.focus();
        }
        if (pane === "fields") {
            this._el("#pts-field-palette-disclosure")[0]?.scrollTo(0, 0);
            this._el("#pts-field-search").val("");
            this._filterFields("");
            this._el("#pts-field-search")[0]?.focus();
        }
        if (pane === "page") {
            const unbound = this.activeTemplate?.target_doctype?.startsWith("Payroll ") && !this._getSelectedCompanyScope();
            this._el("#pts-inspector-disclosure")[0]?.scrollTo(0, 0);
            this._el(unbound ? "#pts-company-select" : "#pts-paper-size-select")[0]?.focus({ preventScroll: true });
        }
        if (this._canvasReady && this.studioTab === "designer" && !this.previewMode) this._updateDynamicEditorCss();
    }

    _filterFields(query) {
        const text = query.trim().toLowerCase();
        let count = 0;
        this._el(".pts-field-chips").each((_, group) => {
            const start = count;
            for (const button of group.querySelectorAll("button")) {
                const match = `${button.textContent} ${button.dataset.token}`.toLowerCase().includes(text);
                button.hidden = !match;
                if (match) count++;
            }
            group.hidden = group.previousElementSibling.hidden = count === start;
        });
        this._el("#pts-field-summary-count").text(String(count));
        this._el("#pts-no-fields").toggleClass("pts-hidden", count > 0);
    }

    _switchStudioMode(tab) {
        if (tab === "console" && this.studioTab !== "console") this._resetPreviewSource();
        this.studioTab = tab === "console" ? "console" : "designer";
        this._closeContextMenu();
        this._syncActionStates();
        if (this._pane) this._setPane();
        this._announceStatus(this.studioTab === "console" ? __("模板列表") : __("设计画布"));
        if (this.studioTab === "console") {
            this._renderConsoleView();
        } else if (this.schema) {
            this._ensureCanvas();
            if (this.activeTemplate?.target_doctype?.startsWith("Payroll ") && !this._getSelectedCompanyScope()) this._setPane("page");
            else this._updateDynamicEditorCss();
        }
    }

    _renderConsoleView() {
        const esc = frappe.utils.escape_html;
        const rows = this.consoleTemplates || this.templates || [];
        const dtOrder = Object.keys(this.fieldCatalog || {});
        const query = String(this.consoleQuery || "").trim().toLowerCase();
        const needsCompany = (row) => row.target_doctype.startsWith("Payroll ") && !row.company;
        const filtered = rows.filter((tpl) => {
            if (this.consoleStatus === "check" && !needsCompany(tpl)) return false;
            if (this.consoleStatus === "default" && !Number(tpl.is_default)) return false;
            if (this.consoleStatus === "off" && Number(tpl.is_active)) return false;
            if (this.consoleFilterDt && tpl.target_doctype !== this.consoleFilterDt) return false;
            if (!query) return true;
            const hay = `${tpl.template_title || ""} ${tpl.name || ""} ${tpl.template_code || ""} ${tpl.company || ""} ${tpl.target_doctype || ""} ${this.fieldCatalog[tpl.target_doctype]?.label || ""}`.toLowerCase();
            return hay.includes(query);
        });

        const typeOptions = dtOrder.map((dt) => `<option value="${esc(dt)}" ${this.consoleFilterDt === dt ? "selected" : ""}>${esc(this.fieldCatalog[dt].label || dt)}</option>`).join("");
        const statuses = [["", "全部"], ["default", "默认模板"], ["check", "待绑定公司"], ["off", "已停用"]];
        const statusOptions = statuses.map(([value, label]) => `<option value="${value}" ${value === this.consoleStatus ? "selected" : ""}>${label}</option>`).join("");

        const modeMap = { fixed_page: "固定行数", expand: "顺延扩行", card_per_page: "每页1人卡片" };
        const oriMap = { landscape: "横版", portrait: "竖版" };
        const factorySet = new Set(["REIMBURSEMENT-CLASSIC", "PAYROLL-JZ-SUMMARY-A4", "PAYROLL-JZ-SLIP-DL", "PAYROLL-QF-SUMMARY-A4", "PAYROLL-QF-SLIP-A4"]);
        const canEdit = Boolean(this.capabilities.can_edit);
        const canCreate = Boolean(this.capabilities.can_create);
        const canDelete = Boolean(this.capabilities.can_delete);

        const bodyHtml = filtered.map((tpl) => {
            const dtLbl = (this.fieldCatalog[tpl.target_doctype] && this.fieldCatalog[tpl.target_doctype].label) || tpl.target_doctype;
            const isDef = Number(tpl.is_default || 0) === 1;
            const isActive = Number(tpl.is_active ?? 1) === 1;
            const isFactory = factorySet.has(tpl.name);
            const statusHtml = needsCompany(tpl) ? '<span class="pts-status-dot is-review">待绑定公司</span>'
                : !isActive ? '<span class="pts-status-dot is-inactive">已停用</span>' : isDef
                ? `<span class="pts-status-dot is-default">默认使用中</span>`
                : '<span class="pts-status-dot">已启用</span>';
            const verNo = Math.max(1, Number(tpl.current_version || 1));
            const toggleLbl = isActive ? "停用" : "启用";
            const attrs = `data-name="${esc(tpl.name)}" data-dt="${esc(tpl.target_doctype)}"`;
            const title = esc(tpl.template_title || tpl.name);
            const actBtns = [
                (!isDef && canEdit && !needsCompany(tpl)) ? `<button type="button" class="pts-tool-btn pts-con-default-btn" data-name="${esc(tpl.name)}" data-dt="${esc(tpl.target_doctype)}">设为默认</button>` : "",
                (canEdit && !isDef) ? `<button type="button" class="pts-tool-btn pts-con-toggle-btn" data-name="${esc(tpl.name)}" data-active="${isActive ? 0 : 1}">${toggleLbl}</button>` : "",
                `<button type="button" class="pts-tool-btn pts-con-export-btn" data-name="${esc(tpl.name)}">导出备份</button>`,
                canCreate ? `<button type="button" class="pts-tool-btn pts-con-dup-btn" data-name="${esc(tpl.name)}" data-title="${esc(tpl.template_title || tpl.name)}">复制</button>` : "",
                (canDelete && !isFactory) ? `<button type="button" class="pts-tool-btn pts-con-del-btn" data-name="${esc(tpl.name)}" data-title="${esc(tpl.template_title || tpl.name)}">删除</button>` : "",
            ].filter(Boolean).join("");
            return `
                <tr>
                    <td><button type="button" class="pts-console-name-main pts-con-design-btn" ${attrs}>${title}</button>
                        <div class="pts-console-name-sub">${esc(dtLbl)} · ${esc(tpl.template_code || tpl.name)}</div></td>
                    <td>${esc(tpl.company || (needsCompany(tpl) ? "未指定" : "全部公司"))}</td>
                    <td>${esc(tpl.paper_size || "A4")} · ${oriMap[tpl.orientation] || "横版"}
                        <div class="pts-console-name-sub">${modeMap[tpl.pagination_mode] || "顺延扩行"}</div></td>
                    <td>${statusHtml}</td>
                    <td>v${verNo}<div class="pts-console-name-sub">${esc((tpl.modified_str || "").slice(0, 10) || "—")}</div></td>
                    <td><div class="pts-console-actions">
                        <button type="button" class="pts-btn ${needsCompany(tpl) ? "pts-con-design-btn" : "pts-con-preview-btn"}" ${attrs}>${needsCompany(tpl) ? "设置" : "预览"}</button>
                        <details class="pts-row-menu"><summary aria-label="${title}的更多操作">更多</summary>
                            <div class="pts-row-tools">${actBtns}</div></details>
                    </div></td>
                </tr>`;
        }).join("");
        const count = `${filtered.length} 个模板${this.catalogTruncated ? " · 仅筛选前 200 个" : ""}`;
        const content = bodyHtml || '<tr><td colspan="6" class="pts-ver-empty">没有符合条件的模板，请调整筛选条件。</td></tr>';
        if (this._el("#pts-console-search").length) {
            this._el("#pts-console-rows").html(content);
            this._el("#pts-catalog-count").text(count);
            this._el("#pts-console-type").html(`<option value="">全部单据类型</option>${typeOptions}`);
            return;
        }
        this._el("#pts-console-view").html(`
            <div class="pts-console-header">
                <input type="search" class="pts-console-search" id="pts-console-search" aria-label="搜索打印模板" placeholder="搜索模板名称、编码或公司" value="${esc(this.consoleQuery || "")}">
                <select id="pts-console-type" class="pts-select" aria-label="筛选单据类型"><option value="">全部单据类型</option>${typeOptions}</select>
                <select id="pts-console-status" class="pts-select" aria-label="筛选模板状态">${statusOptions}</select>
                <button type="button" class="pts-btn" id="pts-reset">重置</button>
                <span id="pts-catalog-count" role="status">${count}</span>
            </div>
            <div class="pts-console-table-wrap">
                <table class="pts-console-table ashan-layout-managed" data-ashan-layout="page" aria-label="打印模板列表">
                    <colgroup><col class="pts-name-col"><col class="pts-company-col"><col class="pts-paper-col"><col class="pts-state-col"><col class="pts-version-col"><col class="pts-actions-col"></colgroup>
                    <thead><tr><th scope="col">模板名称</th><th scope="col">适用公司</th><th scope="col">纸张与分页</th>
                    <th scope="col">状态</th><th scope="col">版本与更新日期</th><th scope="col">操作</th></tr></thead>
                    <tbody id="pts-console-rows">${content}</tbody>
                </table>
            </div>`);
    }

    _openContextMenu(clientX, clientY) {
        const vw = window.innerWidth || 1280;
        const vh = window.innerHeight || 720;
        this._ctxPos = {
            x: Math.min(Math.max(8, clientX), Math.max(8, vw - 196)),
            y: Math.min(Math.max(8, clientY), Math.max(8, vh - 320)),
        };
        this._updateDynamicEditorCss();
        const items = [
            { act: "copy", label: "复制单元格", shortcut: "Ctrl+C" },
            { act: "paste", label: "粘贴", shortcut: "Ctrl+V" },
            { act: "clear", label: "清空内容", shortcut: "Del" },
            { sep: true },
            { act: "painter", label: "格式刷", shortcut: "" },
            { act: "print_title", label: "设打印标题行", shortcut: "" },
            { act: "mark_detail", label: "标为明细循环区", shortcut: "" },
            { sep: true },
            { act: "merge", label: "合并单元格", shortcut: "" },
            { act: "split", label: "拆分单元格", shortcut: "" },
            { sep: true },
            { act: "ins_row_above", label: "上方插入行", shortcut: "" },
            { act: "ins_row_below", label: "下方插入行", shortcut: "" },
            { act: "del_row", label: "删除选中行", shortcut: "" },
            { act: "ins_col_left", label: "左侧插入列", shortcut: "" },
            { act: "ins_col_right", label: "右侧插入列", shortcut: "" },
            { act: "del_col", label: "删除选中列", shortcut: "" },
        ];
        const esc = frappe.utils.escape_html;
        const html = items.map((it) => (
            it.sep
                ? '<div class="pts-ctx-sep"></div>'
                : `<button type="button" class="pts-ctx-item" data-act="${esc(it.act)}"><span>${esc(it.label)}</span><span>${esc(it.shortcut)}</span></button>`
        )).join("");
        this._el("#pts-ctx-menu").html(html).removeClass("pts-hidden");
    }

    _closeContextMenu() {
        this._el("#pts-ctx-menu").addClass("pts-hidden");
    }

    _insertRow(atRow) {
        this._pushUndo();
        const refRowIdx = Math.max(0, Math.min(this.schema.rows.length - 1, atRow - 1));
        const newH = this.schema.rows[refRowIdx]?.pt || 21.11;
        this.schema.rows.splice(atRow, 0, { pt: newH, repeat: "every_page" });

        const newCells = [];
        for (const cell of this.schema.cells) {
            if (cell.r >= atRow) {
                cell.r += 1;
            } else if ((cell.r + cell.rs) > atRow) {
                cell.rs += 1;
            }
            newCells.push(cell);
        }
        // Create 1x1 cells along columns not covered by vertical spans crossing atRow
        const coveredCols = new Set();
        for (const cell of newCells) {
            if (cell.r <= atRow && (cell.r + cell.rs - 1) >= atRow) {
                for (let cc = cell.c; cc < cell.c + cell.cs; cc += 1) coveredCols.add(cc);
            }
        }
        for (let cc = 0; cc < this.schema.cols.length; cc += 1) {
            if (!coveredCols.has(cc)) {
                newCells.push({
                    r: atRow,
                    c: cc,
                    rs: 1,
                    cs: 1,
                    text: "",
                    font_pt: 10,
                    bold: false,
                    align: "center",
                    valign: "middle",
                    vertical: false,
                    shrink_to_fit: true,
                    wrap: false,
                    borders: { t: "thin", r: cc === this.schema.cols.length - 1 ? "medium" : "thin", b: "thin", l: cc === 0 ? "medium" : "thin" },
                });
            }
        }
        newCells.sort((a, b) => (a.r - b.r) || (a.c - b.c));
        this.schema.cells = newCells;

        if (this.schema.detail_band) {
            const db = this.schema.detail_band;
            if (atRow <= db.start_row) {
                db.start_row += 1;
                db.end_row += 1;
                db.template_row += 1;
            } else if (atRow <= db.end_row) {
                db.end_row += 1;
            }
        }
        this.selection = { r1: atRow, c1: 0, r2: atRow, c2: this.schema.cols.length - 1, anchorR: atRow, anchorC: 0 };
        this._renderEditorCanvas();
    }

    _deleteSelectedRows() {
        const s = this.selection;
        const delCount = s.r2 - s.r1 + 1;
        if (this.schema.rows.length - delCount < 2) {
            frappe.msgprint(__("模板至少需保留 2 行。"));
            return;
        }
        this._pushUndo();
        this.schema.rows.splice(s.r1, delCount);

        const nextCells = [];
        for (const cell of this.schema.cells) {
            const cr2 = cell.r + cell.rs - 1;
            if (cr2 < s.r1) {
                nextCells.push(cell);
            } else if (cell.r > s.r2) {
                cell.r -= delCount;
                nextCells.push(cell);
            } else if (cell.r < s.r1 && cr2 > s.r2) {
                cell.rs -= delCount;
                nextCells.push(cell);
            } else if (cell.r < s.r1 && cr2 >= s.r1) {
                cell.rs = s.r1 - cell.r;
                if (cell.rs >= 1) nextCells.push(cell);
            }
        }
        this.schema.cells = this._backfillMissingCells(nextCells);
        if (this.schema.detail_band) {
            const db = this.schema.detail_band;
            if (s.r2 < db.start_row) {
                db.start_row -= delCount;
                db.end_row -= delCount;
                db.template_row -= delCount;
            } else if (s.r1 <= db.end_row && s.r2 >= db.start_row) {
                if (s.r1 <= db.start_row && s.r2 >= db.end_row) {
                    this.schema.detail_band = null;
                } else {
                    const overlap = Math.min(s.r2, db.end_row) - Math.max(s.r1, db.start_row) + 1;
                    db.end_row = Math.max(db.start_row, db.end_row - overlap);
                }
            }
        }
        const safeR = Math.min(s.r1, this.schema.rows.length - 1);
        this.selection = { r1: safeR, c1: 0, r2: safeR, c2: 0, anchorR: safeR, anchorC: 0 };
        this._renderEditorCanvas();
    }

    _insertCol(atCol) {
        this._pushUndo();
        const refPx = this.schema.cols[Math.max(0, Math.min(this.schema.cols.length - 1, atCol - 1))]?.px || 65;
        this.schema.cols.splice(atCol, 0, { px: refPx });

        const newCells = [];
        for (const cell of this.schema.cells) {
            if (cell.c >= atCol) {
                cell.c += 1;
            } else if ((cell.c + cell.cs) > atCol) {
                cell.cs += 1;
            }
            newCells.push(cell);
        }
        const coveredRows = new Set();
        for (const cell of newCells) {
            if (cell.c <= atCol && (cell.c + cell.cs - 1) >= atCol) {
                for (let rr = cell.r; rr < cell.r + cell.rs; rr += 1) coveredRows.add(rr);
            }
        }
        for (let rr = 0; rr < this.schema.rows.length; rr += 1) {
            if (!coveredRows.has(rr)) {
                newCells.push({
                    r: rr,
                    c: atCol,
                    rs: 1,
                    cs: 1,
                    text: "",
                    font_pt: 10,
                    bold: false,
                    align: "center",
                    valign: "middle",
                    vertical: false,
                    shrink_to_fit: true,
                    wrap: false,
                    borders: { t: rr === 0 ? "medium" : "thin", r: "thin", b: rr === this.schema.rows.length - 1 ? "medium" : "thin", l: "thin" },
                });
            }
        }
        newCells.sort((a, b) => (a.r - b.r) || (a.c - b.c));
        this.schema.cells = newCells;
        this.selection = { r1: 0, c1: atCol, r2: this.schema.rows.length - 1, c2: atCol, anchorR: 0, anchorC: atCol };
        this._renderEditorCanvas();
    }

    _deleteSelectedCols() {
        const s = this.selection;
        const delCount = s.c2 - s.c1 + 1;
        if (this.schema.cols.length - delCount < 2) {
            frappe.msgprint(__("模板至少需保留 2 列。"));
            return;
        }
        this._pushUndo();
        this.schema.cols.splice(s.c1, delCount);

        const nextCells = [];
        for (const cell of this.schema.cells) {
            const cc2 = cell.c + cell.cs - 1;
            if (cc2 < s.c1) {
                nextCells.push(cell);
            } else if (cell.c > s.c2) {
                cell.c -= delCount;
                nextCells.push(cell);
            } else if (cell.c < s.c1 && cc2 > s.c2) {
                cell.cs -= delCount;
                nextCells.push(cell);
            } else if (cell.c < s.c1 && cc2 >= s.c1) {
                cell.cs = s.c1 - cell.c;
                if (cell.cs >= 1) nextCells.push(cell);
            }
        }
        this.schema.cells = this._backfillMissingCells(nextCells);
        const safeC = Math.min(s.c1, this.schema.cols.length - 1);
        this.selection = { r1: 0, c1: safeC, r2: 0, c2: safeC, anchorR: 0, anchorC: safeC };
        this._renderEditorCanvas();
    }

    _backfillMissingCells(cellList) {
        const occ = new Set();
        for (const cell of cellList) {
            for (let rr = cell.r; rr < cell.r + cell.rs; rr += 1) {
                for (let cc = cell.c; cc < cell.c + cell.cs; cc += 1) occ.add(`${rr}:${cc}`);
            }
        }
        const out = cellList.slice();
        for (let rr = 0; rr < this.schema.rows.length; rr += 1) {
            for (let cc = 0; cc < this.schema.cols.length; cc += 1) {
                if (!occ.has(`${rr}:${cc}`)) {
                    out.push({
                        r: rr,
                        c: cc,
                        rs: 1,
                        cs: 1,
                        text: "",
                        font_pt: 10,
                        bold: false,
                        align: "center",
                        valign: "middle",
                        vertical: false,
                        shrink_to_fit: true,
                        wrap: false,
                        borders: { t: "thin", r: "thin", b: "thin", l: "thin" },
                    });
                }
            }
        }
        out.sort((a, b) => (a.r - b.r) || (a.c - b.c));
        return out;
    }

    _applyPerimeterBorder(mode) {
        const targets = this._cellsInSelection();
        if (!targets.length) return;
        this._pushUndo();
        const s = this.selection;
        targets.forEach((cell) => {
            cell.borders = cell.borders || { t: "thin", r: "thin", b: "thin", l: "thin" };
            if (mode === "none") {
                cell.borders = { t: "none", r: "none", b: "none", l: "none" };
            } else if (mode === "thin") {
                cell.borders = { t: "thin", r: "thin", b: "thin", l: "thin" };
            } else if (mode === "dotted") {
                cell.borders = { t: "dotted", r: "thin", b: "dotted", l: "thin" };
            } else if (mode === "outer_med") {
                if (cell.r === s.r1) cell.borders.t = "medium";
                if ((cell.r + cell.rs - 1) === s.r2) cell.borders.b = "medium";
                if (cell.c === s.c1) cell.borders.l = "medium";
                if ((cell.c + cell.cs - 1) === s.c2) cell.borders.r = "medium";
            }
        });
        this._renderEditorCanvas();
    }

    _openInlineCellEditor($td) {
        if (!this.capabilities.can_edit && !this.capabilities.can_create) return;
        const r = Number($td.attr("data-r"));
        const c = Number($td.attr("data-c"));
        const cell = this._findCellAt(r, c);
        if (!cell) return;
        this._inlineInputActive = true;
        const origText = cell.text || "";
        const $inp = $('<input type="text" class="pts-inline-editor">').val(origText);
        $td.empty().append($inp);
        $inp.focus().select();

        const commit = (saveIt) => {
            if (!this._inlineInputActive) return;
            this._inlineInputActive = false;
            const nextVal = $inp.val();
            if (saveIt && nextVal !== origText) {
                this._pushUndo();
                cell.text = nextVal;
            }
            this._renderEditorCanvas();
        };
        $inp.on("keydown", (e) => {
            e.stopPropagation();
            if (e.originalEvent?.isComposing) return;
            if (e.key === "Enter" || e.key === "Escape") {
                e.preventDefault();
                commit(e.key === "Enter");
                this._el("td.pts-cell.is-anchor")[0]?.focus({ preventScroll: true });
            }
        });
        $inp.on("blur", () => commit(true));
    }

    _fitLivePreview() {
        const host = this._el("#pts-preview-stage")[0];
        if (!host?.clientWidth || !this.schema || !this.previewMode) return;
        const cssEl = document.getElementById("ashan-print-studio-dynamic-css");
        if (!cssEl) return;
        const pm = this._computePaperMetrics();
        const available = Math.max(1, host.clientWidth - 36);
        const zoom = this.zoomMode === "auto" ? Math.min(1, available / pm.paperW_px, Math.max(1, host.clientHeight - 36) / pm.paperH_px)
            : this.zoomMode === "width" ? Math.min(1, available / pm.paperW_px) : pm.zoom;
        const style = `#ashan-print-studio-root #pts-preview-stage > .ashan-reim-voucher-sheet { flex: none; box-sizing: border-box; width: ${pm.paperW_px}px; max-width: none; min-height: ${pm.paperH_px}px; padding: ${pm.mTopPx}px ${pm.mRightPx}px ${pm.mBottomPx}px ${pm.mLeftPx}px; zoom: ${zoom}; }`;
        cssEl.textContent = cssEl.textContent.split("/* pts-preview-size */")[0] + "/* pts-preview-size */" + style;
        AshanUI.applyExcelShrinkToFit?.(host);
    }

    async _toggleRealDocPreview(forcePreview = null) {
        const targetMode = forcePreview !== null ? Boolean(forcePreview) : !this.previewMode;
        if (!targetMode) {
            this._previewRequestId += 1;
            this.previewMode = false;
            this._el("#pts-desk-scroll").removeClass("pts-hidden");
            this._el("#pts-preview-stage").addClass("pts-hidden").empty();
            this._syncActionStates();
            this._updateDynamicEditorCss();
            return;
        }
        if (this._pane) this._setPane();
        await this._loadRealPreviewIntoStage();
    }

    async _loadRealPreviewIntoStage() {
        const dt = this.activeTemplate?.target_doctype || "Reimbursement Request";
        const docName = this.activePreviewDoc || "";
        const schema = this.schema;
        if (!schema) return;
        const requestId = ++this._previewRequestId;
        const editRevision = this._editRevision;
        const bootstrapRequestId = this._bootstrapRequestId;
        const templateName = this.activeTemplate?.name || "";
        this._previewLoading = true;
        const $btn = this._el("#pts-btn-toggle-preview").prop("disabled", true);
        $btn.prop("textContent", "生成中…");
        // Never leave the previous document visible while a different preview is loading.
        this._el("#pts-preview-stage").empty().addClass("pts-hidden");
        this._el("#pts-desk-scroll").removeClass("pts-hidden");
        this._updateDynamicEditorCss();
        try {
            const res = await frappe.call({
                method: PTS_API.preview,
                type: "POST",
                args: {
                    schema_json: JSON.stringify(schema),
                    target_doctype: dt,
                    doc_name: docName,
                    template_name: this.activeTemplate?.name || "",
                    company: this._getSelectedCompanyScope(),
                },
            });
            if (requestId !== this._previewRequestId) return;
            if (this.activePreviewDoc !== docName || this._editRevision !== editRevision
                || this._bootstrapRequestId !== bootstrapRequestId
                || (this.activeTemplate?.name || "") !== templateName
                || (this.activeTemplate?.target_doctype || "") !== dt) {
                this.previewMode = false;
                this._syncActionStates();
                this._updateDynamicEditorCss();
                frappe.show_alert({ message: __("预览生成期间画布或模板已变化，已忽略旧预览。"), indicator: "orange" });
                return;
            }
            const payload = res && res.message;
            if (!payload || !payload.html) {
                this.previewMode = false;
                this._syncActionStates();
                this._updateDynamicEditorCss();
                frappe.msgprint(__("预览渲染返回为空。"));
                return;
            }
            this.lastPreviewPayload = payload;
            this.previewMode = true;
            AshanUI.mountExcelPrintCss(payload.css || "");
            this._el("#pts-preview-stage").html(payload.html).removeClass("pts-hidden");
            this._el("#pts-desk-scroll").addClass("pts-hidden");
            this._syncActionStates();
            this._fitLivePreview();
        } catch (err) {
            if (requestId === this._previewRequestId) {
                this.previewMode = false;
                this._syncActionStates();
                this._updateDynamicEditorCss();
                frappe.msgprint((err && err.message) || __("生成真实单据预览失败"));
            }
        } finally {
            if (requestId === this._previewRequestId) {
                this._previewLoading = false;
                $btn.prop("disabled", false).prop("textContent", this.previewMode ? "返回编辑" : "打印预览");
            }
        }
    }

    async _testDirectPrint() {
        const dt = this.activeTemplate?.target_doctype || "Reimbursement Request";
        const docName = this.activePreviewDoc || "";
        const schema = this.schema;
        if (!schema) return;
        const requestId = ++this._directPrintRequestId;
        const actionContext = this._captureEditorContext();
        const schemaSnapshot = ptsDeepClone(schema);
        const schemaJson = JSON.stringify(schemaSnapshot);
        const $btn = this._el("#pts-btn-test-print").prop("disabled", true);
        try {
            const res = await frappe.call({
                method: PTS_API.preview,
                type: "POST",
                args: {
                    schema_json: schemaJson,
                    target_doctype: dt,
                    doc_name: docName,
                    template_name: this.activeTemplate?.name || "",
                    company: this._getSelectedCompanyScope(),
                },
            });
            if (requestId !== this._directPrintRequestId) return;
            if (!this._isEditorContextCurrent(actionContext)
                || this.activePreviewDoc !== docName
                || JSON.stringify(this.schema || null) !== schemaJson) {
                frappe.show_alert({ message: __("测试打印生成期间画布、模板或示例单据已变化，已忽略旧打印任务。"), indicator: "orange" });
                return;
            }
            const payload = res && res.message;
            if (payload && payload.html) {
                AshanUI.printExcelPayload(payload, `${docName || dt} - 模板测试打印`);
            } else {
                frappe.msgprint(__("测试打印返回为空。"));
            }
        } catch (err) {
            if (requestId === this._directPrintRequestId) {
                frappe.msgprint((err && err.message) || __("测试打印失败"));
            }
        } finally {
            if (requestId === this._directPrintRequestId) $btn.prop("disabled", false);
        }
    }

    async _saveTemplate() {
        if (this._savingTemplate) return false;
        const title = String(this._el("#pts-title-input").val() || "").trim();
        if (!title) {
            frappe.msgprint(__("请填写模板名称。"));
            return false;
        }
        const changeNote = String(this._el("#pts-change-note-input").val() || "").trim();
        const saveRevision = this._editRevision;
        const saveBootstrapRequestId = this._bootstrapRequestId;
        const saveTemplateName = this.activeTemplate?.name || "";
        const saveDocType = this.activeTemplate?.target_doctype || "Reimbursement Request";
        this._savingTemplate = true;
        this._syncActionStates();
        const $btn = this._el("#pts-btn-save").prop("disabled", true).text("保存中…");
        try {
            const res = await frappe.call({
                method: PTS_API.save,
                type: "POST",
                args: {
                    template_name: this.activeTemplate?.name || "",
                    template_title: title,
                    target_doctype: this.activeTemplate?.target_doctype || "Reimbursement Request",
                    company: this._el("#pts-company-select").val() || "",
                    is_default: this.activeTemplate?.is_default || 0,
                    is_active: 1,
                    schema_json: JSON.stringify(this.schema),
                    change_note: changeNote,
                    expected_modified: this.activeTemplate?.modified || "",
                    source_action: this._pendingSourceAction || "保存修改",
                },
            });
            const msg = (res && res.message) || {};
            if (!msg.template) {
                frappe.msgprint(msg.message || __("保存模板失败：服务器未返回模板。"));
                return false;
            }
            const currentTemplateName = this.activeTemplate?.name || "";
            const currentDocType = this.activeTemplate?.target_doctype || "";
            if (this._bootstrapRequestId !== saveBootstrapRequestId
                || currentTemplateName !== saveTemplateName
                || currentDocType !== saveDocType) {
                frappe.show_alert({ message: __("已保存提交时的模板内容；当前已切换到其他模板，未覆盖当前画布。"), indicator: "green" });
                return false;
            }
            this.activeTemplate = msg.template;
            if (this._editRevision !== saveRevision) {
                this._markDirty(true);
                frappe.show_alert({ message: __("提交时的模板内容已保存；保存期间的新修改仍保留在画布中，请再次保存。"), indicator: "orange" });
                return false;
            }
            this.schema = ptsDeepClone(msg.template.schema);
            this.undoStack = [];
            this._pendingSourceAction = "保存修改";
            this._el("#pts-change-note-input").val("");
            this._markDirty(false);
            frappe.show_alert({ message: msg.message || __("模板已保存生效"), indicator: "green" });
            return await this.loadBootstrap(msg.template.name, msg.template.target_doctype);
        } catch (err) {
            frappe.msgprint((err && err.message) || __("保存模板失败"));
            return false;
        } finally {
            this._savingTemplate = false;
            $btn.text("保存");
            this._syncActionStates();
        }
    }

    _isVersionPreviewRequestCurrent(templateName, requestId) {
        return Boolean(
            requestId === this._versionPreviewRequestId
            && (this.activeTemplate?.name || "") === templateName
            && this._versionPreviewSession?.active
        );
    }

    _isVersionPreviewSessionCurrent(session, requestId = null) {
        return Boolean(
            session
            && session.active
            && this._versionPreviewSession === session
            && (requestId === null || session.requestId === requestId)
        );
    }

    _restoreVersionPreviewCss(session) {
        if (!session || session.cssRestored) return;
        session.cssRestored = true;
        const styleId = "ashan-excel-print-dynamic-css";
        const styleEl = document.getElementById(styleId);
        const currentPreviewCss = this.previewMode && this.lastPreviewPayload
            ? String(this.lastPreviewPayload.css || "")
            : "";
        if (currentPreviewCss) {
            AshanUI.mountExcelPrintCss(currentPreviewCss);
            return;
        }
        if (session.previousStyleExists) {
            if (styleEl) {
                styleEl.textContent = session.previousCss;
            } else {
                AshanUI.mountExcelPrintCss(session.previousCss);
            }
        } else if (styleEl) {
            styleEl.remove();
        }
    }

    async _openVersionsModal() {
        const tplName = this.activeTemplate?.name;
        if (!tplName) return;

        const previousSession = this._versionPreviewSession;
        this._versionPreviewRequestId += 1;
        if (previousSession) {
            previousSession.active = false;
            previousSession.requestId += 1;
            this._restoreVersionPreviewCss(previousSession);
            this._versionPreviewSession = null;
        }
        $(".pts-ver-dialog-wrapper").remove();
        const esc = frappe.utils.escape_html;
        const canEdit = Boolean(this.capabilities.can_edit);
        const dlg = new frappe.ui.Dialog({
            title: __("历史版本与回滚 - {0}", [this.activeTemplate?.template_title || tplName]),
            size: "extra-large",
            static: true,
            secondary_action_label: __("关闭"),
            secondary_action: () => dlg.hide(),
        });
        dlg.$wrapper.addClass("pts-ver-dialog-wrapper");
        dlg.$body.html(`
            <div class="pts-ver-modal-root" id="pts-ver-modal-root">
                <div class="pts-ver-empty">正在加载版本记录...</div>
            </div>
        `);
        const $root = dlg.$body.find("#pts-ver-modal-root");
        const previousStyle = document.getElementById("ashan-excel-print-dynamic-css");
        const previewSession = {
            active: true,
            requestId: 0,
            cssRestored: false,
            previousStyleExists: Boolean(previousStyle),
            previousCss: previousStyle?.textContent || "",
        };
        this._versionPreviewSession = previewSession;
        dlg.onhide = () => {
            previewSession.active = false;
            previewSession.requestId += 1;
            if (this._versionPreviewSession === previewSession) {
                this._restoreVersionPreviewCss(previewSession);
                this._versionPreviewSession = null;
            }
            $root.off().removeAttr("id");
            window.setTimeout(() => {
                if (dlg.$wrapper && !dlg.$wrapper.hasClass("show")) {
                    dlg.$wrapper.remove();
                }
            }, 220);
        };
        dlg.show();

        let versionsData = null;

        const renderListView = (payload) => {
            const list = payload.versions || [];
            const dirtyHtml = this.dirty
                ? `<div class="pts-ver-dirty-banner">当前画布存在未保存调整，回滚操作将直接放弃草稿并基于所选版本生成最新版生效。</div>`
                : "";
            const rowsHtml = list.map((ver) => {
                const isVirtual = ver.name === "__virtual_current__";
                const curTag = ver.is_current ? `<span class="pts-ver-badge-cur">当前生效</span>` : "";
                const noteTxt = ver.change_note ? esc(ver.change_note) : "-";
                const canRollbackRow = !ver.is_current && !isVirtual && canEdit;
                const rbBtn = canRollbackRow
                    ? `<button type="button" class="pts-ver-act-btn is-rollback pts-ver-rollback-btn" data-ver-name="${esc(ver.name)}" data-ver-no="${ver.version_no}">回滚</button>`
                    : "";
                return `
                    <tr>
                        <td class="pts-ver-num-col">v${ver.version_no}${curTag}</td>
                        <td class="pts-ver-time-col">${esc(ver.saved_at)}</td>
                        <td>${esc(ver.modified_by_name)}</td>
                        <td>${esc(ver.source_action)}</td>
                        <td>${esc(ver.change_summary)}</td>
                        <td>${noteTxt}</td>
                        <td class="pts-ver-act-cell">
                            <button type="button" class="pts-ver-act-btn pts-ver-preview-btn" data-ver-name="${esc(ver.name)}" data-ver-no="${ver.version_no}" data-cur="${ver.is_current ? "1" : "0"}">预览</button>
                            ${rbBtn}
                        </td>
                    </tr>
                `;
            }).join("");

            $root.html(`
                <div class="pts-ver-list-view">
                    <div class="pts-ver-summary-bar">
                        <span>当前生效：v${payload.current_version} · 最多保留 ${payload.max_keep} 版历史记录</span>
                        <span>${payload.has_factory_backup ? "出厂默认备份：永久保留" : ""}</span>
                    </div>
                    ${dirtyHtml}
                    <div class="pts-ver-table-wrap">
                        <table class="pts-ver-table">
                            <thead>
                                <tr>
                                    <th>版本</th>
                                    <th>保存时间</th>
                                    <th>修改人</th>
                                    <th>来源</th>
                                    <th>自动变更摘要</th>
                                    <th>备注</th>
                                    <th>操作</th>
                                </tr>
                            </thead>
                            <tbody>${rowsHtml || '<tr><td colspan="7" class="pts-ver-empty">暂无历史版本</td></tr>'}</tbody>
                        </table>
                    </div>
                </div>
                <div class="pts-ver-preview-view pts-hidden">
                    <div class="pts-ver-preview-bar">
                        <span class="pts-ver-preview-meta" id="pts-ver-preview-meta">-</span>
                        <div class="pts-ver-preview-actions">
                            <button type="button" class="pts-ver-btn" id="pts-ver-back-list-btn">返回列表</button>
                            <button type="button" class="pts-ver-btn is-primary" id="pts-ver-commit-rollback-btn">回滚到此版本</button>
                        </div>
                    </div>
                    <div class="pts-ver-preview-stage" id="pts-ver-preview-stage"></div>
                </div>
            `);
        };

        const executeRollback = async (verName, verNo, $triggerBtn) => {
            const actionContext = this._captureEditorContext();
            const expectedModified = this.activeTemplate?.modified || "";
            const confirmation = this.dirty
                ? __("\u5f53\u524d\u753b\u5e03\u6709\u672a\u4fdd\u5b58\u4fee\u6539\u3002\u56de\u6eda\u5c06\u4e22\u5f03\u8fd9\u4e9b\u4fee\u6539\u5e76\u6062\u590d\u6240\u9009\u5386\u53f2\u7248\u672c\uff0c\u662f\u5426\u7ee7\u7eed\uff1f")
                : __("\u786e\u5b9a\u56de\u6eda\u5230\u5386\u53f2\u7248\u672c v{0} \u5417\uff1f\u6b64\u64cd\u4f5c\u4f1a\u751f\u6210\u65b0\u7684\u751f\u6548\u7248\u672c\u3002", [verNo]);
            if (!(await this._confirmEditorContext(confirmation, actionContext))) return;
            if ($triggerBtn) $triggerBtn.prop("disabled", true);
            $root.find("button").prop("disabled", true);
            try {
                const res = await frappe.call({
                    method: PTS_API.rollbackVersion,
                    type: "POST",
                    args: {
                        template_name: tplName,
                        version_name: verName,
                        change_note: String(this._el("#pts-change-note-input").val() || "").trim(),
                        expected_modified: expectedModified,
                    },
                });
                const msg = (res && res.message) || {};
                if (msg.template) {
                    if (!this._isEditorContextCurrent(actionContext)) {
                        frappe.show_alert({ message: __("\u5386\u53f2\u7248\u672c\u5df2\u5728\u670d\u52a1\u5668\u56de\u6eda\uff0c\u4f46\u64cd\u4f5c\u671f\u95f4\u5f53\u524d\u753b\u5e03\u5df2\u53d8\u5316\uff1b\u5df2\u4fdd\u7559\u5f53\u524d\u7f16\u8f91\u3002"), indicator: "orange" });
                        return;
                    }
                    this.activeTemplate = msg.template;
                    this.schema = ptsDeepClone(msg.template.schema);
                    this.undoStack = [];
                    this._pendingSourceAction = "\u4fdd\u5b58\u4fee\u6539";
                    this._el("#pts-change-note-input").val("");
                    this._markDirty(false);
                    $root.off().removeAttr("id");
                    dlg.hide();
                    frappe.show_alert({ message: msg.message || __("\u5df2\u56de\u6eda\u5230 v{0}", [verNo]), indicator: "green" });
                    await this.loadBootstrap(msg.template.name, msg.template.target_doctype);
                }
            } catch (err) {
                frappe.msgprint((err && err.message) || __("\u56de\u6eda\u5386\u53f2\u7248\u672c\u5931\u8d25"));
            } finally {
                $root.find("button").prop("disabled", false);
            }
        };        $root.on("click", ".pts-ver-rollback-btn", (e) => {
            const $b = $(e.currentTarget);
            executeRollback($b.attr("data-ver-name"), $b.attr("data-ver-no"), $b);
        });

        $root.on("click", ".pts-ver-preview-btn", async (e) => {
            const $b = $(e.currentTarget);
            const verName = $b.attr("data-ver-name");
            const verNo = $b.attr("data-ver-no");
            const isCur = $b.attr("data-cur") === "1";
            const requestId = ++previewSession.requestId;
            const globalRequestId = ++this._versionPreviewRequestId;
            $b.prop("disabled", true);
            try {
                const res = await frappe.call({
                    method: PTS_API.previewVersion,
                    type: "POST",
                    args: {
                        template_name: tplName,
                        version_name: verName,
                        doc_name: this.activePreviewDoc || "",
                    },
                });
                if (!this._isVersionPreviewSessionCurrent(previewSession, requestId)
                    || !this._isVersionPreviewRequestCurrent(tplName, globalRequestId)) return;
                const payload = (res && res.message) || {};
                const vi = payload.version_info || {};
                AshanUI.mountExcelPrintCss(payload.css || "");
                $root.find("#pts-ver-preview-meta").text(
                    `预览 v${vi.version_no || verNo} · ${vi.modified_by_name || "-"} · ${vi.saved_at || "-"} · ${vi.change_summary || ""}`
                );
                const $stage = $root.find("#pts-ver-preview-stage").html(payload.html || "");
                if (AshanUI.applyExcelShrinkToFit) {
                    AshanUI.applyExcelShrinkToFit($stage[0]);
                }
                const $commitBtn = $root.find("#pts-ver-commit-rollback-btn");
                $commitBtn
                    .attr("data-ver-name", verName)
                    .attr("data-ver-no", verNo)
                    .toggleClass("pts-hidden", isCur || !canEdit || verName === "__virtual_current__");
                $root.find(".pts-ver-list-view").addClass("pts-hidden");
                $root.find(".pts-ver-preview-view").removeClass("pts-hidden");
            } catch (err) {
                if (this._isVersionPreviewSessionCurrent(previewSession, requestId)
                    && this._isVersionPreviewRequestCurrent(tplName, globalRequestId)) {
                    frappe.msgprint((err && err.message) || __("加载历史版本预览失败"));
                }
            } finally {
                if (this._isVersionPreviewSessionCurrent(previewSession, requestId)) {
                    $b.prop("disabled", false);
                }
            }
        });

        $root.on("click", "#pts-ver-back-list-btn", () => {
            $root.find(".pts-ver-preview-view").addClass("pts-hidden");
            $root.find(".pts-ver-list-view").removeClass("pts-hidden");
        });

        $root.on("click", "#pts-ver-commit-rollback-btn", (e) => {
            const $b = $(e.currentTarget);
            executeRollback($b.attr("data-ver-name"), $b.attr("data-ver-no"), $b);
        });

        try {
            const res = await frappe.call({
                method: PTS_API.versions,
                args: { template_name: tplName },
            });
            if (!this._isVersionPreviewSessionCurrent(previewSession)) return;
            versionsData = (res && res.message) || {};
            renderListView(versionsData);
        } catch (err) {
            if (this._isVersionPreviewSessionCurrent(previewSession)) {
                $root.html(`<div class="pts-ver-empty">${esc((err && err.message) || "加载版本记录失败")}</div>`);
            }
        }
    }

    bindEvents() {
        const root = this.$body;

        root.on("click", "#pts-field-toggle", () => this._setPane(this._pane === "fields" ? "" : "fields"));
        root.on("click", "#pts-page-options", () => this._setPane(this._pane === "page" ? "" : "page"));
        root.on("click", "#pts-btn-close-fields, #pts-btn-close-page", () => this._setPane("", true));
        root.on("input", "#pts-field-search", e => this._filterFields(e.currentTarget.value));
        root.on("keydown", "#pts-field-search", e => {
            if (e.key !== "Enter" || e.originalEvent?.isComposing) return;
            e.preventDefault();
            this._el(".pts-field-chip:visible").first().trigger("click");
        });
        root.on("keydown", e => {
            if (e.key !== "Escape" || e.originalEvent?.isComposing || this._inlineInputActive) return;
            const openMenu = this._el("#pts-management-actions[open], #pts-format-ribbon[open]")[0];
            if (openMenu) {
                openMenu.open = false;
                openMenu.querySelector("summary")?.focus();
            } else if (this._pane) this._setPane("", true);
            else if (this.previewMode) this._toggleRealDocPreview(false);
        });
        root.on("click", ".pts-ribbon button, .pts-action-menu button", e => {
            $(e.currentTarget).closest("details").prop("open", false);
        });
        root.on("focusin", "#pts-cell-text-input", e => {
            this._editingText = { initial: e.currentTarget.value, changed: false, dirty: this.dirty };
        });
        root.on("focusout", "#pts-cell-text-input", e => {
            const { selectionStart, selectionEnd, value } = e.currentTarget;
            this._fieldCursor = { selectionStart, selectionEnd, value, target: this.activeBandTarget || this.selection };
            this._editingText = null;
        });
        root.on("keydown", "#pts-cell-text-input", e => {
            if (e.originalEvent?.isComposing || e.shiftKey || !["Escape", "Enter"].includes(e.key)) return;
            e.preventDefault();
            e.stopPropagation();
            if (e.key === "Escape" && this._editingText?.changed) {
                this.schema = this.undoStack.pop();
                this.redoStack = this._editingText.redo;
                if (this._editingText.oldest) this.undoStack.unshift(this._editingText.oldest);
                this._markDirty(this._editingText.dirty);
                e.currentTarget.value = this._editingText.initial;
                this._syncPageSettingsInputs();
                this._renderEditorCanvas();
            }
            e.currentTarget.blur();
            this._el("td.pts-cell.is-anchor")[0]?.focus({ preventScroll: true });
        });
        // Top meta switches
        root.on("change", "#pts-template-select", (e) => {
            const nextName = $(e.currentTarget).val();
            if (nextName && (!this.activeTemplate || nextName !== this.activeTemplate.name)) {
                this.loadBootstrap(nextName, "", { selector: "#pts-template-select", previousValue: this.activeTemplate?.name || "" });
            }
        });

        root.on("change", "#pts-doctype-select", (e) => {
            const nextDt = $(e.currentTarget).val();
            if (nextDt) {
                this.loadBootstrap("", nextDt, {
                    selector: "#pts-doctype-select",
                    previousValue: this.activeTemplate?.target_doctype || "Reimbursement Request",
                    beforeLoad: () => { this.activePreviewDoc = ""; },
                });
            }
        });

        root.on("change", "#pts-company-select", () => {
            this._resetPreviewSource();
            this._markDirty(true);
        });
        root.on("input", "#pts-title-input", () => {
            this._markDirty(true);
        });

        root.on("change", "#pts-sample-doc-select", (e) => {
            this.activePreviewDoc = $(e.currentTarget).val() || "";
            if (this.previewMode || this._previewLoading) {
                this._loadRealPreviewIntoStage();
            }
        });

        root.on("change", "#pts-paper-size-select, #pts-orientation-select, #pts-pagination-select", () => {
            if (!this.schema) return;
            this._pushUndo();
            this.schema.paper_size = this._el("#pts-paper-size-select").val() || "A4";
            this.schema.orientation = this._el("#pts-orientation-select").val() || "landscape";
            this.schema.pagination_mode = this._el("#pts-pagination-select").val() || "expand";
            if (this.schema.paper_size !== "Custom") {
                const dims = this._resolvePaperDims();
                this.schema.paper_width_mm = dims.w_mm;
                this.schema.paper_height_mm = dims.h_mm;
            }
            this._syncPageSettingsInputs();
            this._renderEditorCanvas();
        });

        root.on("change", "#pts-paper-w-input, #pts-paper-h-input", () => {
            if (!this.schema) return;
            this._pushUndo();
            const w = Math.max(50, Math.min(600, Number(this._el("#pts-paper-w-input").val()) || 210));
            const h = Math.max(50, Math.min(600, Number(this._el("#pts-paper-h-input").val()) || 297));
            this.schema.paper_width_mm = +w.toFixed(1);
            this.schema.paper_height_mm = +h.toFixed(1);
            this._renderEditorCanvas();
        });

        root.on("change", "#pts-m-top, #pts-m-bottom, #pts-m-left, #pts-m-right", () => {
            if (!this.schema) return;
            this._pushUndo();
            const clampM = (sel, def) => {
                const raw = this._el(sel).val();
                if (raw === "" || raw === null || raw === undefined) return def;
                return Math.max(0, Math.min(50, +(Number(raw) || 0).toFixed(1)));
            };
            this.schema.margins_mm = {
                top: clampM("#pts-m-top", 7.6),
                bottom: clampM("#pts-m-bottom", 11.4),
                left: clampM("#pts-m-left", 7.6),
                right: clampM("#pts-m-right", 7.6),
            };
            this._renderEditorCanvas();
        });

        root.on("change", "#pts-zoom-select", () => {
            this.zoomMode = this._el("#pts-zoom-select").val() || "auto";
            if (this.previewMode) this._fitLivePreview();
            else this._updateDynamicEditorCss();
        });

        root.on("click", "#pts-btn-fit-paper-width", () => {
            this._fitColumnsToPaperWidth();
        });

        const syncBandSlotDom = (bar, slot, txt) => {
            const $slot = this._el(`.pts-band-slot[data-bar="${bar}"][data-slot="${slot}"]`);
            $slot.text(txt || "");
        };

        root.on("input", "#pts-hdr-left, #pts-hdr-center, #pts-hdr-right", () => {
            if (!this.schema) return;
            this.schema.header = Object.assign({}, this.schema.header || { font_pt: 9, bold: false }, {
                left: String(this._el("#pts-hdr-left").val() || ""),
                center: String(this._el("#pts-hdr-center").val() || ""),
                right: String(this._el("#pts-hdr-right").val() || ""),
            });
            ["left", "center", "right"].forEach((s) => syncBandSlotDom("header", s, this.schema.header[s]));
            this._markDirty(true);
        });

        root.on("input", "#pts-ftr-left, #pts-ftr-center, #pts-ftr-right", () => {
            if (!this.schema) return;
            this.schema.footer = Object.assign({}, this.schema.footer || { font_pt: 9, bold: false }, {
                left: String(this._el("#pts-ftr-left").val() || ""),
                center: String(this._el("#pts-ftr-center").val() || ""),
                right: String(this._el("#pts-ftr-right").val() || ""),
            });
            ["left", "center", "right"].forEach((s) => syncBandSlotDom("footer", s, this.schema.footer[s]));
            this._markDirty(true);
        });

        root.on("click", ".pts-band-slot", (e) => {
            if (this._inlineInputActive) return;
            const $slot = $(e.currentTarget);
            const bar = $slot.attr("data-bar");
            const slot = $slot.attr("data-slot");
            this.activeBandTarget = { bar, slot };
            this._el(".pts-band-slot").removeClass("is-active");
            $slot.addClass("is-active");
            this._el("#pts-editor-stage td.pts-cell").removeClass("is-sel is-anchor");
            this._el(".pts-col-ruler-th").removeClass("is-col-sel");
            this._el(".pts-row-ruler-td").removeClass("is-row-sel");
            this._syncInspectorAndRibbon();
        });

        root.on("dblclick", ".pts-band-slot", (e) => {
            if (!this.capabilities.can_edit && !this.capabilities.can_create) return;
            const $slot = $(e.currentTarget);
            const bar = $slot.attr("data-bar");
            const slot = $slot.attr("data-slot");
            this.activeBandTarget = { bar, slot };
            this._inlineInputActive = true;
            const origVal = String((this.schema[bar] && this.schema[bar][slot]) || "");
            const $inp = $('<input type="text" class="pts-inline-editor">').val(origVal);
            $slot.empty().append($inp);
            $inp.focus().select();
            const commit = (saveIt) => {
                if (!this._inlineInputActive) return;
                this._inlineInputActive = false;
                const nextVal = String($inp.val() || "");
                if (saveIt && nextVal !== origVal) {
                    this._pushUndo();
                    this.schema[bar] = this.schema[bar] || { left: "", center: "", right: "", font_pt: 9, bold: false };
                    this.schema[bar][slot] = nextVal;
                    this._syncPageSettingsInputs();
                }
                this._renderEditorCanvas();
            };
            $inp.on("keydown", (ev) => {
                ev.stopPropagation();
                if (ev.originalEvent?.isComposing) return;
            if (ev.key === "Enter") commit(true);
                else if (ev.key === "Escape") commit(false);
            });
            $inp.on("blur", () => commit(true));
        });

        // Mode Switch & Undo / Redo
        root.on("click", "#pts-mode-designer", () => this._switchStudioMode("designer"));
        root.on("click", "#pts-mode-console", () => this._switchStudioMode("console"));

        root.on("click", "#pts-btn-undo", () => {
            if (!this.undoStack.length) return;
            if (this.schema) {
                this.redoStack.push(ptsDeepClone(this.schema));
                if (this.redoStack.length > 40) this.redoStack.shift();
            }
            this.schema = this.undoStack.pop();
            this._renderEditorCanvas();
            this._syncPageSettingsInputs();
            this._markDirty(true);
        });
        root.on("click", "#pts-btn-redo", () => this._redo());

        root.on("click", "#pts-btn-save", () => this._saveTemplate());
        root.on("click", "#pts-btn-versions", () => this._openVersionsModal());
        root.on("click", "#pts-btn-toggle-preview", () => this._toggleRealDocPreview());
        root.on("click", "#pts-btn-test-print", () => this._testDirectPrint());

        root.on("click", "#pts-btn-new-blank", async () => {
            if (!(await this._confirmDiscardChanges("新建模板"))) return;
            const dt = this.consoleFilterDt && this.studioTab === "console" ? this.consoleFilterDt : this._el("#pts-doctype-select").val() || "Purchase Order";
            frappe.prompt(
                [
                    { fieldname: "template_title", label: "新模板名称", fieldtype: "Data", reqd: 1, default: `${dt} 打印单` },
                    { fieldname: "target_doctype", label: "适用单据类型", fieldtype: "Select", options: Object.keys(this.fieldCatalog).join("\n"), default: dt, reqd: 1 },
                    { fieldname: "company", label: "适用公司（薪资模板必选）", fieldtype: "Select", options: ["", ...this.allowedCompanies].join("\n") },
                ],
                async (vals) => {
                    const actionContext = this._captureEditorContext();
                    const sourceSchema = this.schema ? ptsDeepClone(this.schema) : null;
                    try {
                        const bRes = await frappe.call({ method: PTS_API.bootstrap, args: { target_doctype: vals.target_doctype } });
                        const draftSchema = bRes?.message?.active_template?.schema
                            || (this._isEditorContextCurrent(actionContext) ? sourceSchema : null);
                        if (!draftSchema) {
                            frappe.msgprint(__("目标单据类型没有可用的基础模板，且当前画布已发生变化；未创建新模板。"));
                            return;
                        }
                        const res = await frappe.call({
                            method: PTS_API.duplicate,
                            type: "POST",
                            args: {
                                target_doctype: vals.target_doctype,
                                company: vals.company || "",
                                new_title: vals.template_title,
                                schema_json: JSON.stringify(draftSchema),
                            },
                        });
                        if (res?.message?.template?.name) {
                            if (!this._isEditorContextCurrent(actionContext)) {
                                frappe.show_alert({ message: __("新模板已创建，但当前画布已变化，未自动切换。"), indicator: "orange" });
                                return;
                            }
                            if (await this.loadBootstrap(res.message.template.name, vals.target_doctype, { confirmed: true })) this._switchStudioMode("designer");
                        }
                    } catch (err) {
                        frappe.msgprint((err && err.message) || __("新建打印模板失败"));
                    }
                },
                __("新建打印模板"),
                __("创建")
            );
        });

        root.on("click", "#pts-btn-duplicate", () => {
            frappe.prompt(
                [{ fieldname: "new_title", label: "另存模板名称", fieldtype: "Data", reqd: 1, default: `${this._el("#pts-title-input").val() || "模板"} 副本` }],
                async (vals) => {
                    const actionContext = this._captureEditorContext();
                    const targetDoctype = this.activeTemplate?.target_doctype || "Reimbursement Request";
                    const company = this._getSelectedCompanyScope();
                    const sourceSchema = this.schema ? ptsDeepClone(this.schema) : null;
                    try {
                        const res = await frappe.call({
                            method: PTS_API.duplicate,
                            type: "POST",
                            args: {
                                target_doctype: targetDoctype,
                                new_title: vals.new_title,
                                company,
                                schema_json: JSON.stringify(sourceSchema),
                            },
                        });
                        if (res?.message?.template?.name) {
                            frappe.show_alert({ message: __("已另存为新模板"), indicator: "green" });
                            if (!this._isEditorContextCurrent(actionContext)) {
                                frappe.show_alert({ message: __("副本已创建，但当前画布已变化，未自动切换。"), indicator: "orange" });
                                return;
                            }
                            await this.loadBootstrap(res.message.template.name, res.message.template.target_doctype);
                        }
                    } catch (err) {
                        frappe.msgprint((err && err.message) || __("另存模板失败"));
                    }
                },
                __("另存为新模板"),
                __("确定另存")
            );
        });

        root.on("click", "#pts-btn-set-default", async () => {
            if (!this.activeTemplate?.name) return;
            try {
                if (this.dirty && !(await this._saveTemplate())) return;
                const templateName = this.activeTemplate?.name || "";
                const targetDoctype = this.activeTemplate?.target_doctype || "";
                const actionContext = this._captureEditorContext();
                const res = await frappe.call({
                    method: PTS_API.setDefault,
                    type: "POST",
                    args: { template_name: templateName },
                });
                if (!this._isEditorContextCurrent(actionContext)) {
                    frappe.show_alert({ message: __("已设为默认，但操作期间当前画布或模板已变化，未自动刷新。"), indicator: "orange" });
                    return;
                }
                frappe.show_alert({ message: res?.message?.message || __("已设为默认"), indicator: "green" });
                await this.loadBootstrap(templateName, targetDoctype, { confirmed: true });
            } catch (err) {
                frappe.msgprint((err && err.message) || __("设默认失败"));
            }
        });

        root.on("click", "#pts-btn-reset-factory", async () => {
            if (!this.activeTemplate?.name || !(await this._confirmDiscardChanges("恢复出厂格式"))) return;
            const actionContext = this._captureEditorContext();
            const templateName = actionContext.templateName;
            const expectedModified = this.activeTemplate?.modified || "";
            const confirmation = __("确定要将【{0}】恢复为系统出厂默认格式吗？原修改记录仍保留在历史版本中。", [this.activeTemplate.template_title]);
            if (!(await this._confirmEditorContext(confirmation, actionContext))) return;
            try {
                const res = await frappe.call({
                    method: PTS_API.resetFactory,
                    type: "POST",
                    args: {
                        template_name: templateName,
                        expected_modified: expectedModified,
                    },
                });
                if (!res?.message?.schema) return;
                if (!this._isEditorContextCurrent(actionContext)) {
                    frappe.show_alert({ message: __("出厂格式已在服务器生效，但操作期间当前画布或模板已变化，未覆盖当前编辑。"), indicator: "orange" });
                    return;
                }
                this.activeTemplate = res.message.template || this.activeTemplate;
                this.schema = res.message.schema;
                this.undoStack = [];
                this._syncPageSettingsInputs();
                this._renderEditorCanvas();
                this._markDirty(false);
                frappe.show_alert({ message: res.message.message, indicator: "green" });
            } catch (err) {
                frappe.msgprint((err && err.message) || __("恢复出厂失败"));
            }
        });

        root.on("click", "#pts-btn-delete", async () => {
            if (!this.activeTemplate?.name || !(await this._confirmDiscardChanges("删除模板"))) return;
            const actionContext = this._captureEditorContext();
            const templateName = actionContext.templateName;
            const targetDoctype = actionContext.targetDoctype;
            const confirmation = __("确定删除模板【{0}】吗？", [this.activeTemplate.template_title]);
            if (!(await this._confirmEditorContext(confirmation, actionContext))) return;
            try {
                await frappe.call({
                    method: PTS_API.del,
                    type: "POST",
                    args: { template_name: templateName },
                });
                frappe.show_alert({ message: __("已删除模板"), indicator: "green" });
                if (this._isEditorContextCurrent(actionContext)) {
                    await this.loadBootstrap("", targetDoctype, { confirmed: true });
                } else {
                    frappe.show_alert({ message: __("模板已删除，但操作期间当前画布已变化；未刷新以保护当前内容。"), indicator: "orange" });
                }
            } catch (err) {
                frappe.msgprint((err && err.message) || __("删除模板失败"));
            }
        });

        root.on("click", "#pts-btn-import-xlsx", () => {
            this._el("#pts-xlsx-file-input").val("").trigger("click");
        });

        root.on("change", "#pts-xlsx-file-input", async (e) => {
            const file = e.target.files && e.target.files[0];
            if (!file || !(await this._confirmDiscardChanges("导入并覆盖画布"))) {
                $(e.currentTarget).val("");
                return;
            }
            const importRequestId = ++this._xlsxImportRequestId;
            const editRevision = this._editRevision;
            const bootstrapRequestId = this._bootstrapRequestId;
            const templateName = this.activeTemplate?.name || "";
            const targetDoctype = this.activeTemplate?.target_doctype || "Reimbursement Request";
            const company = this._getSelectedCompanyScope();
            const paginationMode = this.schema?.pagination_mode || "expand";
            const $btn = this._el("#pts-btn-import-xlsx").prop("disabled", true).text("正在导入...");
            const reader = new FileReader();
            reader.onload = async (ev) => {
                try {
                    const res = await frappe.call({
                        method: PTS_API.importXlsx,
                        type: "POST",
                        args: {
                            file_b64: String(ev.target.result || ""),
                            target_doctype: targetDoctype,
                            pagination_mode: paginationMode,
                        },
                    });
                    if (importRequestId !== this._xlsxImportRequestId) return;
                    if (this._editRevision !== editRevision
                        || this._bootstrapRequestId !== bootstrapRequestId
                        || (this.activeTemplate?.name || "") !== templateName
                        || (this.activeTemplate?.target_doctype || "") !== targetDoctype
                        || this._getSelectedCompanyScope() !== company) {
                        frappe.show_alert({ message: __("导入已完成，但操作期间画布或模板已变化，未覆盖当前编辑。"), indicator: "orange" });
                        return;
                    }
                    if (res?.message?.schema) {
                        this._pushUndo();
                        this._pendingSourceAction = "导入覆盖";
                        this.schema = res.message.schema;
                        this.selection = { r1: 0, c1: 0, r2: 0, c2: 0, anchorR: 0, anchorC: 0 };
                        this._syncPageSettingsInputs();
                        this._renderEditorCanvas();
                        frappe.show_alert({ message: res.message.message, indicator: "green" });
                    }
                } catch (err) {
                    if (importRequestId === this._xlsxImportRequestId) {
                        frappe.msgprint((err && err.message) || __("导入 .xlsx 失败"));
                    }
                } finally {
                    if (importRequestId === this._xlsxImportRequestId) {
                        $btn.prop("disabled", false).text("导入 .xlsx");
                        $(e.currentTarget).val("");
                    }
                }
            };
            reader.onerror = () => {
                if (importRequestId === this._xlsxImportRequestId) {
                    $btn.prop("disabled", false).text("导入 .xlsx");
                    $(e.currentTarget).val("");
                    frappe.msgprint(__("读取 .xlsx 文件失败"));
                }
            };
            reader.readAsDataURL(file);
        });

        // Ribbon Structural & Formatting Controls
        root.on("click", "#pts-btn-merge", () => this._mergeSelectedCells());
        root.on("click", "#pts-btn-split", () => this._splitSelectedCells());
        root.on("click", "#pts-btn-equal-cols", () => this._equalizeSelectedColumns());
        root.on("click", "#pts-btn-equal-rows", () => this._equalizeSelectedRows());
        root.on("click", "#pts-btn-mark-detail", () => {
            this._pushUndo();
            this.schema.detail_band = {
                start_row: this.selection.r1,
                end_row: this.selection.r2,
                template_row: this.selection.r1,
                prefix: "明细",
            };
            this._renderEditorCanvas();
            frappe.show_alert({ message: __("已将第 {0}~{1} 行设为明细循环区", [this.selection.r1 + 1, this.selection.r2 + 1]), indicator: "green" });
        });
        root.on("click", "#pts-btn-row-rep-title", () => this._setSelectedRowsRepeat("print_title"));
        root.on("click", "#pts-btn-row-rep-all", () => this._setSelectedRowsRepeat("every_page"));
        root.on("click", "#pts-btn-row-rep-first", () => this._setSelectedRowsRepeat("first_page_only"));
        root.on("click", "#pts-btn-row-rep-last", () => this._setSelectedRowsRepeat("last_page_only"));
        root.on("click", "#pts-btn-format-painter", () => this._toggleFormatPainter());
        root.on("click", "#pts-btn-copy-cell", () => this._copySelectedCells());
        root.on("click", "#pts-btn-paste-cell", () => this._pasteToSelection());
        root.on("click", "#pts-btn-clear-cell", () => this._clearSelectedCells());

        root.on("click", "#pts-btn-ins-row-above", () => this._insertRow(this.selection.r1));
        root.on("click", "#pts-btn-ins-row-below", () => this._insertRow(this.selection.r2 + 1));
        root.on("click", "#pts-btn-del-row", () => this._deleteSelectedRows());
        root.on("click", "#pts-btn-ins-col-left", () => this._insertCol(this.selection.c1));
        root.on("click", "#pts-btn-ins-col-right", () => this._insertCol(this.selection.c2 + 1));
        root.on("click", "#pts-btn-del-col", () => this._deleteSelectedCols());

        root.on("change", "#pts-font-family-select", (e) => {
            const fam = $(e.currentTarget).val() || "simsun";
            this._mutateSelectedCells((cell) => { cell.font_family = fam; });
        });
        root.on("change", "#pts-font-pt-select", (e) => {
            const pt = Number($(e.currentTarget).val()) || 10;
            if (this.activeBandTarget) {
                const { bar } = this.activeBandTarget;
                this._pushUndo();
                this.schema[bar] = this.schema[bar] || { left: "", center: "", right: "", font_pt: 9, bold: false };
                this.schema[bar].font_pt = pt;
                this._renderEditorCanvas();
                return;
            }
            this._mutateSelectedCells((cell) => { cell.font_pt = pt; });
        });
        root.on("click", "#pts-btn-bold", () => {
            if (this.activeBandTarget) {
                const { bar } = this.activeBandTarget;
                this._pushUndo();
                this.schema[bar] = this.schema[bar] || { left: "", center: "", right: "", font_pt: 9, bold: false };
                this.schema[bar].bold = !this.schema[bar].bold;
                this._renderEditorCanvas();
                return;
            }
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextBold = !(anchor && anchor.bold);
            this._mutateSelectedCells((cell) => { cell.bold = nextBold; });
        });
        root.on("click", "#pts-btn-italic", () => {
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextVal = !(anchor && anchor.italic);
            this._mutateSelectedCells((cell) => { cell.italic = nextVal; });
        });
        root.on("click", "#pts-btn-underline", () => {
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextVal = !(anchor && anchor.underline);
            this._mutateSelectedCells((cell) => { cell.underline = nextVal; });
        });
        root.on("change", "#pts-text-color-select", (e) => {
            const col = String($(e.currentTarget).val() || "#000000");
            this._mutateSelectedCells((cell) => { cell.text_color = col; });
        });
        root.on("change", "#pts-bg-color-select", (e) => {
            const col = String($(e.currentTarget).val() || "#ffffff");
            this._mutateSelectedCells((cell) => { cell.bg_color = col; });
        });
        root.on("change", "#pts-cell-format-select", (e) => {
            const fmt = String($(e.currentTarget).val() || "auto");
            this._mutateSelectedCells((cell) => { cell.format = fmt; });
        });
        root.on("change", "#pts-widget-type-select", (e) => {
            const wType = String($(e.currentTarget).val() || "text");
            this._mutateSelectedCells((cell) => {
                cell.widget_type = wType;
                if (wType !== "image") cell.image_data = "";
            });
        });
        root.on("click", "#pts-btn-upload-img", () => {
            this._el("#pts-cell-img-input").val("").trigger("click");
        });
        root.on("change", "#pts-cell-img-input", (e) => {
            const file = e.target.files && e.target.files[0];
            if (!file) return;
            if (file.size > 1500000) {
                frappe.msgprint(__("图片大小不能超过 1.5 MB，请压缩后重试。"));
                return;
            }
            const reader = new FileReader();
            reader.onload = (ev) => {
                const dataUrl = String(ev.target.result || "");
                if (!/^data:image\/(png|jpeg|jpg|gif|webp|svg\+xml);base64,/i.test(dataUrl)) {
                    frappe.msgprint(__("不支持的图片格式，请上传 PNG / JPG / SVG 图片。"));
                    return;
                }
                this._mutateSelectedCells((cell) => {
                    cell.widget_type = "image";
                    cell.image_data = dataUrl;
                });
            };
            reader.readAsDataURL(file);
        });
        root.on("click", "#pts-btn-align-l", () => this._mutateSelectedCells((cell) => { cell.align = "left"; }));
        root.on("click", "#pts-btn-align-c", () => this._mutateSelectedCells((cell) => { cell.align = "center"; }));
        root.on("click", "#pts-btn-align-r", () => this._mutateSelectedCells((cell) => { cell.align = "right"; }));
        root.on("click", "#pts-btn-valign-t", () => this._mutateSelectedCells((cell) => { cell.valign = "top"; }));
        root.on("click", "#pts-btn-valign-m", () => this._mutateSelectedCells((cell) => { cell.valign = "middle"; }));
        root.on("click", "#pts-btn-valign-b", () => this._mutateSelectedCells((cell) => { cell.valign = "bottom"; }));
        root.on("click", "#pts-btn-center-both", () => this._mutateSelectedCells((cell) => {
            cell.align = "center";
            cell.valign = "middle";
        }));
        root.on("click", "#pts-btn-vertical", () => {
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextVal = !(anchor && anchor.vertical);
            this._mutateSelectedCells((cell) => { cell.vertical = nextVal; });
        });
        root.on("click", "#pts-btn-shrink", () => {
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextVal = !(anchor && anchor.shrink_to_fit);
            this._mutateSelectedCells((cell) => { cell.shrink_to_fit = nextVal; });
        });
        root.on("click", "#pts-btn-wrap", () => {
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const nextVal = !(anchor && anchor.wrap);
            this._mutateSelectedCells((cell) => { cell.wrap = nextVal; });
        });

        root.on("click", "#pts-bdr-none", () => this._applyPerimeterBorder("none"));
        root.on("click", "#pts-bdr-thin", () => this._applyPerimeterBorder("thin"));
        root.on("click", "#pts-bdr-outer-med", () => this._applyPerimeterBorder("outer_med"));
        root.on("click", "#pts-bdr-dotted", () => this._applyPerimeterBorder("dotted"));
        root.on("click", ".pts-bdr-edge", (e) => {
            const edge = $(e.currentTarget).attr("data-edge");
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const cur = (anchor?.borders && anchor.borders[edge]) || "thin";
            const nextEdge = PTS_BORDER_CYCLE[(PTS_BORDER_CYCLE.indexOf(cur) + 1) % PTS_BORDER_CYCLE.length];
            this._mutateSelectedCells((cell) => {
                cell.borders = cell.borders || { t: "thin", r: "thin", b: "thin", l: "thin" };
                cell.borders[edge] = nextEdge;
            });
        });

        // Inspector numeric / text editing
        root.on("change", "#pts-col-px-input", (e) => {
            const raw = String($(e.currentTarget).val() || "").trim();
            if (!raw) return;
            const val = Math.max(16, Math.min(900, Math.round(Number(raw) || 60)));
            const s = this.selection;
            const anchor = this._findCellAt(s.anchorR, s.anchorC);
            if (!anchor) return;
            this._pushUndo();
            if (s.c2 > s.c1 && (s.c2 - s.c1 + 1) > anchor.cs) {
                for (let cc = s.c1; cc <= s.c2; cc += 1) {
                    this.schema.cols[cc].px = val;
                }
            } else if (anchor.cs === 1) {
                this.schema.cols[anchor.c].px = val;
            } else {
                const avg = Math.max(16, Math.round(val / anchor.cs));
                let acc = 0;
                for (let k = 0; k < anchor.cs; k += 1) {
                    this.schema.cols[anchor.c + k].px = k === anchor.cs - 1 ? Math.max(16, val - acc) : avg;
                    acc += avg;
                }
            }
            this._renderEditorCanvas();
        });

        root.on("change", "#pts-row-pt-input", (e) => {
            const raw = String($(e.currentTarget).val() || "").trim();
            if (!raw) return;
            const val = Math.max(10, Math.min(300, Math.round((Number(raw) || 21) * 4) / 4));
            const s = this.selection;
            const anchor = this._findCellAt(s.anchorR, s.anchorC);
            if (!anchor) return;
            this._pushUndo();
            if (s.r2 > s.r1 && (s.r2 - s.r1 + 1) > anchor.rs) {
                for (let rr = s.r1; rr <= s.r2; rr += 1) {
                    this.schema.rows[rr].pt = val;
                }
            } else if (anchor.rs === 1) {
                this.schema.rows[anchor.r].pt = val;
            } else {
                const avg = Math.max(10, Math.round((val / anchor.rs) * 4) / 4);
                for (let k = 0; k < anchor.rs; k += 1) {
                    this.schema.rows[anchor.r + k].pt = avg;
                }
            }
            this._renderEditorCanvas();
        });

        root.on("input", "#pts-cell-text-input", (e) => {
            if (this._editingText && !this._editingText.changed) {
                this._editingText.changed = true;
                this._editingText.redo = this.redoStack;
                this._editingText.oldest = this.undoStack.length === 40 ? this.undoStack[0] : null;
                this._pushUndo();
            }
            const nextVal = String($(e.currentTarget).val() || "");
            if (this.activeBandTarget) {
                const { bar, slot } = this.activeBandTarget;
                this.schema[bar] = this.schema[bar] || { left: "", center: "", right: "", font_pt: 9, bold: false };
                this.schema[bar][slot] = nextVal;
                syncBandSlotDom(bar, slot, nextVal);
                this._syncPageSettingsInputs();
                this._markDirty(true);
                return;
            }
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            if (!anchor) return;
            anchor.text = nextVal;
            const $cell = this._el(`td.pts-c-${anchor.r}-${anchor.c}`);
            const cellIsToken = this._isTokenText(anchor.text);
            const escTxt = frappe.utils.escape_html(this._cellDisplayText(anchor.text));
            $cell.toggleClass("ashan-fit-cell", cellIsToken);
            if (cellIsToken) {
                $cell.attr("title", String(anchor.text).trim());
            } else {
                $cell.removeAttr("title");
            }
            if (cellIsToken || (anchor.shrink_to_fit && !anchor.wrap && !anchor.vertical && anchor.text)) {
                $cell.html(`<span class="ashan-fit-txt">${escTxt}</span>`);
            } else {
                $cell.html(escTxt);
            }
            this._applyEditorTextFit();
            this._markDirty(true);
        });

        root.on("click", ".pts-field-chip", (e) => {
            if (!this.capabilities.can_edit && !this.capabilities.can_create) return;
            const token = $(e.currentTarget).attr("data-token") || "";
            if (!token) return;
            const target = this.activeBandTarget || this.selection;
            const anchor = this._findCellAt(this.selection.anchorR, this.selection.anchorC);
            const { bar, slot } = this.activeBandTarget || {};
            if (!bar && !anchor) return;
            const value = String((bar ? this.schema[bar]?.[slot] : anchor.text) || "");
            const cursor = this._fieldCursor;
            const positioned = cursor?.target === target && cursor.value === value;
            const start = positioned ? cursor.selectionStart : value.length;
            const end = positioned ? cursor.selectionEnd : start;
            const insert = bar && value && !positioned ? ` ${token}` : token;
            const next = value.slice(0, start) + insert + value.slice(end);
            this._pushUndo();
            if (bar) {
                this.schema[bar] ||= { left: "", center: "", right: "", font_pt: 9, bold: false };
                this.schema[bar][slot] = next;
                this._syncPageSettingsInputs();
            } else {
                anchor.text = next;
            }
            this._fieldCursor = { target, value: next, selectionStart: start + insert.length, selectionEnd: start + insert.length };
            this._el("#pts-cell-text-input").val(next);
            this._renderEditorCanvas();
            if (window.matchMedia("(max-width: 60rem)").matches) this._setPane("", true);
        });

        // Canvas cell selection & drag box
        root.on("mousedown", "#pts-editor-stage td.pts-cell", (e) => {
            if (this._inlineInputActive || e.button !== 0) return;
            if (this._editingText) this._el("#pts-cell-text-input")[0]?.blur();
            this.activeBandTarget = null;
            this._el(".pts-band-slot").removeClass("is-active");
            const $td = $(e.currentTarget);
            const r = Number($td.attr("data-r"));
            const c = Number($td.attr("data-c"));
            const rs = Number($td.attr("data-rs") || 1);
            const cs = Number($td.attr("data-cs") || 1);

            if (e.shiftKey) {
                this.selection = Object.assign(
                    this._expandRectAcrossMerges(this.selection.anchorR, this.selection.anchorC, r + rs - 1, c + cs - 1),
                    { anchorR: this.selection.anchorR, anchorC: this.selection.anchorC }
                );
                this._refreshSelectionHighlight();
                return;
            }
            this.isDraggingSel = true;
            this._painterArmed = Boolean(this.formatPainter);
            this.dragStart = { r, c, r2: r + rs - 1, c2: c + cs - 1 };
            this.selection = { r1: r, c1: c, r2: r + rs - 1, c2: c + cs - 1, anchorR: r, anchorC: c };
            this._refreshSelectionHighlight();
            $td.trigger("focus");
        });

        root.on("contextmenu", "#pts-editor-stage td.pts-cell", (e) => this._handleCanvasContextMenu(e));

        root.on("click", ".pts-ctx-item", (e) => {
            const act = $(e.currentTarget).attr("data-act");
            this._closeContextMenu();
            const map = {
                copy: () => this._copySelectedCells(),
                paste: () => this._pasteToSelection(),
                clear: () => this._clearSelectedCells(),
                painter: () => this._toggleFormatPainter(),
                print_title: () => this._setSelectedRowsRepeat("print_title"),
                mark_detail: () => this._el("#pts-btn-mark-detail").trigger("click"),
                merge: () => this._mergeSelectedCells(),
                split: () => this._splitSelectedCells(),
                ins_row_above: () => this._insertRow(this.selection.r1),
                ins_row_below: () => this._insertRow(this.selection.r2 + 1),
                del_row: () => this._deleteSelectedRows(),
                ins_col_left: () => this._insertCol(this.selection.c1),
                ins_col_right: () => this._insertCol(this.selection.c2 + 1),
                del_col: () => this._deleteSelectedCols(),
            };
            if (map[act]) map[act]();
        });

        // Console management events
        root.on("change", "#pts-console-type, #pts-console-status", () => {
            this.consoleFilterDt = this._el("#pts-console-type").val() || "";
            this.consoleStatus = this._el("#pts-console-status").val() || "";
            this._renderConsoleView();
        });
        root.on("input", "#pts-console-search", (e) => {
            if (e.originalEvent?.isComposing) return;
            this.consoleQuery = String(e.currentTarget.value || "");
            this._renderConsoleView();
        });
        root.on("click", "#pts-reset", () => {
            this.consoleQuery = this.consoleFilterDt = this.consoleStatus = "";
            this._el("#pts-console-type, #pts-console-status, #pts-console-search").val("");
            this._renderConsoleView();
            this._el("#pts-console-search")[0]?.focus();
        });
        root.on("click", ".pts-row-menu > summary", (e) => {
            this._el(".pts-row-menu").not(e.currentTarget.parentElement).prop("open", false);
        });
        root.on("keydown", "details", (e) => {
            if (e.key !== "Escape" || !e.currentTarget.open) return;
            e.stopPropagation();
            e.currentTarget.open = false;
            e.currentTarget.querySelector("summary")?.focus();
        });
        root.on("click", "#pts-load-docs", () => this._loadSourceDocuments());
        root.on("click", ".pts-con-design-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const dt = $(e.currentTarget).attr("data-dt");
            const loaded = await this.loadBootstrap(name, dt);
            if (!loaded) return;
            this._switchStudioMode("designer");
        });
        root.on("click", ".pts-con-preview-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const dt = $(e.currentTarget).attr("data-dt");
            const loaded = await this.loadBootstrap(name, dt);
            if (!loaded) return;
            this._switchStudioMode("designer");
            await this._toggleRealDocPreview(true);
        });
        root.on("click", ".pts-con-default-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const dt = $(e.currentTarget).attr("data-dt");
            if (!(await this._confirmDiscardChanges("\u8bbe\u7f6e\u9ed8\u8ba4\u6a21\u677f\u5e76\u5207\u6362"))) return;
            const actionContext = this._captureEditorContext();
            try {
                const res = await frappe.call({ method: PTS_API.setDefault, type: "POST", args: { template_name: name } });
                frappe.show_alert({ message: res?.message?.message || __("\u5df2\u8bbe\u4e3a\u9ed8\u8ba4"), indicator: "green" });
                await this._refreshAfterActionIfContextCurrent(actionContext, name, dt);
            } catch (err) {
                frappe.msgprint((err && err.message) || __("\u8bbe\u9ed8\u5931\u8d25"));
            }
        });        root.on("click", ".pts-con-toggle-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const isActive = Number($(e.currentTarget).attr("data-active") || 0);
            if (!(await this._confirmDiscardChanges("\u5207\u6362\u6a21\u677f\u72b6\u6001\u5e76\u5237\u65b0\u5217\u8868"))) return;
            const actionContext = this._captureEditorContext();
            const currentName = this.activeTemplate?.name || "";
            const currentDoctype = this.activeTemplate?.target_doctype || "";
            try {
                const res = await frappe.call({
                    method: PTS_API.toggleActive,
                    type: "POST",
                    args: { template_name: name, is_active: isActive },
                });
                frappe.show_alert({ message: res?.message?.message || __("\u72b6\u6001\u5df2\u66f4\u65b0"), indicator: "green" });
                await this._refreshAfterActionIfContextCurrent(actionContext, currentName, currentDoctype);
            } catch (err) {
                frappe.msgprint((err && err.message) || __("\u66f4\u65b0\u6a21\u677f\u72b6\u6001\u5931\u8d25"));
            }
        });        root.on("click", ".pts-con-export-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            try {
                const res = await frappe.call({ method: PTS_API.exportJson, args: { template_name: name } });
                const payload = res && res.message;
                if (!payload) return;
                const blob = new Blob([JSON.stringify(payload, null, 2)], { type: "application/json;charset=utf-8" });
                const url = URL.createObjectURL(blob);
                const a = document.createElement("a");
                a.href = url;
                a.download = `${name}.print_template.json`;
                document.body.appendChild(a);
                a.click();
                document.body.removeChild(a);
                URL.revokeObjectURL(url);
                frappe.show_alert({ message: __("已导出模板 JSON 备份"), indicator: "green" });
            } catch (err) {
                frappe.msgprint((err && err.message) || __("导出失败"));
            }
        });
        root.on("click", ".pts-con-dup-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const title = $(e.currentTarget).attr("data-title") || name;
            const loaded = await this.loadBootstrap(name, "");
            if (!loaded) return;
            this._switchStudioMode("designer");
            frappe.prompt(
                [{ fieldname: "new_title", label: "复制模板名称", fieldtype: "Data", reqd: 1, default: `${title} 副本` }],
                async (vals) => {
                    const res = await frappe.call({
                        method: PTS_API.duplicate,
                        type: "POST",
                        args: {
                            target_doctype: this.activeTemplate?.target_doctype || "Reimbursement Request",
                            new_title: vals.new_title,
                            company: this.activeTemplate?.company || "",
                            schema_json: JSON.stringify(this.schema),
                        },
                    });
                    if (res?.message?.template?.name) {
                        frappe.show_alert({ message: __("已复制为新模板"), indicator: "green" });
                        await this.loadBootstrap(res.message.template.name, res.message.template.target_doctype);
                    }
                },
                __("复制打印模板"),
                __("创建")
            );
        });
        root.on("click", ".pts-con-del-btn", async (e) => {
            const name = $(e.currentTarget).attr("data-name");
            const title = $(e.currentTarget).attr("data-title") || name;
            if (!(await this._confirmDiscardChanges("删除模板并刷新列表"))) return;
            const actionContext = this._captureEditorContext();
            const targetDoctype = actionContext.targetDoctype;
            const confirmation = __("确定要删除打印模板【{0}】吗？", [title]);
            if (!(await this._confirmEditorContext(confirmation, actionContext))) return;
            try {
                await frappe.call({ method: PTS_API.del, type: "POST", args: { template_name: name } });
                frappe.show_alert({ message: __("已删除"), indicator: "green" });
                if (this._isEditorContextCurrent(actionContext)) {
                    await this.loadBootstrap("", targetDoctype, { confirmed: true });
                } else {
                    frappe.show_alert({ message: __("模板已删除，但操作期间当前画布已变化；未刷新以保护当前内容。"), indicator: "orange" });
                }
            } catch (err) {
                frappe.msgprint((err && err.message) || __("删除模板失败"));
            }
        });
        root.on("click", "#pts-con-new-btn", () => this._el("#pts-btn-new-blank").trigger("click"));
        root.on("click", "#pts-con-import-json-btn", () => this._el("#pts-json-import-input").val("").trigger("click"));
        root.on("change", "#pts-json-import-input", async (e) => {
            const file = e.target.files && e.target.files[0];
            const $input = $(e.currentTarget);
            const $btn = this._el("#pts-con-import-json-btn");
            if (!file || !(await this._confirmDiscardChanges("导入并切换到 JSON 模板"))) {
                $input.val("");
                return;
            }
            const requestId = ++this._jsonImportRequestId;
            const actionContext = this._captureEditorContext();
            $btn.prop("disabled", true).text("正在导入...");
            const reader = new FileReader();
            reader.onload = async (ev) => {
                try {
                    if (requestId !== this._jsonImportRequestId || !this._isEditorContextCurrent(actionContext)) {
                        return;
                    }
                    const res = await frappe.call({
                        method: PTS_API.importJson,
                        type: "POST",
                        args: { backup_json: String(ev.target.result || "") },
                    });
                    if (requestId !== this._jsonImportRequestId) return;
                    if (res?.message?.template?.name) {
                        frappe.show_alert({ message: __("JSON 备份已导入"), indicator: "green" });
                        if (this._isEditorContextCurrent(actionContext)) {
                            await this.loadBootstrap(
                                res.message.template.name,
                                res.message.template.target_doctype,
                                { confirmed: true }
                            );
                        } else {
                            frappe.show_alert({ message: __("JSON 备份已导入，但当前画布已变化，未自动切换。"), indicator: "orange" });
                        }
                    } else {
                        frappe.msgprint(res?.message?.message || __("导入 JSON 备份失败：服务器未返回模板。"));
                    }
                } catch (err) {
                    if (requestId === this._jsonImportRequestId) {
                        frappe.msgprint((err && err.message) || __("导入 JSON 备份失败"));
                    }
                } finally {
                    if (requestId === this._jsonImportRequestId) {
                        $btn.prop("disabled", false).text("导入JSON备份");
                        $input.val("");
                    }
                }
            };
            reader.onerror = () => {
                if (requestId === this._jsonImportRequestId) {
                    $btn.prop("disabled", false).text("导入JSON备份");
                    $input.val("");
                    frappe.msgprint(__("读取 JSON 备份失败"));
                }
            };
            reader.readAsText(file, "utf-8");
        });

        root.on("mouseenter", "#pts-editor-stage td.pts-cell", (e) => {
            if (!this.isDraggingSel || !this.dragStart) return;
            const $td = $(e.currentTarget);
            const r = Number($td.attr("data-r"));
            const c = Number($td.attr("data-c"));
            const rs = Number($td.attr("data-rs") || 1);
            const cs = Number($td.attr("data-cs") || 1);
            const box = this._expandRectAcrossMerges(
                Math.min(this.dragStart.r, r),
                Math.min(this.dragStart.c, c),
                Math.max(this.dragStart.r2, r + rs - 1),
                Math.max(this.dragStart.c2, c + cs - 1)
            );
            this.selection = Object.assign(box, { anchorR: this.dragStart.r, anchorC: this.dragStart.c });
            this._refreshSelectionHighlight();
        });

        root.on("dblclick", "#pts-editor-stage td.pts-cell", (e) => {
            this._openInlineCellEditor($(e.currentTarget));
        });

        root.on("keydown", "#pts-editor-stage td.pts-cell", (e) => this._handleCanvasCellKeydown(e));

        // Column & Row ruler click selection
        root.on("click", "#pts-select-all-th", () => {
            if (!this.schema) return;
            if (this._editingText) this._el("#pts-cell-text-input")[0]?.blur();
            this.activeBandTarget = null;
            this._el(".pts-band-slot").removeClass("is-active");
            this.selection = { r1: 0, c1: 0, r2: this.schema.rows.length - 1, c2: this.schema.cols.length - 1, anchorR: 0, anchorC: 0 };
            this._refreshSelectionHighlight();
        });

        root.on("click", ".pts-col-ruler-th", (e) => {
            if ($(e.target).hasClass("pts-col-resizer")) return;
            if (this._editingText) this._el("#pts-cell-text-input")[0]?.blur();
            this.activeBandTarget = null;
            this._el(".pts-band-slot").removeClass("is-active");
            const c = Number($(e.currentTarget).attr("data-c"));
            if (e.shiftKey) {
                this.selection = {
                    r1: 0,
                    c1: Math.min(this.selection.anchorC, c),
                    r2: this.schema.rows.length - 1,
                    c2: Math.max(this.selection.anchorC, c),
                    anchorR: 0,
                    anchorC: this.selection.anchorC,
                };
            } else {
                this.selection = {
                    r1: 0,
                    c1: c,
                    r2: this.schema.rows.length - 1,
                    c2: c,
                    anchorR: 0,
                    anchorC: c,
                };
            }
            this._refreshSelectionHighlight();
        });

        root.on("click", ".pts-row-ruler-td", (e) => {
            if ($(e.target).hasClass("pts-row-resizer")) return;
            if (this._editingText) this._el("#pts-cell-text-input")[0]?.blur();
            this.activeBandTarget = null;
            this._el(".pts-band-slot").removeClass("is-active");
            const r = Number($(e.currentTarget).attr("data-r"));
            if (e.shiftKey) {
                this.selection = {
                    r1: Math.min(this.selection.anchorR, r),
                    c1: 0,
                    r2: Math.max(this.selection.anchorR, r),
                    c2: this.schema.cols.length - 1,
                    anchorR: this.selection.anchorR,
                    anchorC: 0,
                };
            } else {
                this.selection = {
                    r1: r,
                    c1: 0,
                    r2: r,
                    c2: this.schema.cols.length - 1,
                    anchorR: r,
                    anchorC: 0,
                };
            }
            this._refreshSelectionHighlight();
        });

        // Drag Resize Column Widths & Row Heights (zoom-aware, zero inline style)
        root.on("mousedown", ".pts-col-resizer", (e) => {
            e.preventDefault();
            e.stopPropagation();
            if (!this.capabilities.can_edit && !this.capabilities.can_create) return;
            const cIdx = Number($(e.currentTarget).attr("data-c"));
            const startX = e.clientX;
            const startPx = this.schema.cols[cIdx].px;
            const metrics = this._computePaperMetrics();
            const zoom = metrics.zoom * metrics.safeW_px / Math.max(1, metrics.colsTotalPx);
            this._pushUndo();
            let rafId = 0;
            const onMove = (mv) => {
                const nextPx = Math.max(16, Math.round(startPx + (mv.clientX - startX) / zoom));
                this.schema.cols[cIdx].px = nextPx;
                if (!rafId) {
                    rafId = window.requestAnimationFrame(() => {
                        rafId = 0;
                        this._updateDynamicEditorCss();
                        this._el(`.pts-col-ruler-th[data-c="${cIdx}"]`).contents().first()[0].textContent = `${ptsColLetter(cIdx)} (${nextPx})`;
                    });
                }
            };
            const onUp = () => {
                $(window).off(".ptsResize");
                this._renderEditorCanvas();
            };
            $(window).on("mousemove.ptsResize", onMove).on("mouseup.ptsResize", onUp);
        });

        root.on("mousedown", ".pts-row-resizer", (e) => {
            e.preventDefault();
            e.stopPropagation();
            if (!this.capabilities.can_edit && !this.capabilities.can_create) return;
            const rIdx = Number($(e.currentTarget).attr("data-r"));
            const startY = e.clientY;
            const startPt = this.schema.rows[rIdx].pt;
            const zoom = this.effectiveZoom || 1.0;
            this._pushUndo();
            let rafId = 0;
            const onMove = (mv) => {
                const nextPt = Math.max(10, Math.round((startPt + ((mv.clientY - startY) / zoom) * 0.75) * 4) / 4);
                this.schema.rows[rIdx].pt = nextPt;
                if (!rafId) {
                    rafId = window.requestAnimationFrame(() => {
                        rafId = 0;
                        this._updateDynamicEditorCss();
                    });
                }
            };
            const onUp = () => {
                $(window).off(".ptsResize");
                this._renderEditorCanvas();
            };
            $(window).on("mousemove.ptsResize", onMove).on("mouseup.ptsResize", onUp);
        });

        $(window).off("mouseup.ptsDragSel").on("mouseup.ptsDragSel", () => {
            const applyPainter = this.isDraggingSel && this._painterArmed && this.formatPainter;
            this.isDraggingSel = false;
            this.dragStart = null;
            this._painterArmed = false;
            if (applyPainter) {
                this._applyFormatPainterToSelection();
            }
        });

        $(document).off("click.ptsCtx").on("click.ptsCtx", (e) => {
            if (!this._el("#ashan-print-studio-root").is(":visible")) return;
            for (const menu of this._el("#pts-management-actions[open], #pts-format-ribbon[open]")) {
                if (!menu.contains(e.target)) menu.open = false;
            }
            if (!$(e.target).closest(".pts-row-menu > summary").length) this._el(".pts-row-menu[open]").prop("open", false);
            if (!$(e.target).closest("#pts-ctx-menu").length) {
                this._closeContextMenu();
            }
        });

        $(document).off("keydown.ptsUndo").on("keydown.ptsUndo", (e) => {
            const $root = $("#ashan-print-studio-root");
            if (!$root.length || !$root.is(":visible") || this.studioTab === "console" || this.previewMode) return;
            if (!$(e.target).closest("#pts-editor-stage").length) return;
            if (this._isEditableCanvasTarget(e.target) || this._inlineInputActive) return;
            const k = String(e.key || "").toLowerCase();
            if ((e.ctrlKey || e.metaKey) && !e.shiftKey && k === "z" && this.undoStack.length) {
                e.preventDefault();
                this._el("#pts-btn-undo").trigger("click");
            } else if ((e.ctrlKey || e.metaKey) && (k === "y" || (e.shiftKey && k === "z")) && this.redoStack.length) {
                e.preventDefault();
                this._redo();
            } else if ((e.ctrlKey || e.metaKey) && k === "c") {
                e.preventDefault();
                this._copySelectedCells();
            } else if ((e.ctrlKey || e.metaKey) && k === "v" && this.cellClipboard) {
                e.preventDefault();
                this._pasteToSelection();
            } else if ((e.key === "Delete" || e.key === "Backspace") && !e.ctrlKey && !e.metaKey) {
                e.preventDefault();
                this._clearSelectedCells();
            }
        });
    }
}
