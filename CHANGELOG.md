# Changelog

All notable changes to this project are recorded in this file.

## [2.2.0] - 2026-12-29

### Added
- **R1 — 采购 P2P 主流程 6 环节原生单据化与 8 个辅助模块零回归**：
  - 将 `Material Request`、`Purchase Order`、`Purchase Receipt`、`Purchase Invoice`、`Reimbursement Request`、`Payment Entry` 全面升级为原生 List + Form 工作流，统一挂载顶部专属流转时间线（`AshanUI.mountP2PDocumentTimeline`）、列表顶部实时统计条与带单供应商/会计默认/源头备注锁定的上游选单弹窗（`AshanUI.openP2PUpstreamPicker`）：MR 新增「物料检索选单」，PO 新增「从物料申请选单」，PR 新增「从采购订单选单」，PI 新增「从采购入库选单」并修复「全部公司」下新建发票 `company` 字段可见必填，RR 保留「获取未付款发票」/打印/快捷付款，PE 仅在 `payment_type === "Pay"` 时挂载「从未付款发票选单」与「从整算单选单」（自动展开名下未付发票至 `references`）。
  - 完整保留 `monthly-settlement-picker`、`wire-transfer-picker`、`procurement-flow-overview`、`tax-invoice-center`、`stock-ledger-workbench`、`qifu-billing-workbench`、`jizhong-billing-workbench`、`monthly-closing-center` 与 `permission-center`。
- **R2 — `v2.1.0` 开关基座渐进切换与一键回退**：
  - 在 `navigation_config.py`、`boot.py`、`authorization_service.py` 与 `ashan_cn_sidebar_v2.js` 扩展 `native_mr`..`native_pe` 开关及 `set_procurement_p2p_flags` 在线切换/一键回退接口；开启 `native_rr` 时自动去重 `财税与结算 -> 整算单据` 并精确隔离 `付款凭证 (Pay)` 与 `销售与收款 -> 收付款凭证` KPI 角标；关闭开关或一键回退即刻恢复原工作台。
- **R3 — 权限隔离、权限中心按角色/按用户 `if_owner` 与左下角公司选择器联动**：
  - 实现 `Material Request` 与 `Reimbursement Request` 普通员工默认 `if_owner` 隔离（`Desk User` 基线 `Custom DocPerm` 幂等保障 + 服务端 `permission_query_conditions`/`has_permission` 拦截 + `mr_to_po` 阶段能力防越权），主管与专岗保留全公司协同查看。
  - 在 `permission-center` 与 `authorization_service.py` 新增按角色及按用户配置 `Purchase Order` / `Purchase Receipt` / `Purchase Invoice`「仅看本人」（`if_owner`）的 `save_p2p_if_owner_policy` 强制 `AND` 覆盖机制，并将 `Payment Entry` 纳入 `RESTRICTED_DOC_DOCTYPES` 与关联受限凭证拦截。
  - 封装 `AshanUI.syncListViewWithWorkContext` 与 `get_p2p_doctype_list_stats`，实现 6 个原生列表页与左下角公司选择器实时联动（单公司 vs 全部有权限公司），并保留 `Payment Entry` `payment_type = "Pay"` 等预设筛选条件。
- **R4 — 每单专属流转时间线与源头单据下游进度严格脱敏**：
  - 新增 `get_document_p2p_timeline` 与统一商业权限判定 `can_view_procurement_commercial_info`（经 `bootinfo.ashan_can_view_commercial` 注入）；普通员工查看本人 `MR` 时，时间线准确展示下游 `PO / PR / PI / PE` 的状态、数量与时间节点，同时在服务端 JSON、`Material Request Item` 字段级 `permlevel=1`、`get_document_audit_timeline`、`procurement_flow_overview_service.py`、`document_details.py` 及原生表单 UI 全面省略单价、金额与供应商名称；采购、财务与管理员查看完整未脱敏数据。

### Verification
- 新增 `scripts/verify_p2p_native_live.py` 端到端 Playwright 与 API 实机验证脚本（1366×768 基线），覆盖 8 个保留模块、开关切换与一键回退、6 个原生单据模块、MR/RR 与 PO/PR/PI `if_owner` 隔离、左下角公司切换及 MR 下游时间线脱敏校验。

## [2.1.0] - 2026-12-29

### Added
- **Phase 1 轻量总览只读化、阶段灰度开关基座与权限双读兼容（#163–#167）**：
  - **两阶段架构预批准**：在 `.agents/architecture/` 完成 Phase 2 独立阶段工作台（`purchase-order-workbench`、`payment-entry-workbench`）与退货/红字发票 API（`make_purchase_return_from_pr`、`make_credit_note_from_pi`）登记。
  - **零表结构灰度开关基座**：在 `navigation_config.py` 与 `boot.py` 新增 `DEFAULT_PROCUREMENT_P2P_FLAGS`（`overview_readonly_v2`、`stage_po_workbench`、`stage_gr_return`、`stage_pi_center_split`、`stage_rr_pay_split`，默认全关闭支持秒级回退），经 `bootinfo.ashan_procurement_p2p_flags` 下发前端，并通过 `AshanUI.resolveProcurementRoute()` 统一解析跳转目标。
  - **Permission Center 权限键双读继承**：在 `authorization_service.py` 注册拆分工作台元数据并实现 `_resolve_group_page_pair()` 域隔离双读继承（保留既有 `procurement-execution-workbench` 键不变，保证回退无损）。
  - **总览与列表动态路由改造**：重塑 `procurement-flow-overview` 为只读进度与动态路由中枢，同步改造 `Material Request` / `Purchase Order` / `Purchase Receipt` / `Purchase Invoice` / `Reimbursement Request` 列表快捷入口走 `AshanUI.resolveProcurementRoute()`。

## [2.0.9] - 2026-12-29

