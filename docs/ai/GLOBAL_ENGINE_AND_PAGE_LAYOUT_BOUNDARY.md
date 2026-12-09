# 全局引擎与页面自有布局的边界规范

状态：强制规范。适用于 `public/js/ashan_ui_kit.js` 与全部 26 个 page 工作台。

## 一、这次"表格右边显示不完全"的真实根因

`AshanUI.keyedTable.syncCanonicalColgroup(table)` 的工作方式是：

1. 读 `thead` 第一行每个 `<th>` 的 `className`，用 `resolveCanonicalColSpec()` 解析成固定 px；
2. 解析顺序：已登记 `col-w-*` / `picker-col-*` 类 → 已登记宽度；`col-w-fluid|expand|fill` → 弹性；表头文案命中 `推进进度 / 全流程足迹` → 固定或弹性；**全部不命中 → 兜底 120px**；
3. 向表格插入自己的 `colgroup.ashan-canonical-colgroup`（`insertBefore(table, firstChild)`，**排在页面自带 colgroup 之前，浏览器只认第一个**）；
4. 给 `table.style` 写 `width / min-width = Σspec !important`。只要没有任何弹性列，就永远写死总宽。

于是当某个页面（a）自己声明了 `<colgroup>` 百分比列宽，（b）`th` 没有挂已登记的 `col-w-*` 类，（c）又调用了 `AshanUI.keyedTable.*` 任一方法（`syncHeader` / `syncFooter` / `scheduleViewportHeight` 内部都会触发 `syncCanonicalColgroup`）时：

- 页面自己的百分比 colgroup 被挤到第二位、完全失效；
- 11 列 × 120px = 1320px 被 `!important` 写死，容器只有 1046px；
- 最右两列（期末结存、操作）整列落到视口外 —— 就是"右边显示不完全"。

## 二、为什么别的页面"看起来没坏"

不是没坏，是**坏得看不见**。全仓事实：

| 页面 | 自带 colgroup | th 挂的类 | 调用 keyedTable | 实际风险 |
| :--- | :--- | :--- | :--- | :--- |
| `stock_ledger_workbench` | 有（百分比） | `sl-*`（未登记） | 旧版有，已移除 | 已修复 |
| `stock_issue_workbench` | 无 | `si-*`（未登记） | 9 处 | **同样被兜底 120px，未验证** |
| `contract_workbench` | 有（`<col class="col-w-*">`） | `th` 上无 col-w 类 | 4 处 | 页面 colgroup 被引擎覆盖，风险同上 |
| `wire_transfer_picker` | 有 | 部分登记 | 2 处 | 待测 |
| `reimbursement_picker` / `monthly_settlement_picker` | 有 | 部分登记 | 0 | 待测 |
| 其余 19 页 | 无 | 多数无 col-w 类 | 0 | 不经过引擎，安全 |

结论：**引擎的兜底 120px 是一个"沉默的放大器"**——只有同时满足"自有 colgroup + 未登记类 + 调用引擎"三条的页面才会炸，而这类页面恰好只有少数几个。

## 三、强制规则

1. **引擎不得覆盖页面自有列宽**。`syncCanonicalColgroup()` 开头必须判定：
   - 表格存在 `:scope > colgroup` 且不带 `ashan-canonical-colgroup` 类 → 视为**页面自有布局**，直接 `return`（只做 `syncStickyOffsets`，不写任何 width）；
   - 表格带 `data-ashan-layout="page"` 或类 `ashan-layout-managed` → 同上。
2. **兜底不许再是 120px**。未登记的列一律按弹性处理（`{elastic: true, minPx: 90}`），让浏览器按内容分配；禁止任何"固定 px 兜底"。
3. **页面必须显式声明所有权**。凡是自己写 `<colgroup>` 的工作台，`<table>` 上必须加 `data-ashan-layout="page"`，把意图写在 DOM 里，而不是靠"没人调用引擎"的偶然。
4. **引擎只在注册表内接管**。`SUPPORTED_TABLES` 是唯一入口；页面不得为了"自动算高度"而顺手调用 `scheduleViewportHeight` 把整表交给引擎（高度与列宽必须解耦成两个 API）。
5. **列宽与高度解耦**：`scheduleViewportHeight()` 只允许改 `height/max-height`，禁止内部连带调用 `syncCanonicalColgroup()`。
6. **回归门禁**：任何改动 `ashan_ui_kit.js` 的 PR 必须跑「26 页表格体检脚本」，断言每页 `table.scrollWidth <= container.clientWidth + 1` 或（页面声明可滚动时）最右列右边界 ≤ 容器右边界，且截断单元格数为 0。

## 四、修复顺序

1. 先加"页面自有布局"判定 + 弹性兜底（一个函数两处改动，风险最低）；
2. 给 4 个自带 colgroup 的页面补 `data-ashan-layout="page"`；
3. 跑 26 页体检，把仍有溢出的页面按 `.agents/rules/15_adaptive_viewport_ledger_ux_standard.md` 逐页重排列宽；
4. 最后再谈把 `SUPPORTED_TABLES` 从 8 个扩到 26 个（列设置记忆），那是能力增强，不是修 bug，必须排在边界修好之后。
