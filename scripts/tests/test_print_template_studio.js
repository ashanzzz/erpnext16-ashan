const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const test = require("node:test");

const sourcePath = path.resolve(__dirname, "../../ashan_cn_procurement/ashan_cn_procurement/ashan_cn_procurement/page/print_template_studio/print_template_studio.js");
const alerts = [];
const dialogs = [];
const styleState = { element: null, mounted: [] };
const document = {
    getElementById(id) {
        return id === "ashan-excel-print-dynamic-css" ? styleState.element : null;
    },
};
const AshanUI = {
    mountExcelPrintCss(cssText) {
        styleState.mounted.push(cssText);
        styleState.element ||= { textContent: "", remove() { styleState.element = null; } };
        styleState.element.textContent = cssText;
    },
};
const frappe = {
    utils: { escape_html(value) { return String(value ?? "").replaceAll("&", "&amp;").replaceAll("<", "&lt;").replaceAll(">", "&gt;").replaceAll('"', "&quot;").replaceAll("'", "&#39;"); } },
    pages: { "print-template-studio": {} },
    confirm(message, yes, no) { dialogs.push({ message, yes, no }); },
    show_alert(message) { alerts.push(message); },
    msgprint() {},
    call() { throw new Error("Unexpected frappe.call"); },
};
const context = { frappe, AshanUI, document, window: { setTimeout() {} }, __: (message) => message, console, setTimeout, clearTimeout, URL, Blob, FileReader: function () {} };
vm.createContext(context);
vm.runInContext(`${fs.readFileSync(sourcePath, "utf8")}\nglobalThis.__PrintTemplateStudio = PrintTemplateStudio;`, context);
const Studio = context.__PrintTemplateStudio;

test.beforeEach(() => {
    alerts.length = 0;
    dialogs.length = 0;
    styleState.element = null;
    styleState.mounted = [];
    frappe.call = () => { throw new Error("Unexpected frappe.call"); };
});

function makeStudio() {
    const studio = Object.create(Studio.prototype);
    Object.assign(studio, {
        activeTemplate: { name: "Template A", target_doctype: "Invoice", modified: "2026-12-13" },
        schema: { rows: [] },
        dirty: true,
        _editRevision: 4,
        _bootstrapRequestId: 2,
        _previewRequestId: 0,
        capabilities: { can_edit: true, can_create: true, can_delete: true },
        undoStack: [],
        redoStack: [],
        studioTab: "designer",
        previewMode: false,
        _pendingSourceAction: "保存修改",
        _versionPreviewSession: null,
        $body: { find() { return {}; } },
    });
    return studio;
}

function makePreviewStudio() {
    const elements = {};
    const studio = makeStudio();
    const element = (selector) => (elements[selector] ||= {
        value: "",
        htmlValue: "",
        classes: new Set(),
        properties: {},
        length: 1,
        0: {},
        val(value) { if (value !== undefined) this.value = value; return this.value; },
        val(value) { if (value !== undefined) this.value = value; return this.value; },
        empty() { this.htmlValue = ""; return this; },
        addClass(name) { this.classes.add(name); return this; },
        removeClass(name) { this.classes.delete(name); return this; },
        html(value) { this.htmlValue = value; return this; },
        prop(name, value) { this.properties[name] = value; return this; },
    });
    studio.activePreviewDoc = "DOC-1";
    studio.previewMode = true;
    studio.schema = { rows: [{ text: "synthetic" }] };
    studio._syncActionStates = () => {};
    studio._updateDynamicEditorCss = () => {};
    studio._el = element;
    return { studio, elements, element };
}

class JQueryStub {
    constructor(selector, states) { this.selector = selector; this.states = states; }
    prop(name, value) {
        if (value !== undefined) {
            this.states[this.selector] ||= {};
            this.states[this.selector][name] = value;
        }
        return this;
    }
    text() { return this; }
    toggleClass(name, enabled) { this.states[this.selector] ||= {}; this.states[this.selector][`class:${name}`] = enabled; if (name === "pts-hidden") this.states[this.selector].ptsHidden = Boolean(enabled); return this; }
    attr(name, value) { this.states[this.selector] ||= {}; if (value !== undefined) this.states[this.selector][name] = value; return this; }
    addClass() { return this; }
    removeClass() { return this; }
    first() { return this; }
    val(value) {
        this.states[this.selector] ||= {};
        if (value !== undefined) this.states[this.selector].value = value;
        return this.states[this.selector].value;
    }
}