### Changed
- **Phase 0 采购流程基线固化、权限驱动删单留痕与合同入口暂缓关闭（#158–#161）**：
  - **暂缓隐藏「采购合同」菜单入口**：从 `home.json` 侧边栏与 `install_unified_business_sidebar` 同步移除 `采购合同 (contract-workbench)` 入口（74 → 73 项），保留底层 `Procurement Contract` 表结构与修复后的 `contract_service.py`（消除非标 `docstatus=0` 改写与 `term_amt` `NameError`）待后续启用。
  - **对齐权限驱动的物理删单与修改修订规则**：
    - 草稿单据（`docstatus=0`）保持自由修改与物理删除；
    - 改造 `overrides/document_lifecycle.py` 与 `services/procurement_picker_service.py`：已提交/已作废单据**存在下级关联单据时严禁直接删除**（前端 `procurement_workbench.js` 同步移除危险级联连带删单按钮并默认 `cascade=0`）；**无下级关联单据且在权限中心拥有该单据 `delete` 权限时**，允许撤回并物理删除，同时自动向 `Ashan Doc Map Log`（`action="Remove"`）写入完整删除审计留痕方便追踪；
    - 为 `update_quick_material_request` 补齐已提交且无下级关联单据的就地修改与重新提交支持（并与 `PO/PR/PI` 对齐下游 `docstatus < 2` 锁定口径）。
  - **安全收口**：`procurement_flow_overview_service.py` 入口强制拦截未登录 `Guest` 调用；`Procurement Management` Workspace 收口为 `public=0` + 业务角色限制并统一文案 `⑤整算申请`。

## [2.0.8] - 2026-12-29

### Added
- **ERPNext 16 原生 14 项细粒度权限矩阵与「制单 / 导出」彻底解耦**：
  - 将权限中心与 `authorization_service.py` 从 4 档整数模式升级为 14 项原生细粒度权限位：`read / select / report / export / print / email`（查看与外发）、`create / write / submit`（制单与过账）、`delete / cancel / amend / lock`（高危回退与封账配置）、`if_owner`（仅限本人创建），彻底解耦“只读可导出”与“制单过账禁导出”，并按多页面并集精确同步至 ERPNext 原生 `Custom DocPerm`。
  - 重构 `permission-center`「工作台与单据权限对照表」UI/UX：顶部支持在「配置: 员工/操作岗」「配置: 管理岗」「双岗对照总览」间切换；每行提供不捆绑导出的 5 档快捷预设（`禁止 / 只读 / 仅草稿 / 制单过账 / 全权`）、4 大能力摘要芯片、行内就地展开全部 14 项原生开关（含依赖保护）及底部 `Custom DocPerm` 并集联动实时试算；新增批量筛选、仅看差异、一键同步及全动作沙盒模拟。
  - 在 `qifu-billing-workbench`、`jizhong-billing-workbench`、`stock-ledger-workbench`、`purchase-invoice-center` 前端与服务端补齐细粒度导出、打印、新建、封账动作门禁。
- **高权限受限单据分岗策略与 `Material Request` 全链路行级隔离**：
  - 将「高权限受限单据可见」升级为独立控制卡并拆分为 `allow_confidential_staff` 与 `allow_confidential_manager`，支持同一业务组内管理岗与员工岗独立授权（通过补丁 `v2_7.upgrade_native_14_permissions_and_restricted_docs` 平滑迁移存量组与权限 JSON）。
  - 为 `Material Request`（物料申请）、`Purchase Order`、`Purchase Receipt` 补齐 `custom_is_restricted_doc`（高权限受限单据）字段，并在 `hooks.py` 注册 Frappe 原生 `permission_query_conditions`、`has_permission` 与 `validate` 下游自动继承钩子（`MR -> PO -> PR -> PI -> Reimbursement Request` 全链路隔离，列表、搜索、直链、侧边栏计数与工作台 KPI 同步隐藏，非高权限人员隐藏勾选框且无法篡改）。

## [2.0.7] - 2026-12-28

### Fixed
- **左侧菜单栏健康度修复与「权限中心」系统管理入口对齐**：
  - 修复 `boot.py` 仅过滤旧版 `workspace_sidebar_item`、遗漏 Frappe 16.62 运行态 `bootinfo.module_sidebars` 的问题，统一通过 `_process_business_sidebar()` 对两个载荷执行角色过滤、空白分组裁剪（`_prune_empty_sections`）与空菜单壳剔除，确保非系统管理员不再看到空「系统管理」等无权限分组。
  - 修复 `home.json` 与 `patches/v2_4/install_unified_business_sidebar.py` 中 3 组同 DocType 菜单因缺少区分性 `filters` 被 Frappe `LINKED_IDENTITY_FIELDS` 去重静默丢弃的问题（`Payment Entry` 付款凭证、`Ashan Monthly Payroll Settlement` 祺富/吉众核定、`Ashan Insurance Setting` 祺富/吉众设置），并同步移除 `open_in_new_tab: 1` 漂移、补齐 `_normalised()` 标准化比较。
  - 对齐侧边栏菜单可见性与页面/DocType 后端真实门禁（消除“导航可见、点入 403”与跨角色泄露）：
    - `boot.py`：`contract-workbench` 对齐 `Procurement Contract`；`purchase-invoice-center` 纳入 `PAGE_READ_DOCTYPES`；`meal-settlement-workbench` 移除 `Purchase Invoice` 旁路泄露；`monthly-closing-center` 补齐 `compliance` 并收口为 `("Monthly Invoice Closing", "Ashan Monthly Meal Settlement")`。
    - `authorization_service.py`：在 `_get_baseline_page_tier` 中补齐 `closing`（`Compliance Manager/Operator`、`HR Manager/User`）与 `meal-settlement-workbench`（`HR Manager/User`）的基线档位映射。
    - `setup.py` & `patches/v2_7/converge_permission_baseline.py`：将 `Employee Certificate Item`、`Compliance Equipment Item` 纳入 `compliance` 模块权限；通过 `Custom DocPerm` 幂等移除 `Ashan Holiday Calendar` 的 `All` 只读放行并限定人事/薪酬角色；为 `Ashan Monthly Meal Settlement` 补齐 `Payroll Manager/Operator` 的 `Custom DocPerm` 并保留 `HR`/`Accounts Manager` 及权限中心托管角色；收敛 `contract-workbench` 与 `meal-settlement-workbench` 的页面基线角色。
  - 修复多角色通过左侧菜单跳转时的 403 与报表缺参隐患：
    - `boot.py`：对公司专属页面（祺富/吉众账单与薪酬页及筛选链接）补充 `User Permission` 公司范围校验，单公司用户不再看到跨公司页面入口。
    - `public/js/procurement_workbench.js` & `services/procurement_picker_service.py`：修复初始化与 `on_page_show` 竞态，并在缺乏 `Purchase Order` 读权限时自动跳过未入库订单混查（消除财务账号打开「采购执行」的 403）。
    - `public/js/ashan_ui_kit.js` & `page/reimbursement_picker/reimbursement_picker.js`：预加载税局发票前先检查 `Tax Invoice` 读权限（消除财务账号打开「整算申请」的 403）。
    - `services/authorization_service.py`：创建/同步主公司 `User Permission` 时自动设置 `is_default = 1`，避免单公司仓库账号打开原生「库存台账明细」报表报 `Filter missing`。
  - 确认 `系统管理 -> 权限中心`（`/desk/permission-center`）仅对 `System Manager` 可见且可正常进入，财务/采购/仓库/油卡/普通员工角色均不可见且直连返回 403。

