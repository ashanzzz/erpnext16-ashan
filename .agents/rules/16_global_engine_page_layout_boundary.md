# 全局表格引擎与页面自有布局的边界

## 硬规则

1. `AshanUI.keyedTable.syncCanonicalColgroup()` **不得覆盖页面自有列宽**：表格存在 `:scope > colgroup`（非 `ashan-canonical-colgroup`）或带 `data-ashan-layout="page"` / `ashan-layout-managed` 时，只同步冻结偏移，不写任何 `width/min-width`。
2. 列宽解析**禁止固定 px 兜底**。未登记 `col-w-*` 的列一律弹性（`minPx: 90`），不得回退 120px。
3. **高度与列宽解耦**：`scheduleViewportHeight()` 只允许改 `height/max-height`，禁止内部再触发 `syncCanonicalColgroup()`。
4. 自带 `<colgroup>` 的工作台，`<table>` 必须显式写 `data-ashan-layout="page"`；不要依赖"没人调用引擎"这种偶然。
5. 引擎接管范围以 `SUPPORTED_TABLES` 为准；页面不得为"自动算高度"把整表交给引擎。

## 为什么

`resolveCanonicalColSpec` 的 120px 兜底 + 引擎把自己的 colgroup `insertBefore` 到页面 colgroup 之前 + `width !important` 三者叠加，会让任何「自带百分比列宽 + th 无登记类 + 调用过 keyedTable」的页面整表被撑成 N×120px，最右列整列落到视口外。这是"表格右边显示不完全"的唯一根因。

## 验收

改 `ashan_ui_kit.js` 的 PR 必须附「26 页表格体检」结果：1366×768 与 1920×1080 下每页 `table.scrollWidth <= container.clientWidth + 1`（页面声明可滚动的则最右列右边界 ≤ 容器右边界），截断单元格数 0。

细则见 `docs/ai/GLOBAL_ENGINE_AND_PAGE_LAYOUT_BOUNDARY.md`。