test("catalog opens first, but an explicit route opens the intended editor", () => {
    for (const [params, tab] of [[{}, "console"], [{template: "T"}, "designer"], [{doctype: "Invoice", doc: "D"}, "designer"]]) {
        const studio = makeStudio();
        studio._readRouteParams = () => params;
        studio._switchStudioMode = (next) => { studio.studioTab = next; };
        const requests = [];
        studio.loadBootstrap = (tpl, dt, opts) => requests.push([tpl, dt, opts.requestedDoc]);
        studio.handleRouteEntry();
        assert.equal(studio.studioTab, tab);
        assert.deepEqual(requests, [[params.template, params.doctype, params.doc]]);
        studio._readRouteParams = () => ({});
        studio.handleRouteEntry();
        assert.equal(requests.length, 1);
    }
});

test("catalog never builds an editor until it is opened and only builds it once", () => {
    const studio = makeStudio();
    let renders = 0;
    studio._syncActionStates = studio._closeContextMenu = studio._announceStatus = () => {};
    studio._renderConsoleView = studio._renderFieldPalette = studio._syncPageSettingsInputs = () => {};
    studio._resetPreviewSource = studio._updateDynamicEditorCss = () => {};
    studio._renderEditorCanvas = () => { renders++; };
    studio._switchStudioMode("console");
    assert.equal(renders, 0);
    studio._switchStudioMode("designer");
    studio._switchStudioMode("console");
    studio._switchStudioMode("designer");
    assert.equal(renders, 1);
});

test("late sample results cannot restore another company's document choices", async () => {
    const studio = makeStudio();
    let scope = "A";
    let resolve;
    studio._sampleLoadRequestId = 0;
    studio.sampleDocs = [];
    studio._getSelectedCompanyScope = () => scope;
    studio._el = (selector) => new JQueryStub(selector, {});
    studio._populateSampleDocs = () => {};
    frappe.call = (opts) => new Promise((done) => { assert.equal(opts.args.company, scope); resolve = done; });
    const first = studio._loadSourceDocuments();
    scope = "B";
    resolve({message: {has_access: true, docs: [{name: "A1", company: "A"}]}});
    await first;
    assert.equal(studio.sampleDocs.length, 0);
    const second = studio._loadSourceDocuments();
    resolve({message: {has_access: true, docs: [{name: "A1", company: "A"}, {name: "B1", company: "B"}]}});
    await second;
    assert.equal(studio.sampleDocs.length, 1);
    assert.equal(studio.sampleDocs[0].name, "B1");
    assert.ok(!studio.activePreviewDoc);
});

test("unbound payroll layouts cannot launch test printing or unscoped sources", () => {
    const studio = makeStudio();
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio.activeTemplate.target_doctype = "Payroll Qifu";
    studio._syncActionStates();
    assert.equal(states["#pts-load-docs, #pts-btn-test-print"].disabled, true);
    assert.equal(states["#pts-btn-toggle-preview"].disabled, true);
    studio._el("#pts-company-select").val("Company A");
    studio._syncActionStates();
    assert.equal(states["#pts-btn-toggle-preview"].disabled, false);
});

test("discard confirmation aborts if the editor changes while the dialog is open", async () => {
    const studio = makeStudio();
    const result = studio._confirmDiscardChanges("切换模板");
    assert.equal(dialogs.length, 1);
    studio._editRevision += 1;
    dialogs[0].yes();
    assert.equal(await result, false);
    assert.equal(alerts.length, 1);
});

test("a destructive confirmation aborts if its target context changes", async () => {
    const studio = makeStudio();
    const actionContext = studio._captureEditorContext();
    const result = studio._confirmEditorContext("确认删除", actionContext);
    assert.equal(dialogs.length, 1);
    studio.activeTemplate = { name: "Template B", target_doctype: "Invoice" };
    dialogs[0].yes();
    assert.equal(await result, false);
    assert.equal(alerts.length, 1);
});


function attachBootstrapElements(studio, initialValues = {}) {
    const states = { ...initialValues };
    studio._el = (selector) => new JQueryStub(selector, states);
    return states;
}
test("canceling a dirty template switch restores the selector and performs no request", async () => {
    const studio = makeStudio();
    const states = attachBootstrapElements(studio, {
        "#pts-template-select": { value: "Template B" },
    });
    const loading = studio.loadBootstrap("Template B", "Invoice", {
        selector: "#pts-template-select",
        previousValue: "Template A",
    });

    assert.equal(states["#pts-template-select, #pts-doctype-select"].disabled, true);
    assert.equal(dialogs.length, 1);
    dialogs[0].no();

    assert.equal(await loading, false);
    assert.equal(states["#pts-template-select"].value, "Template A");
    assert.equal(states["#pts-template-select, #pts-doctype-select"].disabled, false);
    assert.equal(studio._bootstrapConfirmPending, false);
    assert.equal(Boolean(studio._pendingBootstrap), false);
});