## [2.0.6] - 2026-12-28

### Added
- **独立「权限中心」自定义工作台与统一权限组模型（#144）**：
  - 新增 Desk Page `permission-center`（极简双视图 Tab：「权限组管理」与「员工与公司范围」；「权限沙盒验证」与「变更记录」收纳于右上角抽屉；严格遵守无解释性括号后缀、无装饰性 Emoji、无 `backdrop-filter`、零 inline style 与 1366×768 视口预算）。
  - 在 `ashan_ui_kit.css` 沉淀共享滑出抽屉、静态遮罩弹窗、分段 4 档矩阵与开关卡片基础类。
  - 将 `Restricted Access Group` 融合为统一业务权限组实体，组内明确区分「管理岗」与「员工/操作岗」两级，同排呈现 4 档矩阵（`禁止` / `只读` / `制单+导出` / `全权`）与两个数据安全开关（`可看机密费用与受限单据`、`库存台账屏蔽单价与金额`），全部动态读取 ERPNext 16 真实 `Company`、`Employee`、`User`、`Role`、`Page`、`Workspace` 与 `Restricted Access Group` 数据，并同步至 `Role Profile`、`User.role_profiles`、`Page.roles`、`Custom DocPerm` 与持久化变更记录。
  - 支持从在职 `Employee` 与启用 `System User` 动态选人，首次入组按 `Employee.company` 自动初始化单公司范围，同时支持按人手动切换单/多公司范围与多权限组叠加。

### Security & Fixed
- **R4 安全基线收敛与数据库自动迁移（`patches/v2_7/converge_permission_baseline.py`）**：
  - `stock-ledger-workbench` 对仓库/采购角色及开启脱敏的权限组彻底剥离单价与金额字段，前端默认隐藏金额切换开关且强制走数量导出。
  - 彻底移除采购角色对 `qifu-billing-workbench`、`jizhong-billing-workbench`、`reimbursement-picker`、`wire-transfer-picker` 的访问权限，并在 `boot.py`、`Accounting and Finance` Workspace、账单导出/常态配置/`reimbursement/api.py`/`wire_transfer_service.py` 补齐服务端强校验与机密费用行级过滤（保持四柱守恒平账），同时严格保留无关用户的既有 `User Permission`。

## [2.0.5] - 2026-12-28

### Added
- **工具链与 UI 审计能力收口（#125 / #126 / #127）**：
  - 拆分 `scripts/ui_capture_helpers.py` 精简 `capture_ui_context.py`，加固 `socket.io` 异常分级与同源 `/desk/<module>/<page>` 路由一致性脱敏校验。
  - 新增只读 UI 系统目录生成器 `scripts/ui_system_workbench.py`、`scripts/tests/ashan_page_inventory.json` 及 `scripts/fast_sync_security.py` 远程同步安全守卫。
  - 补充 `test_issue_112_113_114_contracts_part1.py` 与 `test_issue_112_113_114_contracts_part2.py`（共 38 项全站 P0/P1/P2 与 Gate-2 生命周期回归测试）。

### Fixed
- **税局发票、打印模板、采购及报销整算高精度闭环（#117 - #122）**：
  - 税局发票中心只读对账隔离、按公司边界匹配、燃料映射设置权限收敛与完整错误处理（#117）。
  - 打印模板设计器按公司作用域隔离导出/默认/预览，收敛键盘可访问折叠区块并加固模板渲染维度上限（#118）。
  - 采购发票中心与采购工作台行动作精简、零税率保留与供应商完整名称提示；报销整算支持 9 位亚分单价精度、零元赠品行与成品油/折扣行合并归集（#119 - #122）。
- **吉众/祺富/旧版薪酬锁定及人员分类口径（#123 / #124）**：
  - 对齐吉众员工五分类人数统计与双时钟期间语义；加固旧版 `Ashan Payroll Settlement` 核定/发放不可变锁与公司授权拦截。
- **Issues #112 / #113 / #114 全站多工作台与 AshanUI 缺陷收敛（#128 - #142）**：
  - `AshanUI` 弹窗/表格生命周期、冻结列优先级、状态徽标与移除全站 `backdrop-filter: blur` 及 `hooks.py` 全局库存 CSS 误引用；整算替换补齐 Pre-validation 与 Savepoint/死锁回滚防护；采购/税票/餐费/油卡/物业/租赁/月结/合同/高速费/电汇/侧边栏全部完成 XSS 转义、`on_page_hide` 清理、防连点锁、`colspan` 对齐与表格/导出缺陷修复，并清理 25 个实机验证脚本环境变量配置。

## [2.0.4] - 2026-12-10

