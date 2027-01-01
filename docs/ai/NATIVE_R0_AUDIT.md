# Ashan 原生化独立复核与 R0 审计

2027-01-01 · [工作台账](../../PROJECT_STATUS.md) · [目录工具](ASHAN_UI_SYSTEM_WORKBENCH.md) · [架构审批](../architecture/ARCHITECTURE_APPROVAL_WORKFLOW.md)

**R0 已进入隔离站验证。** 本分支包含测试、开发期目录和文档。其他实施分支仅同步到临时测试实例。生产未升级、同步、迁移或调整权限与业务口径。外部总纲是研究输入。以下复核按第 0–16 节覆盖，不能替代项目规则或审批。

## 第五轮实测 · 2027-01-01

### A02 业务决定与实施范围

负责人选择 B。采购补录月结供应商的事后采购。财务核对发票并按原权限处理结算。仓库仅查看收货。此次不涉及变更税率、支付政策、生产发布、批准合并或调整任何实际账号。规则 17 与角色矩阵的独立修订见 #184 `c5f5280`。旧记录中的待确认状态仅代表当时的结论。

- #183 `f144d6c`、`7473184` 基于 #179 `3700cf2`。复用 Page、权限中心、原生单据查询和验证钩子、工作台表格、采购路由。只读查询仅选择收货字段，在原生权限过滤中把收货编号查找限定到本次用户和候选单号，退出即恢复。财务入口转到当前配置的采购发票页面，不自动提交或传递勾选。未运行权限中心的全量同步。
- 原实现开票后发票默认为常规采购，导致非财务人员可通过上游追溯。现对全部来源均为月结的新发票设置月结标志，按采购订单和入库来源补查历史标志，保留混合来源原有分类。复查了四类收货和核票查询、总览、原生列表与详情、同组发票、付款和整算入口。只验证下文列明的路径，尚未验收所有原生表单、导出与打印。
- #182 `7c63a97` 只补入整算明细使用的 Frappe 整数转换及回归。扫描应用 309 个 Python 文件，38 份包含 `cint(`，一处直接调用缺少导入。测试先复现异常，修复后两组整算测试 58 项通过。没有修改税率与额度算法。

### 实际测试与限制

1. 复用含临时元数据的隔离站，Frappe 与 ERPNext 均为 16.62.0。组合 #174、#178、#179、#180、#182、#183，实测代码的十个文件与一份组合测试逐个比对哈希。仅有旧测试财年，按其结束日 2026-12-31 过账。普通发票首次因 2027 财年不存在失败，复测仅在测试进程中固定工作日期并启用单据自定义过账时间。未修改财年和系统时钟。不能据此认定跨年正常或空白站可安装。
2. 两轮每轮八个临时身份，共九种组合。采购员创建两行非库存物料的已提交订单及入库单，单岗不能自动出库或生成无票发票。仓库员和仓库经理的响应按字段白名单核对，隐藏供应商、金额、开票状态、制单人及关联链接。无权访问完整订单或入库详情。薪酬账号拒绝。单独采购经理及财务经理在本账套缺少入库读权限，未自动补权。采购兼财务按原有权限获得两种能力。第二家公司三读一写均拒绝。
3. 财务员提交采购发票，未税 50.00，价税合计 56.50，入库待开票差额归零。复现财务员整算类型级提交权为否、具体单据权限为真的差异。创建并提交的复合动作已在建单前校验，财务员被拒，兼有财务员和财务经理权限的测试身份提交整算单并复读状态 1、合计 56.50。未执行付款。另将同一事务内的合成发票临时标为常规采购，核对采购用户原生列表、通用详情、入库追溯及整算和付款校验拒绝。测试最终回滚，核对身份、公司授权、物料、供应商、业务单据、总账和库存记录数量。
4. Bench 权限边界 11 项通过。权限中心首次因模拟数据未隔离发票可见性失败，补充不可见及可见的两组条件，保留 #174 修订后复测 17 项运行测试和 6 项静态测试通过。发票税额回归 4 项通过，指定历史单据样本缺失，1 项跳过。离线合同测试首次有三项模拟环境错误。#172 `d90978c` 补齐权限模块和浏览器全局对象，组合 #183 后合同 27 项、岗位及付款权限 9 项、业务导航 13 项、时间线及隔离 21 项通过。各项仅对应所述版本组合。
5. 隔离站管理员实际打开补录抽屉。浏览器通过合成列表与概览模拟三种岗位，测试切换、撤权后清空、发票入口和四档宽度，未记录控制台或 HTTP 错误。未用三个岗位逐一登录浏览器。离线样板单独验证三岗位与 320、390、1366、1440、1920 五种宽度及意见导出。切换岗位只存在于样板。三台测试容器已正常停止，测试开关已关闭。