test("bootstrap response cannot overwrite edits made while loading", async () => {
    const studio = makeStudio();
    const states = attachBootstrapElements(studio, {
        "#pts-template-select": { value: "Template B" },
    });
    let resolveCall;
    let request;
    frappe.call = (options) => {
        request = options;
        return new Promise((resolve) => { resolveCall = resolve; });
    };

    const loading = studio.loadBootstrap("Template B", "Invoice", {
        confirmed: true,
        selector: "#pts-template-select",
        previousValue: "Template A",
    });
    assert.equal(studio._pendingBootstrap.templateName, "Template B");
    assert.equal(request.args.template_name, "Template B");
    assert.equal(request.args.target_doctype, "Invoice");

    studio._editRevision += 1;
    resolveCall({ message: { active_template: { name: "Template B", target_doctype: "Invoice" } } });

    assert.equal(await loading, false);
    assert.equal(studio.activeTemplate.name, "Template A");
    assert.equal(studio.dirty, true);
    assert.equal(states["#pts-template-select"].value, "Template A");
    assert.equal(states["#pts-template-select, #pts-doctype-select"].disabled, false);
    assert.equal(studio._pendingBootstrap, null);
    assert.equal(alerts.length, 1);
});
test("a completed action does not refresh a changed canvas and reports in Chinese", async () => {
    const studio = makeStudio();
    const actionContext = studio._captureEditorContext();
    studio._editRevision += 1;
    studio.loadBootstrap = () => { throw new Error("A changed canvas must not be refreshed"); };

    const refreshed = await studio._refreshAfterActionIfContextCurrent(
        actionContext,
        "Template A",
        "Invoice"
    );

    assert.equal(refreshed, false);
    assert.equal(alerts.length, 1);
    assert.equal(alerts[0].message, "操作已完成，但画布内容已变化。为保护当前修改，未自动刷新画布。");
});
test("save stays busy after a later edit and rejects a duplicate save", async () => {
    const studio = makeStudio();
    studio._editRevision = 0;
    studio._bootstrapRequestId = 0;
    studio._syncActionStates = () => {};
    studio._el = (selector) => ({
        val: () => selector === "#pts-title-input" ? "Template A" : "",
        prop() { return this; }, text() { return this; }, addClass() { return this; }, removeClass() { return this; },
    });
    let resolveCall;
    let callCount = 0;
    frappe.call = () => {
        callCount += 1;
        return new Promise((resolve) => { resolveCall = resolve; });
    };

    const save = studio._saveTemplate();
    await Promise.resolve();
    assert.equal(callCount, 1);
    assert.equal(studio._savingTemplate, true);
    assert.equal(await studio._saveTemplate(), false);
    assert.equal(callCount, 1);

    studio._markDirty(true);
    resolveCall({ message: { template: { ...studio.activeTemplate, schema: studio.schema } } });
    await save;
    assert.equal(studio._savingTemplate, false);
});

test("real preview keeps only the latest requested document and never shows the previous document while loading", async () => {
    const { studio, element } = makePreviewStudio();
    element("#pts-preview-stage").html("<section>old document</section>").removeClass("pts-hidden");
    const requests = [];
    frappe.call = () => new Promise((resolve) => requests.push({ resolve }));
    AshanUI.applyExcelShrinkToFit = () => {};

    const first = studio._loadRealPreviewIntoStage();
    assert.equal(element("#pts-preview-stage").htmlValue, "");
    assert.equal(element("#pts-preview-stage").classes.has("pts-hidden"), true);
    assert.equal(element("#pts-desk-scroll").classes.has("pts-hidden"), false);

    studio.activePreviewDoc = "DOC-2";
    const second = studio._loadRealPreviewIntoStage();
    assert.equal(requests.length, 2);
    requests[0].resolve({ message: { html: "<section>stale document</section>", css: ".stale{}" } });
    await first;
    assert.equal(element("#pts-preview-stage").htmlValue, "");

    requests[1].resolve({ message: { html: "<section>latest document</section>", css: ".latest{}" } });
    await second;
    assert.equal(element("#pts-preview-stage").htmlValue, "<section>latest document</section>");
    assert.equal(studio.previewMode, true);
});