### Fixed
- **采购发票多选生成整算单（发票中心 / 税局发票中心 → 整算单）完整性与审计合规修复（#101）**：
  - **前端单据日期贯通（A）**：`make_reimbursement_from_invoices` 新增 `posting_date` 参数，整算单落库日期改为 `get_effective_work_date(posting_date)`，不再无条件丢弃弹窗里用户选择的单据日期；`procurement_workbench.js` 提交时补传 `posting_date`。
  - **服务端来源纯度强校验（B）**：新增 `get_settlement_source_snapshot()` 与 `assert_settlement_sources_settleable()`，在落库前统一拦截：发票不存在或跨公司、未提交（`docstatus != 1`）、已付清（`outstanding_amount <= 0`）、有票与无票混装（`assert_single_invoice_type_group()`）、资金轨冲突（`PI.custom_biz_mode` 与本次支出方式不一致，`assert_settlement_fund_rail_consistency()`）。发票类型以税局发票 → `custom_invoice_type` → `bill_no` 的权威顺序判定，前端无法绕过。
  - **编辑流程原子化（C）**：报销工作台不再「先调 `delete_bundle` 再新建」，改为传 `replace_rr_name`；后端在同一事务内先退役旧单（`_retire_reimbursement_for_replacement`）再创建新单，任一步失败整体回滚、原单原样保留；替换场景禁用事务内死锁重试，并校验禁止跨公司替换。
  - **额度并发 TOCTOU（D）**：新增 `lock_purchase_invoices()`（`ORDER BY name ... FOR UPDATE`），在 `make_reimbursement_from_invoices` 与 `ensure_reimbursement_request_for_purchase_invoices` 读取额度/占用前先加行锁，杜绝两个并发请求同时通过额度校验后重复占用同一张发票。
  - **预留审计记录不再物理删除（E）**：新增 `release_reservations_for_purchase_invoices()`，`Reimbursement Source Reservation` 只置为 `Released`；移除 `delete_procurement_document` 与 `delete_reimbursement_bundle` 中 `DELETE FROM tabReimbursement Source Reservation` 的物理删除与 `except Exception: pass` 静默吞异常（改 `frappe.log_error`），保留「谁在何时认领哪张发票」的追溯链。
  - **行操作金额口径**：采购工作台行内【生成整算单】补 `outstanding_amount`，弹窗可用金额不再退化为总额。

### Changed
- 删除 `reimbursement/service.py` 尾部 193 行完全重复的函数块（`_strip_html_plain` / `_resolve_linked_tax_invoice_and_type` / `ensure_reimbursement_request_for_purchase_invoices` 各重复定义一次，后者静默覆盖前者），消除同名函数双实现隐患。

### Tests
- 新增 `ashan_cn_procurement/tests/test_settlement_picker_integrity.py`（25 项，纯静态/桩化，不触碰任何真实单据）：覆盖日期贯通、有票/无票混装、已付清、未提交、资金轨冲突、编辑原子替换、预留记录只释放不删除、额度加锁顺序与重复函数块回归。

## [2.0.3] - 2026-12-08

### Fixed
- **前端表格首帧排版、侧栏重排与页面生命周期修复（#60 / #61 / #62 / #63 / #64）**：
  - 将 `AshanUI.TableLayoutEngine` 自定义列宽/显隐配置合入 `syncCanonicalColgroup` 同步首帧渲染，取消 80ms `MutationObserver` 延迟二次重排并清理失效选择器 `#salary-data-table`，强制单表唯一 `<colgroup>`（#60）。
  - 为 `syncCanonicalColgroup` / `syncStickyOffsets` / `scheduleViewportHeight` 补齐隐藏与零宽预排版防护，并在侧边栏折叠/展开与容器尺寸变化时通过 `ResizeObserver` 与事件联动触发重排（#61）。
  - 移除 `ashan_domain_refactor.css` 对薪酬动态表高变量的 `!important` 覆盖，修复祺富 Tab 高度时机、后台轮询定时器泄漏、`payroll-settlement-workbench` `on_page_show` 方法名及账单工作台页面回访刷新（#62）。
  - 消除采购/合同/结算工作台骨架初始化竞态与双 `<colgroup>`/固定 `left` 冲突，作用域化 Picker 表格选择器并修复 `material_request_workbench` 异步 `require`（#63）。
  - 修复出库工作台 `frappe.require` 未等待、库存流水 `max-height`/`height` 冲突、月度封账冻结与滚轮绑定、油卡台账重复 `class=`、报销弹窗粘性表头、`Purchase Invoice` 列表覆盖及各工作台定时器与装饰性 Emoji 清理（#64）。

## [2.0.2] - 2026-12-08

### Fixed
- **采购来源溯源与备注锁定闭环（#65 / #66 / #67 / #68）**：
  - 贯通购买申请（`Material Request`）-> 采购订单（PO）-> 采购入库（PR）-> 采购发票（PI）-> 领料出库（`Stock Entry`）与报销整算（`Reimbursement Request`）的 `material_request`、`material_request_item` 与 `custom_line_remark` 溯源链，隔离规格字段 `description` 混写（#65）。
  - 强化 `line_remark_guard` 与服务端创建/更新接口（PO/PR/PI/RR/`Stock Entry`）及 `ReimbursementRequest.validate` 防篡改校验，对关联购买申请或上游采购发票的明细禁止修改或清空行备注（#66 / #68）。
  - 锁定采购工作台及报销工作台草稿/改单弹窗中溯源行的备注输入并同步原生表单 `Purchase Order` / `Purchase Receipt` / `Purchase Invoice` 只读联动（#67 / #68）。
  - 补全 `Stock Entry Detail.custom_line_remark` 元数据、历史数据回填补丁（`v2_5`）以及自办电汇收货入库/出库的来源字段与行备注继承（#68）。

## [2.0.1] - 2026-12-07

### Changed
- 将 `ashan_cn_procurement` 版本号真值统一收口至 `ashan_cn_procurement/__init__.py`（`2.0.1`），`pyproject.toml` 改为 `dynamic = ["version"]` 自动读取，消除发版时反复触碰受保护根文件的治理冲突。
- 在 `AGENTS.md`、`AI_PROJECT_INSTRUCTIONS.md`、`PROJECT_MAP.md` 与 `.agents/rules/01_repository_current_state.md` 固化版本化管理规范。

