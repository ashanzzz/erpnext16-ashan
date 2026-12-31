# Ashan 原生化独立复核与 R0 审计

2026-12-31 · [工作台账](../../PROJECT_STATUS.md) · [目录工具](ASHAN_UI_SYSTEM_WORKBENCH.md) · [架构审批](../architecture/ARCHITECTURE_APPROVAL_WORKFLOW.md)

**结论：R0 的源码盘点与离线验证已执行，隔离站实测仍受阻。** 本次改动仅在测试、开发期目录、文档中。未升级、同步、迁移、改权限或业务口径。外部总纲是研究输入。以下复核按第 0–16 节覆盖，不能替代项目规则或审批。

## CONFIRMED · 已核实

基线为 `main` 提交 `7ad8cd93ae0c1a55c9ebc46560f95161775a939f`，tree `70b8fe03530fcaabfa87214a4deebcc17e076e88`。当时本地和远端主分支同提交，跟踪文件无差异，有未跟踪生成目录。App 源码版本与标签均为 2.2.0。实际环境版本、镜像与匿名汇总仅保留在本机，不随公开仓库发布。

### 官方能力矩阵

2026-12-31 读取官方 releases，按产品分别筛选 v16 正式发布，排除预发布和草稿。候选为 [Framework 16.69.1](https://github.com/frappe/frappe/releases/tag/v16.69.1)、[ERPNext 16.64.2](https://github.com/frappe/erpnext/releases/tag/v16.64.2)，均于 12 月 30 日发布。`releases/latest` 当时对 Framework 返回 v15.133.1，不能拿来选 v16。[Frappe UI 1.3.0](https://github.com/frappe/frappe-ui/releases/tag/v1.3.0) 于 12 月 4 日发布，其分片上传要求 Framework 17+。[16.69.0 的迁移说明](https://github.com/frappe/frappe/releases/tag/v16.69.0)涉及 API secret 存储，升级、集成回归及恢复必须单独评审。本次没有把版本候选当作升级目标。

| 对象 | 证据与调用边界 | 结论 |
|---|---|---|
| 视觉语言 | [Espresso](https://frappe.io/design/espresso)、[Frappe UI 1.0](https://frappe.io/blog/engineering/introducing-frappe-ui-10)、[Vue 3 文档](https://ui.frappe.io/docs/introduction) | 以官方语义和状态为参考。保留 Kit CSS 单一来源，不增加 Vue、字体、CDN、第二套主题或常驻服务 |
| Desk 组件目录 | [16.50 公告](https://frappe.io/blog/product-updates/announcing-framework-erpnext-and-hrms-v1650)、[Page 定义](https://github.com/frappe/frappe/blob/v16.62.0/frappe/core/page/component_explorer/component_explorer.json)、[候选示例](https://github.com/frappe/frappe/blob/v16.69.1/frappe/core/page/component_explorer/component_explorer.js) | available。两个标签的 Page JSON 相同，声明 System Manager。示例 JS 有差异，依所用标签查参数 |
| 按钮及空状态 | [组件目录](https://github.com/frappe/frappe/tree/v16.62.0/frappe/public/js/frappe/ui/components) 中 `button.js`、`empty_state.js`、`segmented_button.js`、`stat_card.js` 与 16.69.1 对应文件逐一比较 | 四份相同。离线实测 `frappe.ui.button({label, onclick})` 返回 jQuery 元素，回调返回 Promise 时忙态阻止重复触发，完成或失败恢复。`frappe.ui.empty_state({title, actions})` 重试有效。`.html()` 不保存点击回调。分段和统计卡仅源码确认 |
| 表单、弹窗与资源 | [Dialog](https://github.com/frappe/frappe/blob/v16.62.0/frappe/public/js/frappe/ui/dialog.js)、[assets.js](https://github.com/frappe/frappe/blob/v16.62.0/frappe/public/js/frappe/assets.js)、[资源文档](https://docs.frappe.io/framework/user/en/basics/asset-bundling) | Dialog 对照相同，`frappe.require(items, callback)` 的源码文件有变化。路由切换、失败重试、默认焦点仍需集成验证，不批量换调用 |
| 导航 | [官方层级](https://docs.frappe.io/framework/user/en/desk/navigation)、[Sidebar](https://docs.frappe.io/framework/user/en/desk/navigation/sidebar)、[Workspace](https://docs.frappe.io/framework/user/en/desk/navigation/workspace)、[Desk 设置](https://github.com/frappe/frappe/blob/v16.62.0/frappe/desk/doctype/desktop_settings/desktop_settings.json) | Apps 与 Desktop Icons 是可选模式。Desktop → App → Dock → Sidebar → Page 需按站点模式验证。Sidebar JSON 两标签相同，不推导旧入口可删 |
| Studio 和分析 | [16.60 公告](https://frappe.io/blog/product-updates/announcing-framework-erpnext-and-frappe-hr-v1660)、[Studio Page](https://github.com/frappe/frappe/tree/v16.62.0/frappe/studio/doctype/studio_page) | Studio 已有框架源码，试点仍为 experimental。Insights 另需安装。不增加依赖，不重复开发原型工具 |
| 权限 | [角色](https://docs.frappe.io/erpnext/role-based-permissions)、[用户范围](https://docs.frappe.io/erpnext/user-permissions)、[Page 与 Report](https://docs.frappe.io/erpnext/role-permission-for-page-and-report)、[Hooks](https://docs.frappe.io/framework/user/en/python-api/hooks) | 先由原生角色、DocPerm、User Permission、文档和工作流处理，扩展能力保持统一服务。字段遮罩与导出等效性 not-tested |

### 仓库盘点与复用

- 以 `ashan_cn_procurement/ashan_cn_procurement/` 为包根。`hooks.py` 声明 8 JS 共 1,184,069 字节，8 CSS 共 525,108 字节。按 Git blob 计算合计 1,709,177 字节。Kit JS 590,842、CSS 276,615，采购 JS 461,072。Kit、Shell、Domain CSS 各有 686、520、1,082 处 `!important` 字面匹配。仅计源码，无法推出下载量、阻塞时间或改善比例。
- Kit 与 Shell 同名变量 18 个，`--ashan-action` 默认引用相同，`--ashan-control-height` 需结合选择器和密度取计算值。保留 `ashan_ui_kit.css`，不从外部推荐色板覆盖现有变量。工具推荐中只采用密集表格、可见焦点和低开销方向，舍弃营销布局和外部字体。触屏按项目 44 像素目标，桌面密度以已批控件为准。
- 29 个 Page JS 中 18 个出现 59 次直接创建原生 Dialog，样本库存、油卡、祺富与吉众账单分别为 2、4、2、3。`AshanUI.createDialog` 已封装原生 Dialog 和静态遮罩。两套账单共用 `renderBillingLedgerTable`。21 个页面声明 hide，另外 8 个需要查域运行时与实际清理，不能仅凭字符串判泄漏。Kit 对话框、账期、抽屉和表格先复用。
- `setup.py::sync_all_workspace_sidebars` 从 Home 复制到九个目标。`services/sync_workspace_sidebar.py` 为兼容入口。`hooks.py` 仅全局加载 `ashan_cn_sidebar_v2.js`，旧文件名还出现在历史资源清理逻辑。Home 静态直链覆盖 25 个 Page。合同、员工档案、旧薪酬月结和 UI Studio 需从动态入口、历史深链及授权补查。保留根路径、`boot.py` 登录落地和 `ashan_work_context.js`，暂不重排为九个 Dock。
- `navigation_config.py` 已有 MR、PO、PR、PI、RR、PE 六个原生切换项，源码默认关闭，站点配置与数据库覆盖另查。`hooks.py` 已有 7 个表单、6 个列表入口。`Reimbursement Request` 是本 App 自定义单据，走原生 Form/List 生命周期。`www/business-center.html` 同样需要覆盖。
- `services/authorization_service.py` 已有五对模块角色、权限组、模拟、批量、审计和采购策略。权限中心已有矩阵、成员、模拟与记录，保留现有服务和 `permission_query_service.py`。`get_allowed_companies` 的平台全局范围、显式用户限制、员工及默认公司回退、空集合语义不能混用。模拟值须与真实授权对照，不增加前端推算。
- 358 个显式顶层白名单声明分布于 48 个文件。184 个仅 POST、17 个 GET 和 POST、1 个仅 GET、156 个未显式声明方法。注册表 88 条，含历史豁免机制，不能把两数相减当成违规数。每批沿 UI 动作、服务、单据、事务及读回链逐条核实。

## CORRECTED · 纠偏

1. 计划把提交号写成 tree。`git ls-tree -r -t` 的 963 项含 189 个目录、774 个文件。换行不同会影响本地字节数。Kit JS、CSS 按 `splitlines()` 为 11,390、10,620 行，末尾空行口径差一。公司名称统一按项目使用“吉众”。祺富、吉众各自保留人事导航、表单和算薪引擎，不合并为通用薪酬入口。
2. `scripts/tests/ashan_page_inventory.json` 只有 27 项，缺 P27 和 P29。现有目录以点号扫描成员，会遗漏 `Object.assign` 中的方法。修复后 118 个 Token、22 个已登记项、97 个扫描线索。新增识别保存指示、账期、实体切换、快捷键和水平滚轮。`--inventory` 读取 Git 跟踪路径，避免误把本地生成 HTML 当发布页面，派生物不要提交。
3. 油卡 `formatMoney` 是兼容转接，优先 Kit，再回退原生货币格式。当前内联样式计数来自 9 个页面，物业 150、房租 125、工作餐 48、环保 34、旧薪酬月结 29、员工档案 26、高速费 25、特种设备 19、祺富薪酬 5，共 461。门禁上限 1,588 不等于当前值。先做布局基线，再逐页降低。
4. 两个 `public/css/{qifu,jizhong}_billing_workbench.css` 各 146 字节且只有注释。共享 `ashan_billing_workbench.css` 仍承担实际样式。[申请 #171](https://github.com/ashanzzz/erpnext16-ashan/pull/171) 只允许未来去掉两个全局引用，不删除文件。采购脚本有整站依赖，另行查调用、冷暖加载后再决定。旧例外不作本项目通用批准。

## OPEN · 需复核

- `POLICY_DECISION W01` 对照 `.agents/rules/17_role_matrix_and_confidential_data.md`，五个 Workspace 的源码为公开且空角色。须分别核定允许进入的岗位、应用组和公司。缺少角色声明无法证明可读业务数据，暂不收放任何权限。
- `POLICY_DECISION A01` 规则中的财务可见性与 `can_view_confidential_expenses` 的特殊角色、有效组优先及无组财务回退口径存在差别。请业务负责人确认哪些组确有授权，不能自行改成简单角色并集。保留现状，合成角色对照计数、字段、导出、打印、附件及审计后再决定。祺富账单与薪酬的主体文本也须对照授权 Company 标识，不凭简称改绑定。
- `.github/workflows` 与远端保护设置分开核实。主分支受保护，要求 `governance` 和 `AI hard guardrails`，并未强制 CODEOWNERS 复核，必需批准数为 0。工程流程仍要求独立审批，CI 通过不代表授权。`ashanzzz/docker` 的 `88796dacf846` 中 Containerfile 用 `version-16`，工作流允许同号标签缺失时退回分支，另发布 `latest`。应记录独立版本及摘要，不在 UI 工作里升级。

## BLOCKED · 尚无验收证据

未确认可写且与在用系统隔离的测试站。`verify_permission_center_live.py` 和 `verify_p2p_native_live.py` 含临时用户、权限或单据操作，不能当作只读脚本。未运行线上写入、真实账号模拟、热同步、数据迁移、性能基准、Desk 前后截图或 Penpot 设计验收。尚不能确认全量业务、权限、导出和财务精度。只读元数据覆盖不等于功能覆盖。

隔离验收顺序为先锁定当前版本，再独立评估候选。生成 A、B 两公司和财务、采购、仓库、模块管理员及操作员等合成身份，覆盖本人、他人、空范围、受限、已撤销、已封账和重复请求。核对四柱、零数量金额调整、跨月和季度、精确到分、税额和数量精度、历史快照、原始凭证与打印。每次使用同一数据集、浏览器和网络，留存三档视口双模式、首尾列与内层截断、键盘焦点、200% 缩放、窄屏、深浅色和 A→B→A 十轮。区分冷暖传输、路由可操作时间、接口 P50/P95 与实用户指标。30% 为研究假设。参考 [WCAG 2.2](https://www.w3.org/TR/WCAG22/)、[Playwright 快照](https://playwright.dev/docs/test-snapshots)、[Web Vitals](https://web.dev/articles/vitals)。

## 离线复现与回退

`9270e6a` 的干净副本，Python 214 项中 196 通过、18 跳过。跳过为权限中心 17、采购发票数据库 1。Node 打印模板测试 40 通过。六个测试模块原先分别缺少权限依赖或错误替换包路径，已修复测试加载，保留原断言，单独复跑 65 项包含在上述总数中。使用独立进程隔离各模块的 Frappe 测试替身。

```powershell
python -m unittest discover -s scripts/tests -p 'test_*.py' -q
python -m unittest discover -s tests -p 'test_*.py' -q
$cases = 'china_iit_engine subcent_unit_price permission_center p2p_gate2_permission_regressions page_lifecycle_and_polish purchase_invoice_tax_reconcile table_layout_unification tax_invoice_read_contract p2p_native_ui_contract payroll_legacy_settlement_lock jizhong_employee_type_policy jizhong_salary_mode qifu_employee_type_policy employee_lifecycle_policy business_navigation_v2 p2p_timeline_and_isolation'
foreach ($case in $cases.Split(' ')) {
    python -m unittest discover -s ashan_cn_procurement/ashan_cn_procurement/tests -p "test_$case.py" -q
    if ($LASTEXITCODE -ne 0) { throw $case }
}
node --test scripts/tests/test_print_template_studio.js
python scripts/verify_ai_architecture_governance.py
python scripts/verify_ui_style_governance.py
python scripts/run_ai_guards.py --base-ref 7ad8cd93ae0c
```

干净副本默认门禁与提交差异门禁通过，8 个测试及工具文件有 `UNCLASSIFIED` 警告。原工作区默认守卫把既有 `artifacts/` 五个未跟踪文件计入新增，超过上限四个。保留原文件，不修改守卫或忽略规则。目录离线 Chromium 149 在 1366×768、1440×900、1920×1080 搜索账期和键盘切换主题均成功，文档横向溢出为零，未观察到页面或控制台错误。官方组件独立实验使用上游同标签 jQuery 和三个组件文件，替代翻译及基础工具环境，未加载完整 Desk 样式或数据库。

回退时按提交逆序撤销目录和测试修复，不涉及数据恢复。架构申请与本分支分离，若未获批保留全部全局引用。后续每个实施批次按台账单独留证，未经批准不更改生产或业务政策。