### 尚未签收

- 对 #179 的分批门禁通过，合并计算 #179 与 #183 相对 `f9478e0` 的变更时触发 3 个共享文件超过上限 2。先评审 #179，待其合入后将 #183 切回主线并重新核验。#182 单独评审，建议在整算提交权限复验后一起发布。回退先撤 #183，后撤 #179，#182 可独立撤回。不得为放行改写规则或例外。
- 全量权限同步可能撤销历史上由月结页衍生的授权，须先做只读差异清单。需补测存量自定义组、原生订单与入库的开票进度字段、混合来源、原生报表和打印导出、无票及出库、真实库存、重复提交、实际支付。对候选集分页前权限过滤、500 单和 1000 行边界以及历史来源查询成本要压测。不把有限候选当成全量指标。
- 另查到九处 `rr.submit()` 调用，分布在采购、整算、合同、经常性账单和电汇等代码中。已覆盖采购整算入口和关联发票的公共校验，未逐一提交其他业务单据。其他入口仍须逐域复验，无关业务流程不得自动改权。

## 第四轮实测 · 2026-12-31

现场反馈确认先看已提交申请的执行进度，再查单或新建。月结补录用于已向月结供应商自行采购而未事先申请的业务。保留既有申请和补录两条流程。没有增加新建接口或自动补造申请。对视觉方向的同意不作为 A02、B01、W01、迁移、合并或生产部署批准。

- P01 在工作台首次显示已提交，保留手动切换草稿、全部和单号／明细。参考实际安装的 ERPNext 16.62.0 `controllers/status_updater.py` 及 `stock/doctype/material_request/material_request.json`。筛选在已有两条服务查询分页前按 MR 原生状态生效，保留公司和文档权限过滤。两个视图都展示整单进度，未将下单当成收货，也不根据单据号推断已经付款。复用现有单据抽屉，未增加逐行请求。新建保存后切换相应的草稿或已提交范围。其他原生入口、审批及删除规则不变。
- P10 入口改为「补录月结采购」，保留供应商、实际入库日期、仓库与原有选项，提示查重、供应商建档及生成并提交订单和入库单的影响。该提示不等于自动查重。本轮未改变写入、金额、开票或权限政策。
- 同一隔离站已含第三轮额外元数据。用两种合成非库存物料分别创建草稿和已提交申请，分两次提交采购订单，再分两次提交入库单。两种视图逐步核对 Pending、Partially Ordered、Ordered、Partially Received、Received，以及草稿、全部、不同公司、其他状态无匹配结果。关联链节点从首张订单时的 2 增至两次收货后的 5。结束回滚并核对测试表记录数。未实做停止、撤销、付款、真实库存计价或完整角色测试。
- 浏览器真实请求检查默认已提交及两种视图筛选，四种宽度复测两页工具栏。六种状态和键盘打开关联单据使用合成响应，月结新建表单在测试站真实打开。390 宽采购进度控件由 32 调整至 44 像素高。实际 Desk 宽表仍需内部横滑。离线样板已更新首屏、关联单据、月结场景，重新执行两页五档双视图与意见导出。样板筛选计数为合成数据，不代表正式台账总数。
- 当前组合为 #178 `10fb3a9`、#179 `3700cf2`、#180 `22ed3fd`。保留 #179 先于 #180、回退顺序相反的约束。未合并或部署。新站安装仍需 #181 及税价字段正式审查。