### Added
- 新增版本一致性核验脚本 `scripts/verify_version_sync.py`，支持本地元数据校验以及 `--check-remote` 三端（本地 / GitHub / Unraid 在线容器）版本与修订号对比。

## [2.0.0] - 2026-11-24

### Added
- 交付 Enterprise Core 采购协同履约工作台、祺富前置子报表状态机、标准计薪模式体系，以及物业水电租赁跨公司结算与减免调整口径（PR #49-#57）。

## [v2026.10.14-jizhong-excel-export-reproduction] - 2026-10-14

### Changed
- **工作台按钮精简与全流程自动化收口（彻底移除下游自动生成表的冗余按钮）**：
  - **工资核定页签**：删除【一键重新计算全员薪酬】（`#btn-jz-calc-payroll`）、【核定锁定 (只读封账)】（`#btn-jz-lock-payroll`）与【申请反审核解锁】（`#btn-jz-unlock-payroll`），月度封账与解锁职责唯一归口于顶部全局主按钮；
  - **考勤与工时页签**：删除【按考勤一键核算当月工资】（`#btn-jz-sync-calc-payroll`），考勤确认后自动随四大前置就绪联动算薪；
  - **个人所得税页签**：删除【确认个人所得税台账】（`#btn-jz-confirm-tax`），个税在前置底册齐备时自动核定生成，不允许单表手动确认与取消；
  - **现金发放页签**：删除【确认现金发放】（`#btn-jz-confirm-cash_bills`），现金配钞随实发净额自动生成，不允许单表手动确认与取消；
  - 后端服务层（`services/jizhong_payroll_service.py`）同步阻断对 `tax`、`cash_bills`、`payroll` 的手动确认与取消调用，严密守护“四前置就绪 -> 自动全要素联动核定”的自动化逻辑。
- **全项目操作按钮与提示语言规范化统一（【确认本表】/【取消本表】）**：
  - 前置四张需人工核实确认的底册（员工档案、考勤与工时、社会保险、住房公积金）操作栏确认按钮语言全面统一：
    - 未确认状态：统一规范为 **【确认本表】**；
    - 已确认状态：统一规范为 **【取消本表】**；
  - 交互弹窗与提示文案深度统一：
    - 确认提示：`确认【${current_month}】本表数据吗？确认后本表将在工作台内只读保护。`；
    - 取消弹窗标题：`取消本表（${current_month}）`，表单字段：`取消本表原因`，确认按钮：`确认取消`，加载反馈：`正在取消本表…`；
  - 彻底终结原有“确认员工档案”、“确认社会保险”、“确认考勤工时”、“取消确认现金发放表”等冗长割裂的描述，全系统体验克制严肃统一。

### Added
- **导出表格无考勤人员工时与免填项智能填充（不写0，写本月基本工时）**：
  - 对没有上传考勤记录的人员（固定工资人员、管理人员）：
    - **考勤时间（基本工时）**：不再填 0，自动精准写入当月标准基本工时（如 23 天 × 8h = **184.0h**）；
    - **考勤天数（整天）**：自动写入当月标准工作日天数（如 **23 天**）；
    - **不写 0 规则**：半天、缺勤、各倍率加班工时、调休工时、餐补次数、加班工资、餐补工资、调整项以及免缴的社保公积金项全部置为空白（`None`），严禁输出无意义的 `0`，表格整洁度与财务专业度与原件 1:1 吻合。
- **全项目导出表格大标题统一为【18号宋体加粗】**：
  - 吉众【本月工资核定表】（`A1:AJ1`）、【工资条-A4】（`A1:X1`）以及全套 7 大法定台账（薪资发放表、记账工资表、现金点钞表、社保表、公积金表、个税表、全员历史表等）的大标题（如 `{年}年{月}月员工工资核定表`），全部统一规范为 **18号 宋体 加粗**（`Font(name="宋体", size=18, bold=True)`）；
  - 标题行高统一匹配为 **36.0pt**，彻底杜绝字号放大造成的上下边缘裁剪与挤压。
- **吉众导出表格尺寸、宽度、高度、字体与页面缩放 1:1 毫米级复刻（自查与精确校准）**：
  - **`工资条-A4`（24 列）**：
    - 列宽 1:1 精确对齐：`A(序号): 4.625`、`B(工号): 6.625`、`C(姓名): 10.625`、`D(基本工资): 9.625`、`E~Q(补贴/工时/扣费): 9.0`、`R(收款签字): 15.625`、`S~X(分钞及现金合计): 9.0`；
    - 行高 1:1 精确对齐：第 1 行至第 26 行全部统一为 **30.0pt**（`defaultRowHeight: 15.0`, `customHeight: True`）；
    - 字体 1:1 精确对齐：标题行 `等线 14pt 加粗`，表头、数据行与合计行全部为 `等线 11pt 普通`；
    - 页面设置 1:1 精确对齐：`A4 横向`，页面缩放 `scale: 62%`，页边距 `左右 0.71 英寸，上下 0.75 英寸`，打印区域 `A1:R{tot_row}`，视图 `pageBreakPreview`。
  - **`工资条-信封`（8 列）**：
    - 列宽 1:1 精确对齐：`A(序号): 4.625`、`B~H(工号/姓名/各项汇总/实发): 9.0`（继承 `defaultColWidth: 9.0`）；
    - 行高 1:1 精确对齐：第 1 行表头至第 24 行数据行统一为 **20.1pt**，第 25 行合计行统一为 **15.0pt**；
    - 字体 1:1 精确对齐：第 1~24 行全部为 `等线 8.0pt 普通`（绝不加粗），第 25 行合计行为 `等线 11.0pt 普通`；
    - 页面设置 1:1 精确对齐：信封专用纸 `paperSize: 27`，横向水平垂直双居中打印（`horizontalCentered: 1`, `verticalCentered: 1`），视图缩放 `zoomScale: 130%`。
  - **`本月工资核定表`（36 列）**：
    - 列宽 1:1 精确对齐：全表 36 列统一为 **6.625**（`defaultColWidth: 6.625`，彻底修正原设为 13.0 的过宽偏差）；
    - 行高 1:1 精确对齐：第 1 行标题 **30.0pt**，第 2 行至第 29 行合计行全部统一为 **24.95pt**（`defaultRowHeight: 24.95`, `customHeight: True`）；
    - 字体 1:1 精确对齐：全表统一为 `宋体 10.0pt`（双层复合表头加粗，数据行与合计行不加粗）；
    - 页面设置 1:1 精确对齐：`A4 横向`，页面缩放 `scale: 58%`，页边距 `左右 0.25 英寸，上下 0.75 英寸`，打印区域 `A1:AJ{tot_row}`，视图 `pageBreakPreview`。
