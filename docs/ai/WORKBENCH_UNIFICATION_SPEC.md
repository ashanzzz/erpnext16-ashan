# 26 个工作台统一化规范（祺富 / 吉众孪生一致）

状态：强制规范。目标是"一套骨架、一套类名、一套弹窗、一套表格"，业务差异只留在业务列与业务规则里。

## 一、现状实测（26 个 page）

| 维度 | 现状 | 结论 |
| :--- | :--- | :--- |
| 表格根类名 | 19 种（`sl-table` / `si-data-table` / `jz-print-wide-table` / `qifu-table` / `bill-table-1to1` / `meal-table` / `mcc-table` / `emp-data-table` / `env-table` / `sec-table` / `oil-data-table` / `payroll-data-table` / `pickup…` / `ashan-po-item-table` / `ashan-data-table` / `contract-ledger-table` / `pts-console-table` / `deposit-table` / 裸 `table table-bordered table-sm`） | 必须收敛 |
| KPI 指标行 | 22 页有，7 页无；卡片类名混用 `ashan-kpi-grid` / 自定义 | 统一 `AshanUI.renderKpiRow` |
| 筛选条 / 动作条 | 仅 9 页有标准 48px 条，其余各写各的 | 统一 48px 双条 |
| 期间选择器 | 仅 10 页用 `AshanUI.renderPeriodSelector` | 统一组件 |
| 弹窗构造 | 仅 1 页用 `AshanUI.createDialog`，其余 24 页 `new frappe.ui.Dialog` | 统一封装 |
| 表头/行高/字号 | 部分页自己写死 px，被 `ashan_ui_kit.css` 的 `!important` 反超 | 统一走变量 |
| 祺富 / 吉众 成对页面 | 账单页 463 vs 638 行、薪酬页 4730 vs 7081 行，外壳各自复制 | 抽公共外壳 |

## 二、目标骨架（每个工作台自上而下）

```
[48px] 页头：标题（单行，无副标题小作文） + 期间选择器（‹ YYYY年M月 › + 快捷胶囊）
[60~80px] KPI 行：4~5 张白底灰边卡片（label / value / sub），等宽数字，无彩色左边条
[48px] 筛选条：公司 / 仓库 / 分类 / 关键字 / 复选 + 查询（恒高，nowrap）
[48px] 动作条：模式切换 + 展开折叠 + 导出（恒高，nowrap）
[flex:1] 表格区：统一根类 .ashan-data-table + 页面语义类，表头吸顶，[可选] 页脚守恒条
[36~48px] 底部：记录数 + 四柱守恒 / 分页
```

## 三、类名收敛规则

1. **表格根类统一为 `ashan-data-table`**，页面只允许追加一个语义类用于列宽/语义（如 `sl-table`、`jz-print-wide-table`）：
   ```html
   <table class="ashan-data-table sl-table" data-ashan-layout="page">
   ```
2. 列宽只用两类来源：UI kit 已登记的 `col-w-*`，或页面自己的 `<colgroup>` 百分比类（必须配 `data-ashan-layout="page"`）。
3. 页面私有类一律加页面前缀（`sl-` / `jz-` / `qf-` / `oc-` …），禁止再发明第二套通用语义名。
4. 弹窗一律 `AshanUI.createDialog()`；明细穿透优先"右侧抽屉"或"单层弹窗"，禁止弹窗套弹窗。
5. 数值列统一 `.ashan-num`（右对齐 + `tabular-nums` + `text-overflow: clip`），金额统一 `AshanUI.formatMoney`。

## 四、祺富 / 吉众双生子规则

- 成对页面（账单、薪酬、HR）**共用同一个渲染骨架函数**，差异只通过配置对象传入（公司、账户集合、列定义、计算公式）。
- 视觉必须 100% 同构：同样的 48/60/48 高度、同样的卡片边距、同样的表头字号；只允许业务列不同。
- 现状 `qifu_billing_workbench.js`(463) 与 `jizhong_billing_workbench.js`(638) 已共用 `AshanUI.renderBillingLedgerTable`，把剩余 175 行外壳差异也收进共享层，目标：两页各 ≤ 120 行的配置 + 适配。

## 五、分批改造顺序（按风险从低到高）

1. **P0 边界修复**：见 `GLOBAL_ENGINE_AND_PAGE_LAYOUT_BOUNDARY.md`，先保证"没有任何页面被引擎撑出视口"。
2. **P1 类名收敛**：给 19 个表格根类统一追加 `ashan-data-table`，页面 CSS 选择器改为 `.ashan-data-table.<prefix>-table`（只改选择器，不改布局）。
3. **P1 弹窗统一**：24 页 `new frappe.ui.Dialog` → `AshanUI.createDialog`，逐页截图对比（必须零视觉回归）。
4. **P2 骨架统一**：KPI / 筛选条 / 动作条 / 期间选择器接入共享组件，优先祺富吉众成对页。
5. **P3 能力统一**：`SUPPORTED_TABLES` 从 8 页扩到 26 页，全站获得列显隐 + 列宽记忆。

## 六、验收标准

1. 26 页在 1366×768 / 1920×1080 两档下：无表格溢出、无截断单元格、无半截表头、无弹窗超出视口。
2. 祺富 / 吉众成对页截图逐像素对比（除业务列文案外，容器尺寸误差 ≤ 2px）。
3. 全站 `grep` 只允许出现 1 种"表格根类 + 语义类"写法；`new frappe.ui.Dialog` 计数归零。
4. 三档视口下 `A → B → A` 页面往返，无控制台报错、无布局抖动。