## 第三轮实测 · 2026-12-31

此次为 P01、P10 与侧栏的第一批改动。沿用原生 Desk 侧栏、项目现有页面、服务及 Kit。界面目标以 Espresso 和隔离站 Component Explorer 为参考。未引入运行库、额外字体、常驻进程、主题切换或新接口。未改内核，未切换原生采购入口。仍要核对原生标题、实际权限和大表性能。方案与运行界面分别验收。

### 设计和实现证据

- 本地单文件原型用合成单据、现有 Kit 格式化和系统字体，首屏假设为先核对列表再录入。逐页评审含 29 张原始隔离站首屏，P01 和 P10 提供可操作的新方案。Chromium 在 320、390、1366、1440、1920 宽下执行两页双视图，20 组无页面横向溢出，无检测到的金额截断。月结明细在 1366 和 1440 使用内部横向滚动。测试检索、列设置、公司隔离预填、小数与零税率核对、意见本机保存及导出。未产生外部请求。Penpot 未连接，原型不作为正式运行资源，不记录为用户确认。
- 运行代码在第二轮环境基础上组合 #178、#179、#180，共七个应用文件，逐个比对源码哈希。Frappe 和 ERPNext 均为 16.62.0。测试管理员经实际 Desk 访问两页，在 1366×768、1440×900、1920×1080、390×844 核验单号和明细，共 16 组。工具栏无越界、文档无水平溢出，390 宽主操作与筛选控件满足 44 像素最小尺寸。真实请求按测试物料搜索返回 200。最后一轮未记录页面、控制台、请求失败或 HTTP 错误。实机宽表仍允许内部横向滚动，移动摘要仅在样板内。
- 实际导航往返后每次只标识一个当前页，收起菜单用 Enter 打开，Esc 关闭并回到触发分组。两页新建界面可打开。另以合成响应替换两个页面的四个列表请求，按 1366 和 390 宽检查草稿与正式混选、清空、全选和金额。首次发现复用行残留勾选，修复后复测通过。12 张合成入库单合计 1,200.00 元，未开票 502.00 元，单独选择已开票行保持 0.00 元。这里检验的是浏览器交互，不代表后台开票实测。
- 隔离站通过框架生命周期建立合成物料、申请草稿、订单及入库单。分别检验编码、名称、未命中、另一公司与整单金额。匹配一行时两行完整合计 50.00 元。事务回滚后核对相关表记录数。未测试真实付款、开票写入、即入即出、撤单或删除。三项采购单测在站点直接调用成功，涵盖公司及统计、双视图查询、分摊。另有八组规格投影测试。离线业务导航 13 项和选取的 4 项页面与 Kit 回归通过，分支分别通过架构及样式检查。三处动态 SQL 警告已复核为固定别名白名单和元数据表达式，检索值使用参数绑定。两份既有测试文件提示未分类。

### 风险与复测条件