- **吉众现金发放导出 1:1 复刻（包含两个 Sheets 在同一个 `.xlsx` 文件）**：
  - 参考源文件 `202607吉众人事综合.xlsm` 中的 `工资条-A4` 和 `工资条-信封` 深度解构并从 0 原生生成；
  - **Sheet 1: `工资条-A4`**（24 列）：
    - 包含：`序号`、`工号`、`姓名`、`基本工资`、`基本补贴`、`绩效奖金`、`职位津贴`、`1.5倍工资`、`2倍工资`、`3倍工资`、`工资调整`、`餐补工资`、`应发薪资合计`、`代缴社保`、`代缴公积金`、`代缴个税`、`现金发放工资`、`收款签字`、`现金百元`、`现金五十元`、`现金十元`、`现金五元`、`现金一元`、`现金合计`；
    - 标题行 `A1:X1` 合并居中 `{年}年{月}月工资确认、签收单`（等线 14pt 加粗，行高 30pt）；
    - 数据行每行 30pt，金额等宽靠右，分钞居中，预留 `收款签字` 供员工亲笔签名领钱；
    - 页面打印区域设为 `A1:R{tot_row}`（A4 横向打印），既保证 A~R 列完美缩放居中打印在 A4 纸上签字，又将 S~X 列配钞明细完整常驻右侧供出纳配钞核验；
    - 底部合计行配置全套 `=SUM(...)` 公式与全单元格细边框。
  - **Sheet 2: `工资条-信封`**（8 列）：
    - 包含：`序号`、`工号`、`姓名`、`应发薪资合计`、`代缴社保`、`代缴公积金`、`代缴个税`、`现金发放工资`；
    - 等线 8pt 紧凑版面（行高 20.1pt），专门适配工厂实体工资信封袋装袋与外贴核对；
    - 底部合计行配置全套 `=SUM(...)` 公式与全单元格细边框；
  - 导出文件统一规范命名为：`天津吉众科技有限公司_{period_month}_工资发放表.xlsx`。
- **吉众工资核定导出 1:1 复刻（36 列复合双层银灰表头，参考 `本月工资核定表`）**：
  - 1:1 完整复刻 `202607吉众人事综合.xlsm` 中的 `本月工资核定表` 财务核心母表；
  - 第 1 行：主标题 `{年}年{月}月员工工资核定表`（宋体 14pt 加粗居中，行高 30pt）；
  - 第 2 行：右侧作成审核签署栏 `AE2: 作成:`（行高 25pt）；
  - 第 3 行：左侧 `A3:AD3` 合并呈现业务规则与时间口径说明：`时间口径：满天工时=8h；动态工作日={工作日}天×8h={工作工时}h（参与：基本工时工资、基本补贴工资、职位津贴工资）；固定计薪=21.5天×8h=172h（参与：1.5/2/3倍加班工资、绩效奖金工资）；餐补=单价×次数；工资调整直接计入。`；右侧 `AE3: 复核:`（行高 25pt）；
  - 第 4 & 5 行：36 列复合双层银灰表头（背景色 `#C0C0C0`，宋体 10pt 加粗居中，行高 25pt），包含 14 组语义单元合并（`A4:A5` 序号、`B4:B5` 工号、`C4:C5` 姓名、`D4:H4` 薪资标准、`I4:K4` 考勤天数、`L4:Q4` 工时、`R4:U4` 工时工资、`V4:Y4` 补贴工资、`Z4:Z5` 工资调整、`AA4:AA5` 应发薪资合计、`AB4:AD4` 公司成本、`AE4:AH4` 个人扣除、`AI4:AI5` 实发薪资合计、`AJ4:AJ5` 现金发放工资）；
  - 数据行：36 列要素映射精准到分，数据单元格行高 25pt，数值等宽靠右，全细边框；
  - 合计行：`A~C` 列合并为“合计”，`D~AJ` 列全部配置 `=SUM(...)` 公式，双细底线财务专业边框；
  - 窗口冻结锁定 `D6`，方便多列横向查账扫描；
  - 导出文件统一规范命名为：`天津吉众科技有限公司_{period_month}_工资核定表.xlsx`。

### Changed
- **吉众薪酬工作台前端导出交互无缝升级**：
  - 工资核定页签工具栏按钮更新为【导出工资核定表】（`#btn-jz-export-payroll`），点击即时触发 36 列核定表原生 Excel 导出；
  - 现金发放页签工具栏按钮更新为【导出工资发放表】（`#btn-jz-export-cash`），点击即时触发含 `工资条-A4` 与 `工资条-信封` 两个 Sheets 的工资发放表原生 Excel 导出；
  - 前端基于 Frappe RPC 获取内存 Base64 数据并转为 Blob 二进制流极速触发浏览器原生保存，0 刷新、0 控制台报错。

## [v2026.10.14-employee-policy-retirement] - 2026-10-14

### Added
- **员工档案与算薪全流程加入【工资调整】列 (Salary Adjustment)**：
  - 在吉众员工档案（`Jizhong Employee Salary Profile`）、员工薪资信息表格、编辑新增弹窗、批量参数调整以及【导出薪资信息表】中全面接入【工资调整】（`salary_adjustment`）；
  - 核心算薪法则严格对齐业务标准：正数增加工资，负数扣除工资；
  - **税前工资人员**（税前动态工资、税前固定工资）：工资调整计入税前应发工资，参与当期个税计算并最终影响实发；
  - **税后工资人员**（税后固定工资、税后动态工资）：工资调整计入税后实发工资目标（目标净额 = 固定工资 + 工资调整），以此闭式反推税前应发与当月个税，确保实发金额精确对齐调整后的目标。