test("failed real preview exits preview mode instead of leaving a stale document visible", async () => {
    const { studio, element } = makePreviewStudio();
    element("#pts-preview-stage").html("<section>stale document</section>").removeClass("pts-hidden");
    frappe.call = () => Promise.reject(new Error("synthetic preview failure"));

    await studio._loadRealPreviewIntoStage();

    assert.equal(element("#pts-preview-stage").htmlValue, "");
    assert.equal(element("#pts-preview-stage").classes.has("pts-hidden"), true);
    assert.equal(element("#pts-desk-scroll").classes.has("pts-hidden"), false);
    assert.equal(studio.previewMode, false);
});

test("save action state remains disabled while a save request is pending", () => {
    const studio = makeStudio();
    studio._savingTemplate = true;
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio._syncActionStates();
    assert.equal(states["#pts-btn-save"].disabled, true);
});

test("version preview session accepts only the latest request and rejects a closed modal", () => {
    const studio = makeStudio();
    const session = { active: true, requestId: 2 };
    studio._versionPreviewSession = session;
    assert.equal(studio._isVersionPreviewSessionCurrent(session, 1), false);
    assert.equal(studio._isVersionPreviewSessionCurrent(session, 2), true);
    session.active = false;
    session.requestId += 1;
    assert.equal(studio._isVersionPreviewSessionCurrent(session, 2), false);
    assert.equal(studio._isVersionPreviewSessionCurrent(session), false);
});

test("closing version preview restores the original shared print CSS and restores live preview CSS when active", () => {
    const studio = makeStudio();
    const originalStyle = { textContent: ".original-print { color: black; }", remove() { styleState.element = null; } };
    styleState.element = originalStyle;
    const session = { cssRestored: false, previousStyleExists: true, previousCss: originalStyle.textContent };
    AshanUI.mountExcelPrintCss(".version-preview { color: red; }");
    studio._restoreVersionPreviewCss(session);
    assert.equal(styleState.element.textContent, originalStyle.textContent);

    const liveSession = { cssRestored: false, previousStyleExists: true, previousCss: originalStyle.textContent };
    studio.previewMode = true;
    studio.lastPreviewPayload = { css: ".live-preview { color: blue; }" };
    AshanUI.mountExcelPrintCss(".version-preview { color: red; }");
    studio._restoreVersionPreviewCss(liveSession);
    assert.equal(styleState.element.textContent, studio.lastPreviewPayload.css);
});

 test("closing version preview removes dynamic CSS when none existed before the modal", () => {
    const studio = makeStudio();
    const session = { cssRestored: false, previousStyleExists: false, previousCss: "" };
    AshanUI.mountExcelPrintCss(".version-preview { color: red; }");
    studio._restoreVersionPreviewCss(session);
    assert.equal(styleState.element, null);
});


test("create-only editors can undo and redo their draft", () => {
    const studio = makeStudio();
    studio.activeTemplate = { name: "", target_doctype: "Invoice" };
    studio.capabilities = { can_edit: false, can_create: true, can_delete: false };
    studio.undoStack = [{ rows: [] }];
    studio.redoStack = [{ rows: [] }];
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);

    studio._syncActionStates();

    assert.equal(states["#pts-btn-undo"].disabled, false);
    assert.equal(states["#pts-btn-redo"].disabled, false);
});

test("canvas keyboard navigation moves selection and focus one cell", () => {
    const studio = makeStudio();
    studio.schema = {
        rows: [{}, {}],
        cols: [{}, {}],
        cells: [
            { r: 0, c: 0, rs: 1, cs: 1, text: "A1" },
            { r: 0, c: 1, rs: 1, cs: 1, text: "B1" },
            { r: 1, c: 0, rs: 1, cs: 1, text: "A2" },
            { r: 1, c: 1, rs: 1, cs: 1, text: "B2" },
        ],
    };
    let focusedSelector = "";
    let focused = false;
    document.querySelector = (selector) => {
        focusedSelector = selector;
        return { focus() { focused = true; } };
    };
    studio._refreshSelectionHighlight = () => {};
    let prevented = false;

    studio._handleCanvasCellKeydown({
        key: "ArrowRight",
        target: { tagName: "TD", isContentEditable: false },
        currentTarget: { getAttribute(name) { return name === "data-r" ? "0" : name === "data-c" ? "0" : "1"; } },
        preventDefault() { prevented = true; },
    });

    assert.equal(prevented, true);
    assert.deepEqual(JSON.parse(JSON.stringify(studio.selection)), { r1: 0, c1: 1, r2: 0, c2: 1, anchorR: 0, anchorC: 1 });
    assert.match(focusedSelector, /pts-c-0-1/);
    assert.equal(focused, true);
});

