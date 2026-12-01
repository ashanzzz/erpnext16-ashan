# 当前代码复用目录

## 共享 UI
`public/css/ashan_ui_kit.css`
先查卡片、状态、金额、语义列宽、callout、save indicator、period navigator、entity tabs。

`public/js/ashan_ui_kit.js`
先查：
- `AshanUI.formatMoney`
- `AshanUI.createSaveIndicator`
- `AshanUI.renderPeriodSelector`
- `AshanUI.renderEntityTabs`
- `AshanUI.bindGlobalHotkeys`
- `AshanUI.enableMousewheelHorizontalScroll`
- `AshanUI.formatDocStatus`
- `AshanUI.getNextMonthSameDay` (自适应计算下月当天，期望日期必用)
- `AshanUI.buildContextCard` (2x3对称法定卡片工厂，Position 1 所属公司，Position 6 期望日期)
- `AshanUI.buildTableToolbar` (物理物料表工具栏，含 +添加行 与 统一税率13%/9%/6%/0% 预设)
- `AshanUI.calcRowReciprocal` (行级金额、税率、税额、含税总价双向精确重算引擎)
- `AshanUI.buildAuditCapsule` (单据顶部生命周期审计胶囊)
- `AshanUI.bindHoverTooltip` & `.ashan-hover-tooltip` (全局单例高密度悬浮预览，支持 `data-tooltip` 显式完整文本与省略列自动探测，托管 `.ashan-help-badge` 点击预览与 `<label>` 防误触，滚动/ESC 自动收起)
- `AshanUI.buildHelpBadge` & `AshanUI.HELP_ICON_SVG` & `.ashan-help-badge` (标准化内联矢量 SVG `?` 说明徽标工厂与样式)
- `AshanUI.buildOptionPill` & `.ashan-option-strip` / `.ashan-option-pill` (标准化复选选项胶囊与内联说明徽标)
- `.ashan-label-action-row` & `.ashan-inline-check-action` (字段标签右侧内联勾选操作与状态反馈样式)
- `AshanUI.formatCompactSummary` & `AshanUI.buildTooltipAttrs` (多发票/多供应商/多关联单据紧凑去胶囊展示 + 完整悬浮预览属性工厂)
- `AshanUI.keyedTable` & `AshanUI.createTableProfileRuntime` (增量 Keyed DOM 对账、表头滚轮左右横向滚动、rAF 视口锁高、自动绑定悬浮预览)
- `AshanUI.workspaceDrawer` & `AshanUI.openDocumentWorkspaceDrawer` (单例宽幅右侧滑出工作区抽屉与统一单据穿透查看)

## 工作上下文
`public/js/ashan_work_context.js`
多公司 Workbench 先检查它，不再创建第二套 company global/localStorage context。

## 采购
- `public/js/procurement_workbench.js`
- `public/css/procurement_workbench.css`
- `services/procurement_picker_service.py`

现有阶段至少包括：
`item_to_mr`、`mr_to_po`、`po_to_pr`、`pr_to_pi`、`pi_to_rr`、`pi_to_pay`。

新采购 Page/阶段先判断能否扩展 profile/stage，不创建 `procurement_*_v2`。

## 权限
`services/authorization_service.py`
已有 module/company/payroll/oil-card 权限能力，是自定义模块首选。

## Hooks
`hooks.py` 已有 global assets、role home、doctype JS、list JS、doc events、scheduler、after_migrate。

新增前读取对应 section，禁止重复注册。

## DocType 客户端脚本
当前已有 Purchase Invoice、Reimbursement Request、Vehicle Form JS，以及 Material Request、Purchase Order、Purchase Receipt、Purchase Invoice、Reimbursement Request List JS。

对相同 DocType 新增行为先扩展现有 script，不通过第二个 global include 注入。

## 油卡
`page/oil_card_ledger/*` 是业务来源，但不是新 UI 模板。
新增代码向共享 UI、统一授权、无 inline style 方向收敛。

## 薪酬
已有薪酬 Workbench 和 payroll engine。
搜索时同时检查 Page、service、engine、authorization、company filter、tests。
不能只看前端表格决定算法。

## Workspace/sidebar
新增入口先查 workspace、workspace_sidebar、sidebar JS 和 setup/migration 同步逻辑，避免同一功能出现两个入口。