- **员工档案 Tab (Tab 1) 顶部 KPI 卡片重构**：
  - 卡片 1:【在册员工总数】大字数值 23 人，副标题动态统计：`本月入职：X人 ｜ 本月离职：X人`；
  - 卡片 2:【基本工资总基数】大字数值 ¥ 54,650.00，副标题动态统计用工结构：`本月正式工：X人 ｜ 返聘工：X人 ｜ 其他：X人`；
  - 卡片 3:【社保公积金】主数值显示在保人数，副标题展示参保统计：`社会保险：X人 ｜ 公积金：X人`；
  - 卡片 4 & 5: 保留社会保险申报基数总额与住房公积金申报基数总额。
- **员工档案全面接入退休计算（吉众与祺富共用政策引擎）**：
  - 吉众员工档案全面接入国家《渐进式延迟法定退休年龄》政策引擎（与祺富共用一套底层算法）；
  - 自动推导年龄（按核算账期动态推算）、退休类别、原到龄年月、延迟到龄年月、退休预警状态（临退预警、已达原龄、已到法定退休年龄等）；
  - 员工档案表格增加 5 列独立展示：`原退休年龄`、`原退休年月`、`延迟退休年龄`、`延迟退休年月`、`退休状态`；
  - 员工档案新建/编辑弹窗集成实时退休测算预览卡片，输入身份证号即时自动推导年龄、性别、生日和退休窗口。
- **用工性质规范化 6 大标准分类**：
  - 统一规范为：`正式工`、`返聘工`、`其他-返聘工`、`其他-正式工`、`临时工`、`本月离职`；
  - 严格贯彻业务铁律：**本月离职、返聘工、其他-返聘工，均不参与下月保险和公积金**。
- **用工性质参与规则设置矩阵（吉众与祺富共用）**：
  - 员工档案工具栏新增【用工性质规则设置】快捷通道；
  - 弹窗展示 6 种用工性质对 5 大模块（`社会保险`、`住房公积金`、`个人所得税`、`工资核定表`、`现金发放表`）的勾选规则矩阵；
  - 打勾的人员参与对应模块的计算并写入该表中；未打勾则不参算、不写入表中；
  - 默认基准规则：正式工/其他-正式工全选；返聘工/其他-返聘工免社保公积金；临时工免社保公积金与个税；本月离职免下月社保公积金；
  - 设置持久化保存至 `Jizhong Employee Type Policy` 与 `Qifu Employee Type Policy`，并实时联动后端算薪与台账生成。

### Changed
- **删除部门与岗位（吉众与祺富彻底纯净化）**：
  - 吉众员工档案表格、考勤表格、编辑弹窗、历史大宽表中彻底移除 `部门` 与 `岗位` 字段与列；
  - 祺富员工档案表格、车间实发表、综合结算表、编辑弹窗中同步移除 `部门` 与 `岗位` 列；
  - DocType 层面设为隐藏/兼容，前端彻底杜绝视觉噪点。
- **工资核定与个税表展示优化**：
  - 个税未核定出来时，税后固定工资不显示税前工资与个税等，税后动态工资不显示税后工资，统一黄色标注“还未生成个税”；
  - 个税台账“目标工资”列严格对齐计薪方式：税后工资人员展示税后实发工资，税前工资人员展示税前应发工资。
- **历史数据穿透修复**：
  - 修复历史数据选择“全部账期”时因状态强约束导致只显示本月的问题，全部历史账期记录全量完整穿透展示。

## [v2026.10.13-iit-refactor] - 2026-10-13

### Added
- **通用中国居民个人所得税核心计算引擎 (Universal China IIT Engine)**：
  - 核心计算全面采用 `Decimal` 与 `ROUND_HALF_UP` 严格还原 Excel/VBA 舍入口径，彻底消除二进制浮点 0.01 元误差。
  - 税后工资反推采用闭式 7 级累计预扣模型，验算必须到分严格完全相等（`money_round(net_verified) == money_round(target_net)`），彻底废除 `abs < 0.02` 宽松容差。
  - 严格解耦“实发工资实际扣款 (`actual_payroll_deduction_cur`)”与“个税税前允许专项扣除 (`tax_deductible_special_cur`)”，支持公积金及各项社保法定抵扣封顶。
  - 祺富与吉众统一接入权威计算核心，两公司调用同一底层算法实现 0.00 元误差完全一致。
  - **陈亮 (A0001) 2026-07 真实黄金算例 1:1 对齐**：税前金额精确对齐至 **11,247.88 元**，当月个税 **61.86 元**，税后实发 **10,500.00 元**。
- **吉众薪酬工作台前置准入强拦截 (Prerequisite Gate)**：
  - 只有【员工档案】、【社会保险】、【住房公积金】以及【考勤与工时】（固定工资人员免考勤工时）全部核定确认后，才允许进入【工资核定】、【个人所得税】、【现金发放】等后续页面。
  - 前置未全部齐备前，点击后续 Tab 自动拦截并弹窗列出未完成步骤清单进行明确引导。
- **四大前置核定瞬间自动触发算薪与个税 (Instant Auto-Calculation)**：
  - 在前置核定最后一步确认的瞬间，后台即刻自动触发执行全员薪酬核算与个税累计预扣计算，无需用户手动寻找或点击“执行月度薪酬核算”按钮。
- **吉众全要素综合历史数据大宽表 (Full-Element Comprehensive Master Ledger)**：
  - 扩展历史数据台账至 45+ 列全要素大宽表，系统涵盖：人事档案、考勤与工时、工资薪酬收入、个人五险一金扣除分项、专项附加扣除 7 项分项、个人所得税核算明细、税后实发与 5 档现金配钞、单位统筹成本分项与企业综合总成本。
  - 支持“本月当前数据（全部在册人员）”、各个历史归档月份与“全部账期”无缝穿透切换，支持表头滑轮横向滚动。