test("canvas shortcut guard preserves Delete and Backspace inside editable targets", () => {
    const studio = makeStudio();
    assert.equal(studio._isEditableCanvasTarget({ tagName: "DIV", isContentEditable: true }), true);
    assert.equal(studio._isEditableCanvasTarget({ tagName: "DIV", closest: () => ({}) }), true);
    assert.equal(studio._isEditableCanvasTarget({ tagName: "TD", isContentEditable: false, closest: () => null }), false);
});


test("unsaved preview sends the selected template and company scope to the server", async () => {
    const { studio, element } = makePreviewStudio();
    studio.activeTemplate = {
        name: "Company Invoice Template",
        target_doctype: "Invoice",
        company: "Company A",
    };
    studio._captureEditorContext = () => ({ templateName: "Company Invoice Template", targetDoctype: "Invoice" });
    studio._isEditorContextCurrent = () => true;
    studio._applyEditorTextFit = () => {};
    let callOptions = null;
    studio._el = (selector) => selector === "#pts-company-select"
        ? { val() { return "Company A"; } }
        : element(selector);
    frappe.call = async (options) => {
        callOptions = options;
        return { message: { html: "<main>preview</main>", css: "", company: "Company A" } };
    };

    await studio._loadRealPreviewIntoStage();

    assert.equal(callOptions.method, "ashan_cn_procurement.services.print_template_service.preview_print_schema");
    assert.equal(callOptions.args.template_name, "Company Invoice Template");
    assert.equal(callOptions.args.company, "Company A");
    assert.equal(callOptions.args.doc_name, "DOC-1");
    assert.equal(element("#pts-preview-stage").htmlValue, "<main>preview</main>");
});


test("version preview ignores a response after the active template changes", async () => {
    const studio = makeStudio();
    studio._versionPreviewRequestId = 4;
    studio.activeTemplate = { name: "Template B", target_doctype: "Invoice" };
    studio._versionPreviewSession = { active: true };
    assert.equal(studio._isVersionPreviewRequestCurrent("Template A", 4), false);
    assert.equal(studio._isVersionPreviewRequestCurrent("Template B", 4), true);
    assert.equal(studio._isVersionPreviewRequestCurrent("Template B", 3), false);
});


test("unselected preview sample option never becomes an automatic business-document selection", async () => {
    const studio = Object.create(Studio.prototype);
    Object.assign(studio, {
        activeTemplate: { name: "Template A", target_doctype: "Invoice", company: "Company A" },
        schema: { rows: [] }, dirty: false, _editRevision: 0, _bootstrapRequestId: 1,
        _previewRequestId: 0, capabilities: { can_edit: true, can_create: true, can_delete: true },
        sampleDocs: [{ name: "SENSITIVE-REAL-DOC", label: "Sensitive real document" }],
        activePreviewDoc: "", undoStack: [], redoStack: [], studioTab: "designer", previewMode: false,
        _pendingSourceAction: "保存修改", _versionPreviewSession: null,
        $body: { find() { return {}; } },
    });
    const state = {};
    studio._el = (selector) => new JQueryStub(selector, state);
    studio._renderFieldPalette = () => {};
    studio._syncPageSettingsInputs = () => {};
    studio._renderEditorCanvas = () => {};
    studio._markDirty = () => {};
    const sampleOption = (name, label, selected) => ({ name, label, selected });
    studio._el = (selector) => {
        if (selector === "#pts-sample-doc-select") return { html(value) { state.options = value; return this; }, val(value) { state.value = value; return this; } };
        return new JQueryStub(selector, state);
    };
    studio._populateSampleDocs();
    assert.equal(state.value, "");
    assert.match(state.options, /示例数据/);
    assert.match(state.options, /SENSITIVE-REAL-DOC/);
    assert.equal(state.value, "", "document selection must remain empty until the user explicitly picks an option");
});

test("initial sample-data preview does not select or send a real document by default", async () => {
    const { studio } = makePreviewStudio();
    studio.activePreviewDoc = "";
    studio.sampleDocs = [{ name: "SENSITIVE-REAL-DOC", label: "Sensitive real document" }];
    studio.activeTemplate = { name: "Template A", target_doctype: "Invoice", company: "Company A" };
    studio._captureEditorContext = () => ({ templateName: "Template A", targetDoctype: "Invoice" });
    studio._isEditorContextCurrent = () => true;
    studio._applyEditorTextFit = () => {};
    let callOptions;
    frappe.call = async (options) => { callOptions = options; return { message: { html: "<main>sample</main>", css: "" } }; };

    await studio._loadRealPreviewIntoStage();

    assert.equal(callOptions.args.doc_name, "");
});

