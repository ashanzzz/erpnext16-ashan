# 全局表格引擎与页面自有布局的边界

## 硬规则

1. **引擎不得覆盖页面自有列宽**。`syncCanonicalColgroup()` 开头必须判定：
   - 表格带 `ashan-layout-managed` 类 → 只清掉 canonical colgroup 与 inline width，然后 `return`；
   - 表格带 `data-ashan-layout="page"` → 同上（本项目规范要求的显式标记）；
   - 页面注册了 `AshanUI._syncTableCustomLayout(table)` 并返回 true → 引擎放手。
2. **现状警告（main 分支已实现，务必知道）**：`syncCanonicalColgroup()` 现在会执行
   `table.querySelectorAll(":scope > colgroup:not(.ashan-canonical-colgroup)").forEach(el => el.remove())`
   —— **页面自带的 colgroup 会被直接删掉**。所以"页面自己写 colgroup 就安全"不再成立，**必须显式挂 `ashan-layout-managed`**，否则列宽会被 120px 兜底接管。
3. 列宽解析**禁止固定 px 兜底**。未登记 `col-w-*` 的列一律弹性（`minPx: 90`），不得回退 120px。
4. **高度与列宽解耦**：`scheduleViewportHeight()` 只允许改 `height/max-height`，禁止内部再触发 `syncCanonicalColgroup()`。
5. 自带 `<colgroup>` 的工作台，`<table>` 必须同时写 `class="... ashan-layout-managed"` 与 `data-ashan-layout="page"`。
6. 引擎接管范围以 `SUPPORTED_TABLES` 为准；页面不得为"自动算高度"把整表交给引擎（否则会连带触发列宽接管）。

## 为什么

`resolveCanonicalColSpec` 的 120px 兜底 + 引擎把自己的 colgroup `insertBefore` 到页面 colgroup 之前 + `width !important` 三者叠加，会让任何「自带百分比列宽 + th 无登记类 + 调用过 keyedTable」的页面整表被撑成 N×120px，最右列整列落到视口外。这是"表格右边显示不完全"的唯一根因。

## 验收

改 `ashan_ui_kit.js` 的 PR 必须附「26 页表格体检」结果：1366×768 与 1920×1080 下每页 `table.scrollWidth <= container.clientWidth + 1`（页面声明可滚动的则最右列右边界 ≤ 容器右边界），截断单元格数 0。

细则见 `docs/ai/GLOBAL_ENGINE_AND_PAGE_LAYOUT_BOUNDARY.md`。