1. `POLICY_DECISION A02` 月结岗位口径存在差异。此次以四个临时身份、两家公司核验，另一公司共 16 项请求均拒绝。本公司岗位可见范围尚不能按规则 17 验收。详细证据留在本机。发布前须确认岗位并覆盖 Page、服务、汇总、导出与关联单据。未调整实际角色或放宽授权。
2. 首次切换物料明细失败。采购服务 15 个行规格表达式改为按元数据使用现有物料规格后，暴露已开票覆盖字段缺失。空账套执行已有 v2_2 逻辑后恢复，#181 仅为后续空站安装申请。创建申请时另复现 Stock Settings 不含旧默认仓库字段，已保留现有公司查询作为回退。报销服务另有同类读取，须分域复验。
3. 扩大范围后先后遇到订单税率与发票含税单价字段缺失。仅在合成站空表加九项临时税价定义后复测通过，未用假设税率绕过财务检查。测试字段类型来自差异清单，标签和位置不代表正式元数据。干净安装、完整计税、历史数据兼容和实际授权仍待验收。
4. 复用角色与财务规则，保留原始票据和历史数据。当时尚待确认的 A02 已于第五轮明确，B01、W01 及权限中心仍待复核。原生单据修订、跨模块批量行为、低配硬件性能、暗色与完整键盘路线未签收。原型和本机证据不进公开仓库。

回退按 #180、#179 的逆依赖顺序撤销前端和服务，#178 可独立撤销。各分支基于 `f9478e0`。本轮未改正式数据库。测试站附加的字段仅存在于隔离数据目录，禁止反向同步。三个测试容器已正常退出。

## 第二轮实测 · 2026-12-31