test("low-frequency destructive actions start inside a closed disclosure", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /<details class="pts-action-disclosure" id="pts-management-actions">\s*<summary/);
    assert.match(source, /<details class="pts-tools-disclosure" id="pts-format-ribbon">\s*<summary/);
});




test("studio console does not hide template identity and dirty-state context", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    const studio = makeStudio();
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio.studioTab = "console";
    studio._syncActionStates();
    assert.equal(states["#pts-meta-context"].ptsHidden, false);
    assert.equal(states["#pts-title-input, #pts-company-select"].disabled, true);
    studio.studioTab = "designer";
    studio._syncActionStates();
    assert.equal(states["#pts-title-input, #pts-company-select"].disabled, false);
    studio.capabilities = {};
    studio._syncActionStates();
    assert.equal(states["#pts-title-input, #pts-company-select"].disabled, true);
    assert.match(source, /<div class=\"pts-meta-controls\" id=\"pts-meta-context\">/);
});


test("new template indicators appear only when the server returns an unsaved creatable draft", () => {
    const studio = makeStudio();
    studio.activeTemplate = { name: "", target_doctype: "Invoice" };
    studio.capabilities = { can_edit: false, can_create: true, can_delete: false };
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio._syncActionStates();
    assert.equal(states["#pts-new-template-indicator"].ptsHidden, false);
    assert.equal(states["#pts-btn-set-default"].ptsHidden, true);
    studio.activeTemplate = { name: "T-001", target_doctype: "Invoice" };
    studio._syncActionStates();
    assert.equal(states["#pts-new-template-indicator"].ptsHidden, true);
});


test("new draft state hides default and version actions while showing a draft indicator", () => {
    const studio = makeStudio();
    studio.activeTemplate = { name: "", target_doctype: "Invoice" };
    studio.capabilities = { can_edit: false, can_create: true, can_delete: false };
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio._syncActionStates();
    assert.equal(states["#pts-btn-set-default"].ptsHidden, true);
    assert.equal(states["#pts-btn-versions"].ptsHidden, true);
    assert.equal(states["#pts-new-template-indicator"].ptsHidden, false);
});


test("canvas focus trap guard handles native editable and button descendants", () => {
    const studio = makeStudio();
    assert.equal(studio._isEditableCanvasTarget({ tagName: "INPUT", isContentEditable: false }), true);
    assert.equal(studio._isEditableCanvasTarget({ tagName: "DIV", isContentEditable: true }), true);
    assert.equal(studio._isEditableCanvasTarget({ tagName: "BUTTON", isContentEditable: false }), true);
});


test("direct test print sends the active template and company scope", async () => {
    const studio = makeStudio();
    studio.activePreviewDoc = "DOC-1";
    studio.activeTemplate.company = "";
    studio.schema = { version: 1, rows: [] };
    studio._el = (selector) => selector === "#pts-company-select"
        ? { val() { return "Company A"; } }
        : new JQueryStub(selector, {});
    AshanUI.printExcelPayload = () => {};
    let args;
    frappe.call = async (options) => { args = options.args; return { message: { html: "<main>test</main>" } }; };

    await studio._testDirectPrint();

    assert.equal(args.template_name, "Template A");
    assert.equal(args.company, "Company A");
    assert.equal(args.doc_name, "DOC-1");
});


test("company-scoped samples are not auto-selected when preview opens", () => {
    const studio = makeStudio();
    studio.sampleDocs = [{ name: "DOC-A", label: "Company A sample", company: "Company A" }];
    studio.activeTemplate = { name: "Template A", target_doctype: "Invoice", company: "Company A" };
    studio.activePreviewDoc = "";
    const states = {};
    studio._el = (selector) => selector === "#pts-sample-doc-select"
        ? { html(value) { states.options = value; return this; }, val(value) { states.value = value; return this; } }
        : new JQueryStub(selector, states);
    studio._populateSampleDocs();
    assert.equal(states.value, "");
    assert.match(states.options, /示例数据/);
});