- **个人所得税台账目标工资与设置优化**：
  - 个税台账“目标工资”列根据计薪方式动态标注明确的【税后】（实发）或【税前】（应发）胶囊徽标，杜绝业务概念混淆。
  - 个税台账左侧集成免征额度（默认上月值 5000.00 元/月）与计薪周期起始月（默认 12 月开始，可调整为 1 月开始）快捷设置面板。

### Changed
- **实现工资核定、个税、现金发放自动确认标绿与封账就绪**：
  - 四大前置步骤人工确认后触发自动算薪，【工资核定】、【个人所得税】、【现金发放】自动确认并同步标绿，全部 7 项步骤圆点全部为绿灯（\`status-ok\`）。
  - 测算完成后立即进入【可核定本月数据】就绪状态，顶栏【立即核定本月数据】与工资表【核定锁定 (只读封账)】按钮自动高亮激活，用户核对后可直接一键封账归档。
- **工资核定 KPI 卡片重构为 5 大核心财务指标**：
  - 全面更新为【合计税前工资】、【合计税后工资】、【合计社保】、【合计公积金】、【合计个税】5 张单行指标卡片。
  - 主数值精准对应：税前工资 ¥174,591.13 - 个人社保 ¥10,640.38 - 个人公积金 ¥3,986.00 - 代扣个税 ¥4,607.14 = 税后工资 ¥155,357.61，平账关系一目了然。
  - 副标题完整展现：在职计薪人数、草稿/已核定状态、现金实发、单位统筹成本与社保/公积金总额。
- **新增计算中动态过渡与标题自动流转**：
  - 在四大前置核定瞬间触发后台计算或点击一键测算时，【工资核定】、【个人所得税】、【现金发放】Tab 页签及明细单标题动态隐藏常规名称，切换显示【计算中...】及旋转呼吸指示灯。
  - 计算完成后，系统自动恢复正规标题（【工资核定】、【个人所得税】、【现金发放】与对应月度明细单标题），并平滑灌入完整的三表最新数据。
- **修复历史数据台账选择全部账期时的全量穿透展示**：
  - `get_tax_settlement_full_sheet` 增加 `period_month='ALL'` 支持，自动汇聚全部历史账期记录与大汇总。
  - 修复历史数据前端在选择【全部账期】时强制取当月的缺陷；个税 68 列台账、综合工资台账、五险一金明细表选择【全部账期】时，均能 100% 完整穿透并展示涵盖全部 20 个历史账期的 460+ 条全量记录。
- **修正确认与数据展示时序（三表同源同时生成）**：
  - 【工资核定】、【个人所得税】、【现金发放】三者是由同一次算薪操作同时生成的，数据相互影响闭环。
  - 彻底废除在已测算状态下把有效金额遮蔽为“还未生成个税”的逻辑；算薪完成后，工资核定表完整展示税前应发、各项扣除、代扣个税、实发薪资与现金发放，与个税 68 列台账、现金配钞表 100% 保持同步互通印证。
- 调整工作台页面 Tab 顺序为：【员工档案】-> 【社会保险】-> 【住房公积金】-> 【考勤与工时】-> 【工资核定】-> 【个人所得税】-> 【现金发放】-> 【历史数据】。
- 工资核定页面在个人所得税尚未确认生成前：
  - 税后固定工资：不显示税前工资与个税，实发显示约定固定工资，税前/个税列黄色高亮标注 `<span class="jz-status-badge jz-status-tax-pending">还未生成个税</span>`。
  - 动态计薪工资：不显示税后实发与现金发放，实发/现金/个税列黄色高亮标注 `<span class="jz-status-badge jz-status-tax-pending">还未生成个税</span>`。
- 修复历史账期个税起征点累计 SQL 读取逻辑，在遇到历史数据起征点缺失或为 0 时自动兜底为法定 5,000 元/月，保证 `prev_thresh` 历史累计连续性。

### Verification
- 单元测试套件 `test_china_iit_engine.py` 11 项核心个税与舍入测试 100% 通过。
- 薪酬模式与 UI 契约测试 `test_jizhong_salary_mode.py`、`test_salary_workbench_ui_contract.py` 全部 39 项测试 100% 通过。
- Playwright 桌面实机全流程测试通过：验证 Tab 顺序、前置准入拦截、黄色未生成状态、个税 68 列税后/税前标签、45 列综合历史大宽表，浏览器控制台 0 报错。
- `python scripts/run_ai_guards.py` 与 `python scripts/verify_ui_style_governance.py` 门禁 100% 通过。

## [Unreleased] - 2026-10-13

### Added

- Added a complete Jizhong payroll history center with four views:
  - 68-column individual income tax ledger.
  - 22-column social insurance and housing fund ledger.
  - 26-column payroll, attendance, and personnel ledger.
  - 14-column payroll summary.
- Added current-month personnel coverage to the Jizhong history center.
- Added period and employee filters for historical payroll records.
- Added history export for each ledger view.
- Added inline monthly tax exemption amount settings beside the tax ledger confirmation action.
- Added monthly tax cycle start-month settings. The default cycle starts in December.
- Added tax-cycle recalculation after changing the exemption amount or cycle start month.
- Added salary-mode-aware target salary reporting in the tax ledger.

### Changed

- Moved the Jizhong payroll approval tab before the individual income tax tab.
- Added yellow `还未生成个税` status display when tax-dependent values are not ready.
- Kept tax-after fixed salary rows focused on target net salary before tax approval.
- Kept tax-before salary rows focused on gross salary before tax approval.
- Improved company-specific employee policy and payroll data isolation for Qifu and Jizhong.
- Updated payroll workflow, UI contracts, and verification scripts.

### Verification

- AI architecture governance passed with zero blocking violations.
- UI style governance passed with no new inline styles.
- Frappe migration and frontend asset build passed on October 13, 2026.
- Jizhong Playwright verification passed with zero console errors.