基线 `f9478e0` 已合入获批的 [#171](https://github.com/ashanzzz/erpnext16-ashan/pull/171)。以下证据来自空白安装与合成数据。测试环境复用现有同版本镜像，独立网络、站点、数据库、缓存、队列和源码目录，不发布端口，不启用调度和外发。建站时修复了测试站静态目录遍历权限与 WebSocket 回连地址。结束前关闭测试开关，三个临时容器正常停止。未复制生产账套。证据文件保留在本机。

### 实施与验收边界

| 变更 | 已执行 | 仍待验证 |
|---|---|---|
| [#173](https://github.com/ashanzzz/erpnext16-ashan/pull/173) `3d65e74` | 仅移除两条空 CSS 引用，三项回归测试通过。采购发票列表、公司表单、祺富与吉众账单各跑三档桌面宽度。共 12 对加载，扩展资源从 16 到 14，CSS 从 8 到 6。每次记录的扩展 JS/CSS transferSize 从 317,365 到 316,469 字节。账单响应及采样布局一致，7 对截图相同，5 对有相对时间或控件边缘差异 | 网络拦截仅允许测试站，重复加载未利用缓存。该样本不能证明全站提速。回退时恢复两条引用 |
| [#174](https://github.com/ashanzzz/erpnext16-ashan/pull/174) `12dce86` | Bench 兼容测试会预先加载其他模块。已限制公积金替身生命周期，库存台账的模拟查询不再替换框架数据库。权限中心 23、授权边界 11、登录 4、清册 2、发票 4，共 44 项通过，1 项跳过 | 发票实单测试依赖固定历史单据，未引入原始凭证。与离线结果有重合，不相加。回退仅撤销测试改动 |
| [#175](https://github.com/ashanzzz/erpnext16-ashan/pull/175) `97b6204` | 吉众在 1366、1440 宽和两页在更窄视口均能复现按钮裁切。仅改现有账单共享 CSS。390、683、900、1366、1440、1920 两页共 12 组均无工具栏越界、标题竖排、文档横向溢出，右侧末列内部滚动可达。390 触摸模拟下主控与页签最小 44×44，键盘焦点可见，账期浮层未越界。6 组账单刷新响应与基线相同 | 仅测当期样本。未覆盖全部账期、浮层内每个选项、打印导出和最终业务审批。全仓另有八个页面也使用相同选择器，待分别按挂载位置验证。回退只撤销共享样式该次变更 |

### 29 页首屏检查

Chromium 149 在 1366×768 通过 Desk 路由以测试管理员身份逐页进入。29 页均到达路由且存在内容，25 页未记录请求失败、HTTP 错误或页面和控制台错误。权限中心另已打开并关闭权限沙盒与审计抽屉，切换员工与公司范围。组件目录可打开，能检测到按钮、空状态与统计卡函数。默认 Desk 并未全局导出统计卡。组件目录因隔离网络拦截外部头像产生一次错误，不能登记为零错误。

| ID | 初次结果 | 核验与下一步 |
|---|---|---|
| P08 | 库存汇总 500 | 现有权限模型中的 8 种单据和物料逐一核对，仅采购发票缺受限标记。单据字段在测试站按既有元数据补齐后恢复。等待 [#176](https://github.com/ashanzzz/erpnext16-ashan/pull/176) 安装修复审批，禁止删掉查询中的保密条件 |
| P12 | 电汇统计 500 | 新装站缺发票类型。补入测试元数据后恢复。等待 [#177](https://github.com/ashanzzz/erpnext16-ashan/pull/177) 审批，不推断默认类型 |
| P17 | 旧薪酬月结 500，复测仍失败 | 员工档案查询依赖七个历史列，包括 `fixed_net_salary`。已核实当前版本化定义无对应列。保留已锁定数据与两套独立薪酬入口。不得自行映射工资、补贴、扣除或迁入旧表单 |
| P23 | 物业水电 417 | 缺有效费率时服务按现有规则拒绝计算。空站加入合成租赁、水表、电表及生效费率后首屏无错误。待单独验证未配置状态下的中文引导、草稿及月结 |

复测前仅为隔离站配置了五项现有字段定义，包括采购发票的受限、类型及子表金额、税额、税率，不含历史值。此后 15 种单据的 Custom Field 定义仍有 54 条差异，其中 49 条字段名可在应用代码中检索到。存在历史字段、可选能力和补丁依赖，不能按差值直接补建。`custom_is_restricted_doc`、`custom_invoice_type`、`fixed_net_salary` 分别在 9、14、4 个非测试文件出现。临时配置不等于空白安装已修复。需要另用空白数据目录验证后续安装变更。

### 实际角色与账务核对

隔离站使用 9 个临时身份、8 种角色。两个财务身份分别限制在不同公司，另有采购、仓库、薪酬、油卡、物业、合规和税票角色。按身份切换并清理请求缓存，调用已有服务，结束后回滚临时账号。九者均不能取权限中心数据或另一公司库存汇总。财务仅能读取各自公司账单，其余七者两套账单均拒绝。补入受限标记后，仓库可读自己公司的库存汇总且金额 KPI 不返回，财务可读金额。测试未覆盖真实浏览器中的九个独立会话、全部写动作或导出。五个公开工作区在各角色的 Workspace 列表中都存在，需要单独确认入口政策，不据此推定业务数据泄露。

| 合成样本 | 期初 | 本期收入 | 未关联整算的支出 | 总账余额 | 当前账单结余 |
|---|---:|---:|---:|---:|---:|
| A | ¥ 0.00 | ¥ 1,234.56 | ¥ 123.45 | ¥ 1,111.11 | ¥ 1,234.56 |
| B | ¥ 0.00 | ¥ 2,468.13 | ¥ 678.92 | ¥ 1,789.21 | ¥ 2,468.13 |

两家共四张合成 Journal Entry 经标准生命周期提交，总账按公司只读复算。`services/billing_recurring_service.py::build_company_account_ledgers` 会先排除不满足条件的无整算支出，页面有拦截提示，表内按过滤后金额平衡。**POLICY_DECISION B01** 需要确认账单展示范围及是否并列展示未计入金额与总账余额。此轮未改过滤、期初、金额、过账或导出口径。

## CONFIRMED · 第一次复核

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

## 第一次复核的限制与后续验收范围（隔离站进展见上方）

第一次复核时未确认可写且与在用系统隔离的测试站。`verify_permission_center_live.py` 和 `verify_p2p_native_live.py` 含临时用户、权限或单据操作，不能当作只读脚本。未运行线上写入、真实账号模拟、热同步、数据迁移、性能基准、Desk 前后截图或 Penpot 设计验收。尚不能确认全量业务、权限、导出和财务精度。只读元数据覆盖不等于功能覆盖。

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