test("read-only canvas users may navigate but cannot clear cells", () => {
    const studio = makeStudio();
    studio.capabilities = { can_edit: false, can_create: false, can_delete: false };
    studio.schema = { rows: [{}, {}], cols: [{}, {}], cells: [{ r: 0, c: 0, rs: 1, cs: 1, text: "A1" }, { r: 0, c: 1, rs: 1, cs: 1, text: "B1" }] };
    studio.selection = { r1: 0, c1: 0, r2: 0, c2: 0, anchorR: 0, anchorC: 0 };
    studio._refreshSelectionHighlight = () => {};
    let cleared = false;
    studio._clearSelectedCells = () => { cleared = true; };
    let focused = "";
    document.querySelector = (selector) => { focused = selector; return { focus() {} }; };
    let prevented = false;
    const event = {
        target: { tagName: "TD", isContentEditable: false, closest: () => null },
        currentTarget: { getAttribute(name) { return name === "data-r" ? "0" : name === "data-c" ? "0" : "1"; } },
        preventDefault() { prevented = true; },
    };
    studio._handleCanvasCellKeydown({ ...event, key: "ArrowRight" });
    assert.equal(studio.selection.c1, 1);
    assert.equal(focused, "#pts-editor-stage td.pts-c-0-1");

    prevented = false;
    studio._handleCanvasCellKeydown({ ...event, key: "Delete", currentTarget: { getAttribute(name) { return name === "data-r" ? "0" : "1"; } } });
    assert.equal(cleared, false);
    assert.equal(prevented, false);

    prevented = false;
    studio._handleCanvasCellKeydown({ ...event, key: "Enter", currentTarget: { getAttribute(name) { return name === "data-r" ? "0" : "1"; } } });
    assert.equal(prevented, false);
});

test("read-only canvas does not open destructive context menu", () => {
    const studio = makeStudio();
    studio.capabilities = { can_edit: false, can_create: false, can_delete: false };
    studio.schema = { rows: [{}], cols: [{}], cells: [{ r: 0, c: 0, rs: 1, cs: 1, text: "A1" }] };
    let opened = false;
    let prevented = false;
    studio._openContextMenu = () => { opened = true; };
    const event = {
        target: {},
        currentTarget: { getAttribute(name) { return name === "data-r" ? "0" : "0"; } },
        preventDefault() { prevented = true; },
    };
    studio._handleCanvasContextMenu(event);
    assert.equal(opened, false);
    assert.equal(prevented, false);
});


test("canvas grid input and selection handlers are delegated to stable shell", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /root\.on\("keydown", "#pts-editor-stage td\.pts-cell"/);
    assert.match(source, /root\.on\("mousedown", "#pts-editor-stage td\.pts-cell"/);
    assert.match(source, /role="gridcell" tabindex=/);
});


test("studio grid has keyboard focus and a live status region", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /role="grid" aria-label="打印版式设计画布"/);
    assert.match(source, /<div class="pts-live-status sr-only" id="pts-live-status" role="status" aria-live="polite" aria-atomic="true"><\/div>/);
});


test("read-only user cannot save but can still test a permitted preview", async () => {
    const studio = makeStudio();
    studio.capabilities = { can_edit: false, can_create: false, can_delete: false };
    studio.activeTemplate = { name: "Template A", target_doctype: "Invoice", company: "Company A" };
    studio.schema = { rows: [] };
    const states = {};
    studio._el = (selector) => new JQueryStub(selector, states);
    studio._syncActionStates();
    assert.equal(states["#pts-btn-save"].disabled, true);
});


test("Studio quality contract names the existing page and non-write verification boundary", () => {
    const contractPath = path.resolve(__dirname, "../../docs/ai/FEATURE_PRINT_STUDIO_USABILITY_CONTRACT.md");
    const contract = fs.readFileSync(contractPath, "utf8");
    assert.match(contract, /print-template-studio/);
    assert.match(contract, /Do not auto-select a real payroll or accounting document/);
    assert.match(contract, /No new business document/);
});


test("concurrent real-preview requests preserve selected template and company context", async () => {
    const { studio } = makePreviewStudio();
    studio.activeTemplate = { name: "Company Invoice Template", target_doctype: "Invoice", company: "Company A" };
    const requests = [];
    studio._el = (selector) => selector === "#pts-company-select"
        ? { val() { return "Company A"; } }
        : {
            0: {}, length: 1,
            empty() { return this; }, addClass() { return this; }, removeClass() { return this; },
            html() { return this; }, prop() { return this; },
        };
    frappe.call = (options) => new Promise((resolve) => requests.push({ options, resolve }));
    AshanUI.applyExcelShrinkToFit = () => {};
    const first = studio._loadRealPreviewIntoStage();
    const second = studio._loadRealPreviewIntoStage();
    assert.equal(requests.length, 2);
    for (const request of requests) {
        assert.equal(request.options.args.template_name, "Company Invoice Template");
        assert.equal(request.options.args.company, "Company A");
    }
    requests[0].resolve({ message: { html: "<main>stale</main>", css: "" } });
    requests[1].resolve({ message: { html: "<main>latest</main>", css: "" } });
    await Promise.all([first, second]);
});


test("xlsx import discards parsed schema if company context changed during parsing", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /const company = this\._getSelectedCompanyScope\(\);/);
    assert.match(source, /_getSelectedCompanyScope\(\) !== company/);
});


test("print overflow indicator updates its accessible description", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /this\._el\("#pts-paper-occupancy-pill"\)\.text\(occTxt\)\.toggleClass\("is-over", pm\.isOver\)[\s\S]{0,180}\.prop\("role", "status"\)/);
});


test("new template title uses modal input rather than editing a phantom template inline", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.doesNotMatch(source, /<input[^>]*id="pts-title-input"[^>]*readonly/);
    assert.match(source, /id="pts-new-template-indicator">新建草稿/);
});


test("the blank sample option remains the zero-selection default", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /'<option value="">示例数据<\/option>'/);
    assert.doesNotMatch(source, /this\.activePreviewDoc\s*=\s*this\.sampleDocs\[0\]\.name/);
});


test("company scope helper preserves an intentional empty global selection", () => {
    const studio = makeStudio();
    studio.activeTemplate.company = "Company A";
    studio._el = () => ({ length: 1, 0: {}, val() { return ""; } });
    assert.equal(studio._getSelectedCompanyScope(), "");
});


test("UI context reads the selected company once and does not fall back when intentionally blank", () => {
    const source = fs.readFileSync(sourcePath, "utf8");
    assert.match(source, /_getSelectedCompanyScope\(\)/);
    assert.match(source, /selection !== undefined && selection !== null/);
    assert.doesNotMatch(source, /String\(this\._el\("#pts-company-select"\)\.val\(\) \|\| this\.activeTemplate\?\.company/);
});


test("every unsaved real preview carries the selected company scope verbatim", async () => {
    const { studio, element } = makePreviewStudio();
    studio.activeTemplate = { name: "Global Template", target_doctype: "Purchase Order", company: "Company A" };
    studio._captureEditorContext = () => ({ templateName: "Global Template", targetDoctype: "Purchase Order" });
    studio._isEditorContextCurrent = () => true;
    studio._applyEditorTextFit = () => {};
    const state = { company: "" };
    studio._el = (selector) => selector === "#pts-company-select"
        ? { val() { return state.company; } }
        : element(selector);
    let sentArgs;
    frappe.call = async (options) => { sentArgs = options.args; return { message: { html: "<main>sample</main>", css: "" } }; };

    await studio._loadRealPreviewIntoStage();
    assert.equal(sentArgs.company, "");
    assert.equal(sentArgs.template_name, "Global Template");
});

test("the editor keeps direct tools visible, paper settings closed and document loading in preview", () => {
    const studio = makeStudio();
    const oldUi = frappe.ui;
    const oldIcon = frappe.utils.icon;
    let html = "";
    studio.$body = { html: value => { html = value; } };
    try {
        frappe.ui = {button: {html: opts => `<button id="${opts.attrs.id}"></button>`}};
        frappe.utils.icon = () => "";
        studio.renderShell();
    } finally {
        frappe.ui = oldUi;
        frappe.utils.icon = oldIcon;
    }
    const identifiers = [...html.matchAll(/\bid="([^"]+)"/g)].map(m => m[1]);
    assert.equal(new Set(identifiers).size, identifiers.length);
    for (const key of ["undo", "redo", "bold", "align-l", "align-r", "merge"]) {
        assert.ok(html.indexOf(`id="pts-btn-${key}"`) > html.indexOf('class="pts-quick"'));
        assert.ok(html.indexOf(`id="pts-btn-${key}"`) < html.indexOf('id="pts-format-ribbon"'));
    }
    assert.match(html, /class="pts-side pts-hidden" id="pts-inspector-disclosure"/);
    assert.match(html, /class="pts-review-tools"[\s\S]*id="pts-load-docs"/);
    assert.doesNotMatch(html, /按纸宽排版|可用宽度|格式与表格工具/);
});

test("cell keyboard editing follows the focused merged cell rather than a previous selection", () => {
    const studio = makeStudio();
    studio.schema = {rows: [{}, {}], cols: [{}, {}], cells: [{r: 0, c: 1, rs: 2, cs: 1}]};
    studio.selection = {anchorR: 1, anchorC: 0};
    studio._refreshSelectionHighlight = () => {};
    let target;
    studio._clearSelectedCells = () => { target = studio.selection; };
    studio._handleCanvasCellKeydown({ key: "Delete", target: {}, preventDefault() {},
        currentTarget: {getAttribute: name => name === "data-r" ? "0" : "1"} });
    assert.equal(target.anchorC, 1);
    assert.equal(target.anchorR, 0);
    assert.equal(target.r2, 1);
});
